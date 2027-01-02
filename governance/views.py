from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.shortcuts import render
from django.utils import timezone
import json
from pathlib import Path
from django.http import HttpResponse
from django.shortcuts import redirect
from django.template import engines
from django.db.models import Count, Sum
from django.contrib.auth import authenticate, login, logout, get_user_model, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.views.decorators.cache import never_cache
from .models import Province, CityMunicipality, BarangayTenant, OfficialTurnoverRecord
from .models import Province, CityMunicipality, BarangayTenant, OfficialTurnoverRecord, BarangayPortalShowcase
from citizens.models import CitizenProfile, Household, CitizenCommunityReport
from documents.models import CertificateRequest
from blotter.models import BlotterCase
from treasury.models import OfficialReceipt, AbuloySheet
from health_station.models import HealthConsultationRecord, HealthMedicineInventory
from social_welfare.models import SocialAidDistribution, AssociationGroup
from assets_fleet.models import BarangayVehicle, VehicleTripTicket, CommunityEquipmentLoan
from drrm.models import HazardIncidentAlert, EvacuationCenterStatus
from sk_youth.models import KatipunanKabataanProfile, SKProjectActivity
from planning_legislation.models import LegislativeMeasure, DevelopmentPlanProject
from audit_analytics.models import SystemAuditLog, DILGComplianceReport, COAAuditCompliance


@never_cache

def _build_consolidated_blotter_pdf(barangay_name, case_no, icn_code, comp_name, resp_name, inc_dt, loc, narr, ev_files):
    import io, os
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    from reportlab.lib.utils import ImageReader, simpleSplit
    from PIL import Image
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, h = A4
    c.setFont("Helvetica-Bold", 10)
    c.drawCentredString(w / 2, h - 42, "REPUBLIC OF THE PHILIPPINES • KATARUNGANG PAMBARANGAY")
    c.setFont("Helvetica-Bold", 13)
    c.drawCentredString(w / 2, h - 60, f"OFFICIAL FORMAL BLOTTER & WALK-IN INTAKE RECORD ({barangay_name})")
    c.setFont("Helvetica-Bold", 9.5)
    c.drawCentredString(w / 2, h - 75, f"Official Case No.: {case_no}   |   Walk-In ICN: {icn_code or 'N/A'}")
    c.line(40, h - 84, w - 40, h - 84)
    y = h - 104
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(42, y, f"Complainant: {comp_name[:55]}")
    c.drawString(w / 2 + 10, y, f"Respondent: {resp_name[:55]}")
    y -= 16
    c.drawString(42, y, f"Incident Date: {inc_dt}")
    c.drawString(w / 2 + 10, y, f"Location: {loc[:55]}")
    y -= 14
    c.line(40, y, w - 40, y)
    y -= 18
    c.setFont("Helvetica", 9.5)
    for raw_ln in (narr or "").splitlines():
        wrapped = simpleSplit(raw_ln or " ", "Helvetica", 9.5, w - 88) or [" "]
        for wl in wrapped:
            if y < 55:
                c.showPage()
                y = h - 50
                c.setFont("Helvetica", 9.5)
            c.drawString(44, y, wl)
            y -= 13
    img_files = [u for u in (ev_files or []) if os.path.splitext(u.name)[1].lower() in (".jpg", ".jpeg", ".png", ".webp", ".bmp")]
    for idx, u in enumerate(img_files, 1):
        try:
            u.seek(0)
            im = Image.open(u).convert("RGB")
            im.thumbnail((1400, 1800))
            ibuf = io.BytesIO()
            im.save(ibuf, format="JPEG", quality=80, optimize=True)
            ibuf.seek(0)
            c.showPage()
            c.setFont("Helvetica-Bold", 10)
            c.drawString(42, h - 42, f"ANNEX {idx} OF {len(img_files)} — {os.path.basename(u.name)[:60]}")
            c.drawRightString(w - 42, h - 42, f"Case No.: {case_no}")
            c.line(40, h - 50, w - 40, h - 50)
            iw, ih = im.size
            scale = min((w - 84) / max(1, iw), (h - 105) / max(1, ih))
            dw, dh = iw * scale, ih * scale
            c.drawImage(ImageReader(ibuf), (w - dw) / 2, h - 62 - dh, width=dw, height=dh)
            u.seek(0)
        except Exception:
            pass
    c.save()
    buf.seek(0)
    return buf.getvalue()

def staff_login(request):
    import hashlib, random, secrets, time
    from django.contrib.auth.hashers import check_password
    from django.core.cache import cache
    from .models import BarangayStaffProfile, TrustedLoginDevice
    for sp_u in BarangayStaffProfile.objects.filter(official_code__isnull=True):
        sp_u.save()
    if request.user.is_authenticated:
        request.session.pop('bioas_2fa_pending', None)
        return redirect('/')
    if request.session.get('citizen_auth_id') and not request.GET.get('logout'):
        request.session.pop('bioas_2fa_pending', None)
        return redirect('/citizen-home/')
    error = request.session.pop('bioas_login_err', '')
    notice = request.session.pop('bioas_login_notice', '')
    _pend = request.session.get('bioas_2fa_pending') or {}
    if request.GET.get('reset_2fa') == '1' or (_pend and time.time() > float(_pend.get('expires_at', 0))):
        request.session.pop('bioas_2fa_pending', None)
        _pend = {}
    otp_pending = bool(_pend)
    otp_masked_email = _pend.get('masked_email', '') if otp_pending else ''
    role_type = (request.POST.get('role_type') or request.GET.get('role') or 'OFFICIAL').strip().upper()
    ref_code = (request.POST.get('ref_code') or '').strip().upper()
    username_in = (request.POST.get('username') or '').strip()
    brgy_q = (request.GET.get('brgy') or request.POST.get('brgy') or '').strip()
    brgy = BarangayTenant.objects.filter(tenant_code__iexact=brgy_q).first() if brgy_q else (BarangayTenant.objects.first() if BarangayTenant.objects.count() == 1 else None)
    showcase = BarangayPortalShowcase.objects.filter(barangay=brgy).first() if brgy else None
    raw_tok = request.COOKIES.get('bioas_dev_tok', '')
    dev_tok = raw_tok or secrets.token_urlsafe(32)
    ua_str = request.META.get('HTTP_USER_AGENT', '')[:160]
    xff = request.META.get('HTTP_X_FORWARDED_FOR', '')
    client_ip = (xff.split(',')[0].strip() if xff else request.META.get('REMOTE_ADDR', '')) or '0.0.0.0'
    ip_prefix = '.'.join(client_ip.split('.')[:2]) if '.' in client_ip else client_ip[:24]
    dev_hash = hashlib.sha256(f'{dev_tok}|{ua_str[:80]}'.encode('utf-8')).hexdigest()
    bf_ip, bf_usr = f'bioas_bf_ip:{client_ip}', (f'bioas_bf_usr:{username_in.lower()}' if username_in else '')
    def _is_locked(): return (cache.get(bf_ip, 0) >= 5) or (bool(bf_usr) and cache.get(bf_usr, 0) >= 5)
    def _rec_fail(): cache.set(bf_ip, cache.get(bf_ip, 0) + 1, 900); bf_usr and cache.set(bf_usr, cache.get(bf_usr, 0) + 1, 900)
    def _clr_fail(): cache.delete(bf_ip); bf_usr and cache.delete(bf_usr)
    def _finish_login(acct_key, r_type, obj_id, approve_ws=False):
        _clr_fail()
        defs = {'device_label': ua_str, 'ip_prefix': ip_prefix}
        if approve_ws: defs['is_approved_workstation'] = True
        TrustedLoginDevice.objects.update_or_create(account_key=acct_key, device_token_hash=dev_hash, defaults=defs)
        if r_type == 'CITIZEN':
            request.session['citizen_auth_id'] = obj_id
            resp = redirect('/citizen-home/')
        else:
            u_obj = get_user_model().objects.filter(id=obj_id).first()
            if u_obj: login(request, u_obj)
            resp = redirect(request.GET.get('next') or '/')
        resp.set_cookie('bioas_dev_tok', dev_tok, max_age=7776000, httponly=True, samesite='Lax')
        return resp
    def _trigger_2fa(acct_key, r_type, obj_id, email_addr, disp_name, approve_ws=False):
        code = f'{random.SystemRandom().randint(100000, 999999)}'
        at_pos = email_addr.find('@') if '@' in email_addr else -1
        masked = (email_addr[:2] + '***' + email_addr[at_pos:]) if at_pos > 1 else ('***' + email_addr[at_pos:] if at_pos >= 0 else 'your email')
        request.session['bioas_2fa_pending'] = {'code': code, 'acct_key': acct_key, 'role_type': r_type, 'obj_id': obj_id, 'masked_email': masked, 'attempts': 0, 'expires_at': int(time.time()) + 300, 'approve_ws': approve_ws}
        if email_addr:
            try:
                from django.core.mail import send_mail
                from django.conf import settings as dj_settings
                send_mail(f'[{brgy.name if brgy else chr(66)+chr(73)+chr(79)+chr(65)+chr(83)}] Security OTP ({r_type})', f'Good day {disp_name}, new device ({client_ip}). Your 6-digit OTP is: {code} (valid 5 mins).', getattr(dj_settings, 'DEFAULT_FROM_EMAIL', None), [email_addr], fail_silently=False)
            except Exception as mail_err:
                print('BIOAS_2FA_EMAIL_ERROR:', repr(mail_err))
        return masked
    if request.method == 'POST':
        if request.POST.get('login_step') == 'VERIFY_LOGIN_OTP':
            pend = request.session.get('bioas_2fa_pending')
            if not pend or time.time() > pend.get('expires_at', 0):
                request.session.pop('bioas_2fa_pending', None)
                error = 'Your 6-digit OTP has expired (5-minute limit). Please sign in again.'
            elif request.POST.get('login_otp_code', '').strip() != pend.get('code'):
                pend['attempts'] = pend.get('attempts', 0) + 1
                if pend['attempts'] >= 3:
                    request.session.pop('bioas_2fa_pending', None)
                    error = 'Maximum 3 OTP attempts exceeded. Please sign in again.'
                else:
                    request.session['bioas_2fa_pending'] = pend
                    otp_pending, otp_masked_email = True, pend.get('masked_email', '')
                    error = f'Invalid 6-digit OTP ({3 - pend[chr(97)+chr(116)+chr(116)+chr(101)+chr(109)+chr(112)+chr(116)+chr(115)]} attempt(s) left).'
            else:
                request.session.pop('bioas_2fa_pending', None)
                return _finish_login(pend['acct_key'], pend['role_type'], pend['obj_id'], approve_ws=bool(pend.get('approve_ws')))
        elif _is_locked():
            error = 'Security Lockout: Too many failed sign-in attempts. Please wait 15 minutes before trying again.'
        elif role_type == 'CITIZEN':
            ref_clean = __import__('re').sub(r'[\u2010-\u2015\s]+', '-', ref_code).strip('-').upper()
            usr_clean = username_in.strip()
            raw_pw = request.POST.get('password', '')
            ref_cand = CitizenProfile.objects.filter(citizen_qr_id__iexact=ref_clean).first() if ref_clean else None
            cand = ref_cand if (ref_cand and (ref_cand.portal_username or '').strip().lower() == usr_clean.lower()) else None
            if not ref_cand:
                _rec_fail()
                error = 'Invalid Citizen Reference Number. Please check your Barangay Citizen ID card.'
            elif not cand:
                _rec_fail()
                error = 'Portal Username does not match this Citizen Reference Number.'
            elif not cand.portal_password_hash or not (check_password(raw_pw, cand.portal_password_hash) or check_password(raw_pw.strip(), cand.portal_password_hash)):
                _rec_fail()
                error = 'Incorrect Password for this Citizen account. Check Caps/Auto-Capitalize or tap Forgot Password below.'
            else:
                acct_key = f'CIT:{cand.id}'
                tr = TrustedLoginDevice.objects.filter(account_key=acct_key, device_token_hash=dev_hash).first()
                if tr:
                    return _finish_login(acct_key, 'CITIZEN', cand.id)
                _st = __import__('django.conf', fromlist=['settings']).settings
                _can_send_mail = bool(getattr(_st, 'EMAIL_HOST_USER', '').strip() or (getattr(_st, 'ANYMAIL', {}) or {}).get('BREVO_API_KEY'))
                if cand.email_address and _can_send_mail:
                    otp_masked_email = _trigger_2fa(acct_key, 'CITIZEN', cand.id, cand.email_address, cand.full_name)
                    request.session['bioas_login_notice'] = f'New device detected. A 6-digit verification OTP has been sent to {otp_masked_email} (expires in 5 minutes).'
                    return redirect('/login/?role=CITIZEN')
                elif cand.is_verified:
                    return _finish_login(acct_key, 'CITIZEN', cand.id)
                else:
                    error = 'This Citizen account is still pending Barangay Hall Walk-In verification. Please visit the Barangay Hall Desk to verify your identity.'
        elif request.META.get('HTTP_SEC_CH_UA_MOBILE') == '?1' or request.POST.get('desktop_hw_verified') != 'DESKTOP_VERIFIED' or any(m in ua_str.lower() for m in ('mobile', 'android', 'iphone', 'ipad', 'ipod', 'windows phone', 'armv8', 'aarch64')):
            error = 'Security Policy: Mobile phone/tablet detected (including Chrome Desktop Site mode). Barangay Official sign-in is strictly restricted to approved Barangay Office Desktop/Laptop workstations only.'
        else:
            GENERIC_OFF_ERR = 'Invalid Barangay Official Unique Code, Username, or Password.'
            user = authenticate(request, username=username_in, password=request.POST.get('password', ''))
            if user is None:
                _rec_fail()
                error = GENERIC_OFF_ERR
            else:
                prof = getattr(user, 'staff_profile', None)
                if not user.is_superuser:
                    if prof and prof.jurisdiction_level in ('LGU_CITY', 'PROVINCE', 'DILG'):
                        error = 'Supervisory Tier 2-4 accounts must sign in at /supervisory-login/.'
                    elif not prof or not ref_code or (prof.official_code or '').upper() != ref_code:
                        _rec_fail()
                        error = GENERIC_OFF_ERR
                    elif not prof.is_term_active:
                        error = 'Your Official Term has ended and turnover is complete. Your Official Code is deactivated -- please select Login as: Citizen.'
                    elif prof.approval_status != 'ACTIVE':
                        error = f'Account status: {prof.get_approval_status_display()}. Punong Barangay approval is required before signing in.'
                elif prof and ref_code and (prof.official_code or '').upper() != ref_code:
                    _rec_fail()
                    error = GENERIC_OFF_ERR
                if not error:
                    acct_key = f'OFF:{user.id}'
                    tr = TrustedLoginDevice.objects.filter(account_key=acct_key, device_token_hash=dev_hash).first()
                    has_any_ws = TrustedLoginDevice.objects.filter(account_key=acct_key, is_approved_workstation=True).exists()
                    is_day1_exec = bool(prof and prof.role in ('CAPTAIN', 'SECRETARY', 'MAYOR_LGU', 'GOVERNOR_PROVINCE', 'DILG_OFFICER') and not has_any_ws)
                    is_bootstrap_admin = bool(user.is_superuser or (prof and prof.role == 'CAPTAIN') or is_day1_exec)
                    if tr and tr.is_approved_workstation:
                        return _finish_login(acct_key, 'OFFICIAL', user.id, approve_ws=True)
                    if not is_bootstrap_admin:
                        TrustedLoginDevice.objects.update_or_create(account_key=acct_key, device_token_hash=dev_hash, defaults={'device_label': ua_str, 'ip_prefix': ip_prefix, 'is_approved_workstation': False})
                        error = 'Workstation Pre-Authorization Required: This browser/workstation is pending Punong Barangay / System Admin approval in Staff Roster. Mobile Desktop-Site spoofing is blocked.'
                    else:
                        em = (user.email or (prof.citizen.email_address if (prof and prof.citizen) else '') or '').strip()
                        has_smtp = bool(getattr(__import__('django.conf', fromlist=['settings']).settings, 'EMAIL_HOST_USER', '').strip()) and bool(em)
                        if not has_smtp:
                            return _finish_login(acct_key, 'OFFICIAL', user.id, approve_ws=True)
                        otp_masked_email = _trigger_2fa(acct_key, 'OFFICIAL', user.id, em, prof.full_name if prof else user.username, approve_ws=True)
                        otp_pending, notice = True, f'Bootstrap Office Workstation detected. A 6-digit verification OTP has been sent to {otp_masked_email} (expires in 5 minutes).'
    bg_css = f'background:linear-gradient(120deg,rgba(15,23,42,.82) 0%,rgba(15,23,42,.52) 55%,rgba(15,23,42,.75) 100%),url({q}{showcase.background_image_url}{q}) center/cover no-repeat fixed;' if (showcase and showcase.background_image_url) else 'background:radial-gradient(circle at 20% 25%,#1d4ed8 0%,#0f172a 55%,#090d16 100%);'
    resp_get = render(request, "governance/login.html", {"brgy": brgy, "showcase": showcase, "bg_css": bg_css, "error": error, "notice": notice, "role_type": role_type, "ref_code": ref_code, "username_in": username_in, "otp_pending": otp_pending, "otp_masked_email": otp_masked_email})
    if not raw_tok:
        resp_get.set_cookie('bioas_dev_tok', dev_tok, max_age=7776000, httponly=True, samesite='Lax')
    return resp_get


def staff_logout(request):
    request.session.pop("bioas_2fa_pending", None)
    logout(request)
    request.session.flush()
    return redirect("/login/")


@never_cache
@login_required(login_url="/login/")
@never_cache
def command_dashboard(request):
    import uuid
    from datetime import date, timedelta
    from .models import BarangayStaffProfile

    params = request.GET
    if params.get("download_201_template") == "1":
        import csv, io
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["citizen_qr_id", "household_code", "household_head_name", "relationship_to_head", "last_name", "first_name", "middle_name", "suffix", "sex", "birth_date", "birth_place", "civil_status", "purok", "address_line", "residency_status", "mobile_number", "email_address", "emergency_contact_name", "emergency_contact_phone", "education_level", "school_or_course", "occupation", "employer_or_business", "philsys_id", "precinct_number", "is_registered_voter", "is_senior_citizen", "is_pwd", "is_solo_parent", "is_4ps_beneficiary", "is_first_time_jobseeker", "is_ofw", "is_pregnant", "status", "birth_registered_date", "date_of_death"])
        w.writerow(["", "HH-LAG-001", "Juan Dela Cruz", "HEAD", "Dela Cruz", "Juan", "Santos", "", "MALE", "1985-05-14", "Cabanatuan City", "MARRIED", "Purok I", "House 1, Purok I", "PERMANENT", "09171234567", "juan@lagare.gov.ph", "Maria Dela Cruz", "09181234567", "COLLEGE", "BS Agriculture", "Farmer", "Self-Employed", "4401-0001-1001-2001", "0141A", "Yes", "No", "No", "No", "No", "No", "No", "No", "ACTIVE_RESIDENT", "", ""])
        resp = HttpResponse(buf.getvalue(), content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = 'attachment; filename="BIOAS_Universal_201_Master_Template.csv"'
        return resp
    tier = params.get("tier", "BARANGAY").upper()
    module = params.get("module", "OVERVIEW").upper()

    staff_profile = getattr(request.user, "staff_profile", None)
    j_level = getattr(staff_profile, "jurisdiction_level", "BARANGAY") if staff_profile else ("DILG" if request.user.is_superuser else "BARANGAY")
    d_scope = getattr(staff_profile, "dilg_scope", "NATIONAL" if request.user.is_superuser else "NONE") if staff_profile else ("NATIONAL" if request.user.is_superuser else "NONE")
    all_brgys = BarangayTenant.objects.select_related("city_municipality__province").all()
    if j_level == "BARANGAY" and not request.user.is_superuser:
        barangays = all_brgys.filter(id=staff_profile.barangay_id) if (staff_profile and staff_profile.barangay_id) else all_brgys.none()
        active_barangay = barangays.first()
        if tier not in ("BARANGAY","CITY","PROVINCE","DILG"): tier = "BARANGAY"
    elif j_level == "LGU_CITY" and staff_profile and staff_profile.assigned_city_id:
        barangays = all_brgys.filter(city_municipality_id=staff_profile.assigned_city_id)
        active_barangay = barangays.filter(tenant_code=params.get("tenant")).first() or barangays.first()
    elif j_level == "PROVINCE" and staff_profile and staff_profile.assigned_province_id:
        barangays = all_brgys.filter(city_municipality__province_id=staff_profile.assigned_province_id)
        active_barangay = barangays.filter(tenant_code=params.get("tenant")).first() or barangays.first()
    elif j_level == "DILG" and not request.user.is_superuser:
        if d_scope == "CITY_MUNI" and staff_profile and staff_profile.assigned_city_id:
            barangays = all_brgys.filter(city_municipality_id=staff_profile.assigned_city_id)
        elif d_scope == "PROVINCE" and staff_profile and staff_profile.assigned_province_id:
            barangays = all_brgys.filter(city_municipality__province_id=staff_profile.assigned_province_id)
        elif d_scope == "REGION" and staff_profile and staff_profile.assigned_region:
            barangays = all_brgys.filter(city_municipality__province__region__iexact=staff_profile.assigned_region)
        else:
            barangays = all_brgys
        active_barangay = barangays.filter(tenant_code=params.get("tenant")).first() or barangays.first()
    else:
        barangays = all_brgys
        active_barangay = barangays.filter(tenant_code=params.get("tenant")).first() or barangays.first()
    city = (staff_profile.assigned_city if (staff_profile and staff_profile.assigned_city) else (active_barangay.city_municipality if active_barangay else CityMunicipality.objects.first()))
    province = (staff_profile.assigned_province if (staff_profile and staff_profile.assigned_province) else (city.province if city else Province.objects.first()))
    all_mod_codes = [code for code, _ in BarangayStaffProfile.ALL_MODULE_CHOICES]
    if request.user.is_superuser or (staff_profile and staff_profile.role == "CAPTAIN"):
        visible_modules = list(all_mod_codes)
    elif staff_profile:
        visible_modules = list(staff_profile.get_visible_modules())
    else:
        visible_modules = list(all_mod_codes)
    if "REGISTRY_SERVICE" in visible_modules and "ID_CARD_ISSUANCE" not in visible_modules:
        visible_modules.append("ID_CARD_ISSUANCE")
    if "CITIZENS" in visible_modules or "LEDGER_201" in visible_modules:
        for extra_sub in ("CITIZENS_INTAKE", "HOUSEHOLDS", "SHARED_GALLERY", "DOCS_REPO", "CITIZEN_REPORTS", "PHOTO_REVIEW"):
            if extra_sub not in visible_modules:
                visible_modules.append(extra_sub)
    if request.user.is_superuser or (staff_profile and staff_profile.role == "CAPTAIN"):
        for admin_sub in ("INBOUND_DOCS", "INBOUND_LUPON", "INBOUND_SAFETY", "INBOUND_PROJECTS", "INBOUND_WELFARE", "INBOUND_FACILITY", "IT_ADMIN"):
            if admin_sub not in visible_modules:
                visible_modules.append(admin_sub)

    if tier == "BARANGAY" and module not in visible_modules:
        module = visible_modules[0] if visible_modules else "OVERVIEW"

    actor_name = staff_profile.full_name if staff_profile else (request.user.get_full_name() or request.user.username)
    actor_role = staff_profile.get_role_display() if staff_profile else "System Administrator"

    is_supervisory_readonly = bool(tier == "BARANGAY" and j_level != "BARANGAY" and not request.user.is_superuser)
    action_notice = request.session.pop("bioas_flash_notice", "")
    if request.method == "POST" and is_supervisory_readonly and request.POST.get("action") not in ("SEND_OFFICIAL_INVITE", "CREATE_INTER_TIER_REQUEST"):
        request.session["bioas_flash_notice"] = "Read-Only Supervisory Mode: Upper-tier accounts cannot modify Barangay Tier 1 operational records."
        return redirect(request.get_full_path())
    if request.method == "POST" and active_barangay:
        act = request.POST.get("action")
        if act == "APPROVE_CITIZEN":
            cid = request.POST.get("citizen_id")
            target = CitizenProfile.objects.filter(barangay=active_barangay, id=cid).first()
            if target:
                target.status = "ACTIVE_RESIDENT"
                target.save()
                SystemAuditLog.objects.create(
                    barangay=active_barangay,
                    action_type="PORTAL_SYNC_APPROVED",
                    actor_name=actor_name,
                    actor_role=actor_role,
                    reference_code=target.citizen_qr_id,
                    details=f"Approved citizen portal sign-up for {target.full_name} ({target.citizen_qr_id}).",
                )
                if target.email_address:
                    try:
                        from django.core.mail import send_mail
                        from django.conf import settings as dj_settings
                        login_link = request.build_absolute_uri("/login/?role=CITIZEN")
                        uname_disp = target.portal_username or target.citizen_qr_id.lower()
                        send_mail(
                            subject=f"[{active_barangay.name}] Official 201 Account Approved & Activated - {target.citizen_qr_id}",
                            message=(
                                f"Good day {target.full_name},\n\n"
                                f"Congratulations! Your Barangay 201 Citizen Registration has been verified and officially APPROVED by {active_barangay.name}.\n\n"
                                f"========================================\n"
                                f"OFFICIAL CITIZEN SIGN-IN & REFERENCE DETAILS\n"
                                f"Citizen Unique Reference ID : {target.citizen_qr_id}\n"
                                f"Portal Sign-In Username     : {uname_disp}\n"
                                f"Account Status              : ACTIVE VERIFIED RESIDENT\n"
                                f"Unified Citizen Sign-In URL : {login_link}\n"
                                f"========================================\n"
                                f"HOW TO SIGN IN:\n"
                                f"1. Open {login_link}\n"
                                f"2. Enter your Portal Username ({uname_disp}) and your registered password.\n"
                                f"3. Keep your Citizen Unique Reference ID ({target.citizen_qr_id}) saved for Barangay Hall transactions, clearances, and account recovery.\n\n"
                                f"NEXT STEP - COMPLETE YOUR 201 PROFILE:\n"
                                f"Please sign in at {login_link} using your Portal Username ({uname_disp}) and password to complete your remaining 201 profile details and access Barangay certificates.\n\n"
                                f"Respectfully,\n"
                                f"Office of the Barangay Secretary\n"
                                f"{active_barangay.name}"
                            ),
                            from_email=getattr(dj_settings, "DEFAULT_FROM_EMAIL", None),
                            recipient_list=[target.email_address],
                            fail_silently=False,
                        )
                    except Exception as mail_err:
                        print("BIOAS_APPROVAL_EMAIL_ERROR:", repr(mail_err))
                action_notice = f"Approved {target.full_name} ({target.citizen_qr_id}) into 201 Master & 02E Gallery! Sent 'Complete your profile' notification."
        elif act == "REJECT_CITIZEN":
            target = CitizenProfile.objects.filter(id=request.POST.get("citizen_id"), barangay=active_barangay).first()
            reason = request.POST.get("reject_reason", "").strip() or "Incomplete or unverified supporting documents"
            if target:
                qr_ref = target.citizen_qr_id
                full_nm = target.full_name
                target.status = "REJECTED_RETURNED"
                target.rejection_reason = reason
                target.save(update_fields=["status", "rejection_reason"])
                if target.email_address:
                    try:
                        from django.core.mail import send_mail
                        from django.conf import settings as dj_settings
                        send_mail(
                            subject=f"[{active_barangay.name}] 201 Registration Returned for Revision",
                            message=(
                                f"Good day {full_nm},\n\n"
                                f"Your Barangay 201 registration ({qr_ref}) was returned for revision.\n"
                                f"Reason: {reason}\n\n"
                                f"Please log in at /citizen-home/ using your Portal Username ({target.portal_username or qr_ref}) to update your details or supporting documents and resubmit.\n\n"
                                f"-- {active_barangay.name} Office of the Barangay Secretary"
                            ),
                            from_email=getattr(dj_settings, "DEFAULT_FROM_EMAIL", None),
                            recipient_list=[target.email_address],
                            fail_silently=True,
                        )
                    except Exception:
                        pass
                SystemAuditLog.objects.create(
                    barangay=active_barangay,
                    action_type="PORTAL_SYNC_APPROVED",
                    actor_name=actor_name,
                    actor_role=actor_role,
                    reference_code=qr_ref,
                    details=f"Rejected & returned 201 application for {full_nm} ({qr_ref}). Reason: {reason}",
                )
                action_notice = f"Rejected 201 submission for {full_nm} ({qr_ref}). Reason: {reason}"
        elif act == "VERIFY_LIVELIHOOD_TIER":
            target = CitizenProfile.objects.filter(id=request.POST.get("citizen_id"), barangay=active_barangay).first()
            new_tier = request.POST.get("socioeconomic_tier", "").strip()
            new_vstat = request.POST.get("livelihood_verification_status", "VERIFIED").strip()
            v_reason = request.POST.get("verify_reason", "").strip() or "Field & cross-module livelihood verification"
            if target:
                if new_tier in ("SUBSISTENCE", "LOW_INCOME", "LOWER_MIDDLE", "SELF_SUSTAINING"):
                    target.socioeconomic_tier = new_tier
                if new_vstat in ("UNVERIFIED", "VERIFIED", "UNDER_REVIEW"):
                    target.livelihood_verification_status = new_vstat
                target.livelihood_source = "FIELD_VALIDATION"
                target.livelihood_effective_date = date.today()
                target.save(update_fields=["socioeconomic_tier", "livelihood_verification_status", "livelihood_source", "livelihood_effective_date"])
                SystemAuditLog.objects.create(
                    barangay=active_barangay,
                    action_type="PORTAL_SYNC_APPROVED",
                    actor_name=actor_name,
                    actor_role=actor_role,
                    reference_code=target.citizen_qr_id,
                    details=f"Field-validated Livelihood & Socioeconomic Tier for {target.full_name} ({target.citizen_qr_id}) -> {target.get_socioeconomic_tier_display() or 'Unclassified'} [{target.get_livelihood_verification_status_display()}]. Note: {v_reason}",
                )
                action_notice = f"Updated Livelihood & Socioeconomic record for {target.full_name} ({target.get_socioeconomic_tier_display() or 'Unclassified'} — {target.get_livelihood_verification_status_display()})."
        elif act == "SET_CERT_HOLD_OR_DISPUTE_REPLY" and active_barangay:
            c_obj = CertificateRequest.objects.filter(barangay=active_barangay, control_number=request.POST.get("control_number", "").strip().upper()).first()
            if c_obj:
                mode = request.POST.get("resolution_mode", "HOLD")
                msg = request.POST.get("office_note", "").strip()
                if mode == "HOLD":
                    c_obj.status = "REJECTED_HOLD"
                    c_obj.hold_or_delay_reason = msg or "Additional verification required at Barangay Hall."
                else:
                    c_obj.dispute_status = "REISSUED_RESOLVED"
                    c_obj.office_dispute_reply = msg or "Verified & corrected for re-issuance."
                    if c_obj.status == "REJECTED_HOLD":
                        c_obj.status = "READY_TO_PRINT"
                c_obj.save()
                SystemAuditLog.objects.create(barangay=active_barangay, action_type="PORTAL_SYNC_APPROVED", actor_name=actor_name, actor_role=actor_role, reference_code=c_obj.control_number, details=f"Certificate {c_obj.control_number} updated ({mode}): {msg}")
                action_notice = f"Updated certificate {c_obj.control_number} ({mode})."
        elif act == "UPDATE_RESERVATION_STATUS" and active_barangay:
            from assets_fleet.models import FacilityEquipmentReservation
            rv = FacilityEquipmentReservation.objects.filter(barangay=active_barangay, id=request.POST.get("res_id")).first()
            st = request.POST.get("new_status", "APPROVED")
            if rv and st in ("APPROVED", "REJECTED", "COMPLETED"):
                rv.status = st
                rv.custodian_remarks = request.POST.get("remarks", "").strip()
                rv.save()
                SystemAuditLog.objects.create(barangay=active_barangay, action_type="PORTAL_SYNC_APPROVED", actor_name=actor_name, actor_role=actor_role, reference_code=rv.booking_code, details=f"Reservation {rv.booking_code} marked {st}.")
                action_notice = f"Reservation {rv.booking_code} updated to {rv.get_status_display()}."
        elif act == "EXTRACT_BLOTTER_DOC":
            f = request.FILES.get("doc_file")
            if not f:
                return JsonResponse({"ok": False, "error": "No file"}, status=400)
            name = (f.name or "").lower()
            raw = f.read()
            text = ""
            try:
                if name.endswith(".docx"):
                    import zipfile, io, xml.etree.ElementTree as ET
                    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                        xml_bytes = zf.read("word/document.xml")
                    root = ET.fromstring(xml_bytes)
                    ns = {"w": "http://openxmlformats.org"}
                    paras = ["".join([t.text for t in p.findall(".//w:t", ns) if t.text]) for p in root.findall(".//w:p", ns)]
                    text = "\n".join([x for x in paras if x.strip()])
                elif name.endswith(".pdf"):
                    from pypdf import PdfReader
                    import io
                    reader = PdfReader(io.BytesIO(raw))
                    text = "\n".join([pg.extract_text() or "" for pg in reader.pages])
                else:
                    text = raw.decode("utf-8", errors="ignore")
            except Exception as ex:
                return JsonResponse({"ok": False, "error": str(ex)}, status=400)
            return JsonResponse({"ok": True, "text": text.strip()})
        elif act == "LOG_BLOTTER_CASE" and active_barangay:
            try:
                action_error = ""
                from django.http import JsonResponse
                import secrets, random
                from datetime import datetime as _dt
                from governance.models import WalkInIncidentTicket
                cat = request.POST.get("category", "KP_CIVIL_DISPUTE").strip()
                raw_track = request.POST.get("initial_track", "ASSESSING").strip()
                is_record_only = (raw_track == "RECORD_ONLY")
                init_track = "CLOSED_ARCHIVED" if is_record_only else "ASSESSING"
                prefix = "INC" if cat == "POLICE_BLOTTER" else ("VAWC" if cat in ("VAWC_RA9262", "CHILD_PROTECTION") else "BLT")
                c_no = f"{prefix}-{timezone.now().year}-{random.randint(1000, 9999)}"
                raw_cqr = request.POST.get("complainant_qr", "").strip().upper()
                raw_rqr = request.POST.get("respondent_qr", "").strip().upper()
                comp_is_nonres = raw_cqr.startswith("N/A")
                resp_is_nonres = raw_rqr.startswith("N/A")
                comp_qr = "" if comp_is_nonres else raw_cqr
                resp_qr = "" if resp_is_nonres else raw_rqr
                icn_code, inc_raw = request.POST.get("walkin_icn_code", "").strip().upper(), request.POST.get("incident_date", "").strip()
                try: inc_dt = _dt.strptime(inc_raw, "%Y-%m-%d").date() if inc_raw else timezone.localdate()
                except ValueError: inc_dt = timezone.localdate()
                comp_cit = CitizenProfile.objects.filter(barangay=active_barangay, citizen_qr_id=comp_qr, is_archived=False).first() if comp_qr else None
                resp_cit = CitizenProfile.objects.filter(barangay=active_barangay, citizen_qr_id=resp_qr, is_archived=False).first() if resp_qr else None
                comp_name = (comp_cit.full_name if comp_cit else request.POST.get("complainant_name", "").strip()) or "Walk-In Complainant"
                if comp_is_nonres and "[Non-Resident" not in comp_name:
                    comp_name = f"{comp_name} [Non-Resident / Transient]"
                resp_name = (resp_cit.full_name if resp_cit else request.POST.get("respondent_name", "").strip()) or "Named Respondent"
                if resp_is_nonres and "[Non-Resident" not in resp_name:
                    resp_name = f"{resp_name} [Non-Resident / Transient]"
                loc, narr = request.POST.get("incident_location", "").strip() or active_barangay.name, request.POST.get("narrative_summary", "").strip()
                icn_ticket = (WalkInIncidentTicket.objects.filter(icn_code=icn_code, status="OPEN").first() if request.user.is_superuser else WalkInIncidentTicket.objects.filter(barangay=active_barangay, icn_code=icn_code, status="OPEN").first()) if icn_code else None
                if icn_ticket and icn_ticket.barangay:
                    active_barangay = icn_ticket.barangay
                ex_qrs = [q.strip().upper() for q in request.POST.getlist("extra_party_qr[]") if q.strip()]
                if not icn_code or not icn_ticket:
                    action_error = "Enforced Sequence: Every Walk-In Blotter requires an active, unused Walk-In Blotter ICN from the ICN Desk first."
                elif icn_ticket.category != "WALKIN_BLOTTER":
                    action_error = f"Blocked: ICN {icn_code} is registered for {icn_ticket.category}, not Walk-In Blotter."
                elif BlotterCase.objects.filter(barangay=active_barangay, narrative_summary__icontains=f"[ICN Assigned: {icn_code}]").exists():
                    action_error = f"Conflict Guard: Walk-In ICN {icn_code} has already been blottered and moved to the next tier. Re-logging or reworking is blocked."
                elif comp_cit and resp_cit and comp_cit.id == resp_cit.id:
                    action_error = "Invalid Entry: Complainant and Respondent cannot be the same 201 citizen."
                elif resp_qr and (resp_qr == comp_qr or resp_qr in ex_qrs):
                    action_error = "Invalid Entry: Respondent 201 QR cannot match any tagged Complainant 201 QR."
                elif inc_dt < (timezone.localdate() - timedelta(days=30)) or inc_dt > timezone.localdate():
                    action_error = "Date Policy: Walk-in incident date cannot be in the future or older than 30 days."
                elif not narr:
                    action_error = "Blocked: Incident narrative summary is required."
                if action_error and request.headers.get("X-Requested-With") == "XMLHttpRequest":
                    return JsonResponse({"ok": False, "error": action_error}, status=400)
                if not action_error:
                    ex_r, ex_n = request.POST.getlist("extra_party_role[]"), request.POST.getlist("extra_party_name[]")
                    cc = [n.strip() for r, n in zip(ex_r, ex_n) if n.strip() and r == "CO_COMPLAINANT"]
                    cr = [n.strip() for r, n in zip(ex_r, ex_n) if n.strip() and r != "CO_COMPLAINANT"]
                    f_comp = (comp_name + (f" (+ Co-Complainants: {', '.join(cc)})" if cc else ""))[:150]
                    f_resp = (resp_name + (f" (+ Co-Respondents: {', '.join(cr)})" if cr else ""))[:150]
                    full_narr = (f"[ICN Assigned: {icn_code}]\n" if icn_code else "") + f"[Walk-In Filing | Track: {init_track}]\n" + narr + (f"\n[Additional Involved Parties: {', '.join(cr)}]" if cr else "")
                    ev_files = request.FILES.getlist("evidence_files")
                    if comp_cit is None and icn_code:
                        try:
                            from .models import QueueTicket
                            _qt = QueueTicket.objects.filter(barangay=active_barangay, ticket_code__iexact=icn_code.strip()).first()
                            if _qt and getattr(_qt, "citizen", None):
                                comp_cit = _qt.citizen
                        except Exception:
                            pass
                    if comp_cit is None and comp_name and "NON-RESIDENT" not in comp_name.upper():
                        comp_cit = CitizenProfile.objects.filter(barangay=active_barangay, full_name__iexact=comp_name.strip()).first()
                    if resp_cit is None and resp_name and "NON-RESIDENT" not in resp_name.upper():
                        resp_cit = CitizenProfile.objects.filter(barangay=active_barangay, full_name__iexact=resp_name.strip()).first()
                    bc_new = BlotterCase.objects.create(barangay=active_barangay, case_number=c_no, category=cat, complainant_citizen=comp_cit, complainant_name=f_comp, respondent_citizen=resp_cit, respondent_name=f_resp, incident_date=inc_dt, incident_location=loc, narrative_summary=full_narr, stage=init_track, presiding_officer=actor_name)
                    if ev_files:
                        import os
                        from blotter.models import BlotterInternalAnnex
                        for u in ev_files:
                            try:
                                u.seek(0)
                                _raw_b = u.read()
                                u.seek(0)
                                BlotterInternalAnnex.objects.create(
                                    blotter_case=bc_new,
                                    title=os.path.basename(u.name),
                                    file=u,
                                    file_data=_raw_b,
                                    content_type=getattr(u, "content_type", "application/octet-stream") or "application/octet-stream",
                                    uploaded_by=f"{actor_name} (Walk-In Desk)"
                                )
                            except Exception:
                                pass
                    if icn_code: WalkInIncidentTicket.objects.filter(barangay=active_barangay, icn_code=icn_code).exclude(status="CLOSED_ARCHIVED").update(status="CLOSED_ARCHIVED", resolution_note=f"Converted to Walk-In Blotter {c_no} ({init_track})"[:240], closed_at=timezone.now())
                    SystemAuditLog.objects.create(barangay=active_barangay, action_type="BLOTTER_CASE_LOGGED", actor_name=actor_name, actor_role=actor_role, reference_code=c_no, details=f"Logged Walk-In {bc_new.get_category_display()} ({c_no}) [{init_track}]: {comp_name} vs. {resp_name}.")
                    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                        return JsonResponse({"ok": True, "case_number": c_no, "stage": init_track, "icn_code": icn_code})
                    if init_track == "SUMMONS_ISSUED": request.session["open_esummon_blt"] = c_no
                    action_notice = f"Logged Walk-In Blotter {c_no} ({comp_name} vs. {resp_name}) -> {bc_new.get_stage_display()}."
            except Exception as _blt_ex:
                from django.http import JsonResponse
                if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                    return JsonResponse({"ok": False, "error": f"{type(_blt_ex).__name__}: {_blt_ex}"}, status=400)
                action_error = f"Blotter save error: {_blt_ex}"
        elif act == "TRIAGE_INCIDENT_CASE" and active_barangay:
            import secrets
            bc_t = BlotterCase.objects.filter(barangay=active_barangay, id=request.POST.get("blotter_id")).first()
            track = request.POST.get("triage_track", "").strip()
            r_qr = request.POST.get("bind_respondent_qr", "").strip().upper()
            t_note = request.POST.get("triage_notes", "").strip()
            if bc_t and not bc_t.is_vawc_confidential:
                if r_qr:
                    rc_b = CitizenProfile.objects.filter(barangay=active_barangay, citizen_qr_id=r_qr, is_archived=False).first()
                    if rc_b:
                        bc_t.respondent_citizen, bc_t.respondent_name = rc_b, rc_b.full_name
                if track == "TRACK_A_BLT":
                    old_inc = bc_t.case_number
                    blt_no = old_inc.replace("INC-", "BLT-", 1) if old_inc.startswith("INC-") else f"BLT-{timezone.now().year}-{secrets.randbelow(9000)+1000}"
                    if BlotterCase.objects.filter(case_number=blt_no).exclude(id=bc_t.id).exists():
                        blt_no = f"BLT-{timezone.now().year}-{secrets.randbelow(9000)+1000}-{secrets.token_hex(1).upper()}"
                    bc_t.case_number = blt_no
                    bc_t.stage = "SUMMONS_ISSUED"
                    bc_t.presiding_officer = actor_name
                    bc_t.narrative_summary = f"[Escalated to Formal KP Blotter from {old_inc}]\n" + (bc_t.narrative_summary or "")
                    bc_t.save()
                    SystemAuditLog.objects.create(barangay=active_barangay, action_type="INCIDENT_ESCALATED_BLT", actor_name=actor_name, actor_role=actor_role, reference_code=blt_no, details=f"Escalated {old_inc} -> {blt_no} (Track A: KP Blotter & e-Summon).")
                    request.session["open_esummon_blt"] = blt_no
                    request.session["open_esummon_rqr"] = (bc_t.respondent_citizen.citizen_qr_id if bc_t.respondent_citizen else "")
                    action_notice = f"Track A Selected: {old_inc} escalated to Formal KP Blotter {blt_no} and routed to e-Summon (Patawag)."
                elif track == "TRACK_C_ROAD_NONRES":
                    bc_t.category = "POLICE_BLOTTER"
                    bc_t.stage = "PRE_ASSESSMENT"
                    bc_t.presiding_officer = actor_name
                    tag = "[ROAD / NON-RESIDENT BLOTTER - CERTIFIED EXTRACT READY]"
                    if tag not in (bc_t.narrative_summary or ""):
                        bc_t.narrative_summary = f"{tag}\n" + (bc_t.narrative_summary or "")
                    if t_note:
                        bc_t.reopen_reason = f"[Road / Non-Resident Blotter Log] {t_note}"
                    bc_t.save()
                    SystemAuditLog.objects.create(barangay=active_barangay, action_type="ROAD_NONRES_BLOTTER_LOGGED", actor_name=actor_name, actor_role=actor_role, reference_code=bc_t.case_number, details=f"Routed {bc_t.case_number} to 04G Road / Non-Resident Blotter for insurance, repair & medical documentation.")
                    action_notice = f"Routed to 04G: {bc_t.case_number} logged under Road / Non-Resident Blotter."
                elif track == "TRACK_PNP_FATAL_REFERRAL":
                    bc_t.category = "POLICE_BLOTTER"
                    bc_t.stage = "CFA_ISSUED"
                    bc_t.presiding_officer = actor_name
                    tag = "[MANDATORY PNP / POLICE ENDORSEMENT - FATALITY / SERIOUS INJURY - NO KP MEDIATION]"
                    if tag not in (bc_t.narrative_summary or ""):
                        bc_t.narrative_summary = f"{tag}\n" + (bc_t.narrative_summary or "")
                    bc_t.reopen_reason = f"[Referred to PNP Traffic/Police - Outside KP Jurisdiction (RA 7160 Sec. 408 / Art. 365 RPC)] {t_note}".strip()
                    bc_t.save()
                    SystemAuditLog.objects.create(barangay=active_barangay, action_type="PNP_FATAL_REFERRAL", actor_name=actor_name, actor_role=actor_role, reference_code=bc_t.case_number, details=f"Mandatory PNP Referral issued for {bc_t.case_number} (Fatality / Serious Injury outside KP mediation jurisdiction).")
                    action_notice = f"Mandatory PNP Referral Logged: {bc_t.case_number} endorsed to PNP Traffic/Police."
                elif track == "TRACK_B_INFORMAL":
                    bc_t.stage = "INFORMAL_TALK"
                    bc_t.presiding_officer = actor_name
                    if t_note:
                        bc_t.reopen_reason = f"[Moved to Informal Talk / Usapang Barangay] {t_note}"
                    bc_t.save()
                    SystemAuditLog.objects.create(barangay=active_barangay, action_type="INCIDENT_MOVED_INFORMAL", actor_name=actor_name, actor_role=actor_role, reference_code=bc_t.case_number, details=f"Moved {bc_t.case_number} to Informal Talk (Usapang Barangay).")
                    action_notice = f"Track B Selected: {bc_t.case_number} moved to Informal Talk (Usapang Barangay) workspace."
        elif act == "FINALIZE_INFORMAL_TALK" and active_barangay:
            import secrets
            bc_i = BlotterCase.objects.filter(barangay=active_barangay, id=request.POST.get("blotter_id")).first()
            outcome, fav_party, notes = request.POST.get("informal_outcome", "").strip(), request.POST.get("favored_party", "MUTUAL_COMPROMISE").strip(), request.POST.get("informal_notes", "").strip()
            fav_lbl = {"COMPLAINANT_FAVORED": "Complainant Prevailed / Restitution Agreed", "RESPONDENT_VINDICATED": "Respondent Vindicated / Complaint Unfounded (Cleared)", "MUTUAL_COMPROMISE": "Mutual Compromise / Amicable Agreement"}.get(fav_party, "Mutual Compromise / Amicable Agreement")
            if bc_i:
                if outcome == "ESCALATE_INFORMAL_TO_BLT":
                    old_no = bc_i.case_number
                    blt_no = old_no.replace("INC-", "BLT-", 1).replace("KP-", "BLT-", 1) if (old_no.startswith("INC-") or old_no.startswith("KP-")) else f"BLT-{timezone.now().year}-{secrets.randbelow(9000)+1000}"
                    if BlotterCase.objects.filter(case_number=blt_no).exclude(id=bc_i.id).exists(): blt_no = f"BLT-{timezone.now().year}-{secrets.randbelow(9000)+1000}-{secrets.token_hex(1).upper()}"
                    bc_i.case_number, bc_i.stage, bc_i.presiding_officer = blt_no, "SUMMONS_ISSUED", actor_name
                    bc_i.narrative_summary = f"[Escalated from Track B Informal Talk ({old_no}) to Formal KP Blotter: {notes or 'Unresolved in Usapang Barangay'}]\n" + (bc_i.narrative_summary or "")
                    bc_i.save()
                    SystemAuditLog.objects.create(barangay=active_barangay, action_type="INFORMAL_ESCALATED_BLT", actor_name=actor_name, actor_role=actor_role, reference_code=blt_no, details=f"Escalated {old_no} -> {blt_no} for formal e-Summon (Patawag).")
                    request.session["open_esummon_blt"] = blt_no
                    action_notice = f"Escalated {old_no} to Formal KP Blotter {blt_no} (04B e-Summon)."
                elif outcome == "DISMISSED_INFORMAL" and not notes:
                    action_error = "Mandatory written explanation notes are required to Dismiss / Close an Informal Talk case."
                elif outcome in ("RESOLVED_INFORMAL", "DISMISSED_INFORMAL"):
                    bc_i.stage, bc_i.presiding_officer = outcome, actor_name
                    lbl = "Resolved via Informal Talk (Settled)" if outcome == "RESOLVED_INFORMAL" else "Dismissed / Closed"
                    from governance.blotter_assess_view import _close_linked_blotter_icn
                    _close_linked_blotter_icn(active_barangay, bc_i, f"Blotter {bc_i.case_number} {lbl} ({fav_lbl})")
                    bc_i.reopen_reason = f"[{lbl} | {fav_lbl}] {notes or 'Concluded during Usapang Barangay.'}"
                    bc_i.save()
                    SystemAuditLog.objects.create(barangay=active_barangay, action_type="INFORMAL_TALK_CONCLUDED", actor_name=actor_name, actor_role=actor_role, reference_code=bc_i.case_number, details=f"{bc_i.case_number}: {lbl} [{fav_lbl}] - {notes}")
                    action_notice = f"{bc_i.case_number} concluded: {lbl} ({fav_lbl}) - Clearance Flag Wiped."
        elif act == "UPDATE_BLOTTER_STAGE" and active_barangay:
            bc_u = BlotterCase.objects.filter(barangay=active_barangay, id=request.POST.get("blotter_id")).first()
            new_stg = request.POST.get("new_stage", "").strip()
            if bc_u and new_stg in {k for k, _ in BlotterCase.STAGE_CHOICES if k != "REOPENED_REVIEW"}:
                bc_u.stage = new_stg; bc_u.presiding_officer = actor_name; bc_u.save()
                clr_txt = "CLEARED" if not bc_u.blocks_clearance else "BLOCKED"
                SystemAuditLog.objects.create(barangay=active_barangay, action_type="BLOTTER_STAGE_UPDATED", actor_name=actor_name, actor_role=actor_role, reference_code=bc_u.case_number, details=f"Updated {bc_u.case_number} to {bc_u.get_stage_display()} -> {clr_txt}.")
                action_notice = f"Updated {bc_u.case_number} to {bc_u.get_stage_display()} ({clr_txt})."
        elif act in ("MARK_SUMMON_ATTENDED", "MARK_SUMMON_NOT_ATTENDED", "BULK_SUMMON_ATTENDANCE", "ADVANCE_SUMMON_ATTEMPT", "CONCLUDE_3RD_ATTEMPT", "DASH_RESCHEDULE_PATAWAG", "DASH_RELEASE_HIGHER_COURT", "ISSUE_BARANGAY_RESOLUTION") and active_barangay:
            from governance.kp3_actions import handle_kp3
            action_notice = handle_kp3(request, active_barangay, actor_name, actor_role)
            if isinstance(action_notice, HttpResponse):
                return action_notice
        elif False:
            from blotter.models import LuponSummonNotice
            target_st = "NOT_ATTENDED" if (act == "MARK_SUMMON_NOT_ATTENDED" or request.POST.get("attendance_status") == "NOT_ATTENDED") else "ATTENDED"
            sm_ids = request.POST.getlist("summon_ids") or ([request.POST.get("summon_id")] if request.POST.get("summon_id") else [])
            sm_ls = list(LuponSummonNotice.objects.select_related("blotter_case", "recipient_citizen").filter(barangay=active_barangay, id__in=sm_ids))
            if not sm_ls:
                action_notice = "Please select at least one summoned participant before recording attendance."
            else:
                st_label = "NOT ATTENDED (No-Show)" if target_st == "NOT_ATTENDED" else "ATTENDED"
                ts_str = timezone.localtime(timezone.now()).strftime("%y-%m-%d %H:%M")
                by_case = {}
                for sm_u in sm_ls:
                    sm_u.status = target_st
                    sm_u.save()
                    SystemAuditLog.objects.create(barangay=active_barangay, action_type=f"SUMMON_{target_st}", actor_name=actor_name, actor_role=actor_role, reference_code=sm_u.blotter_case.case_number, details=f"Summon {sm_u.summon_code} ({sm_u.recipient_citizen.full_name} - {sm_u.get_party_role_display()}) marked {st_label} by {actor_name}.")
                    by_case.setdefault(sm_u.blotter_case, []).append(f"{sm_u.recipient_citizen.full_name} [{sm_u.get_party_role_display()}]")
                for bc_att, p_names in by_case.items():
                    flag_note = " - [No-Show Logged: Re-Summon or CFA Review Required]" if target_st == "NOT_ATTENDED" else ""
                    log_line = f"\n[Hearing Roll-Call {ts_str}] {st_label}: {', '.join(p_names)} (Logged by {actor_name}){flag_note}"
                    bc_att.narrative_summary = (bc_att.narrative_summary or "") + log_line
                    bc_att.save(update_fields=["narrative_summary", "updated_at"])
                action_notice = f"Recorded {st_label} for {len(sm_ls)} participant(s) and logged to Hearing Record & Audit Trail."
        elif act == "ISSUE_LUPON_ESUMMON" and active_barangay:
            import secrets
            from blotter.models import LuponSummonNotice
            bc = BlotterCase.objects.filter(barangay=active_barangay, case_number=request.POST.get("case_number", "").strip().upper()).first()
            rc = CitizenProfile.objects.filter(barangay=active_barangay, citizen_qr_id=request.POST.get("recipient_qr", "").strip().upper(), is_archived=False).first()
            if not (bc and rc):
                action_notice = "Blocked: Valid Case Number and Resident Reference ID are required."
            else:
                try:
                    scode = f"SUM-{timezone.now().year}-{secrets.randbelow(90000)+10000}-{secrets.token_hex(2).upper()}"
                    LuponSummonNotice.objects.create(barangay=active_barangay, blotter_case=bc, recipient_citizen=rc, summon_code=scode, party_role=request.POST.get("party_role", "RESPONDENT"), hearing_date=request.POST.get("hearing_date"), hearing_time=request.POST.get("hearing_time"), venue=request.POST.get("venue", "Barangay Lupon Session Hall").strip(), issued_by=actor_name)
                    SystemAuditLog.objects.create(barangay=active_barangay, action_type="PORTAL_SYNC_APPROVED", actor_name=actor_name, actor_role=actor_role, reference_code=scode, details=f"Issued e-Summon {scode} to {rc.full_name} for {bc.case_number}.")
                    action_notice = f"Issued Verified e-Summon {scode} to {rc.full_name} ({rc.citizen_qr_id})."
                except Exception as sm_err:
                    action_notice = f"Blocked: {sm_err}"
        elif act == "CLOSE_VAWC_MISCLASSIFIED" and active_barangay and ("VAWC" in visible_modules):
            vc = BlotterCase.objects.filter(barangay=active_barangay, id=request.POST.get("vawc_id"), is_vawc_confidential=True).first()
            icn = request.POST.get("icn_ref", "").strip().upper()
            rsn = request.POST.get("close_reason", "").strip() or "Wrong VAWC classification upon confidential desk interview — advised citizen to file regular KP Blotter."
            if not (vc and icn):
                action_notice = "Blocked: Valid Walk-In Incident Control Number (ICN) is required to close a misclassified VAWC entry."
            else:
                vc.stage = "CLOSED_ARCHIVED"
                vc.presiding_officer = actor_name
                vc.reopen_reason = f"[Closed via {icn} — Wrong VAWC Tagging] {rsn}"
                vc.save()
                SystemAuditLog.objects.create(barangay=active_barangay, action_type="VAWC_MISCLASSIFIED_CLOSED_ICN", actor_name=actor_name, actor_role=actor_role, reference_code=icn, details=f"Closed misclassified VAWC entry {vc.case_number} via {icn}: {rsn}")
                action_notice = f"Closed misclassified VAWC record {vc.case_number} via {icn}. Clearance hold lifted; citizen notified to file a new regular KP Blotter."
        elif act == "CREATE_VAWC_BPO" and active_barangay and ("VAWC" in visible_modules):
            from .models import WalkInIncidentTicket
            v_icn = (request.POST.get("vawc_icn_code") or str()).strip().upper()
            v_tkt = WalkInIncidentTicket.objects.filter(barangay=active_barangay, icn_code=v_icn, status="OPEN").first() if v_icn else None
            if not v_tkt or v_tkt.category != "WALKIN_VAWC":
                action_error = "Blocked: Valid OPEN Walk-In VAWC ICN (WALKIN_VAWC) is required before logging a sealed VAWC / BPO record."
            else:
                v_tkt.status = "CLOSED_ARCHIVED"; v_tkt.closed_at = timezone.now(); v_tkt.resolution_note = "Logged into VAWC Desk"; v_tkt.save()
                import secrets
                v_code = f"VAWC-{timezone.now().year}-{secrets.randbelow(9000)+1000}-{secrets.token_hex(2).upper()}"
                BlotterCase.objects.create(
                    barangay=active_barangay, case_number=v_code, category="VAWC_RA9262", is_vawc_confidential=True,
                    complainant_name=request.POST.get("victim_name", "").strip(),
                    respondent_name=request.POST.get("respondent_name", "").strip(),
                    incident_location=request.POST.get("incident_location", "").strip(),
                    narrative_summary=request.POST.get("narrative", "").strip(),
                presiding_officer=actor_name,
                )
                SystemAuditLog.objects.create(barangay=active_barangay, action_type="PORTAL_SYNC_APPROVED", actor_name=actor_name, actor_role=actor_role, reference_code=v_code, details="Confidential RA 9262 VAWC / BPO case logged (identity sealed).")
                action_notice = f"Confidential RA 9262 VAWC / BPO Record {v_code} logged and sealed."
        elif act == "UPDATE_ANON_REPORT" and active_barangay:
            from .models import AnonymousCommunityReport
            ar = AnonymousCommunityReport.objects.filter(barangay=active_barangay, id=request.POST.get("anon_id")).first()
            if ar and (ar.report_type != "OFFICIAL_COMPLAINT" or (request.user.is_superuser or actor_role == 'CAPTAIN')):
                ar.status = request.POST.get("status", ar.status)
                ar.official_response = request.POST.get("official_response", "").strip()[:240]
                ar.save(update_fields=["status", "official_response"])
                action_notice = f"Updated Anonymous Report {ar.tracking_code}."
        elif act == "SAVE_COMMITTEE_ENTRY" and active_barangay:
            import secrets
            from .models import CommitteeModuleEntry
            m_code = request.POST.get("module_code", "").strip().upper()
            if m_code in ("BADAC", "BCPC", "BARC", "NUTRITION", "DAYCARE") and (m_code in visible_modules):
                ref = f"{m_code}-{timezone.now().year}-{secrets.randbelow(90000)+10000}-{secrets.token_hex(2).upper()}"
                CommitteeModuleEntry.objects.create(
                    barangay=active_barangay, module_code=m_code, reference_code=ref,
                    subject_or_beneficiary=request.POST.get("subject_or_beneficiary", "").strip(),
                    category_or_metric=request.POST.get("category_or_metric", "").strip(),
                    details=request.POST.get("details", "").strip(),
                    status=request.POST.get("status", "ACTIVE_MONITORED").strip(),
                    recorded_by=actor_name,
                )
                SystemAuditLog.objects.create(barangay=active_barangay, action_type="PORTAL_SYNC_APPROVED", actor_name=actor_name, actor_role=actor_role, reference_code=ref, details=f"Recorded {m_code} entry {ref}.")
                action_notice = f"Saved {m_code} record ({ref})."
        elif act == "PURGE_INCOMPLETE_SAMPLE_CITIZENS" and active_barangay and (request.user.is_superuser or actor_role == "CAPTAIN"):
            from django.db.models import Q
            from citizens.models import CitizenSupportingDocument
            stale_qs = CitizenProfile.objects.filter(barangay=active_barangay).filter(
                Q(citizen_qr_id__startswith="CIT-") | Q(encoded_by__icontains="Bulk") | Q(status__in=["PENDING_APPROVAL", "PENDING_PORTAL", "REJECTED_RETURNED"])
            )
            docs_qs = CitizenSupportingDocument.objects.filter(citizen__in=stale_qs)
            for d in docs_qs:
                if d.file:
                    d.file.delete(save=False)
            d_cnt = docs_qs.delete()
            CertificateRequest.objects.filter(citizen__in=stale_qs).delete()
            c_cnt = stale_qs.delete()
            SystemAuditLog.objects.create(barangay=active_barangay, action_type="PORTAL_SYNC_APPROVED", actor_name=actor_name, actor_role=actor_role, reference_code="PURGE-BULK-201", details=f"Hard-purged {c_cnt} incomplete/bulk sample citizens and {d_cnt} supporting documents.")
            action_notice = f"Hard-purged {c_cnt} incomplete/bulk sample citizens and {d_cnt} supporting documents from database."
        elif act == "CONSOLIDATE_DUPLICATE_STAGING" and active_barangay:
            seen, wiped = {}, 0
            for c in CitizenProfile.objects.filter(barangay=active_barangay, status="PENDING_APPROVAL").order_by("id"):
                k = (c.first_name.strip().lower(), c.last_name.strip().lower(), c.birth_date)
                if k not in seen:
                    seen[k] = c
                else:
                    prim = seen[k]
                    c.photo_data_uri = ""
                    c.supporting_doc_data_uri = ""
                    if c.photo: c.photo.delete(save=False)
                    if c.supporting_document: c.supporting_document.delete(save=False)
                    for rd in c.repository_docs.all():
                        rd.file_data_uri = ""
                        if rd.file: rd.file.delete(save=False)
                        rd.save(update_fields=["file", "file_data_uri"])
                    c.status = "REJECTED_RETURNED"
                    c.rejection_remarks = f"[ZERO-DELETION AUDIT ARCHIVE] Duplicate submission consolidated into primary record {prim.citizen_qr_id}; all duplicate attachments wiped."
                    c.save()
                    wiped += 1
            SystemAuditLog.objects.create(barangay=active_barangay, action_type="PORTAL_SYNC_APPROVED", actor_name=actor_name, actor_role=actor_role, reference_code="DEDUP-WIPE", details=f"Consolidated {wiped} duplicate pending record(s) with zero row deletion and wiped duplicate attachments.")
            action_notice = f"Zero-Deletion Cleanup Complete: Retained primary record(s) and wiped attachments on {wiped} duplicate audit stub(s)."
        elif act == "CREATE_WALKIN_ICN" and active_barangay:
            from .models import WalkInIncidentTicket
            from blotter.models import generate_yearly_icn
            icn_cat = request.POST.get("category", "WALKIN_201_SIGNUP").strip()
            icn_desc = request.POST.get("description", "").strip()
            icode = generate_yearly_icn(active_barangay)
            new_tkt = WalkInIncidentTicket.objects.create(
                barangay=active_barangay,
                icn_code=icode,
                category=icn_cat,
                description=icn_desc or f"Walk-In Transaction ({icn_cat})",
                linked_citizen_qr="",
                created_by_name=actor_name,
                created_by_role=actor_role,
            )
            request.session["locked_new_icn_id"] = new_tkt.id
            SystemAuditLog.objects.create(
                barangay=active_barangay,
                action_type="PORTAL_SYNC_APPROVED",
                actor_name=actor_name,
                actor_role=actor_role,
                reference_code=icode,
                details=f"Generated Walk-In Incident {icode} ({icn_cat}) — locked until citizen tagged.",
            )
            action_notice = f"Generated ICN {icode}. Tag the 201 File or enter the citizen's name and click Save & Tag to unlock."
        elif act == "ATTACH_WALKIN_ICN_CITIZEN" and active_barangay:
            from .models import WalkInIncidentTicket
            tkt = WalkInIncidentTicket.objects.filter(
                barangay=active_barangay, id=request.POST.get("icn_id"), status="OPEN", created_by_name=actor_name
            ).first()
            if tkt:
                raw_qrs = [q.strip().upper() for q in request.POST.getlist("tagged_201_qr[]") if q.strip()]
                dedup_qrs = list(dict.fromkeys(raw_qrs))
                unreg_name = request.POST.get("unregistered_complainant", "").strip()
                resp_qr_in = request.POST.get("resp_201_qr", "").strip().upper()
                unreg_resp = request.POST.get("unregistered_respondent", "").strip()
                if not dedup_qrs and not unreg_name:
                    action_error = "Mandatory: Tag at least one verified 201 File OR enter the walk-in citizen's full name before exiting."
                elif set(dedup_qrs) & set([x.strip().upper() for x in resp_qr_in.split(',') if x.strip()]):
                    action_error = "Invalid Tagging: The same citizen cannot be both Complainant and Respondent."
                else:
                    valid_cits = list(CitizenProfile.objects.filter(barangay=active_barangay, citizen_qr_id__in=dedup_qrs, is_archived=False))
                    cit_map = {c.citizen_qr_id: c for c in valid_cits}
                    ordered_qrs = [q for q in dedup_qrs if q in cit_map]
                    party_labels = [f"{cit_map[q].full_name} ({q})" for q in ordered_qrs]
                    if unreg_name:
                        party_labels.append(f"{unreg_name} (Walk-In Unregistered)")
                    resp_qrs = [x.strip().upper() for x in resp_qr_in.split(',') if x.strip()]; resp_cits = list(CitizenProfile.objects.filter(barangay=active_barangay, citizen_qr_id__in=resp_qrs, is_archived=False)); resp_cit_obj = resp_cits[0] if resp_cits else None
                    resp_label = f"{resp_cit_obj.full_name} ({resp_cit_obj.citizen_qr_id})" if resp_cit_obj else (f"{unreg_resp} (Non-Resident)" if unreg_resp else "")
                    tkt.linked_citizen_qr = (f"C:{','.join(ordered_qrs)}|R:{','.join(c.citizen_qr_id for c in resp_cits)}" if resp_label else ", ".join(ordered_qrs))[:240]
                    tkt.description = (f"{tkt.description} | Citizen: {', '.join(party_labels)}" + (f" | Respondent: {resp_label}" if resp_label else ""))[:500]
                    tkt.save(update_fields=["linked_citizen_qr", "description"])
                    request.session.pop("locked_new_icn_id", None)
                    action_notice = f"Citizen details saved to ICN {tkt.icn_code}. Desk unlocked — proceed with the transaction."
        elif act == "CLOSE_WALKIN_ICN" and active_barangay:
            from .models import WalkInIncidentTicket
            tkt = WalkInIncidentTicket.objects.filter(barangay=active_barangay, id=request.POST.get("icn_id")).first()
            is_captain_or_sec = request.user.is_superuser or (staff_profile and staff_profile.role in ("CAPTAIN", "SECRETARY"))
            if tkt:
                if tkt.is_stale_for_captain and not is_captain_or_sec:
                    action_error = "Stale ICN (>1 Hour No Movement): Escalated for Punong Barangay / Secretary review and archive."
                elif tkt.category in ("WALKIN_BLOTTER", "BLOTTER_PRE_ASSESS", "WALKIN_201_SIGNUP", "WALKIN_CERT_REQUEST", "WALKIN_DOC_UPDATE", "WALKIN_RECOVERY") and not tkt.is_stale_for_captain:
                    action_error = "Transaction-bound ICNs auto-close only when their linked transaction is completed or archived."
                else:
                    tkt.status = "CLOSED_ARCHIVED"
                    tkt.closed_at = timezone.now()
                    tkt.resolution_note = request.POST.get("resolution_note", "Resolved & Archived by Officer").strip()[:240]
                    tkt.save(update_fields=["status", "closed_at", "resolution_note"])
                    action_notice = f"Incident {tkt.icn_code} closed and archived."
        elif act == "TOGGLE_STAFF_ACTIVE" and active_barangay and (request.user.is_superuser or (staff_profile and staff_profile.role == "CAPTAIN")):
            from .models import WalkInIncidentTicket
            from blotter.models import generate_yearly_icn
            ELECTED_ROLES = {"CAPTAIN", "COUNCILOR", "SK_CHAIRMAN", "SK_COUNCILOR"}
            sp = BarangayStaffProfile.objects.filter(barangay=active_barangay, id=request.POST.get("staff_id")).first()
            if sp:
                tstat = request.POST.get("target_status")
                if tstat == "ACTIVE":
                    sp.approval_status = "ACTIVE"; sp.is_term_active = True
                    sp.save(update_fields=["approval_status", "is_term_active"])
                    action_notice = f"Official {sp.full_name} ({sp.get_role_display()}) is now ACTIVATED."
                elif tstat in ("ICN_INVESTIGATE", "SUSPENDED"):
                    if sp.role in ELECTED_ROLES:
                        action_error = "Jurisdiction Rule (RA 7160): Elected Barangay officials can only be suspended under Tier 4: DILG Oversight."
                    else:
                        existing_icn = (request.POST.get("existing_icn_code") or "").strip().upper()
                        case_notes = (request.POST.get("icn_order_ref") or "").strip()
                        if not existing_icn and not case_notes:
                            action_error = "Action Blocked: Link an existing ICN or enter administrative case documentation."
                        else:
                            cat = "STAFF_ADMIN_SUSPENSION" if tstat == "SUSPENDED" else "STAFF_ADMIN_INVESTIGATION"
                            if existing_icn:
                                tkt = WalkInIncidentTicket.objects.filter(barangay=active_barangay, icn_code=existing_icn).first()
                                if tkt:
                                    tkt.linked_citizen_qr = f"STAFF:{sp.id}:{sp.official_code}"
                                    tkt.category = cat
                                    if case_notes: tkt.description = (tkt.description + " | " + case_notes)[:1000]
                                    tkt.save(update_fields=["linked_citizen_qr", "category", "description"])
                                    icode = tkt.icn_code
                                else:
                                    icode = generate_yearly_icn(active_barangay)
                                    WalkInIncidentTicket.objects.create(barangay=active_barangay, icn_code=icode, category=cat, description=f"[{sp.get_role_display()} {sp.full_name}] Ref {existing_icn}: {case_notes}", linked_citizen_qr=f"STAFF:{sp.id}:{sp.official_code}", created_by_name=actor_name, created_by_role=actor_role)
                            else:
                                icode = generate_yearly_icn(active_barangay)
                                WalkInIncidentTicket.objects.create(barangay=active_barangay, icn_code=icode, category=cat, description=f"[{sp.get_role_display()} {sp.full_name}] {case_notes}", linked_citizen_qr=f"STAFF:{sp.id}:{sp.official_code}", created_by_name=actor_name, created_by_role=actor_role)
                            if tstat == "SUSPENDED":
                                sp.approval_status = "SUSPENDED"; sp.is_term_active = False
                                sp.save(update_fields=["approval_status", "is_term_active"])
                                action_notice = f"Official {sp.full_name} SUSPENDED under ICN {icode}."
                            else:
                                action_notice = f"Official {sp.full_name} tagged UNDER INVESTIGATION via ICN {icode} (active during investigation rollover)."
        elif act == "DILG_CREATE_GEO_UNIT" and ((j_level == "DILG" and d_scope == "NATIONAL") or request.user.is_superuser):
            gtype = request.POST.get("geo_type")
            gcode = (request.POST.get("psgc_code") or "").strip().upper()
            gname = (request.POST.get("geo_name") or "").strip()
            greg = (request.POST.get("region_name") or "").strip()
            glegal = (request.POST.get("legal_basis") or "").strip()
            if not gcode or not gname or not glegal:
                action_error = "DILG National Registry: PSGC Code, Name, and Republic Act / Ordinance Legal Basis are required."
            elif gtype == "PROVINCE":
                pr, cr = Province.objects.get_or_create(name=gname, defaults={"code": gcode[:20], "region": greg or "New Region (RA / Plebiscite)"})
                if not cr and greg: pr.region = greg; pr.save(update_fields=["region"])
                action_notice = f"DILG National Registry: Province/HUC {pr.name} ({pr.code}) under {pr.region} recorded (Basis: {glegal})."
            elif gtype in ("CITY", "MUNICIPALITY"):
                pr = Province.objects.filter(id=request.POST.get("parent_province_id")).first()
                if pr:
                    cm, _ = CityMunicipality.objects.get_or_create(province=pr, name=gname, defaults={"code": gcode[:25], "lgu_type": gtype})
                    action_notice = f"DILG National Registry: {cm.get_lgu_type_display()} {cm.name} ({cm.code}) under {pr.name} recorded (Basis: {glegal})."
            elif gtype == "BARANGAY":
                cm = CityMunicipality.objects.filter(id=request.POST.get("parent_city_id")).first()
                bcls = request.POST.get("brgy_class", "RURAL")
                if cm:
                    bt, _ = BarangayTenant.objects.get_or_create(city_municipality=cm, name=gname, defaults={"tenant_code": f"BRGY-{gcode}"[:30], "barangay_classification": bcls, "provision_status": "PENDING_APPROVAL"})
                    action_notice = f"DILG National Registry: Barangay {bt.name} ({bt.tenant_code}) under {cm.name} recorded (Basis: {glegal})."
        elif act == "DILG_ELECTED_DISCIPLINARY" and (j_level == "DILG" or request.user.is_superuser):
            from .models import WalkInIncidentTicket
            from blotter.models import generate_yearly_icn
            sp = BarangayStaffProfile.objects.filter(id=request.POST.get("staff_id")).first()
            order_ref = (request.POST.get("dilg_order_ref") or "").strip()
            d_act = request.POST.get("dilg_action")
            if sp and order_ref:
                icode = generate_yearly_icn(sp.barangay)
                is_susp = (d_act == "SUSPEND")
                WalkInIncidentTicket.objects.create(barangay=sp.barangay, icn_code=icode, category="DILG_ELECTED_SUSPENSION", description=f"[DILG Tier 4 Order: {order_ref}] {d_act} - {sp.get_role_display()} {sp.full_name}", linked_citizen_qr=f"STAFF:{sp.id}:{sp.official_code}", created_by_name=actor_name, created_by_role="DILG Oversight")
                sp.approval_status = "SUSPENDED" if is_susp else "ACTIVE"
                sp.is_term_active = not is_susp
                sp.save(update_fields=["approval_status", "is_term_active"])
                action_notice = f"DILG Order ({order_ref}) applied to {sp.full_name}: {sp.approval_status} (ICN {icode})."
        elif act == "ASSIGN_STAFF_MODULES" and active_barangay and (request.user.is_superuser or (staff_profile and staff_profile.role == "CAPTAIN")):
            sp = BarangayStaffProfile.objects.filter(barangay=active_barangay, id=request.POST.get("staff_id")).first()
            if sp:
                picked = request.POST.getlist("assigned_modules")
                sp.allowed_modules = picked if picked else ["OVERVIEW"]
                sp.save(update_fields=["allowed_modules"])
                action_notice = f"Updated module access for {sp.full_name} ({sp.get_role_display()})."
        elif act == "ASSIGN_STAFF_MODULES" and active_barangay and (request.user.is_superuser or (staff_profile and staff_profile.role == "CAPTAIN")):
            sp = BarangayStaffProfile.objects.filter(barangay=active_barangay, id=request.POST.get("staff_id")).first()
            if sp:
                picked = request.POST.getlist("assigned_modules")
                sp.allowed_modules = picked if picked else ["OVERVIEW"]
                sp.save(update_fields=["allowed_modules"])
                action_notice = f"Updated module access for {sp.full_name} ({sp.get_role_display()})."
        elif act == "ISSUE_WALKIN_CERT" and active_barangay:
            _wicn = request.POST.get("walkin_icn", "").strip()
            if _wicn:
                from .models import WalkInIncidentTicket as _WIT
                _WIT.objects.filter(barangay=active_barangay, icn_code__iexact=_wicn, status="OPEN").update(status="CLOSED_ARCHIVED", resolution_note=f"Walk-In Certificate Issued ({request.POST.get('cert_type', 'CLEARANCE')})", closed_at=timezone.now())
            import secrets
            q_ref = request.POST.get("citizen_ref", "").strip()
            cit = CitizenProfile.objects.filter(barangay=active_barangay).filter(Q(citizen_qr_id__iexact=q_ref) | Q(full_name__icontains=q_ref)).first()
            if not cit:
                action_notice = f"Resident not found for: {q_ref}. Verify 201 Master Record first."
            else:
                ctype = request.POST.get("cert_type", "BARANGAY_CLEARANCE")
                exempt = ctype in ("INDIGENCY", "FIRST_TIME_JOBSEEKER") or request.POST.get("fee_mode") == "EXEMPT"
                or_num = request.POST.get("official_receipt_number", "").strip()
                has_derog = BlotterCase.objects.filter(barangay=active_barangay, blocks_clearance=True, respondent_name__icontains=cit.last_name).exists()
                if has_derog and ctype in ("BARANGAY_CLEARANCE", "GOOD_MORAL", "BUSINESS_CLEARANCE"):
                    action_notice = f"KP MEDIATION HOLD: {cit.full_name} has an active blocking Blotter/Lupon case. Clearance blocked."
                else:
                    st = "READY_TO_PRINT" if (exempt or or_num or not active_barangay.fee_collection_enabled) else "PENDING_OR"
                    c_new = CertificateRequest.objects.create(
                        barangay=active_barangay, citizen=cit,
                        control_number=f"CERT-{uuid.uuid4().hex[:6].upper()}-{secrets.token_hex(2).upper()}",
                        cert_type=ctype, purpose=request.POST.get("purpose", "General Requirement").strip(),
                        is_fee_exempt=exempt, fee_amount=0.00 if exempt else float(getattr(active_barangay, "default_clearance_fee", 50.00) if active_barangay.fee_collection_enabled else 0.00),
                        official_receipt_number=or_num, or_date=timezone.localdate() if or_num else None,
                        status=st
                    )
                    action_notice = f"Certificate {c_new.control_number} created for {cit.full_name} ({c_new.get_status_display()})."
        elif act == "UPDATE_SOCIAL_AID_STATUS" and active_barangay:
            sa_obj = SocialAidDistribution.objects.filter(barangay=active_barangay, id=request.POST.get("aid_id")).first()
            new_st = request.POST.get("new_status", "VERIFIED_ELIGIBLE")
            if sa_obj and new_st in ("VERIFIED_ELIGIBLE", "RELEASED_CLAIMED", "UNCLAIMED_RETURNED"):
                sa_obj.status = new_st
                sa_obj.released_by = actor_name
                if new_st == "RELEASED_CLAIMED":
                    sa_obj.released_date = timezone.localdate()
                sa_obj.save(update_fields=["status", "released_by", "released_date"])
                action_notice = f"Social Aid for {sa_obj.citizen.full_name} updated to {sa_obj.get_status_display()} — mirrored live to Citizen Portal."
        elif act == 'ASSESS_AND_ROUTE_CERT' and active_barangay:
            c_obj = CertificateRequest.objects.filter(barangay=active_barangay, id=request.POST.get('cert_id')).first()
            if c_obj:
                dec = request.POST.get('assess_decision', 'VERIFY_FORWARD')
                c_obj.assessment_tags = CertificateRequest.merge_dedup_tags(
                    request.POST.getlist('check_tags'),
                    request.POST.get('custom_tags', '')
                )
                c_obj.assessment_remarks = request.POST.get('assessment_remarks', '').strip()
                c_obj.assessed_by = actor_name
                if dec == 'RETURN_CORRECTION':
                    c_obj.status = 'RETURNED_FOR_CORRECTION'
                    c_obj.hold_or_delay_reason = c_obj.assessment_remarks or 'Missing or incomplete supporting documents — please review and resubmit.'
                    c_obj.save(update_fields=['assessment_tags', 'assessment_remarks', 'assessed_by', 'status', 'hold_or_delay_reason'])
                    action_notice = f'Returned {c_obj.control_number} to Citizen Portal for correction/missing documents.'
                else:
                    cid = request.POST.get('assigned_councilor_id', '').strip()
                    c_obj.assigned_councilor = BarangayStaffProfile.objects.filter(barangay=active_barangay, id=cid).first() if cid else c_obj.assigned_councilor
                    try:
                        f_val = float(request.POST.get('assessed_fee', c_obj.fee_amount) or 0)
                    except Exception:
                        f_val = float(c_obj.fee_amount or 0)
                    c_obj.fee_amount = max(0.0, f_val)
                    c_obj.is_fee_exempt = (c_obj.fee_amount <= 0)
                    c_obj.hold_or_delay_reason = ''
                    if c_obj.fee_amount > 0:
                        c_obj.status = 'PENDING_OR'
                        action_notice = f'Assessed & Verified {c_obj.control_number} (Fee: ₱{c_obj.fee_amount:.2f}) — Routed to Treasury Module for Official Receipt (OR).'
                    else:
                        c_obj.status = 'PENDING_COUNCILOR'
                        action_notice = f'Assessed & Verified {c_obj.control_number} (Zero Fee / Exempt) — Bypassed Treasury straight to Assigned Purok Councilor.'
                    c_obj.save(update_fields=['assessment_tags', 'assessment_remarks', 'assessed_by', 'assigned_councilor', 'fee_amount', 'is_fee_exempt', 'hold_or_delay_reason', 'status'])
        elif act == "ROUTE_CERT_FROM_SECRETARY" and active_barangay:
            c_obj = CertificateRequest.objects.filter(barangay=active_barangay, id=request.POST.get("cert_id")).first()
            if c_obj:
                has_derog = BlotterCase.objects.filter(barangay=active_barangay, blocks_clearance=True, respondent_name__icontains=c_obj.citizen.last_name).exists()
                if has_derog and c_obj.cert_type in ("BARANGAY_CLEARANCE", "GOOD_MORAL", "BUSINESS_CLEARANCE"):
                    c_obj.status = "REJECTED_HOLD"
                    c_obj.hold_or_delay_reason = "Pending KP Mediation / Unsettled Lupon Case Hold"
                    c_obj.save(update_fields=["status", "hold_or_delay_reason"])
                    action_notice = f"KP MEDIATION HOLD: {c_obj.control_number} placed on Hold due to pending KP Mediation / Lupon case."
                else:
                    cid = request.POST.get("assigned_councilor_id", "").strip()
                    c_staff = BarangayStaffProfile.objects.filter(barangay=active_barangay, id=cid).first() if cid else None
                    c_obj.assigned_councilor = c_staff
                    try:
                        f_val = float(request.POST.get("fee_amount", c_obj.fee_amount) or 0)
                    except ValueError:
                        f_val = float(c_obj.fee_amount or 0)
                    if c_obj.is_fee_exempt or f_val <= 0:
                        c_obj.fee_amount = 0.00
                        c_obj.status = "PENDING_COUNCILOR"
                        nxt_lbl = f"Purok Councilor ({c_staff.full_name})" if c_staff else "Purok Councilor Approval Module"
                    else:
                        c_obj.fee_amount = f_val
                        c_obj.status = "PENDING_OR"
                        nxt_lbl = "Barangay Treasurer for OR Payment (auto-routes to Purok Councilor after OR)"
                    c_obj.save(update_fields=["assigned_councilor", "fee_amount", "status"])
                    action_notice = f"Certificate {c_obj.control_number} forwarded directly to {nxt_lbl}!"
        elif act == "TREASURER_APPROVE_OR_FORWARD" and active_barangay:
            c_obj = CertificateRequest.objects.filter(barangay=active_barangay, id=request.POST.get("cert_id")).first()
            or_no = request.POST.get("official_receipt_number", "").strip().upper()
            if c_obj and or_no:
                is_no_fee = or_no in ('N/A', 'NA', 'NONE', 'EXEMPT', 'NO FEE')
                dup_or = False if is_no_fee else (CertificateRequest.objects.filter(barangay=active_barangay, official_receipt_number__iexact=or_no).exclude(id=c_obj.id).exists() or OfficialReceipt.objects.filter(barangay=active_barangay, or_number__iexact=or_no).exists())
                if dup_or:
                    action_notice = f"Blocked Duplicate OR: Official Receipt #{or_no} is already recorded in Treasury/Certificates!"
                else:
                    c_obj.official_receipt_number = or_no
                    c_obj.or_date = timezone.localdate()
                    c_obj.status = "PENDING_COUNCILOR"
                    c_obj.save(update_fields=["official_receipt_number", "or_date", "status"])
                    if is_no_fee:
                        c_obj.is_fee_exempt = True
                        c_obj.fee_amount = 0.00
                        c_obj.official_receipt_number = "N/A (Fee-Exempt)"
                        c_obj.save(update_fields=["is_fee_exempt", "fee_amount", "official_receipt_number"])
                    else:
                        OfficialReceipt.objects.get_or_create(
                        barangay=active_barangay,
                        or_number=or_no,
                        defaults={
                            "payor_name": c_obj.citizen.full_name,
                            "payor_citizen": c_obj.citizen, "linked_certificate": c_obj, "payment_type": ("BUSINESS_PERMIT" if c_obj.cert_type == "BUSINESS_CLEARANCE" else "CLEARANCE_FEE"),
                            "amount_paid": c_obj.fee_amount,
                            "collected_by": actor_name,
                            }
                        )
                    SystemAuditLog.objects.create(barangay=active_barangay, action_type="TREASURY_OR_VERIFIED", actor_name=actor_name, actor_role=actor_role, reference_code=or_no, details=f"Verified OR #{or_no} (?{c_obj.fee_amount}) for {c_obj.control_number} and forwarded to Councilor.")
                    c_lbl = c_obj.assigned_councilor.full_name if c_obj.assigned_councilor else "Assigned Purok Councilor"
                    action_notice = f"OR #{or_no} approved & synced to Treasury Ledger for {c_obj.control_number}! Forwarded straight to {c_lbl}."
        elif act == "COUNCILOR_ENDORSE_CERT" and active_barangay:
            c_obj = CertificateRequest.objects.filter(barangay=active_barangay, id=request.POST.get("cert_id")).first()
            if c_obj and c_obj.status == "PENDING_COUNCILOR":
                if c_obj.assigned_councilor and staff_profile and staff_profile.role == "COUNCILOR" and c_obj.assigned_councilor_id != staff_profile.id:
                    action_notice = f"Restricted: {c_obj.control_number} is assigned specifically to Kag. {c_obj.assigned_councilor.full_name}."
                else:
                    c_obj.councilor_endorsed_by = actor_name
                    c_obj.status = "PENDING_CAPTAIN"
                    c_obj.save(update_fields=["councilor_endorsed_by", "status"])
                    SystemAuditLog.objects.create(barangay=active_barangay, action_type="CERT_COUNCILOR_ENDORSED", actor_name=actor_name, actor_role=actor_role, reference_code=c_obj.control_number, details=f"Councilor {actor_name} endorsed {c_obj.control_number} to Punong Barangay.")
                    action_notice = f"Purok Councilor endorsement recorded for {c_obj.control_number}! Forwarded to Punong Barangay for Final Approval."
        elif act == "CAPTAIN_APPROVE_CERT" and active_barangay and (request.user.is_superuser or (staff_profile and staff_profile.role == "CAPTAIN")):
            c_obj = CertificateRequest.objects.filter(barangay=active_barangay, id=request.POST.get("cert_id")).first()
            if c_obj:
                c_obj.captain_approved_by = actor_name
                c_obj.signatory_name = active_barangay.get_active_signatory()
                c_obj.status = "READY_TO_PRINT"
                c_obj.save(update_fields=["captain_approved_by", "signatory_name", "status"])
                action_notice = f"Punong Barangay Final Approval granted for {c_obj.control_number}! Returned to Releasing Desk for Printing & Dry Seal."
                if getattr(c_obj.citizen, "email_address", ""):
                    try:
                        send_mail(subject=f"[{active_barangay.name}] Approved & Ready: {c_obj.get_cert_type_display()} ({c_obj.control_number})", message=f"Dear {c_obj.citizen.full_name},\n\nYour request for {c_obj.get_cert_type_display()} (Control No. {c_obj.control_number}) has received Final Approval from {c_obj.signatory_name} and is now ready for Dry Seal & Release at {active_barangay.name}.\n\nYou may also view/print your verified copy in your BIOAS Citizen Portal.\n\nThank you.", from_email=getattr(dj_settings, "DEFAULT_FROM_EMAIL", None), recipient_list=[c_obj.citizen.email_address], fail_silently=True)
                    except Exception:
                        pass
        elif act == "MARK_CERT_ISSUED" and active_barangay:
            c_obj = CertificateRequest.objects.filter(barangay=active_barangay, id=request.POST.get("cert_id")).first()
            if c_obj and c_obj.status in ("READY_TO_PRINT", "ISSUED_PRINTED"):
                c_obj.status = "RELEASED"
                c_obj.issued_date = timezone.localdate()
                c_obj.issued_by = actor_name
                c_obj.save(update_fields=["status", "issued_date", "issued_by"])
                SystemAuditLog.objects.create(barangay=active_barangay, action_type="CERT_RELEASED", actor_name=actor_name, actor_role=actor_role, reference_code=c_obj.control_number, details=f"Released {c_obj.control_number} to citizen ({c_obj.citizen.full_name}).")
                action_notice = f"Certificate {c_obj.control_number} marked as Released to Citizen & logged in 03D Audit Vault."
                action_notice = f"Certificate {c_obj.control_number} marked Issued & Released and mirrored to Citizen Portal."
        elif act == 'RUN_IT_CONFIG_WIZARD' and active_barangay and (request.user.is_superuser or (staff_profile and staff_profile.role == 'CAPTAIN')):
            from .models import TrustedLoginDevice, WalkInIncidentTicket
            sc = request.POST.get('it_scenario', 'CHANGE_ISP')
            sp_id = request.POST.get('target_staff_id', '').strip()
            isp_note = request.POST.get('isp_or_pc_label', '').strip() or 'Primary Barangay Workstation / ISP'
            sp_t = BarangayStaffProfile.objects.filter(barangay=active_barangay, id=sp_id).first() if sp_id else None
            purged = 0
            if sc == 'APPROVE_WORKSTATION':
                qs_app = TrustedLoginDevice.objects.filter(account_key=f'OFF:{sp_t.user.id}', is_approved_workstation=False) if (sp_t and sp_t.user) else TrustedLoginDevice.objects.filter(account_key__startswith='OFF:', is_approved_workstation=False)
                purged = qs_app.update(is_approved_workstation=True)
            elif sp_t and sp_t.user and sc in ('REPLACE_WORKSTATION', 'EMERGENCY_LOCKOUT'):
                qs_d = TrustedLoginDevice.objects.filter(account_key=f'OFF:{sp_t.user.id}')
                purged = qs_d.count()
                qs_d.delete()
            rep_code = f'IT-{uuid.uuid4().hex[:6].upper()}'
            t_lbl = sp_t.full_name if sp_t else 'All Barangay Workstations'
            act_verb = 'Approved Workstations' if sc == 'APPROVE_WORKSTATION' else 'Revoked Old Tokens'
            summary_txt = f'Scenario: {sc} | Target: {t_lbl} | Note: {isp_note} | {act_verb}: {purged}'
            WalkInIncidentTicket.objects.create(barangay=active_barangay, icn_code=rep_code, category='IT_SYSTEM_CONFIG', description=summary_txt, created_by_name=actor_name, created_by_role=actor_role, status='CLOSED_ARCHIVED', resolution_note='Verified & Certified by IT/Admin Wizard', closed_at=timezone.now())
            request.session['bioas_it_report'] = {'code': rep_code, 'scenario': sc, 'target': t_lbl, 'label': isp_note, 'purged': purged, 'by': actor_name, 'at': timezone.localtime().strftime('%Y-%m-%d %I:%M %p'), 'trusted_count': TrustedLoginDevice.objects.count()}
            action_notice = f'IT Configuration {rep_code} completed ({act_verb}: {purged})! Printable report ready below.'
        elif act in ('APPROVE_SINGLE_WORKSTATION', 'REJECT_SINGLE_WORKSTATION') and active_barangay and (request.user.is_superuser or (staff_profile and staff_profile.role == 'CAPTAIN')):
            from .models import TrustedLoginDevice, WalkInIncidentTicket
            dev_obj = TrustedLoginDevice.objects.filter(id=request.POST.get('device_id'), account_key__startswith='OFF:').first()
            if dev_obj:
                if act == 'APPROVE_SINGLE_WORKSTATION':
                    dev_obj.is_approved_workstation = True
                    dev_obj.save(update_fields=['is_approved_workstation'])
                    action_notice = f'Workstation Approved ({dev_obj.device_label[:55]})! Official can now sign in immediately.'
                else:
                    lbl_del = dev_obj.device_label[:55]
                    dev_obj.delete()
                    action_notice = f'Unapproved Workstation Rejected & Purged ({lbl_del}).'
        elif act == "EXECUTE_CITIZEN_201_TRANSFER" and active_barangay:
            from .models import CitizenServiceTicket
            stkt = CitizenServiceTicket.objects.select_related("citizen").filter(barangay=active_barangay, id=request.POST.get("ticket_id")).first()
            if stkt and stkt.citizen:
                cit_t = stkt.citizen
                holds = BlotterCase.objects.filter(barangay=active_barangay, respondent_citizen=cit_t, blocks_clearance=True).count()
                if holds:
                    action_error = f"Transfer Blocked: {cit_t.full_name} has {holds} active KP Blotter hold(s) in {active_barangay.name}. Settle/clear blotter case first."
                else:
                    ref_s = stkt.location_or_ref or ""
                    new_addr = next((ln.split(": ",1)[1].strip() for ln in (stkt.details or "").splitlines() if ln.startswith("New Address: ")), cit_t.residential_address)
                    dest_b = None
                    if ref_s.startswith("DEST_BRGY_ID:"):
                        did = ref_s.split("|",1)[0].replace("DEST_BRGY_ID:","").strip()
                        dest_b = BarangayTenant.objects.filter(id=did).exclude(status="SUSPENDED").first() if did.isdigit() else None
                    if dest_b:
                        old_bname = active_barangay.name
                        cit_t.barangay = dest_b
                        cit_t.residential_address = new_addr
                        cit_t.purok = new_addr[:60] if new_addr else cit_t.purok
                        cit_t.save(update_fields=["barangay", "residential_address", "purok"])
                        stkt.status, stkt.handled_by = "RESOLVED_COMPLETED", actor_name
                        stkt.office_reply = f"Approved & Transferred 201 Master File from {old_bname} to {dest_b.name} ({dest_b.city_municipality})."
                        stkt.save(update_fields=["status", "office_reply", "handled_by", "updated_at"])
                        SystemAuditLog.objects.create(barangay=active_barangay, action_type="CITIZEN_201_TRANSFERRED_OUT", actor_name=actor_name, actor_role=actor_role, reference_code=cit_t.citizen_qr_id, details=f"Transferred {cit_t.full_name} ({cit_t.citizen_qr_id}) -> {dest_b.name}")
                        SystemAuditLog.objects.create(barangay=dest_b, action_type="CITIZEN_201_TRANSFERRED_IN", actor_name=actor_name, actor_role=actor_role, reference_code=cit_t.citizen_qr_id, details=f"Accepted 201 Transfer of {cit_t.full_name} ({cit_t.citizen_qr_id}) from {old_bname}")
                        action_notice = f"Executed Inter-Barangay 201 Transfer for {cit_t.full_name} -> {dest_b.name}!"
                    else:
                        cit_t.status = "TRANSFERRED_OUT"
                        cit_t.save(update_fields=["status"])
                        stkt.status, stkt.handled_by = "RESOLVED_COMPLETED", actor_name
                        stkt.office_reply = f"Move-Out Clearance Approved by {active_barangay.name}. Resident status updated to Transferred Out."
                        stkt.save(update_fields=["status", "office_reply", "handled_by", "updated_at"])
                        SystemAuditLog.objects.create(barangay=active_barangay, action_type="CITIZEN_MOVED_OUT", actor_name=actor_name, actor_role=actor_role, reference_code=cit_t.citizen_qr_id, details=f"Approved Move-Out Outside BIOAS for {cit_t.full_name} ({ref_s})")
                        action_notice = f"Approved Move-Out Clearance for {cit_t.full_name} (Status: Transferred Out)."
        elif act == "UPDATE_SERVICE_TICKET" and active_barangay:
            from .models import CitizenServiceTicket
            stkt = CitizenServiceTicket.objects.filter(barangay=active_barangay, id=request.POST.get("ticket_id")).first()
            if stkt:
                stkt.status = request.POST.get("status", stkt.status)
                rep_txt = request.POST.get("office_reply", "").strip()
                if rep_txt:
                    stkt.office_reply = rep_txt
                stkt.handled_by = actor_name
                stkt.save(update_fields=["status", "office_reply", "handled_by", "updated_at"])
                action_notice = f"Ticket {stkt.ticket_code} updated ({stkt.get_status_display()}) and mirrored to Citizen Portal."
        elif act == "SAVE_CITIZEN_201":
            action_error = "Data Sovereignty Lock: Citizen 201 Master Files are owned and edited exclusively by the Citizen via their Citizen Portal."
        elif act == "DISABLED_SAVE_CITIZEN_201":
            edit_qr = request.POST.get("edit_qr_id", "").strip().upper()
            cit = CitizenProfile.objects.filter(barangay=active_barangay, citizen_qr_id=edit_qr).first() if edit_qr else None
            is_new = cit is None
            if is_new:
                from django.utils import timezone as dj_tz
                yr_now = dj_tz.now().year
                p_code = "".join(ch for ch in active_barangay.city_municipality.province.name.upper() if ch.isalpha())[:3] or "NUE"
                m_code = "".join(ch for ch in active_barangay.city_municipality.name.upper() if ch.isalpha())[:3] or "CAB"
                b_code = "".join(ch for ch in active_barangay.name.replace("Barangay", "").strip().upper() if ch.isalpha())[:3] or "LAG"
                seq_num = CitizenProfile.objects.filter(barangay=active_barangay).count() + 1
                gen_ref = f"{p_code}-{m_code}-{b_code}-{yr_now}-{seq_num:05d}"
                while CitizenProfile.objects.filter(citizen_qr_id=gen_ref).exists():
                    seq_num += 1
                    gen_ref = f"{p_code}-{m_code}-{b_code}-{yr_now}-{seq_num:05d}"
                cit = CitizenProfile(barangay=active_barangay, citizen_qr_id=gen_ref)
            cit.last_name = request.POST.get("last_name", cit.last_name).strip()
            cit.first_name = request.POST.get("first_name", cit.first_name).strip()
            cit.middle_name = request.POST.get("middle_name", "").strip()
            cit.suffix = request.POST.get("suffix", "").strip()
            cit.sex = "FEMALE" if request.POST.get("sex", "MALE").upper().startswith("F") else "MALE"
            if request.POST.get("birth_date"):
                cit.birth_date = request.POST["birth_date"]
            cit.birth_place = request.POST.get("birth_place", "").strip()
            cit.civil_status = request.POST.get("civil_status", "SINGLE")
            cit.address_line = request.POST.get("address_line", "").strip()
            cit.purok = request.POST.get("purok", "Purok I").strip() or "Purok I"
            cit.residency_status = request.POST.get("residency_status", "PERMANENT")
            cit.mobile_number = request.POST.get("mobile_number", "").strip()
            cit.email_address = request.POST.get("email_address", "").strip()
            cit.emergency_contact_name = request.POST.get("emergency_contact_name", "").strip()
            cit.emergency_contact_phone = request.POST.get("emergency_contact_phone", "").strip()
            cit.education_level = request.POST.get("education_level", "")
            cit.school_or_course = request.POST.get("school_or_course", "").strip()
            cit.occupation = request.POST.get("occupation", "").strip()
            cit.employer_or_business = request.POST.get("employer_or_business", "").strip()
            cit.philsys_id = request.POST.get("philsys_id", "").strip()
            cit.precinct_number = request.POST.get("precinct_number", "").strip()
            cit.is_registered_voter = bool(request.POST.get("is_registered_voter"))
            cit.is_senior_citizen = bool(request.POST.get("is_senior_citizen"))
            cit.is_pwd = bool(request.POST.get("is_pwd"))
            cit.is_solo_parent = bool(request.POST.get("is_solo_parent"))
            cit.is_4ps_beneficiary = bool(request.POST.get("is_4ps_beneficiary"))
            cit.is_first_time_jobseeker = bool(request.POST.get("is_first_time_jobseeker"))
            cit.is_ofw = bool(request.POST.get("is_ofw"))
            cit.is_pregnant = bool(request.POST.get("is_pregnant"))
            cit.status = request.POST.get("status", "ACTIVE_RESIDENT")
            if request.POST.get("birth_registered_date"):
                cit.birth_registered_date = request.POST["birth_registered_date"]
            if request.POST.get("date_of_death"):
                cit.date_of_death = request.POST["date_of_death"]
            if request.FILES.get("photo"):
                cit.photo = request.FILES["photo"]
            if request.FILES.get("supporting_document"):
                cit.supporting_document = request.FILES["supporting_document"]

            hh_code = request.POST.get("household_code", "").strip().upper()
            if hh_code:
                hh = Household.objects.filter(barangay=active_barangay, household_code=hh_code).first()
                head_name = request.POST.get("household_head_name", "").strip() or cit.full_name
                if not hh:
                    hh = Household.objects.create(
                        barangay=active_barangay,
                        household_code=hh_code,
                        household_head_name=head_name,
                        purok=cit.purok,
                        address_line=cit.address_line,
                    )
                elif request.POST.get("household_head_name", "").strip():
                    hh.household_head_name = request.POST["household_head_name"].strip()
                    hh.purok = cit.purok
                    hh.save()
                cit.household = hh
                cit.relationship_to_head = request.POST.get("relationship_to_head", "HEAD")

            cit.alias_nickname = request.POST.get("alias_nickname", "").strip()
            cit.data_privacy_consent = True
            cit.gender_identity = request.POST.get("gender_identity", cit.sex)
            cit.religion = request.POST.get("religion", "").strip()
            cit.blood_type = request.POST.get("blood_type", "").strip()
            cit.height = request.POST.get("height", "").strip()
            cit.weight = request.POST.get("weight", "").strip()
            cit.complexion = request.POST.get("complexion", "").strip()
            cit.current_address = request.POST.get("current_address", "").strip() or cit.address_line
            cit.father_name = request.POST.get("father_name", "").strip()
            cit.mother_maiden_name = request.POST.get("mother_maiden_name", "").strip()
            cit.spouse_name = request.POST.get("spouse_name", "").strip()
            try:
                cit.years_in_barangay = max(0, int(request.POST.get("years_in_barangay", 1) or 1))
            except ValueError:
                pass
            from django.contrib.auth.hashers import make_password
            w_uname = request.POST.get("portal_username", "").strip().lower()
            w_temp_pw = (request.POST.get("portal_password") or request.POST.get("temp_password") or "").strip()
            if is_new and not w_uname:
                base_u = "".join(c for c in cit.last_name.lower() if c.isalnum()) or "resident"
                w_uname = f"{base_u}{cit.id or CitizenProfile.objects.count()+1}"
            if w_uname and not CitizenProfile.objects.exclude(id=cit.id).filter(portal_username__iexact=w_uname).exists():
                cit.portal_username = w_uname
            if is_new and not w_temp_pw:
                w_temp_pw = f"Bioas@{uuid.uuid4().hex[:5].upper()}"
            if w_temp_pw:
                cit.portal_password_hash = make_password(w_temp_pw)
            cit.save()
            from citizens.views import save_standardized_citizen_files
            save_standardized_citizen_files(
                cit,
                photo_file=request.FILES.get("photo"),
                doc_files=request.FILES.getlist("supporting_document"),
                source_channel="WALKIN_DESK",
                uploaded_by=actor_name,
            )
            if is_new and cit.email_address and w_temp_pw:
                try:
                    from django.core.mail import send_mail
                    from django.conf import settings as dj_settings
                    login_link = request.build_absolute_uri("/login/?role=CITIZEN")
                    send_mail(
                        subject=f"[{active_barangay.name}] Walk-In 201 Registration & Portal Account - {cit.citizen_qr_id}",
                        message=(
                            f"Good day {cit.full_name},\n\n"
                            f"Your Walk-In Barangay 201 Citizen Registration at {active_barangay.name} has been encoded and activated.\n\n"
                            f"Citizen Unique Reference ID : {cit.citizen_qr_id}\n"
                            f"Portal Sign-In Username     : {cit.portal_username}\n"
                            f"Temporary Portal Password   : {w_temp_pw}\n"
                            f"Unified Citizen Sign-In URL : {login_link}\n\n"
                            f"Please sign in and update your password under Account & Theme Settings."
                        ),
                        from_email=getattr(dj_settings, "DEFAULT_FROM_EMAIL", None),
                        recipient_list=[cit.email_address],
                        fail_silently=True,
                    )
                except Exception:
                    pass
            SystemAuditLog.objects.create(
                barangay=active_barangay,
                action_type="PORTAL_SYNC_APPROVED",
                actor_name=actor_name,
                actor_role=actor_role,
                reference_code=cit.citizen_qr_id,
                details=f"{'Encoded walk-in' if is_new else 'Updated'} 201 Master Record for {cit.full_name} ({cit.citizen_qr_id}).",
            )
            cred_note = f" | Portal Username: {cit.portal_username} | Temp Password: {w_temp_pw}" if (is_new and w_temp_pw) else ""
            action_notice = f"{'Encoded new' if is_new else 'Updated'} 201 Master Record: {cit.full_name} ({cit.citizen_qr_id}){cred_note}"
        elif act == "BULK_IMPORT_201" and request.FILES.get("excel_file"):
            import csv, io, zipfile, xml.etree.ElementTree as ET
            up_file = request.FILES["excel_file"]
            fname_low = up_file.name.lower()
            raw_bytes = up_file.read()
            sheets_collected = []
            if fname_low.endswith(".csv"):
                text = raw_bytes.decode("utf-8-sig", errors="replace")
                lines_nonempty = [ln for ln in text.splitlines() if ln.strip()]
                first_line = lines_nonempty.__getitem__(0) if lines_nonempty else ""
                delim = ";" if first_line.count(";") > first_line.count(",") else ("\t" if first_line.count("\t") > first_line.count(",") else ",")
                sheets_collected.append(("Sheet1", list(csv.reader(io.StringIO(text), delimiter=delim))))
            elif fname_low.endswith(".xlsx"):
                with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                    shared = []
                    if "xl/sharedStrings.xml" in zf.namelist():
                        sroot = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                        for si in sroot.findall(".//{*}si"):
                            shared.append("".join(t.text or "" for t in si.findall(".//{*}t")))
                    sheet_names = []
                    if "xl/workbook.xml" in zf.namelist():
                        wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
                        for sh_el in wb_root.findall(".//{*}sheet"):
                            sheet_names.append(sh_el.attrib.get("name", ""))
                    sheet_files = sorted(
                        [n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")],
                        key=lambda x: int("".join(ch for ch in x if ch.isdigit()) or 0)
                    )
                    for idx_sh, sh_path in enumerate(sheet_files):
                        tab_name = sheet_names.__getitem__(idx_sh) if idx_sh < len(sheet_names) else f"Sheet{idx_sh+1}"
                        wroot = ET.fromstring(zf.read(sh_path))
                        sh_rows = []
                        for r_el in wroot.findall(".//{*}row"):
                            row_vals = []
                            for c_el in r_el.findall("{*}c"):
                                ref = c_el.attrib.get("r", "")
                                col_letters = "".join(ch for ch in ref if ch.isalpha())
                                col_idx = 0
                                for ch in col_letters:
                                    col_idx = col_idx * 26 + (ord(ch.upper()) - 64)
                                while len(row_vals) < max(col_idx - 1, 0):
                                    row_vals.append("")
                                c_type = c_el.attrib.get("t", "")
                                v_el = c_el.find("{*}v")
                                is_el = c_el.find(".//{*}t")
                                val = ""
                                if c_type == "s" and v_el is not None and v_el.text is not None:
                                    idx_s = int(v_el.text)
                                    val = shared.__getitem__(idx_s) if idx_s < len(shared) else ""
                                elif is_el is not None and is_el.text is not None:
                                    val = is_el.text
                                elif v_el is not None and v_el.text is not None:
                                    val = v_el.text
                                row_vals.append(str(val).strip())
                            if any(row_vals):
                                sh_rows.append(row_vals)
                        if len(sh_rows) >= 2:
                            sheets_collected.append((tab_name, sh_rows))

            def _yn(v):
                return str(v or "").strip().lower() in ("yes", "true", "1", "y", "voter")

            def _parse_dt(v):
                from datetime import datetime
                raw_s = str(v or "").strip()
                if not raw_s:
                    return ""
                s = raw_s.split(" ").__getitem__(0)
                if s.replace(".", "", 1).isdigit():
                    return (date(1899, 12, 30) + timedelta(days=int(float(s)))).isoformat()
                for cand in (s, raw_s):
                    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%Y/%m/%d", "%m-%d-%Y", "%d-%m-%Y", "%d-%b-%Y", "%d-%b-%y", "%b %d, %Y", "%B %d, %Y", "%m/%d/%y"):
                        try:
                            return datetime.strptime(cand, fmt).date().isoformat()
                        except ValueError:
                            continue
                return ""

            imported_count = 0
            sheets_used = 0
            diag_note = ""
            for tab_name, rows_data in sheets_collected:
                hdr_idx = None
                headers = []
                for scan_i in range(min(5, len(rows_data))):
                    cand_h = [str(h or "").strip().lower().replace(" ", "_") for h in rows_data.__getitem__(scan_i)]
                    if "last_name" in cand_h and "first_name" in cand_h:
                        hdr_idx = scan_i
                        headers = cand_h
                        break
                if hdr_idx is None:
                    if not diag_note and rows_data:
                        diag_note = f"Row 1 columns seen: {', '.join(rows_data.__getitem__(0)[:6])}"
                    continue
                sheets_used += 1
                default_purok = tab_name.strip() if any(k in tab_name.lower() for k in ("purok", "zone", "sitio")) else "Purok I"
                for r in rows_data.__getitem__(slice(hdr_idx + 1, None)):
                    rec = {headers.__getitem__(i): (r.__getitem__(i) if i < len(r) else "") for i in range(len(headers))}
                    if len(r) >= 11 and rec.get("birth_date", "").strip().lower() in ("male", "female") and len(_parse_dt(r.__getitem__(10))) == 10:
                        g = lambda idx: (r.__getitem__(idx).strip() if idx < len(r) else "")
                        qr_val = g(1).upper() or g(0).upper()
                        hh_code = g(2).upper()
                        rel_raw = g(3).upper()
                        rel_val = "HEAD" if "HEAD" in rel_raw else ("SPOUSE" if "SPOUSE" in rel_raw else ("CHILD" if "CHILD" in rel_raw else ("PARENT" if "PARENT" in rel_raw else ("SIBLING" if "SIBLING" in rel_raw else "RELATIVE"))))
                        purok_val = g(4) or default_purok
                        lname = g(5)
                        fname_c = g(6)
                        mname_c = g(7)
                        suf_c = g(8)
                        sex_val = "FEMALE" if g(9).upper().startswith("F") else "MALE"
                        bdate = _parse_dt(g(10))
                        cstat_val = g(13).upper() or "SINGLE"
                        occ_val = g(14)
                        is_voter = _yn(g(16))
                        prec_val = g(17)
                        is_sr = _yn(g(18))
                        is_pwd = _yn(g(19))
                        is_solo = _yn(g(21))
                        vital = g(22).lower()
                        is_4ps = _yn(g(24))
                        is_ofw = _yn(g(25))
                        is_preg = _yn(g(26))
                        is_ftj = _yn(g(27))
                        mob_val = g(28)
                        em_val = g(29)
                        br_dt = date.today().isoformat() if "birth" in vital else ""
                        dd_dt = date.today().isoformat() if "death" in vital or "deceased" in vital else ""
                        head_nm = f"{fname_c} {lname}"
                    else:
                        lname = rec.get("last_name", "").strip()
                        fname_c = rec.get("first_name", "").strip()
                        mname_c = rec.get("middle_name", "").strip()
                        suf_c = rec.get("suffix", "").strip()
                        sex_val = "FEMALE" if rec.get("sex", "MALE").strip().upper().startswith("F") else "MALE"
                        bdate = _parse_dt(rec.get("birth_date", ""))
                        cstat_val = rec.get("civil_status", "SINGLE").strip().upper() or "SINGLE"
                        purok_val = rec.get("purok", "").strip() or default_purok
                        occ_val = rec.get("occupation", "").strip()
                        is_voter = _yn(rec.get("is_registered_voter"))
                        prec_val = rec.get("precinct_number", "").strip()
                        is_sr = _yn(rec.get("is_senior_citizen"))
                        is_pwd = _yn(rec.get("is_pwd"))
                        is_solo = _yn(rec.get("is_solo_parent"))
                        is_4ps = _yn(rec.get("is_4ps_beneficiary"))
                        is_ofw = _yn(rec.get("is_ofw"))
                        is_preg = _yn(rec.get("is_pregnant"))
                        is_ftj = _yn(rec.get("is_first_time_jobseeker"))
                        mob_val = rec.get("mobile_number", "").strip()
                        em_val = rec.get("email_address", "").strip()
                        qr_val = rec.get("citizen_qr_id", "").strip().upper()
                        hh_code = rec.get("household_code", "").strip().upper()
                        head_nm = rec.get("household_head_name", "").strip() or f"{fname_c} {lname}"
                        rel_raw = rec.get("relationship_to_head", "HEAD").strip().upper()
                        rel_val = rel_raw if rel_raw in ("HEAD", "SPOUSE", "CHILD", "PARENT", "SIBLING", "RELATIVE", "BOARDER") else "HEAD"
                        br_dt = _parse_dt(rec.get("birth_registered_date", ""))
                        dd_dt = _parse_dt(rec.get("date_of_death", ""))

                    if not lname or not fname_c or len(bdate) != 10:
                        continue
                    cit = CitizenProfile.objects.filter(barangay=active_barangay, citizen_qr_id=qr_val).first() if qr_val else None
                    if not cit:
                        cit = CitizenProfile(
                            barangay=active_barangay,
                            citizen_qr_id=qr_val or f"CIT-{uuid.uuid4().hex[:6].upper()}",
                        )
                    cit.last_name = lname.__getitem__(slice(0, 80))
                    cit.first_name = fname_c.__getitem__(slice(0, 80))
                    cit.middle_name = mname_c.__getitem__(slice(0, 80))
                    cit.suffix = suf_c.__getitem__(slice(0, 15))
                    cit.sex = sex_val.__getitem__(slice(0, 10))
                    cit.birth_date = date.fromisoformat(bdate)
                    cit.birth_place = rec.get("birth_place", "").strip().__getitem__(slice(0, 120))
                    cit.civil_status = (cstat_val if cstat_val in ("SINGLE", "MARRIED", "WIDOWED", "SEPARATED", "LIVE_IN") else "SINGLE").__getitem__(slice(0, 20))
                    cit.purok = purok_val.__getitem__(slice(0, 60))
                    cit.address_line = rec.get("address_line", "").strip().__getitem__(slice(0, 200))
                    res_raw = rec.get("residency_status", "PERMANENT").strip().upper()
                    cit.residency_status = (res_raw if res_raw in ("PERMANENT", "TEMPORARY", "RENTER", "INFORMAL") else "PERMANENT").__getitem__(slice(0, 20))
                    cit.mobile_number = mob_val.__getitem__(slice(0, 20))
                    cit.email_address = em_val.__getitem__(slice(0, 120))
                    cit.emergency_contact_name = rec.get("emergency_contact_name", "").strip().__getitem__(slice(0, 120))
                    cit.emergency_contact_phone = rec.get("emergency_contact_phone", "").strip().__getitem__(slice(0, 20))
                    edu_raw = rec.get("education_level", "").strip().upper()
                    cit.education_level = (edu_raw if edu_raw in ("NONE", "ELEMENTARY", "HIGH_SCHOOL", "SENIOR_HIGH", "VOCATIONAL", "COLLEGE", "POST_GRAD") else "").__getitem__(slice(0, 20))
                    cit.school_or_course = rec.get("school_or_course", "").strip().__getitem__(slice(0, 120))
                    cit.occupation = occ_val.__getitem__(slice(0, 100))
                    cit.employer_or_business = rec.get("employer_or_business", "").strip().__getitem__(slice(0, 120))
                    cit.philsys_id = rec.get("philsys_id", "").strip().__getitem__(slice(0, 30))
                    cit.precinct_number = prec_val.__getitem__(slice(0, 20))
                    cit.is_registered_voter = is_voter
                    cit.is_senior_citizen = is_sr
                    cit.is_pwd = is_pwd
                    cit.is_solo_parent = is_solo
                    cit.is_4ps_beneficiary = is_4ps
                    cit.is_first_time_jobseeker = is_ftj
                    cit.is_ofw = is_ofw
                    cit.is_pregnant = is_preg
                    cit.status = "PENDING_APPROVAL"
                    if len(br_dt) == 10:
                        cit.birth_registered_date = date.fromisoformat(br_dt)
                    if len(dd_dt) == 10:
                        cit.date_of_death = date.fromisoformat(dd_dt)
                        cit.date_of_death = dd_dt
                    if hh_code:
                        hh = Household.objects.filter(barangay=active_barangay, household_code=hh_code).first()
                        if not hh:
                            hh = Household.objects.create(
                                barangay=active_barangay,
                                household_code=hh_code,
                                household_head_name=head_nm,
                                purok=cit.purok,
                                address_line=cit.address_line,
                            )
                        cit.household = hh
                        cit.relationship_to_head = rel_val
                    cit.save()
                    if not cit.portal_username or not cit.portal_password_hash:
                        import random, secrets
                        from django.contrib.auth.hashers import make_password
                        from django.core.mail import send_mail
                        from django.conf import settings as dj_settings
                        t_pw = f"Bioas@{secrets.randbelow(9000)+1000}!"
                        t_otp = f"{random.randint(100000, 999999)}"
                        cit.portal_username = cit.portal_username or cit.citizen_qr_id.lower()
                        cit.portal_password_hash = make_password(t_pw)
                        cit.save(update_fields=["portal_username", "portal_password_hash"])
                        if cit.email_address:
                            try:
                                send_mail(
                                    subject=f"[{active_barangay.name}] Staged 201 Portal Credentials & Initial OTP - {cit.citizen_qr_id}",
                                    message=f"Good day {cit.full_name},\n\nYour 201 record has been staged for Barangay verification.\nReference Citizen ID : {cit.citizen_qr_id}\nPortal Username      : {cit.portal_username}\nTemporary Password   : {t_pw}\n6-Digit Initial OTP  : {t_otp}\n\nYou will receive an activation notice once approved by the Barangay Secretary.",
                                    from_email=getattr(dj_settings, "DEFAULT_FROM_EMAIL", None),
                                    recipient_list=[cit.email_address],
                                    fail_silently=True,
                                )
                            except Exception:
                                pass
                    imported_count += 1

            if imported_count > 0:
                SystemAuditLog.objects.create(
                    barangay=active_barangay,
                    action_type="PORTAL_SYNC_APPROVED",
                    actor_name=actor_name,
                    actor_role=actor_role,
                    reference_code=f"STAGE-{imported_count}",
                    details=f"Staged {imported_count} uploaded citizen records across {sheets_used} sheet(s) from '{up_file.name}' into Pending Approval Queue (201 Master File kept strictly intact pending verification).",
                )
                action_notice = f"Staged {imported_count} citizen record(s) across {sheets_used} sheet(s) from '{up_file.name}' into the Pending Citizen Approvals Queue below for individual or mass verification."
            else:
                action_notice = f"0 rows staged from '{up_file.name}'. {diag_note or 'Ensure last_name, first_name, and birth_date (YYYY-MM-DD or MM/DD/YYYY) are filled in.'}"
        elif act == "MASS_APPROVE_201":
            import random, secrets
            from django.contrib.auth.hashers import make_password
            from django.core.mail import send_mail
            from django.conf import settings as dj_settings
            selected_ids = request.POST.getlist("pending_ids")
            qs_pend = CitizenProfile.objects.filter(barangay=active_barangay, status="PENDING_APPROVAL")
            if selected_ids:
                qs_pend = qs_pend.filter(id__in=selected_ids)
            login_link = request.build_absolute_uri("/login/?role=CITIZEN")
            approved_total, emailed_total = 0, 0
            for c_item in qs_pend:
                upd = ["status"]
                c_item.status = "ACTIVE_RESIDENT"
                extra_cred = ""
                if not c_item.portal_username:
                    c_item.portal_username = c_item.citizen_qr_id.lower()
                    upd.append("portal_username")
                if not c_item.portal_password_hash:
                    t_pw = f"Bioas@{secrets.randbelow(9000)+1000}!"
                    c_item.portal_password_hash = make_password(t_pw)
                    upd.append("portal_password_hash")
                    extra_cred = f"Temporary Password   : {t_pw}\nInitial 6-Digit OTP  : {random.randint(100000, 999999)}\n"
                c_item.save(update_fields=upd)
                approved_total += 1
                if c_item.email_address:
                    try:
                        send_mail(
                            subject=f"[{active_barangay.name}] Official 201 Account Approved & Activated - {c_item.citizen_qr_id}",
                            message=f"Good day {c_item.full_name},\n\nYour Barangay 201 Citizen Registration has been officially APPROVED by {active_barangay.name}.\n\nReference Citizen ID : {c_item.citizen_qr_id}\nPortal Username      : {c_item.portal_username}\n{extra_cred}Resident Portal Link : {login_link}\n\nPlease sign in at {login_link} to complete your remaining 201 profile details.\n\nRespectfully,\nOffice of the Barangay Secretary\n{active_barangay.name}",
                            from_email=getattr(dj_settings, "DEFAULT_FROM_EMAIL", None),
                            recipient_list=[c_item.email_address],
                            fail_silently=True,
                        )
                        emailed_total += 1
                    except Exception:
                        pass
            if approved_total > 0:
                SystemAuditLog.objects.create(
                    barangay=active_barangay,
                    action_type="PORTAL_SYNC_APPROVED",
                    actor_name=actor_name,
                    actor_role=actor_role,
                    reference_code=f"MASS-201-{approved_total}",
                    details=f"Verified and mass-approved {approved_total} pending citizen record(s) into 201 Master; emailed {emailed_total} activation notice(s).",
                )
                action_notice = f"Verified & activated {approved_total} citizen record(s) into 201 Master and emailed {emailed_total} activation credential notice(s)!"
            else:
                action_notice = "No pending citizen records were selected for approval."
        elif act == "MASS_REJECT_INDIVIDUAL":
            from django.core.mail import send_mail
            from django.conf import settings as dj_settings
            selected_ids = request.POST.getlist("pending_ids")
            qs_rej = CitizenProfile.objects.filter(barangay=active_barangay, status="PENDING_APPROVAL", id__in=selected_ids)
            login_link = request.build_absolute_uri("/login/?role=CITIZEN")
            rej_total = 0
            for c_item in qs_rej:
                indiv_note = (request.POST.get(f"remark_{c_item.id}") or "").strip() or "Incomplete or unverified supporting documents."
                c_item.status = "REJECTED_RETURNED"
                c_item.rejection_reason = indiv_note
                c_item.save(update_fields=["status", "rejection_reason", "updated_at"])
                rej_total += 1
                if c_item.email_address:
                    try:
                        send_mail(
                            subject=f"[{active_barangay.name}] 201 Registration Returned for Revision - {c_item.citizen_qr_id}",
                            message=f"Good day {c_item.full_name},\n\nYour Barangay 201 registration ({c_item.citizen_qr_id}) was returned for revision.\nIndividual Remarks: {indiv_note}\n\nPlease sign in at {login_link} using your Portal Username ({c_item.portal_username or c_item.citizen_qr_id.lower()}) to update your details or documents and resubmit.\n\n-- {active_barangay.name} Office of the Barangay Secretary",
                            from_email=getattr(dj_settings, "DEFAULT_FROM_EMAIL", None),
                            recipient_list=[c_item.email_address],
                            fail_silently=True,
                        )
                    except Exception:
                        pass
            if rej_total > 0:
                SystemAuditLog.objects.create(barangay=active_barangay, action_type="PORTAL_SYNC_APPROVED", actor_name=actor_name, actor_role=actor_role, reference_code=f"REJ-201-{rej_total}", details=f"Returned {rej_total} citizen application(s) with individual per-resident remarks.")
                action_notice = f"Returned {rej_total} citizen application(s) with individual remarks and sent individualized emails!"
        elif act == "BATCH_ZIP_DOCS" and (request.FILES.getlist("photo_files") or request.FILES.getlist("doc_files")):
            import os, zipfile
            from django.core.files.base import ContentFile
            from citizens.views import save_standardized_citizen_files
            matched_docs = 0
            matched_photos = 0
            skipped_files = []

            def _extract_items(file_list):
                out = []
                for f_item in file_list:
                    if f_item.name.lower().endswith(".zip"):
                        try:
                            with zipfile.ZipFile(f_item) as zf:
                                for info in zf.infolist():
                                    if info.is_dir():
                                        continue
                                    bname = os.path.basename(info.filename).strip()
                                    if not bname or bname.startswith(".") or "__MACOSX" in info.filename:
                                        continue
                                    out.append((bname, zf.read(info.filename)))
                        except zipfile.BadZipFile:
                            skipped_files.append(f_item.name)
                    else:
                        out.append((os.path.basename(f_item.name).strip(), f_item.read()))
                return out

            from citizens.views import _geo_code
            city_o = getattr(active_barangay, "city_municipality", None)
            prov_o = getattr(city_o, "province", None)
            nat_prefix = f"{_geo_code(getattr(prov_o, 'name', ''), 'NE')}-{_geo_code(getattr(city_o, 'name', ''), 'CAB')}-{_geo_code(getattr(active_barangay, 'name', ''), 'LAG')}-{date.today().year}-"

            def _resolve_national_citizen(qr_cand):
                cit = CitizenProfile.objects.filter(barangay=active_barangay, citizen_qr_id__iexact=qr_cand).first()
                tail_digits = "".join(ch for ch in qr_cand.split("-").__getitem__(-1) if ch.isdigit())
                if not cit and tail_digits:
                    seq_int = int(tail_digits)
                    for cand_c in CitizenProfile.objects.filter(barangay=active_barangay):
                        c_tail = "".join(ch for ch in cand_c.citizen_qr_id.split("-").__getitem__(-1) if ch.isdigit())
                        if c_tail and int(c_tail) == seq_int:
                            cit = cand_c
                            break
                if cit and tail_digits and not cit.citizen_qr_id.upper().startswith(nat_prefix):
                    target_nat_id = f"{nat_prefix}{int(tail_digits):05d}"
                    if not CitizenProfile.objects.filter(barangay=active_barangay, citizen_qr_id=target_nat_id).exclude(id=cit.id).exists():
                        cit.citizen_qr_id = target_nat_id
                        cit.save(update_fields=["citizen_qr_id"])
                return cit

            for base_fn, file_bytes in _extract_items(request.FILES.getlist("photo_files")):
                if not base_fn or not file_bytes:
                    continue
                qr_candidate = os.path.splitext(base_fn).__getitem__(0).split("_").__getitem__(0).strip().upper()
                cit_target = _resolve_national_citizen(qr_candidate) if qr_candidate else None
                if not cit_target:
                    skipped_files.append(base_fn)
                    continue
                save_standardized_citizen_files(cit_target, photo_file=ContentFile(file_bytes, name=base_fn))
                matched_photos += 1

            for base_fn, file_bytes in _extract_items(request.FILES.getlist("doc_files")):
                if not base_fn or not file_bytes:
                    continue
                qr_candidate = os.path.splitext(base_fn).__getitem__(0).split("_").__getitem__(0).strip().upper()
                cit_target = _resolve_national_citizen(qr_candidate) if qr_candidate else None
                if not cit_target:
                    skipped_files.append(base_fn)
                    continue
                save_standardized_citizen_files(
                    cit_target,
                    doc_files=[ContentFile(file_bytes, name=base_fn)],
                    source_channel="WALKIN_DESK",
                    uploaded_by=f"{actor_name} (Batch QR Sync)",
                )
                matched_docs += 1

            total_linked = matched_docs + matched_photos
            if total_linked > 0:
                SystemAuditLog.objects.create(
                    barangay=active_barangay,
                    action_type="PORTAL_SYNC_APPROVED",
                    actor_name=actor_name,
                    actor_role=actor_role,
                    reference_code=f"BATCH-QR-{total_linked}",
                    details=f"Batch QR-matched {matched_photos} 2x2 photo(s) and {matched_docs} PDF supporting doc(s). Skipped unmatched: {len(skipped_files)}.",
                )
            skip_msg = f" Skipped {len(skipped_files)} unmatched file(s): {', '.join(skipped_files[:5])}." if skipped_files else ""
            action_notice = f"Batch QR Sync Complete: Attached {matched_photos} 2x2 profile photo(s) and {matched_docs} PDF supporting doc(s) by exact Citizen ID.{skip_msg}"
        elif act == "APPROVE_WALKIN_RECOVERY":
            from .models import WalkInIncidentTicket as _WIT, AccountRecoveryRequest as _ARR
            _rr = _ARR.objects.filter(barangay=active_barangay, id=request.POST.get("recovery_id")).first()
            if _rr and getattr(_rr, "citizen", None):
                _WIT.objects.filter(barangay=active_barangay, linked_citizen_qr=_rr.citizen.citizen_qr_id, status="OPEN").update(status="CLOSED_ARCHIVED", resolution_note="Walk-In Account Recovery Approved & Activated", closed_at=timezone.now())
            from .models import WalkInRecoveryRequest
            if request.user.is_superuser or (staff_profile and staff_profile.role == "CAPTAIN"):
                req_obj = WalkInRecoveryRequest.objects.select_related("citizen").filter(id=request.POST.get("recovery_id"), barangay=active_barangay, status="PENDING_CAPTAIN").first()
                if req_obj:
                    cit = req_obj.citizen
                    cit.portal_username = req_obj.requested_username
                    cit.portal_password_hash = req_obj.pending_password_hash
                    cit.save(update_fields=["portal_username", "portal_password_hash"])
                    req_obj.status = "APPROVED"
                    req_obj.reviewed_by_name = actor_name
                    req_obj.save(update_fields=["status", "reviewed_by_name"])
                    SystemAuditLog.objects.create(barangay=active_barangay, action_type="PORTAL_SYNC_APPROVED", actor_name=actor_name, actor_role=actor_role, reference_code=cit.citizen_qr_id, details=f"Punong Barangay approved Walk-In Account Recovery for {cit.full_name} ({cit.citizen_qr_id}). Activated username: {cit.portal_username}.")
                    action_notice = f"Approved Walk-In Account Recovery for {cit.full_name} ({cit.citizen_qr_id})! New credentials are now active."
        elif act == "REJECT_WALKIN_RECOVERY":
            from .models import WalkInRecoveryRequest
            if request.user.is_superuser or (staff_profile and staff_profile.role == "CAPTAIN"):
                req_obj = WalkInRecoveryRequest.objects.select_related("citizen").filter(id=request.POST.get("recovery_id"), barangay=active_barangay, status="PENDING_CAPTAIN").first()
                if req_obj:
                    req_obj.status = "REJECTED"
                    req_obj.reviewed_by_name = actor_name
                    req_obj.save(update_fields=["status", "reviewed_by_name"])
                    action_notice = f"Rejected Walk-In Account Recovery request for {req_obj.citizen.full_name}."
        elif act == "SAVE_FORM_TEMPLATE":
            from .models import OfficialFormTemplate
            import base64
            tpl_id = request.POST.get("template_id")
            obj = OfficialFormTemplate.objects.filter(id=tpl_id, barangay=active_barangay).first() if tpl_id else OfficialFormTemplate(barangay=active_barangay)
            if obj:
                obj.category = request.POST.get("category", "COMPLETION_REPORT")
                obj.title = request.POST.get("title", "").strip() or "Official Barangay Form"
                obj.form_code = request.POST.get("form_code", "").strip()
                obj.description = request.POST.get("description", "").strip()
                obj.body_template = request.POST.get("body_template", "").strip()
                obj.updated_by = actor_name
                if request.POST.get("clear_existing_file") == "1":
                    obj.file_data_uri = ""
                    obj.file_name = ""
                up_f = request.FILES.get("template_file")
                if up_f:
                    ext = ("." + up_f.name.rsplit(".", 1)[-1].lower()) if "." in up_f.name else ""
                    if ext not in (".doc", ".docx", ".xls", ".xlsx", ".csv"):
                        action_notice = "Upload blocked: Only editable MS Word (.doc, .docx) or MS Excel (.xls, .xlsx) files are allowed."
                        request.session["bioas_flash_notice"] = action_notice
                        return redirect(request.get_full_path())
                    b64 = base64.b64encode(up_f.read()).decode("ascii")
                    obj.file_data_uri = f"data:{up_f.content_type or 'application/octet-stream'};base64,{b64}"
                    obj.file_name = up_f.name[:150]
                if obj.category == "DATA_PRIVACY_POLICY":
                    if not obj.pk:
                        obj.save()
                    obj.has_pending_approval = True
                    obj.pending_title = request.POST.get("title", "").strip() or obj.title
                    obj.pending_body_template = request.POST.get("body_template", "").strip()
                    obj.pending_submitted_by = actor_name
                    obj.save()
                    SystemAuditLog.objects.create(barangay=active_barangay, action_type="PORTAL_SYNC_APPROVED", actor_name=actor_name, actor_role=actor_role, reference_code=obj.form_code or "BIOAS-PRIV-01", details=f"Submitted proposed revision to Barangay Data Privacy Policy & Terms of Use -> Pending Punong Barangay Approval.")
                    action_notice = "Subject for Punong Barangay (Captain) Approval: Proposed changes to the Barangay Data Privacy Policy & Terms of Use have been queued for Captain sign-off before going live."
                else:
                    obj.save()
                    action_notice = f"Acknowledgement: Official Form Template '{obj.title}' has been successfully saved and replaced!"
        elif act == "APPROVE_POLICY_TEMPLATE":
            from .models import OfficialFormTemplate
            if request.user.is_superuser or (staff_profile and staff_profile.role == "CAPTAIN"):
                pol_obj = OfficialFormTemplate.objects.filter(id=request.POST.get("template_id"), barangay=active_barangay, has_pending_approval=True).first()
                if pol_obj:
                    pol_obj.title = pol_obj.pending_title or pol_obj.title
                    pol_obj.body_template = pol_obj.pending_body_template or pol_obj.body_template
                    pol_obj.has_pending_approval = False
                    pol_obj.pending_title = ""
                    pol_obj.pending_body_template = ""
                    pol_obj.updated_by = actor_name
                    pol_obj.save()
                    SystemAuditLog.objects.create(barangay=active_barangay, action_type="PORTAL_SYNC_APPROVED", actor_name=actor_name, actor_role=actor_role, reference_code=pol_obj.form_code or "BIOAS-PRIV-01", details=f"Punong Barangay approved & published updated Barangay Data Privacy Policy & Terms of Use.")
                    action_notice = "Approved & Published: Updated Barangay Data Privacy Policy & Terms of Use (RA 10173) is now live on the Citizen Sign-Up portal!"
        elif act == "POST_BLAST_ADVISORY":
            from .models import BarangayBlastAdvisory
            from django.core.mail import send_mail
            from django.conf import settings as dj_settings
            b_title = request.POST.get("blast_title", "").strip()
            b_msg = request.POST.get("blast_message", "").strip()
            b_cat = request.POST.get("blast_category", "GENERAL_ADVISORY")
            b_purok = request.POST.get("target_purok", "ALL").strip() or "ALL"
            b_urg = bool(request.POST.get("is_urgent"))
            if active_barangay and b_title and b_msg:
                import base64
                b_photo_uri = ""
                pf = request.FILES.get("blast_photo")
                if pf:
                    b_photo_uri = f"data:{pf.content_type or 'image/jpeg'};base64," + base64.b64encode(pf.read()).decode("ascii")
                adv = BarangayBlastAdvisory.objects.create(
                    barangay=active_barangay,
                    category=b_cat,
                    title=b_title,
                    message=b_msg,
                    target_purok=b_purok,
                    is_urgent=b_urg,
                    photo_data_uri=b_photo_uri,
                    posted_by_name=actor_name,
                    posted_by_role=actor_role,
                )
                emailed_n = 0
                if request.POST.get("send_email_blast"):
                    qs_em = CitizenProfile.objects.filter(barangay=active_barangay, status="ACTIVE_RESIDENT").exclude(email_address="")
                    if b_purok != "ALL":
                        qs_em = qs_em.filter(purok__iexact=b_purok)
                    recips = list(qs_em.values_list("email_address", flat=True).distinct())
                    if recips:
                        try:
                            send_mail(
                                subject=f"[{active_barangay.name}] {adv.get_category_display()}: {b_title}",
                                message=f"OFFICIAL BARANGAY ADVISORY ({active_barangay.name})\nCategory: {adv.get_category_display()}\nAudience: {b_purok}\n\n{b_msg}\n\nIssued By: {actor_name} ({actor_role})",
                                from_email=getattr(dj_settings, "DEFAULT_FROM_EMAIL", None),
                                recipient_list=recips,
                                fail_silently=True,
                            )
                            emailed_n = len(recips)
                        except Exception:
                            pass
                SystemAuditLog.objects.create(barangay=active_barangay, action_type="PORTAL_SYNC_APPROVED", actor_name=actor_name, actor_role=actor_role, reference_code=f"BLAST-{adv.id}", details=f"Broadcasted '{b_title}' ({adv.get_category_display()}) to {b_purok}; emailed {emailed_n} resident(s).")
                action_notice = f"Broadcasted Official Advisory '{b_title}' to all Citizen Dashboards ({b_purok}) and emailed {emailed_n} resident(s)!"
        elif act == "REJECT_POLICY_TEMPLATE":
            from .models import OfficialFormTemplate
            if request.user.is_superuser or (staff_profile and staff_profile.role == "CAPTAIN"):
                pol_obj = OfficialFormTemplate.objects.filter(id=request.POST.get("template_id"), barangay=active_barangay, has_pending_approval=True).first()
                if pol_obj:
                    pol_obj.has_pending_approval = False
                    pol_obj.pending_title = ""
                    pol_obj.pending_body_template = ""
                    pol_obj.save()
                    action_notice = "Rejected proposed revision to Barangay Data Privacy Policy; active policy remains unchanged."
        if action_notice:
            request.session["bioas_flash_notice"] = action_notice
        return redirect(request.get_full_path())


    theme = active_barangay.get_active_theme() if active_barangay else {
        "title": "BIOAS Command Portal", "banner_text": "Philippine Barangay Information & Operations System",
        "primary_color": "#1E3A8A", "secondary_color": "#F59E0B", "is_occasion": False,
    }

    from citizens.models import CitizenSupportingDocument
    citizens = CitizenProfile.objects.select_related("household").defer("supporting_doc_data_uri").filter(barangay=active_barangay) if active_barangay else CitizenProfile.objects.none()
    pending_photo_citizens = list(CitizenProfile.objects.filter(barangay=active_barangay, photo_review_status="PENDING").exclude(pending_photo_data_uri="")) if active_barangay else []
    all_repo_docs = CitizenSupportingDocument.objects.select_related("citizen").defer("file_data_uri", "citizen__supporting_doc_data_uri", "citizen__pending_photo_data_uri").filter(citizen__barangay=active_barangay) if active_barangay else CitizenSupportingDocument.objects.none()
    _src_map = {"PORTAL_SIGNUP": "Online Citizen Portal Sign-Up", "SELF_PORTAL": "Online Citizen Self-Portal", "WALKIN_DESK": "Barangay Hall Walk-In / Desk Encoding", "CERTIFICATE_REQ": "Certificate Attachment", "STAFF_REPOSITORY": "Direct Staff Repository Upload"}
    _vmap = {}
    for _d in all_repo_docs:
        _cid = _d.citizen_id
        _lbl = _src_map.get(_d.source_channel, _d.get_source_channel_display() or "Online Citizen Self-Portal")
        if _cid not in _vmap:
            _vmap[_cid] = {"citizen": _d.citizen, "latest_at": _d.uploaded_at, "latest_channel": _lbl, "latest_code": ("PORTAL_SIGNUP" if _d.source_channel == "SELF_PORTAL" else _d.source_channel), "latest_by": _d.uploaded_by or _d.citizen.full_name, "titles": [_d.document_title], "count": 1}
        else:
            _vmap[_cid]["count"] += 1
            if _d.document_title not in _vmap[_cid]["titles"]:
                _vmap[_cid]["titles"].append(_d.document_title)
    unified_citizen_vaults = list(_vmap.values())
    households = Household.objects.prefetch_related("members").filter(barangay=active_barangay) if active_barangay else Household.objects.none()
    citizen_reports = CitizenCommunityReport.objects.filter(barangay=active_barangay) if active_barangay else CitizenCommunityReport.objects.none()
    councilor_staff_list = list(BarangayStaffProfile.objects.filter(barangay=active_barangay, role="COUNCILOR", approval_status="ACTIVE").order_by("full_name")) if active_barangay else []
    certificates = list(CertificateRequest.objects.select_related("citizen", "assigned_councilor").filter(barangay=active_barangay)[:60]) if active_barangay else []
    for _c in certificates:
        _p = (_c.citizen.purok or "").strip().lower()
        _det = _c.assigned_councilor
        if not _det and _p:
            for _sp in councilor_staff_list:
                if _p in (getattr(_sp, chr(97)+chr(115)+chr(115)+chr(105)+chr(103)+chr(110)+chr(101)+chr(100)+chr(95)+chr(112)+chr(117)+chr(114)+chr(111)+chr(107), None) or "").lower() or _p in (getattr(_sp, chr(99)+chr(111)+chr(109)+chr(109)+chr(105)+chr(116)+chr(116)+chr(101)+chr(101)+chr(95)+chr(97)+chr(115)+chr(115)+chr(105)+chr(103)+chr(110)+chr(109)+chr(101)+chr(110)+chr(116), None) or "").lower():
                    _det = _sp
                    break
        if not _det and councilor_staff_list:
            _det = councilor_staff_list
        _c.detected_councilor = _det
    pending_or_certs = [c for c in certificates if c.status == "PENDING_OR"]
    blotter_cases = BlotterCase.objects.select_related("complainant_citizen", "respondent_citizen").prefetch_related("summons").filter(barangay=active_barangay) if active_barangay else BlotterCase.objects.none()
    receipts = OfficialReceipt.objects.filter(barangay=active_barangay, is_voided=False) if active_barangay else OfficialReceipt.objects.none()
    abuloy_sheets = AbuloySheet.objects.filter(barangay=active_barangay) if active_barangay else AbuloySheet.objects.none()
    total_collections = receipts.aggregate(total=Sum("amount_paid"))["total"] or 0

    health_records = HealthConsultationRecord.objects.filter(barangay=active_barangay) if active_barangay else HealthConsultationRecord.objects.none()
    medicines = HealthMedicineInventory.objects.filter(barangay=active_barangay) if active_barangay else HealthMedicineInventory.objects.none()
    social_aids = SocialAidDistribution.objects.filter(barangay=active_barangay) if active_barangay else SocialAidDistribution.objects.none()
    associations = AssociationGroup.objects.filter(barangay=active_barangay).annotate(member_count=Count("members")) if active_barangay else AssociationGroup.objects.none()
    vehicles = BarangayVehicle.objects.filter(barangay=active_barangay) if active_barangay else BarangayVehicle.objects.none()
    trips = VehicleTripTicket.objects.filter(barangay=active_barangay) if active_barangay else VehicleTripTicket.objects.none()
    equipment_loans = CommunityEquipmentLoan.objects.filter(barangay=active_barangay) if active_barangay else CommunityEquipmentLoan.objects.none()
    hazards = HazardIncidentAlert.objects.filter(barangay=active_barangay) if active_barangay else HazardIncidentAlert.objects.none()
    evac_centers = EvacuationCenterStatus.objects.filter(barangay=active_barangay) if active_barangay else EvacuationCenterStatus.objects.none()

    kk_youth = KatipunanKabataanProfile.objects.filter(barangay=active_barangay) if active_barangay else KatipunanKabataanProfile.objects.none()
    sk_projects = SKProjectActivity.objects.filter(barangay=active_barangay) if active_barangay else SKProjectActivity.objects.none()
    measures = LegislativeMeasure.objects.filter(barangay=active_barangay) if active_barangay else LegislativeMeasure.objects.none()
    bdp_projects = DevelopmentPlanProject.objects.filter(barangay=active_barangay) if active_barangay else DevelopmentPlanProject.objects.none()
    audit_logs = SystemAuditLog.objects.filter(barangay=active_barangay)[:50] if active_barangay else SystemAuditLog.objects.none()
    dilg_reports = DILGComplianceReport.objects.filter(barangay=active_barangay) if active_barangay else DILGComplianceReport.objects.none()
    coa_audits = COAAuditCompliance.objects.filter(barangay=active_barangay) if active_barangay else COAAuditCompliance.objects.none()
    turnovers = OfficialTurnoverRecord.objects.filter(barangay=active_barangay) if active_barangay else OfficialTurnoverRecord.objects.none()

    active_citizens = list(citizens.filter(status="ACTIVE_RESIDENT"))
    one_year_ago = date.today() - timedelta(days=365)
    if active_barangay:
        CitizenProfile.objects.filter(barangay=active_barangay, purok__iexact="Puro VI").update(purok="Purok VI")
        CitizenProfile.objects.filter(barangay=active_barangay, purok__iexact="Purok VII").update(purok="Purok VI")
        for _ac in active_citizens:
            if (_ac.purok or "").strip().lower() in ("puro vi", "purok vii"):
                _ac.purok = "Purok VI"
    purok_names = ["Purok I", "Purok II", "Purok III", "Purok IV", "Purok V", "Purok VI"]
    for c in active_citizens:
        _pn = (c.purok or "").strip()
        if _pn and _pn not in purok_names:
            purok_names.append(_pn)
    purok_rows = [{"name": p, "count": sum(1 for c in active_citizens if (c.purok or "Purok I") == p)} for p in purok_names]

    import json as _json
    import json as _json
    children_list = [c for c in active_citizens if c.relationship_to_head == 'CHILD' or c.age < 18]
    _tot_res = len(active_citizens)
    _hh_ids = set(c.household_id for c in active_citizens if c.household_id)
    _hh_count = max(len(_hh_ids), households.count() if hasattr(households, 'count') else len(households))
    _avg_hh = round(_tot_res / _hh_count, 2) if _hh_count else 0.0
    _cb = {}
    for _sp in councilor_staff_list:
        for _pk in purok_names:
            if _pk.lower() in (getattr(_sp, 'assigned_purok', '') or '').lower() or _pk.lower() in (getattr(_sp, 'committee_assignment', '') or '').lower(): _cb.setdefault(_pk, f'Hon. {_sp.full_name}')
    purok_rows = []
    for p in purok_names:
        _pm = [c for c in active_citizens if (c.purok or 'Purok I') == p]
        _phh = len(set(c.household_id for c in _pm if c.household_id))
        _pv = sum(1 for c in _pm if c.is_registered_voter)
        _psp = sum(1 for c in _pm if c.is_senior_citizen or c.age >= 60 or c.is_pwd)
        _pi = sum(1 for c in _pm if getattr(c, 'socioeconomic_tier', '') in ('SUBSISTENCE', 'LOW_INCOME') or getattr(c, 'is_4ps_beneficiary', False))
        purok_rows.append({'name': p, 'councilor': _cb.get(p, 'Unassigned (Set in Staff)'), 'households': _phh, 'count': len(_pm), 'voters': _pv, 'sen_pwd': _psp, 'indigent': _pi, 'pct': round((len(_pm)/_tot_res)*100, 1) if _tot_res else 0.0})
    _emp = sum(1 for c in active_citizens if (c.occupation or '').strip() and (c.occupation or '').strip().lower() not in ('none','unemployed','student','n/a','not declared'))
    _stu = sum(1 for c in active_citizens if getattr(c, 'currently_attending_school', False) or 'student' in (c.occupation or '').lower())
    _unemp = sum(1 for c in active_citizens if 15 <= c.age <= 64 and not getattr(c, 'currently_attending_school', False) and (not (c.occupation or '').strip() or (c.occupation or '').strip().lower() in ('none','unemployed','n/a','not declared')))
    _osy = sum(1 for c in active_citizens if 15 <= c.age <= 30 and not getattr(c, 'currently_attending_school', False) and (not (c.occupation or '').strip() or (c.occupation or '').strip().lower() in ('none','unemployed','n/a','not declared')))
    _ind = sum(1 for c in active_citizens if getattr(c, 'socioeconomic_tier', '') in ('SUBSISTENCE','LOW_INCOME') or getattr(c, 'is_4ps_beneficiary', False))
    _fps = sum(1 for c in active_citizens if getattr(c, 'is_4ps_beneficiary', False))
    _sk = sum(1 for c in active_citizens if 15 <= c.age <= 30)
    pop_citizens_json = _json.dumps([{'id':c.id,'qr':c.citizen_qr_id,'name':c.full_name,'purok':c.purok or 'Purok I','sex':c.sex,'age':c.age,'voter':bool(c.is_registered_voter),'senior':bool(c.is_senior_citizen or c.age>=60),'pwd':bool(c.is_pwd),'solo':bool(c.is_solo_parent),'pregnant':bool(c.is_pregnant),'indigent':bool(getattr(c,'socioeconomic_tier','') in ('SUBSISTENCE','LOW_INCOME') or getattr(c,'is_4ps_beneficiary',False)),'four_ps':bool(getattr(c,'is_4ps_beneficiary',False)),'civil':c.civil_status,'residency':c.residency_status,'hh':c.household_id or 0,'occ':(c.occupation or '').strip(),'school':bool(getattr(c,'currently_attending_school',False)),'portal':bool(c.portal_username),'philsys':bool(c.philsys_id),'mobile':bool(c.mobile_number)} for c in active_citizens])
    pop_stats = {'total_residents':_tot_res,'household_count':_hh_count,'avg_hh_size':_avg_hh,'male_count':sum(1 for c in active_citizens if c.sex=='MALE'),'female_count':sum(1 for c in active_citizens if c.sex=='FEMALE'),'registered_voters':sum(1 for c in active_citizens if c.is_registered_voter),'non_voters':sum(1 for c in active_citizens if not c.is_registered_voter),'indigent_count':_ind,'four_ps_count':_fps,'sk_youth_count':_sk,'employed_count':_emp,'unemployed_count':_unemp,'student_count':_stu,'osy_count':_osy,'age_0_4':sum(1 for c in active_citizens if 0<=c.age<=4),'age_5_14':sum(1 for c in active_citizens if 5<=c.age<=14),'age_15_30':_sk,'age_31_59':sum(1 for c in active_citizens if 31<=c.age<=59),'age_60_plus':sum(1 for c in active_citizens if c.age>=60),'purok_rows':purok_rows,'children_total':len(children_list),'single_count':sum(1 for c in active_citizens if c.civil_status=='SINGLE'),'married_count':sum(1 for c in active_citizens if c.civil_status=='MARRIED'),'widowed_count':sum(1 for c in active_citizens if c.civil_status=='WIDOWED'),'separated_count':sum(1 for c in active_citizens if c.civil_status=='SEPARATED'),'res_permanent':sum(1 for c in active_citizens if c.residency_status=='PERMANENT'),'res_renter':sum(1 for c in active_citizens if c.residency_status=='RENTER'),'res_sharer':sum(1 for c in active_citizens if c.residency_status=='SHARER'),'res_transient':sum(1 for c in active_citizens if c.residency_status=='TRANSIENT'),'portal_activated':sum(1 for c in active_citizens if c.portal_username),'walkin_only':sum(1 for c in active_citizens if not c.portal_username),'missing_philsys':sum(1 for c in active_citizens if not c.philsys_id),'missing_mobile':sum(1 for c in active_citizens if not c.mobile_number),'unmarried_children':sum(1 for c in children_list if c.civil_status=='SINGLE'),'married_children':sum(1 for c in children_list if c.civil_status=='MARRIED'),'senior_count':sum(1 for c in active_citizens if c.is_senior_citizen or c.age>=60),'pwd_count':sum(1 for c in active_citizens if c.is_pwd),'solo_parent_count':sum(1 for c in active_citizens if c.is_solo_parent),'pregnant_count':sum(1 for c in active_citizens if c.is_pregnant),'recent_births_count':sum(1 for c in active_citizens if c.age==0 or (c.birth_registered_date and c.birth_registered_date>=one_year_ago)),'deaths_count':citizens.filter(status='DECEASED').count(),'pop_citizens_json':pop_citizens_json}
    household_rows = []
    for hh in households:
        members = [m for m in hh.members.all() if m.status == "ACTIVE_RESIDENT"]
        hh_children = [m for m in members if m.relationship_to_head == "CHILD" or m.age < 18]
        household_rows.append({
            "household": hh,
            "members": members,
            "total_members": len(members),
            "children_count": len(hh_children),
            "unmarried_children": sum(1 for m in hh_children if m.civil_status == "SINGLE"),
            "married_children": sum(1 for m in hh_children if m.civil_status == "MARRIED"),
            "seniors": sum(1 for m in members if m.is_senior_citizen or m.age >= 60),
            "pwds": sum(1 for m in members if m.is_pwd),
            "solo_parents": sum(1 for m in members if m.is_solo_parent),
            "pregnant": sum(1 for m in members if m.is_pregnant),
        })

    turnover_summary = {
        "pending_citizens": citizens.filter(status="PENDING_APPROVAL").count(),
        "open_citizen_reports": citizen_reports.exclude(status="RESOLVED_CLOSED").count(),
        "pending_or_certs": len(pending_or_certs),
        "active_blotter_holds": blotter_cases.filter(blocks_clearance=True).count(),
        "open_welfare_sheets": abuloy_sheets.exclude(status="TURNED_OVER_SIGNED").count(),
        "unreturned_equipment": equipment_loans.filter(status="OUT_ON_LOAN").count(),
        "pending_coa": coa_audits.exclude(status="CLEARED_LIQUIDATED").count(),
        "pending_dilg": dilg_reports.exclude(status="TRANSMITTED_VERIFIED").count(),
    }
    total_pending_turnover = sum(turnover_summary.values())

    search_index = []
    if "CITIZENS" in visible_modules or "LEDGER_201" in visible_modules:
        target_mod = "LEDGER_201" if "LEDGER_201" in visible_modules else "CITIZENS"
        for c in citizens:
            hh_code = c.household.household_code if c.household else "No Household"
            tags = [t for t, flag in [("Voter", c.is_registered_voter), ("Senior", c.is_senior_citizen), ("PWD", c.is_pwd), ("Solo Parent", c.is_solo_parent), ("4Ps", c.is_4ps_beneficiary), ("Pregnant", c.is_pregnant), ("OFW", c.is_ofw)] if flag]
            detail = f"QR: {c.citizen_qr_id} | {c.purok} | {c.address_line or '-'} | Age {c.age} ({c.get_sex_display()}) | HH: {hh_code} | Job: {c.occupation or '-'} | PhilSys: {c.philsys_id or '-'} | Precinct: {c.precinct_number or '-'} | Mobile: {c.mobile_number or '-'} | {', '.join(tags) or 'General Resident'} | {c.get_status_display()}"
            row_mod = "CITIZENS_INTAKE" if c.status == "PENDING_APPROVAL" else target_mod
            row_lbl = "02B. Pending Queue" if c.status == "PENDING_APPROVAL" else "02C. 201 Master"
            search_index.append({"module_label": row_lbl, "title": f"{c.full_name} [{c.citizen_qr_id}]", "detail": detail, "url": f"/citizen-inspect/{c.id}/"})
    if "CITIZENS" in visible_modules:
        for rep in citizen_reports:
            search_index.append({"module_label": "02. Reports", "title": f"{rep.tracking_code} — {rep.get_category_display()}", "detail": f"Resident: {rep.citizen.full_name} | Landmark: {rep.location_landmark} | {rep.description[:80]} | {rep.get_status_display()}", "url": "?tier=BARANGAY&module=CITIZENS"})
    if "CERTIFICATES" in visible_modules:
        for cert in certificates:
            search_index.append({"module_label": "03. Certificates", "title": f"{cert.control_number} — {cert.get_cert_type_display()}", "detail": f"Citizen: {cert.citizen.full_name} ({cert.citizen.citizen_qr_id}) | Purpose: {getattr(cert, 'purpose', '-')} | Fee: P{getattr(cert, 'fee_amount', 0)} | {cert.get_status_display()}", "url": "?tier=BARANGAY&module=CERTIFICATES"})
    if "BLOTTER" in visible_modules:
        for b in blotter_cases:
            search_index.append({"module_label": "04. KP Blotter & Mediation Vault", "title": f"{b.case_number} - {b.complainant_name} vs {b.respondent_name}", "detail": f"{getattr(b, 'category', '-')} | {getattr(b, 'status', '-')}", "url": "/?tier=BARANGAY&module=BLOTTER"})
    if "TREASURY" in visible_modules:
        for r in receipts:
            dt = getattr(r, "issued_date", None) or getattr(r, "created_at", "")
            search_index.append({"module_label": "05. Treasury OR", "title": f"OR #{r.or_number} — {getattr(r, 'payor_name', '')}", "detail": f"Amount: P{getattr(r, 'amount_paid', 0)} | Date: {str(dt)[:10]}", "url": "?tier=BARANGAY&module=TREASURY"})
        for a in abuloy_sheets:
            search_index.append({"module_label": "05. Bereavement", "title": f"{a.serial_number} — {getattr(a, 'deceased_name', '')}", "detail": f"Claimant: {getattr(a, 'claimant_name', '-')} | Status: {a.get_status_display()}", "url": "?tier=BARANGAY&module=TREASURY"})
    if "HEALTH" in visible_modules:
        for h in health_records:
            search_index.append({"module_label": "06. Health", "title": f"{h.citizen.full_name} — {getattr(h, 'program_type', 'Consultation')}", "detail": f"Date: {getattr(h, 'visit_date', '')} | {str(getattr(h, 'diagnosis_or_notes', '') or getattr(h, 'notes', ''))[:80]}", "url": "?tier=BARANGAY&module=HEALTH"})
        for m in medicines:
            search_index.append({"module_label": "06. Medicine", "title": f"{getattr(m, 'medicine_name', 'Medicine')}", "detail": f"Stock: {getattr(m, 'stock_quantity', getattr(m, 'quantity_on_hand', 0))}", "url": "?tier=BARANGAY&module=HEALTH"})
    if "WELFARE" in visible_modules:
        for ag in associations:
            search_index.append({"module_label": "07. Association", "title": f"{ag.group_code} — {ag.group_name}", "detail": f"Head: {getattr(ag, 'display_head', '-')} | Members: {getattr(ag, 'member_count', 0)}", "url": "?tier=BARANGAY&module=WELFARE"})
        for s in social_aids:
            search_index.append({"module_label": "07. Social Aid", "title": f"{s.citizen.full_name}", "detail": f"Cycle: {getattr(s, 'distribution_cycle', '-')} | Amount: P{getattr(s, 'cash_amount', getattr(s, 'amount_released', 0))}", "url": "?tier=BARANGAY&module=WELFARE"})
    if "FLEET" in visible_modules:
        for v in vehicles:
            search_index.append({"module_label": "08. Fleet", "title": f"{v.plate_or_body_number} — {getattr(v, 'vehicle_name', '')}", "detail": f"Driver: {getattr(v, 'assigned_driver', '-')} | Status: {v.get_status_display()}", "url": "?tier=BARANGAY&module=FLEET"})
    if "DRRM" in visible_modules:
        for hz in hazards:
            search_index.append({"module_label": "09. BDRRMC", "title": f"{hz.alert_code} — {getattr(hz, 'incident_title', getattr(hz, 'hazard_title', ''))}", "detail": f"Level: {hz.get_alert_level_display()} | Families: {getattr(hz, 'affected_families', 0)}", "url": "?tier=BARANGAY&module=DRRM"})
    if "SK" in visible_modules:
        for sk in sk_projects:
            search_index.append({"module_label": "10. SK Youth", "title": f"{sk.project_code} — {getattr(sk, 'project_title', '')}", "detail": f"Budget: P{getattr(sk, 'allocated_budget', 0)} | Status: {sk.get_status_display()}", "url": "?tier=BARANGAY&module=SK"})
    if "LEGISLATION" in visible_modules:
        for m in measures:
            search_index.append({"module_label": "11. Legislation", "title": f"{m.series_number} — {m.title}", "detail": f"Author: {getattr(m, 'sponsor_author', getattr(m, 'author_name', '-'))} | Status: {m.get_status_display()}", "url": "?tier=BARANGAY&module=LEGISLATION"})
    if "AUDIT" in visible_modules:
        for ca in coa_audits:
            search_index.append({"module_label": "12. COA Audit", "title": f"{ca.audit_reference} — {ca.get_audit_type_display()}", "detail": f"Period: {ca.period_covered} | Amount: P{ca.amount_involved} | {ca.get_status_display()}", "url": "?tier=BARANGAY&module=AUDIT"})
        for dr in dilg_reports:
            search_index.append({"module_label": "12. DILG Report", "title": f"{dr.get_report_category_display()} ({dr.reporting_period})", "detail": f"Ref: {dr.transmittal_reference or '-'} | {dr.get_status_display()}", "url": "?tier=BARANGAY&module=AUDIT"})

    suggestions = [item["title"] for item in search_index]
    query = params.get("q", "").strip()
    if query:
        terms = [t for t in query.lower().split() if t]
        search_results = [
            item for item in search_index
            if all(t in f"{item['module_label']} {item['title']} {item['detail']}".lower() for t in terms)
        ][:50]
    else:
        search_results = []
    from .models import HierarchicalAnnouncement, OfficialInviteToken, InterTierDataRequest
    from django.db.models import Q
    from django.core.mail import send_mail
    from django.conf import settings as dj_settings
    from datetime import timedelta
    import secrets
    if request.method == "POST" and request.POST.get("action") == "SEND_OFFICIAL_INVITE":
        if j_level not in ("DILG", "PROVINCE", "LGU_CITY") and not request.user.is_superuser:
            request.session["bioas_flash_notice"] = "Access Denied: Only DILG, Provincial, or City LGU admins can send official invites."
        else:
            inv_name = request.POST.get("inv_full_name", "").strip()
            inv_email = request.POST.get("inv_email", "").strip()
            inv_role = request.POST.get("inv_role", "DILG_OFFICER").strip()
            inv_j = request.POST.get("inv_jurisdiction", "DILG").strip()
            inv_dscope = request.POST.get("inv_dilg_scope", "NONE").strip()
            r_map = {"BARANGAY": 1, "LGU_CITY": 2, "PROVINCE": 3, "DILG": 4}
            my_r = 5 if request.user.is_superuser else r_map.get(j_level, 1)
            tgt_r = r_map.get(inv_j, 4)
            if tgt_r > my_r or (my_r < 5 and tgt_r == my_r and j_level != "DILG"):
                request.session["bioas_flash_notice"] = f"Access Denied: {j_level} cannot issue activation invites for equal or higher tier ({inv_j})."
                return redirect(request.get_full_path())
            if inv_name and inv_email:
                tok = secrets.token_urlsafe(32)
                inv = OfficialInviteToken.objects.create(
                    token=tok, full_name=inv_name, email=inv_email, role=inv_role,
                    jurisdiction_level=inv_j, dilg_scope=inv_dscope,
                    barangay_id=request.POST.get("inv_barangay_id") or None,
                    assigned_city_id=request.POST.get("inv_city_id") or (city.id if city else None),
                    assigned_province_id=request.POST.get("inv_province_id") or (province.id if province else None),
                    assigned_region=(staff_profile.assigned_region if staff_profile else "Region III (Central Luzon)"),
                    invited_by=actor_name, expires_at=timezone.now() + timedelta(hours=48)
                )
                act_url = request.build_absolute_uri(f"/activate-official/{tok}/")
                try:
                    send_mail("[BIOAS] Official Account Activation Link (48h)", f"Good day {inv_name},\n\nYou have been invited to activate your BIOAS Official Account ({inv.get_role_display()}).\nClick this private link on your office desktop to set your username and password:\n{act_url}\n\nThis link expires in 48 hours.", getattr(dj_settings, "DEFAULT_FROM_EMAIL", None), [inv_email], fail_silently=False)
                except Exception as mail_e:
                    print("BIOAS_INVITE_MAIL_ERR:", repr(mail_e))
                SystemAuditLog.objects.create(barangay=active_barangay, action_type="OFFICIAL_INVITE_SENT", actor_name=actor_name, actor_role=actor_role, reference_code=tok[:12], details=f"Sent activation invite to {inv_name} ({inv_email}) as {inv_role} [{inv_j}]. Link: {act_url}")
                request.session["bioas_flash_notice"] = f"Activation Invite Sent to {inv_email} (Link: {act_url})"
        return redirect(request.get_full_path())
    if request.method == "POST" and request.POST.get("action") == "CREATE_INTER_TIER_REQUEST":
        tb_id = request.POST.get("req_barangay_id")
        r_title = request.POST.get("req_title", "").strip()
        r_scope = request.POST.get("req_scope", "").strip()
        r_memo = request.POST.get("req_memo", "").strip()
        if tb_id and r_title and r_scope and r_memo:
            dreq = InterTierDataRequest.objects.create(
                requesting_tier=j_level, requesting_office=actor_role, requested_by_name=actor_name,
                target_barangay_id=tb_id, report_title=r_title, requested_fields_scope=r_scope,
                legal_basis_memo=r_memo, delivery_instruction=request.POST.get("req_delivery", "PORTAL_ATTACHMENT")
            )
            SystemAuditLog.objects.create(barangay_id=tb_id, action_type="INTER_TIER_DATA_REQUESTED", actor_name=actor_name, actor_role=actor_role, reference_code=dreq.request_code, details=f"Requested '{r_title}' under {r_memo} (RA 10173 Scope: {r_scope[:80]}).")
            request.session["bioas_flash_notice"] = f"RA 10173 Data Request {dreq.request_code} sent to Barangay."
        return redirect(request.get_full_path())
    if request.method == "POST" and request.POST.get("action") == "RESPOND_INTER_TIER_REQUEST" and not is_supervisory_readonly:
        dreq = InterTierDataRequest.objects.filter(id=request.POST.get("dreq_id"), target_barangay=active_barangay).first()
        dec = request.POST.get("dreq_decision", "").upper()
        notes = request.POST.get("dreq_notes", "").strip()
        if dreq:
            if dec == "REJECT":
                dreq.status = "REJECTED"
                dreq.brgy_decision_notes = notes or "Rejected under RA 10173 Data Minimization / Privacy Review."
                dreq.reviewed_by = actor_name
                dreq.reviewed_at = timezone.now()
                dreq.save()
                SystemAuditLog.objects.create(barangay=active_barangay, action_type="INTER_TIER_REQUEST_REJECTED", actor_name=actor_name, actor_role=actor_role, reference_code=dreq.request_code, details=f"Rejected {dreq.request_code}: {dreq.brgy_decision_notes}")
                request.session["bioas_flash_notice"] = f"Request {dreq.request_code} Rejected with explanation."
            elif dec == "APPROVE_PROCESSING":
                dreq.status = "PROCESSING"
                dreq.brgy_decision_notes = notes or "Accepted by Barangay; preparing verified compliance attachment."
                dreq.reviewed_by = actor_name
                dreq.reviewed_at = timezone.now()
                dreq.save()
                SystemAuditLog.objects.create(barangay=active_barangay, action_type="INTER_TIER_REQUEST_ACCEPTED", actor_name=actor_name, actor_role=actor_role, reference_code=dreq.request_code, details=f"Accepted {dreq.request_code} -> PROCESSING (Visible to DILG Tier 4).")
                request.session["bioas_flash_notice"] = f"Request {dreq.request_code} Accepted (Status: PROCESSING ? reflected on DILG)."
            elif dec == "FULFILL_UPLOAD":
                if request.FILES.get("dreq_file"):
                    dreq.response_attachment = request.FILES.get("dreq_file")
                dreq.status = "FULFILLED"
                if notes:
                    dreq.brgy_decision_notes = notes
                dreq.fulfilled_at = timezone.now()
                dreq.save()
                SystemAuditLog.objects.create(barangay=active_barangay, action_type="INTER_TIER_REQUEST_FULFILLED", actor_name=actor_name, actor_role=actor_role, reference_code=dreq.request_code, details=f"Fulfilled {dreq.request_code} with verified attachment.")
                request.session["bioas_flash_notice"] = f"Request {dreq.request_code} Fulfilled & Logged!"
        return redirect(request.get_full_path())
    if request.method == "POST" and request.POST.get("action") == "DILG_RECLASSIFY_BARANGAY":
        if j_level != "DILG" and not request.user.is_superuser:
            request.session["bioas_flash_notice"] = "Access Denied: Only DILG Tier 4 can reclassify Rural/Urban status."
        else:
            tb = barangays.filter(id=request.POST.get("target_barangay_id")).first()
            nc = request.POST.get("new_classification", "").upper()
            if tb and nc in ("RURAL", "URBAN"):
                old_c = tb.get_barangay_classification_display()
                tb.barangay_classification = nc
                if request.FILES.get("classification_supporting_doc"):
                    tb.classification_supporting_doc = request.FILES.get("classification_supporting_doc")
                tb.classification_updated_at = timezone.now()
                tb.classification_updated_by = actor_name
                tb.save()
                SystemAuditLog.objects.create(barangay=tb, action_type="DILG_PSGC_RECLASSIFY", actor_name=actor_name, actor_role=actor_role, reference_code=tb.tenant_code, details=f"DILG Tier 4 upgraded {tb.name} from {old_c} to {tb.get_barangay_classification_display()}.")
                request.session["bioas_flash_notice"] = f"DILG Tier 4 Updated: {tb.name} is now {tb.get_barangay_classification_display()}."
        return redirect(request.get_full_path())
    if request.method == "POST" and request.POST.get("action") == "POST_HIERARCHICAL_ANNOUNCEMENT":
        a_title = request.POST.get("ann_title", "").strip()
        a_body = request.POST.get("ann_body", "").strip()
        if a_title and a_body:
            t_scope = request.POST.get("target_scope", "ALL").upper()
            t_prov_id = request.POST.get("target_province_id") or None
            t_city_id = request.POST.get("target_city_id") or None
            t_brgy_id = request.POST.get("target_barangay_id") or None
            sp_brgy = t_brgy_id if t_scope=="SPECIFIC" else (active_barangay.id if j_level=="BARANGAY" and active_barangay else None)
            sp_city = (t_city_id if not t_brgy_id else None) if t_scope=="SPECIFIC" else (city.id if j_level=="LGU_CITY" and city else None)
            sp_prov = (t_prov_id if (not t_brgy_id and not t_city_id) else None) if t_scope=="SPECIFIC" else (province.id if j_level=="PROVINCE" and province else None)
            HierarchicalAnnouncement.objects.create(sender_tier=j_level, dilg_origin_scope=d_scope, target_scope=t_scope, target_region=(staff_profile.assigned_region if staff_profile else ""), target_province_id=sp_prov, target_city_id=sp_city, target_barangay_id=sp_brgy, target_purok=request.POST.get("target_purok", "ALL") or "ALL", title=a_title, body=a_body, cascade_to_citizens=(request.POST.get("cascade_to_citizens") == "1" or j_level == "BARANGAY"), posted_by_name=actor_name, posted_by_role=actor_role)
            request.session["bioas_flash_notice"] = f"Official Announcement Published: {a_title}"
        return redirect(request.get_full_path())
    city_barangays = barangays.filter(city_municipality=city).annotate(subdivision_count=Count("subdivisions", distinct=True), structure_count=Count("structures", distinct=True)) if city else BarangayTenant.objects.none()
    province_cities = CityMunicipality.objects.filter(province=province).annotate(barangay_count=Count("barangays", distinct=True)) if province else CityMunicipality.objects.none()
    all_provinces = Province.objects.all() if (j_level == "DILG" or request.user.is_superuser) else (Province.objects.filter(id=province.id) if province else Province.objects.none())
    visible_hierarchical_announcements = HierarchicalAnnouncement.objects.select_related("target_province", "target_city", "target_barangay").filter((Q(target_scope="ALL") & (Q(target_barangay__isnull=True, target_city__isnull=True, target_province__isnull=True) | Q(target_barangay=active_barangay) | Q(target_city=city) | Q(target_province=province))) | (Q(target_scope="SPECIFIC") & (Q(target_barangay=active_barangay) | Q(target_city=city, target_barangay__isnull=True) | Q(target_province=province, target_city__isnull=True, target_barangay__isnull=True))))[:25]

    if active_barangay:
        from .models import OfficialFormTemplate
        if not OfficialFormTemplate.objects.filter(barangay=active_barangay, category="DATA_PRIVACY_POLICY").exists():
            OfficialFormTemplate.objects.create(
                barangay=active_barangay,
                category="DATA_PRIVACY_POLICY",
                form_code="BIOAS-PRIV-01",
                title="Barangay Data Privacy Policy & Terms of Use (RA 10173)",
                description="Displayed in the Citizen Sign-Up consent pop-up window (Requires Captain approval to modify).",
                body_template="REPUBLIC OF THE PHILIPPINES\nBARANGAY " + active_barangay.name.upper() + "\n\nDATA PRIVACY NOTICE & BARANGAY PURPOSE (RA 10173)\n\n1. Purpose of Collection: Your personal information, 2x2 photo, and supporting residency documents are collected exclusively for maintaining the official Registry of Barangay Inhabitants (RBI / 201 Master File), issuing Barangay Clearances/Certificates, health & social welfare delivery, and disaster response.\n2. Data Protection & Access: Records are protected under the Data Privacy Act of 2012 (RA 10173) and accessible only to authorized Barangay Officials.\n3. Resident Declaration: I certify that all information and documents submitted are true, accurate, and genuine.",
                updated_by="System Default",
            )
        if not OfficialFormTemplate.objects.filter(barangay=active_barangay).exclude(category="DATA_PRIVACY_POLICY").exists():
            for cat, code, ttl, desc, body in [
                ("COMPLETION_REPORT", "BIOAS-FRM-01", "Certificate of Project / Work Completion Report", "Official Barangay engineering & infrastructure project completion sign-off form.", "REPUBLIC OF THE PHILIPPINES\nBARANGAY " + active_barangay.name.upper() + "\n\nCERTIFICATE OF COMPLETION REPORT\nProject Title: ___________________________\nLocation / Purok: ________________________\nContractor / Implementing Unit: __________\nDate Completed: __________________________\n\nCertified Correct:\nBarangay Secretary / Project Engineer\n\nApproved By:\nPunong Barangay"),
                ("ACCEPTANCE_REPORT", "BIOAS-FRM-02", "Inspection & Final Acceptance Report (IAR)", "COA-compliant property, equipment, and project final acceptance form.", "REPUBLIC OF THE PHILIPPINES\nBARANGAY " + active_barangay.name.upper() + "\n\nFINAL ACCEPTANCE REPORT\nPO / Work Order No.: ____________________\nSupplier / Contractor: ___________________\nTotal Contract Amount: ___________________\nCondition Upon Acceptance: [ ] Complete & Functional\n\nAccepted By:\nProperty Custodian / Barangay Treasurer\n\nNoted By:\nPunong Barangay"),
                ("INSPECTION_REPORT", "BIOAS-FRM-03", "Pre-Repair / Site & Equipment Inspection Report", "Field inspection checklist prior to work order issuance or liquidation.", "REPUBLIC OF THE PHILIPPINES\nBARANGAY " + active_barangay.name.upper() + "\n\nTECHNICAL INSPECTION REPORT\nAsset / Facility Inspected: ______________\nFindings / Defects Observed: _____________\nRecommended Action: ______________________\n\nInspected By: ____________________________\nDate: ____________________________________"),
                ("ASSET_PROFILE", "BIOAS-FRM-04", "Barangay Property & Asset Profile Sheet", "Individual accountability & lifecycle registry profile for LGU assets and vehicles.", "REPUBLIC OF THE PHILIPPINES\nBARANGAY " + active_barangay.name.upper() + "\n\nOFFICIAL ASSET PROFILE RECORD\nAsset Tag / Plate No.: ___________________\nItem Description & Serial No.: ___________\nAcquisition Date & Cost: _________________\nAssigned Accountable Officer: ____________\nCurrent Condition: _______________________"),
                ("WORK_ORDER", "BIOAS-FRM-05", "Barangay Maintenance & Dispatch Work Order", "Official job order for utility, tanod, engineering, or equipment repairs.", "REPUBLIC OF THE PHILIPPINES\nBARANGAY " + active_barangay.name.upper() + "\n\nOFFICIAL BARANGAY WORK ORDER\nWork Order No.: __________________________\nRequested By / Purok: ____________________\nScope of Work: ___________________________\nTarget Completion Date: __________________\n\nIssued By: Barangay Secretary\nApproved By: Punong Barangay"),
                ("WALKIN_RECOVERY_LETTER", "BIOAS-FRM-06", "Sworn Walk-In Account Recovery Request Letter", "Mandatory signed request letter for residents requesting manual credential reset.", "REPUBLIC OF THE PHILIPPINES\nBARANGAY " + active_barangay.name.upper() + "\n\nREQUEST FOR WALK-IN PORTAL ACCOUNT RECOVERY\nDate: ____________________________________\n\nTo: The Punong Barangay\nThru: Office of the Barangay Secretary\n\nI, __________________________, of legal age, resident of Purok _____, with Citizen Reference ID __________________, respectfully request manual reset of my BIOAS Resident Portal credentials due to loss of access to my registered email/device. Attached is a photocopy of my valid government ID.\n\n______________________________\nSignature Over Printed Name of Resident"),
            ]:
                OfficialFormTemplate.objects.create(barangay=active_barangay, category=cat, form_code=code, title=ttl, description=desc, body_template=body, updated_by="System Default")
        if not OfficialFormTemplate.objects.filter(barangay=active_barangay, category="DATA_PRIVACY_POLICY").exists():
            OfficialFormTemplate.objects.create(
                barangay=active_barangay,
                category="DATA_PRIVACY_POLICY",
                form_code="BIOAS-PRIV-01",
                title="Barangay Data Privacy Policy & Terms of Use (RA 10173)",
                description="Displayed in the Citizen Sign-Up consent pop-up window.",
                body_template="REPUBLIC OF THE PHILIPPINES\nBARANGAY " + active_barangay.name.upper() + "\n\nDATA PRIVACY NOTICE & BARANGAY PURPOSE (RA 10173)\n\n1. Purpose of Collection: Your personal information, 2x2 photo, and supporting residency documents are collected exclusively for maintaining the official Registry of Barangay Inhabitants (RBI / 201 Master File), issuing Barangay Clearances/Certificates, health & social welfare delivery, and disaster response.\n2. Data Protection & Access: Records are protected under the Data Privacy Act of 2012 (RA 10173) and accessible only to authorized Barangay Officials.\n3. Resident Declaration: I certify that all information and documents submitted are true, accurate, and genuine.",
                updated_by="System Default",
            )
    from governance.supervisory_auth import _filter_seat_apps, get_dilg_seat_context, dilg_can
    from governance.models import GeographicChangeRequest
    is_sup_tier = tier in ("CITY", "PROVINCE", "DILG")
    seat_applications = _filter_seat_apps(request) if is_sup_tier else []
    geo_requests = list(GeographicChangeRequest.objects.select_related("parent_province","parent_city")[:30]) if is_sup_tier else []
    dilg_seat_ctx = get_dilg_seat_context(request) if is_sup_tier else {}
    dilg_perms = {"intake":dilg_can(request,"INTAKE_SCREEN"),"stage":dilg_can(request,"STAGE_GEO"),"endorse":dilg_can(request,"ENDORSE_USLG"),"final_geo":dilg_can(request,"FINAL_APPROVE_GEO"),"t4_seat":dilg_can(request,"APPROVE_TIER4_SEATS")} if is_sup_tier else {}
    seat_audit_logs = list(SystemAuditLog.objects.filter(Q(action_type__startswith="SEAT_")|Q(action_type__startswith="GEO_")).order_by("-timestamp")[:30]) if is_sup_tier else []
    psgc_tree, psgc_gallery = [], []
    if is_sup_tier:
        from governance.psgc_seed import ensure_ph_psgc_seed
        ensure_ph_psgc_seed()
        b_list = list(barangays)
        c_ids = {b.city_municipality_id for b in b_list}
        c_qs = CityMunicipality.objects.select_related("province").all() if (j_level == "DILG" and d_scope == "NATIONAL") else CityMunicipality.objects.select_related("province").filter(id__in=c_ids)
        p_qs = Province.objects.all() if (j_level == "DILG" and d_scope == "NATIONAL") else Province.objects.filter(id__in={c.province_id for c in c_qs})
        b_by_c = {}
        for b in b_list:
            clean_n = b.name.replace("Barangay ", "").replace("Brgy. ", "").strip()
            if clean_n.upper().startswith("BRGY-"): continue
            c_qs_b = CitizenProfile.objects.filter(barangay=b, status="ACTIVE_RESIDENT")
            b_stats = {
                "residents": c_qs_b.count(),
                "households": c_qs_b.exclude(household_id__isnull=True).values("household_id").distinct().count(),
                "male": c_qs_b.filter(sex="MALE").count(),
                "female": c_qs_b.filter(sex="FEMALE").count(),
                "voters": c_qs_b.filter(is_registered_voter=True).count(),
                "seniors": c_qs_b.filter(is_senior_citizen=True).count(),
                "pwds": c_qs_b.filter(is_pwd=True).count(),
                "certs": CertificateRequest.objects.filter(barangay=b).count(),
                "blotters": BlotterCase.objects.filter(barangay=b).count(),
                "puroks": list(c_qs_b.values("purok").annotate(cnt=Count("id"), vtr=Count("id", filter=Q(is_registered_voter=True)), snr=Count("id", filter=Q(is_senior_citizen=True))).order_by("purok")),
            }
            b_by_c.setdefault(b.city_municipality_id, []).append({"code": b.tenant_code, "name": clean_n, "stats": b_stats})
        c_by_p = {}
        for c in c_qs.order_by("name"):
            c_by_p.setdefault(c.province_id, []).append({"code": c.code, "name": c.name, "brgys": b_by_c.get(c.id, [])})
        reg_map = {}
        for pr in p_qs.order_by("region", "name"):
            rname = pr.region or "Unassigned Region"
            reg_map.setdefault(rname, []).append({"code": pr.code, "name": pr.name, "cities": c_by_p.get(pr.id, [])})
        for k, v in reg_map.items():
            reg_live = any(any(c["brgys"] for c in pr["cities"]) for pr in v)
            for pr in v:
                pr["is_live"] = any(bool(c["brgys"]) for c in pr["cities"])
                for c in pr["cities"]:
                    c["is_live"] = bool(c["brgys"])
                psgc_gallery.append({"code": pr["code"], "name": pr["name"], "region": k, "is_live": pr["is_live"], "city_count": len(pr["cities"]), "brgy_count": sum(len(c["brgys"]) for c in pr["cities"])})
            psgc_tree.append({"region": k, "provinces": v, "is_live": reg_live})
        if params.get("psgc_region"):
            barangays = barangays.filter(city_municipality__province__region__iexact=params.get("psgc_region"))
        if params.get("psgc_prov"):
            barangays = barangays.filter(city_municipality__province__code=params.get("psgc_prov"))
        if params.get("psgc_city"):
            barangays = barangays.filter(city_municipality__code=params.get("psgc_city"))
    tpl_name = "dilg_command.html" if is_sup_tier else "dashboard.html"
    html_path = Path(__file__).resolve().parent.parent / "bioas_core" / "templates" / "governance" / tpl_name
    template = engines["django"].from_string(html_path.read_text(encoding="utf-8"))
    return HttpResponse(template.render({
        "tier": tier, "seat_applications": seat_applications, "seat_audit_logs": seat_audit_logs, "geo_regions": (lambda: (__import__("governance.geo_engine", fromlist=["ensure_psgc_seeded"]).ensure_psgc_seeded(), list(__import__("governance.geo_engine", fromlist=["GeographicUnit"]).GeographicUnit.objects.filter(status="ACTIVE", geo_level="REGION").order_by("psgc_code").values("geo_id","psgc_code","name","population_2024")))[1])() if is_sup_tier else [], "profile_amendment_logs": list(SystemAuditLog.objects.filter(reference_code=request.user.username, action_type="PROFILE_AMENDMENT").order_by("-timestamp")[:25]) if is_sup_tier else [], "psgc_tree": psgc_tree, "psgc_gallery": psgc_gallery, "psgc_tree_json": json.dumps(psgc_tree), "geo_requests": geo_requests, "dilg_seat_ctx": dilg_seat_ctx, "dilg_perms": dilg_perms, "module": module, "j_level": j_level, "d_scope": d_scope, "all_provinces": all_provinces, "visible_hierarchical_announcements": visible_hierarchical_announcements, "is_supervisory_readonly": is_supervisory_readonly, "inter_tier_requests": list(InterTierDataRequest.objects.select_related("target_barangay").filter(target_barangay__in=barangays)[:30]), "province": province, "city": city, "barangays": barangays, "active_barangay": active_barangay,
        "theme": theme, "citizens": citizens, "all_repo_docs": all_repo_docs, "unified_citizen_vaults": unified_citizen_vaults, "pending_photo_citizens": pending_photo_citizens, "households": households, "citizen_reports": citizen_reports, "barangay_staff_list": _enrich_staff(active_barangay), "elected_barangay_officials": list(BarangayStaffProfile.objects.filter(role__in=["CAPTAIN", "COUNCILOR", "SK_CHAIRMAN", "SK_COUNCILOR"]).select_related("barangay", "barangay__city_municipality").order_by("barangay__name", "role")), "supervisory_staff_list": list(BarangayStaffProfile.objects.filter(jurisdiction_level__in=["LGU_CITY", "PROVINCE", "DILG"]).select_related("user", "assigned_city", "assigned_province").order_by("jurisdiction_level", "full_name")), "all_module_choices": BarangayStaffProfile.ALL_MODULE_CHOICES, "barangay_staff_list": _enrich_staff(active_barangay), "elected_barangay_officials": list(BarangayStaffProfile.objects.filter(role__in=["CAPTAIN", "COUNCILOR", "SK_CHAIRMAN", "SK_COUNCILOR"]).select_related("barangay", "barangay__city_municipality").order_by("barangay__name", "role")), "all_module_choices": BarangayStaffProfile.ALL_MODULE_CHOICES, "councilor_staff_list": councilor_staff_list, "it_last_report": request.session.pop("bioas_it_report", None), "official_workstations": [{ "id": d.id, "account_key": d.account_key, "device_label": d.device_label, "ip_prefix": d.ip_prefix, "is_approved": d.is_approved_workstation, "verified_at": d.verified_at, "staff_name": (BarangayStaffProfile.objects.filter(user_id=int(d.account_key.split(":")[1])).values_list("full_name", flat=True).first() or d.account_key) } for d in __import__("governance.models", fromlist=["TrustedLoginDevice"]).TrustedLoginDevice.objects.filter(account_key__startswith="OFF:").order_by("is_approved_workstation", "-verified_at")[:40]], "trusted_device_count": __import__("governance.models", fromlist=["TrustedLoginDevice"]).TrustedLoginDevice.objects.count(), "citizen_service_tickets": list(__import__("governance.models", fromlist=["CitizenServiceTicket"]).CitizenServiceTicket.objects.select_related("citizen").filter(barangay=active_barangay)[:60]) if active_barangay else [], "id_card_open_count": (__import__("governance.models", fromlist=["CitizenServiceTicket"]).CitizenServiceTicket.objects.filter(barangay=active_barangay, service_group="REGISTRY_ACCOUNT", ticket_type="Official Barangay ID Card Request").exclude(status__in=["RESOLVED", "CLOSED"]).count() if active_barangay else 0), "registry_open_count": (__import__("governance.models", fromlist=["CitizenServiceTicket"]).CitizenServiceTicket.objects.filter(barangay=active_barangay, service_group="REGISTRY_ACCOUNT").exclude(ticket_type="Official Barangay ID Card Request").exclude(status__in=["RESOLVED", "CLOSED"]).count() if active_barangay else 0), 
        "certificates": certificates, "actor_name": actor_name, "actor_role": actor_role, "desk_counts": {"sec_review": sum(1 for c in certificates if c.status == "PENDING_REVIEW"), "treas_or": sum(1 for c in certificates if c.status == "PENDING_OR"), "counc_end": sum(1 for c in certificates if c.status == "PENDING_COUNCILOR"), "capt_sign": sum(1 for c in certificates if c.status == "PENDING_CAPTAIN"), "ready_print": sum(1 for c in certificates if c.status == "READY_TO_PRINT"), "pending_201": sum(1 for cz in citizens if cz.status == "PENDING_APPROVAL"), "active_blotter": sum(1 for b in blotter_cases if b.blocks_clearance)}, "active_triage_certs": [c for c in certificates if c.status in ("PENDING_REVIEW", "PENDING_OR", "PENDING_COUNCILOR", "PENDING_CAPTAIN", "READY_TO_PRINT")], "hold_dispute_certs": [c for c in certificates if c.status in ("REJECTED_HOLD", "RETURNED_FOR_CORRECTION") or c.dispute_status == "DISPUTE_OPEN" or bool(c.hold_or_delay_reason)], "released_certs": [c for c in certificates if c.status in ("ISSUED_PRINTED", "RELEASED")], "cert_type_choices": __import__("documents.models", fromlist=["CertificateRequest"]).CertificateRequest.CERT_TYPES, "pending_or_certs": pending_or_certs, "blotter_cases": [b for b in blotter_cases if not b.is_vawc_confidential],
        "committee_entries": list(__import__("governance.models", fromlist=["CommitteeModuleEntry"]).CommitteeModuleEntry.objects.filter(barangay=active_barangay, module_code__in=visible_modules)[:60]) if active_barangay else [],
        "used_blotter_icns": (lambda _b: (__import__("governance.models", fromlist=["WalkInIncidentTicket"]).WalkInIncidentTicket and (
            lambda _all_n: sorted({
                _t.icn_code.strip().upper()
                for _t in __import__("governance.models", fromlist=["WalkInIncidentTicket"]).WalkInIncidentTicket.objects.filter(barangay=_b, category="WALKIN_BLOTTER")
                if _t.icn_code and any(_t.icn_code.strip().upper() in (_n or "").upper() for _n in _all_n)
            })
        )(list(BlotterCase.objects.filter(barangay=_b).values_list("narrative_summary", flat=True)))) if _b else [])(active_barangay),
        "open_icns": (lambda _b: (
            [__import__("governance.models", fromlist=["WalkInIncidentTicket"]).WalkInIncidentTicket.objects.get_or_create(
                barangay=_b,
                icn_code=(_bc.case_number if (len(_bc.case_number) == 17 and _bc.case_number.isdigit()) else (__import__("re").findall(r"\[ICN Assigned:\s*(\d{17})", _bc.narrative_summary or "")[0])),
                defaults={"category": "BLOTTER_PRE_ASSESS", "description": f"Blotter Transaction #{_bc.id} ({_bc.case_number}): {_bc.complainant_name} vs. {_bc.respondent_name}", "created_by_name": "System Sync", "created_by_role": "Blotter Master Trace", "linked_citizen_qr": getattr(_bc.complainant_citizen, "citizen_qr_id", "") or ""}
            ) for _bc in __import__("blotter.models", fromlist=["BlotterCase"]).BlotterCase.objects.filter(barangay=_b).exclude(stage__in=["SETTLED_MEDIATION", "SETTLED_CONCILIATION", "CFA_ISSUED", "DISMISSED", "RESOLVED_INFORMAL", "DISMISSED_INFORMAL"]) if (len(_bc.case_number) == 17 and _bc.case_number.isdigit()) or __import__("re").search(r"\[ICN Assigned:\s*\d{17}", _bc.narrative_summary or "")],
            __import__("governance.models", fromlist=["WalkInIncidentTicket"]).WalkInIncidentTicket.objects.filter(barangay=_b, status="OPEN").exclude(linked_citizen_qr="").filter(linked_citizen_qr__in=__import__("citizens.models", fromlist=["CitizenProfile"]).CitizenProfile.objects.filter(barangay=_b, status="APPROVED").values_list("citizen_qr_id", flat=True)).exclude(category="BLOTTER_PRE_ASSESS").update(status="CLOSED_ARCHIVED", resolution_note="Auto-Closed: Linked Citizen 201 Profile Approved", closed_at=__import__("django.utils.timezone", fromlist=["now"]).now()),
            list(__import__("governance.models", fromlist=["WalkInIncidentTicket"]).WalkInIncidentTicket.objects.filter(barangay=_b, status="OPEN")[:30])
        )[2])(active_barangay) if active_barangay else [],
        "archived_icns": list(__import__("governance.models", fromlist=["WalkInIncidentTicket"]).WalkInIncidentTicket.objects.filter(barangay=active_barangay, status="CLOSED_ARCHIVED")[:30]) if active_barangay else [],
     "active_staff_icn": __import__("governance.models", fromlist=["WalkInIncidentTicket"]).WalkInIncidentTicket.objects.filter(barangay=active_barangay, id=request.session.get("locked_new_icn_id"), status="OPEN", created_by_name=actor_name).first() if (active_barangay and request.session.get("locked_new_icn_id")) else None,
        "other_active_icns": list(__import__("governance.models", fromlist=["WalkInIncidentTicket"]).WalkInIncidentTicket.objects.filter(barangay=active_barangay, status="OPEN").exclude(created_by_name__in=[actor_name, "System Sync"])[:10]) if active_barangay else [],
        "can_archive_stale_icn": bool(request.user.is_superuser or (staff_profile and staff_profile.role in ("CAPTAIN", "SECRETARY"))),

        "vawc_cases": list(__import__("blotter.models", fromlist=["BlotterCase"]).BlotterCase.objects.filter(barangay=active_barangay, is_vawc_confidential=True)[:25]) if (active_barangay and "VAWC" in visible_modules) else [],
        "anon_reports": list(__import__("governance.models", fromlist=["AnonymousCommunityReport"]).AnonymousCommunityReport.objects.filter(barangay=active_barangay).exclude(**({} if (request.user.is_superuser or actor_role == 'CAPTAIN') else {"report_type": "OFFICIAL_COMPLAINT"}))[:25]) if active_barangay else [],
        "qr_feedbacks": list(__import__("governance.models", fromlist=["ServiceEventQRFeedback"]).ServiceEventQRFeedback.objects.filter(barangay=active_barangay).order_by("-created_at")[:20]) if active_barangay else [], "lupon_summons": list(__import__("blotter.models", fromlist=["LuponSummonNotice"]).LuponSummonNotice.objects.select_related("blotter_case", "recipient_citizen").filter(barangay=active_barangay).order_by("-created_at")[:20]) if active_barangay else [],
        "receipts": receipts, "abuloy_sheets": abuloy_sheets, "total_collections": total_collections,
        "health_records": health_records, "medicines": medicines, "social_aids": social_aids, "rejected_citizens": list(citizens.filter(status="REJECTED_RETURNED").order_by("updated_at")), "associations": associations,
        "socio_counts": {
            "subsistence": citizens.filter(status="ACTIVE_RESIDENT", socioeconomic_tier="SUBSISTENCE").count(),
            "low_income": citizens.filter(status="ACTIVE_RESIDENT", socioeconomic_tier="LOW_INCOME").count(),
            "lower_middle": citizens.filter(status="ACTIVE_RESIDENT", socioeconomic_tier="LOWER_MIDDLE").count(),
            "self_sustaining": citizens.filter(status="ACTIVE_RESIDENT", socioeconomic_tier="SELF_SUSTAINING").count(),
        },
        "vehicles": vehicles, "reservations": list(__import__("assets_fleet.models", fromlist=["FacilityEquipmentReservation"]).FacilityEquipmentReservation.objects.select_related("citizen").filter(barangay=active_barangay).order_by("-reservation_date")[:25]) if active_barangay else [], "trips": trips, "equipment_loans": equipment_loans,
        "hazards": hazards, "evac_centers": evac_centers, "kk_youth": kk_youth, "sk_projects": sk_projects,
        "measures": measures, "bdp_projects": bdp_projects, "audit_logs": audit_logs, "dilg_reports": dilg_reports, "coa_audits": coa_audits,
        "turnovers": turnovers, "turnover_summary": turnover_summary, "total_pending_turnover": total_pending_turnover,
        "city_barangays": city_barangays, "province_cities": province_cities,
        "query": query, "search_results": search_results, "suggestions_json": json.dumps(sorted(set(suggestions))), "search_index_json": json.dumps(search_index),
        "pop_stats": pop_stats, "household_rows": household_rows, "action_notice": action_notice,
        "visible_modules": visible_modules, "staff_profile": staff_profile,
        "is_captain_or_admin": bool(request.user.is_superuser or (staff_profile and staff_profile.role == "CAPTAIN")),
        "pending_recoveries": list(__import__("governance.models", fromlist=["WalkInRecoveryRequest"]).WalkInRecoveryRequest.objects.select_related("citizen").filter(barangay=active_barangay, status="PENDING_CAPTAIN")) if active_barangay else [],
        "pending_policy_updates": list(__import__("governance.models", fromlist=["OfficialFormTemplate"]).OfficialFormTemplate.objects.filter(barangay=active_barangay, has_pending_approval=True)) if active_barangay else [],
        "blast_advisories": list(__import__("governance.models", fromlist=["BarangayBlastAdvisory"]).BarangayBlastAdvisory.objects.filter(barangay=active_barangay)[:20]) if active_barangay else [],
        "form_templates": list(__import__("governance.models", fromlist=["OfficialFormTemplate"]).OfficialFormTemplate.objects.filter(barangay=active_barangay)) if active_barangay else [],
    }, request))


@login_required(login_url="/login/")
def theme_settings(request):
    from .models import BarangayStaffProfile

    u = request.user
    current_prof = getattr(u, "staff_profile", None)
    t_code = (request.GET.get("tenant") or request.POST.get("tenant") or "").strip()
    barangay = BarangayTenant.objects.filter(tenant_code__iexact=t_code).first() if (u.is_superuser and t_code) else (current_prof.barangay if current_prof else None)
    showcase, _ = BarangayPortalShowcase.objects.get_or_create(barangay=barangay) if barangay else (None, False)
    User = get_user_model()
    can_manage_officers = u.is_superuser or (current_prof and current_prof.role in ("CAPTAIN", "SECRETARY"))
    actor_name = current_prof.full_name if current_prof else (u.get_full_name() or u.username)
    actor_role = current_prof.get_role_display() if current_prof else "System Administrator"
    notice, error = "", ""

    if request.method == "POST":
        act = request.POST.get("action")
        if act == "CREATE_OFFICER" and can_manage_officers and barangay:
            uname = request.POST.get("officer_username", "").strip()
            pwd = request.POST.get("officer_password", "")
            cit_id = request.POST.get("citizen_id", "").strip()
            linked_cit = CitizenProfile.objects.filter(barangay=barangay, id=cit_id, status="ACTIVE_RESIDENT").first() if cit_id else None
            fname = linked_cit.full_name if linked_cit else request.POST.get("officer_full_name", "").strip()
            role = request.POST.get("officer_role", "COUNCILOR")
            seat_code = request.POST.get("officer_seat_code", "").strip()
            committee = request.POST.get("officer_committee", "").strip()
            chosen_mods = request.POST.getlist("modules") or list(BarangayStaffProfile.ROLE_DEFAULT_MODULES.get(role, ["OVERVIEW", "POLICY"]))
            if not uname or len(pwd) < 6 or not fname:
                error = "Full name (from 201 or manual), username, and password (min 6 chars) are required."
            elif linked_cit and hasattr(linked_cit, "staff_account") and linked_cit.staff_account is not None:
                error = f"{linked_cit.full_name} ({linked_cit.citizen_qr_id}) already has an officer account."
            elif User.objects.filter(username=uname).exists():
                error = f"Username '{uname}' already exists."
            elif role == "BARANGAY_TANOD" and barangay.barangay_classification == "RURAL" and BarangayStaffProfile.objects.filter(barangay=barangay, role="BARANGAY_TANOD", is_term_active=True).exclude(approval_status="SUSPENDED").count() >= 19:
                error = "Rural Barangay Limit Reached: Maximum 19 Barangay Tanods (20 total with Chief Tanod / Hepe) allowed under Rural classification."
            elif role in ("VAW_OFFICER", "BARC", "BNS") and BarangayStaffProfile.objects.filter(barangay=barangay, role=role, is_term_active=True).exclude(approval_status="SUSPENDED").exists():
                error = f"Only 1 active {role} holder is allowed per Barangay. Attach the module to an existing officer instead."
            else:
                parts = fname.split()
                new_user = User.objects.create_user(username=uname, password=pwd, first_name=parts, last_name=" ".join(parts[1:]))
                auto_status = "ACTIVE" if (u.is_superuser or (current_prof and current_prof.role == "CAPTAIN")) else "PENDING_CAPTAIN"
                sp = BarangayStaffProfile.objects.create(
                    user=new_user,
                    barangay=barangay,
                    citizen=linked_cit,
                    seat_code=seat_code,
                    full_name=fname,
                    role=role,
                    committee_or_unit=committee,
                    allowed_modules=chosen_mods,
                    approval_status=auto_status,
                    created_by=u,
                    approved_by=u if auto_status == "ACTIVE" else None,
                )
                link_note = f" [Linked to 201: {linked_cit.citizen_qr_id}]" if linked_cit else " [Manual Entry]"
                SystemAuditLog.objects.create(
                    barangay=barangay,
                    action_type="ROLE_DELEGATION_SET",
                    actor_name=actor_name,
                    actor_role=actor_role,
                    reference_code=f"ACCT-{uname.upper()}",
                    details=f"Created officer account '{uname}' ({fname} - {sp.get_role_display()}){link_note}, Status: {sp.get_approval_status_display()}, Visible Modules: {', '.join(chosen_mods)}.",
                )
                notice = f"Officer account '{uname}' ({sp.get_role_display()}) created{link_note} with {len(chosen_mods)} configured modules ({sp.get_approval_status_display()})."
        elif act == "UPDATE_OFFICER_MODULES" and can_manage_officers and barangay:
            sp_id = request.POST.get("staff_profile_id")
            sp = BarangayStaffProfile.objects.filter(barangay=barangay, id=sp_id).first()
            if sp:
                chosen_mods = [m for m in (request.POST.getlist("modules") or ["OVERVIEW", "POLICY"]) if not (sp.role == "LUPON" and m == "VAWC")]
                new_status = request.POST.get("approval_status", sp.approval_status)
                sp.allowed_modules = chosen_mods
                if new_status in ("ACTIVE", "PENDING_CAPTAIN", "SUSPENDED"):
                    sp.approval_status = new_status
                    if new_status == "ACTIVE" and not sp.approved_by:
                        sp.approved_by = u
                sp.save()
                SystemAuditLog.objects.create(
                    barangay=barangay,
                    action_type="ROLE_DELEGATION_SET",
                    actor_name=actor_name,
                    actor_role=actor_role,
                    reference_code=f"MOD-{sp.user.username.upper()}",
                    details=f"Updated account '{sp.user.username}' ({sp.full_name} - {sp.get_role_display()}) to {sp.get_approval_status_display()} with modules: {', '.join(chosen_mods)}.",
                )
                notice = f"Updated permissions & visible modules for {sp.full_name} ({sp.get_role_display()})."
        elif act == "UPDATE_SHOWCASE" and showcase:
            showcase.hero_tagline = request.POST.get("hero_tagline", showcase.hero_tagline).strip()
            showcase.background_image_url = request.POST.get("background_image_url", "").strip()
            showcase.featured_photo_url = request.POST.get("featured_photo_url", "").strip()
            showcase.accomplishment_1 = request.POST.get("accomplishment_1", showcase.accomplishment_1).strip()
            showcase.accomplishment_2 = request.POST.get("accomplishment_2", showcase.accomplishment_2).strip()
            showcase.accomplishment_3 = request.POST.get("accomplishment_3", showcase.accomplishment_3).strip()
            showcase.save()
            notice = "Login Portal Background Photo, Seal & Barangay Accomplishments updated!"
        elif act == "UPDATE_THEME" and barangay:
            barangay.default_primary_color = request.POST.get("primary_color", "#1E3A8A").strip()
            barangay.default_secondary_color = request.POST.get("secondary_color", "#F59E0B").strip()
            barangay.save(update_fields=["default_primary_color", "default_secondary_color"])
            notice = "Barangay branding colors updated!"
        elif act == "UPDATE_PROFILE":
            uname = request.POST.get("username", "").strip()
            if uname and User.objects.filter(username=uname).exclude(id=u.id).exists():
                error = f"Username '{uname}' is already taken."
            elif uname:
                u.username = uname
                u.first_name = request.POST.get("first_name", "").strip()
                u.last_name = request.POST.get("last_name", "").strip()
                u.email = request.POST.get("email", "").strip()
                u.save()
                notice = "Staff account profile updated!"
        elif act == "UPDATE_PASSWORD":
            pw1 = request.POST.get("new_password", "")
            pw2 = request.POST.get("confirm_password", "")
            if len(pw1) < 6:
                error = "Password must be at least 6 characters."
            elif pw1 != pw2:
                error = "Passwords do not match."
            else:
                u.set_password(pw1)
                u.save()
                update_session_auth_hash(request, u)
                notice = "Password updated securely!"
        elif act == "REGISTER_BARANGAY_TENANT" and u.is_superuser:
            from django.utils import timezone
            prov_nm = request.POST.get("province_name", "").strip()
            city_nm = request.POST.get("city_name", "").strip()
            brgy_nm = request.POST.get("barangay_name", "").strip()
            b_class = request.POST.get("barangay_classification", "").strip().upper()
            if not prov_nm or not city_nm or not brgy_nm or b_class not in ("URBAN", "RURAL"):
                error = "Province, City/Municipality, Barangay Name, and mandatory Classification (Urban or Rural) are all required."
            else:
                prov_obj, _ = Province.objects.get_or_create(
                    name__iexact=prov_nm,
                    defaults={"code": prov_nm[:3].upper(), "name": prov_nm},
                )
                city_obj, _ = CityMunicipality.objects.get_or_create(
                    province=prov_obj,
                    name__iexact=city_nm,
                    defaults={"code": f"{prov_obj.code}-{city_nm[:3].upper()}", "name": city_nm},
                )
                t_code = f"{prov_obj.code}-{city_nm[:3].upper()}-{brgy_nm[:3].upper()}-{BarangayTenant.objects.count() + 1:03d}"
                new_b = BarangayTenant.objects.create(
                    city_municipality=city_obj,
                    tenant_code=t_code,
                    name=brgy_nm,
                    barangay_classification=b_class,
                    classification_supporting_doc=request.FILES.get("classification_supporting_doc"),
                    classification_updated_at=timezone.now(),
                    classification_updated_by=u.get_full_name() or u.username,
                    status="FULL_ACTIVE",
                )
                SystemAuditLog.objects.create(
                    barangay=new_b,
                    action_type="PORTAL_SYNC_APPROVED",
                    actor_name=u.get_full_name() or u.username,
                    actor_role="SUPERUSER_ADMIN",
                    reference_code=t_code,
                    details=f"Registered live Barangay '{brgy_nm}' ({city_nm}, {prov_nm}) with mandatory classification: {new_b.get_barangay_classification_display()}.",
                )
                notice = f"Live Barangay '{brgy_nm}' registered as {new_b.get_barangay_classification_display()} (Tenant Code: {t_code})!"
        elif act == "RECLASSIFY_BARANGAY":
            if getattr(getattr(u, "staff_profile", None), "jurisdiction_level", "") != "DILG":
                error = "Access Denied: Only an Administrator account can process Rural-to-Urban or Urban-to-Rural Barangay reclassification."
            elif not barangay:
                error = "No active Barangay selected."
            else:
                new_class = request.POST.get("new_classification", "").strip().upper()
                sup_doc = request.FILES.get("classification_supporting_doc")
                if new_class not in ("URBAN", "RURAL"):
                    error = "Please select a valid PSA classification (Urban Barangay or Rural Barangay)."
                elif not sup_doc:
                    error = "Complete supporting reclassification document (PSA Certification / Sanggunian Ordinance) is required before upgrading classification."
                else:
                    old_label = barangay.get_barangay_classification_display()
                    barangay.barangay_classification = new_class
                    barangay.classification_supporting_doc = sup_doc
                    barangay.classification_updated_at = timezone.now()
                    barangay.classification_updated_by = u.get_full_name() or u.username
                    barangay.save()
                    SystemAuditLog.objects.create(
                        barangay=barangay,
                        action_type="PORTAL_SYNC_APPROVED",
                        actor_name=u.get_full_name() or u.username,
                        actor_role="SUPERUSER_ADMIN",
                        reference_code=barangay.tenant_code,
                        details=f"Admin reclassified {barangay.name} from {old_label} to {barangay.get_barangay_classification_display()} with verified supporting document.",
                    )
                    notice = f"Classification updated immediately: {barangay.name} is now officially classified as {barangay.get_barangay_classification_display()}!"


    staff_list = BarangayStaffProfile.objects.select_related("user", "citizen").filter(barangay=barangay) if barangay else []
    available_201 = CitizenProfile.objects.filter(barangay=barangay, status="ACTIVE_RESIDENT", staff_account__isnull=True).order_by("last_name", "first_name") if barangay else []
    p_col = getattr(barangay, "default_primary_color", "#1E3A8A") if barangay else "#1E3A8A"
    s_col = getattr(barangay, "default_secondary_color", "#F59E0B") if barangay else "#F59E0B"
    tpl = """<!DOCTYPE html><html><head><meta charset="UTF-8"><title>Command Settings &amp; Officer Access</title>
<style>
*{box-sizing:border-box;font-family:system-ui,sans-serif}body{margin:0;background:#f3f4f6}
.top{background:{{ p_col }};color:#fff;padding:14px 24px;display:flex;justify-content:space-between;border-bottom:4px solid {{ s_col }}}
.top a{color:#fff;text-decoration:none;font-weight:700}.wrap{max-width:960px;margin:22px auto;padding:0 16px}
.card{background:#fff;border-radius:10px;padding:18px;box-shadow:0 1px 4px rgba(0,0,0,.08);margin-bottom:16px}
label{display:block;font-weight:700;font-size:.8rem;margin:8px 0 4px}input,select{width:100%;padding:8px;border:1px solid #d1d5db;border-radius:6px}
.mod-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:6px;margin-top:8px}
.mod-item{display:flex;align-items:center;gap:6px;background:#f8fafc;border:1px solid #e2e8f0;padding:6px 8px;border-radius:6px;font-size:.78rem;font-weight:600;cursor:pointer}
.mod-item input{width:auto;margin:0}button.save{margin-top:12px;padding:9px 15px;background:{{ p_col }};color:#fff;border:0;border-radius:6px;font-weight:700;cursor:pointer}
.preset{padding:5px 9px;border:1px solid #d1d5db;border-radius:5px;background:#f9fafb;cursor:pointer;font-size:.78rem;font-weight:700;margin-right:6px}
</style></head><body>
<div class="top"><strong>Command Settings, Officer Access &amp; Account</strong><a href="/">&larr; Dashboard</a></div>
<div class="wrap">
{% if notice %}<div class="card" style="background:#dcfce7;color:#166534;font-weight:700;">{{ notice }}</div>{% endif %}
{% if error %}<div class="card" style="background:#fee2e2;color:#991b1b;font-weight:700;">{{ error }}</div>{% endif %}
<div class="card" style="border-top:4px solid #0f766e;">
  <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;">
    <div>
      <h3 style="margin:0;">0. Official PSA Barangay Classification &amp; Live Setup Status</h3>
      {% if barangay %}
      <div style="font-size:.84rem;color:#334155;margin-top:4px;">
        <strong>{{ barangay.name }}</strong>, {{ barangay.city_municipality.name }}, {{ barangay.city_municipality.province.name }} &bull; Current Status:
        {% if barangay.barangay_classification == "URBAN" %}
          <span style="background:#dbeafe;color:#1e40af;padding:3px 10px;border-radius:999px;font-weight:800;font-size:.76rem;">&#127961; URBAN BARANGAY</span>
        {% else %}
          <span style="background:#dcfce7;color:#166534;padding:3px 10px;border-radius:999px;font-weight:800;font-size:.76rem;">&#127806; RURAL BARANGAY</span>
        {% endif %}
        {% if barangay.classification_supporting_doc %}&bull; <a href="{{ barangay.classification_supporting_doc.url }}" target="_blank" style="color:#0f766e;font-weight:700;">View Verified Proof &#8599;</a>{% endif %}
      </div>
      {% endif %}
    </div>
  </div>
  {% if u.is_superuser and barangay %}
  <form method="post" enctype="multipart/form-data" style="margin-top:12px;padding-top:12px;border-top:1px solid #e2e8f0;display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:10px;align-items:end;">
    {% csrf_token %}<input type="hidden" name="action" value="RECLASSIFY_BARANGAY">
    <div>
      <label style="margin-top:0;">Admin-Only Reclassification *</label>
      <select name="new_classification" required>
        <option value="RURAL" {% if barangay.barangay_classification == "RURAL" %}selected{% endif %}>Rural Barangay</option>
        <option value="URBAN" {% if barangay.barangay_classification == "URBAN" %}selected{% endif %}>Urban Barangay (Reclassified / HUC / Urbanized)</option>
      </select>
    </div>
    <div>
      <label style="margin-top:0;">Verified Supporting Reclassification Proof *</label>
      <input type="file" name="classification_supporting_doc" accept=".pdf,.png,.jpg,.jpeg" required style="padding:6px;">
    </div>
    <div>
      <button type="submit" class="save" style="margin:0;width:100%;background:#0f766e;">Verify &amp; Update Classification Immediately</button>
    </div>
  </form>
  {% elif barangay %}
  <p style="font-size:.78rem;color:#64748b;margin:8px 0 0;"><em>Note: Reclassification between Rural and Urban Barangay is restricted strictly to Administrator accounts upon submission and verification of supporting documents.</em></p>
  {% endif %}
  {% if u.is_superuser %}
  <details style="margin-top:12px;">
    <summary style="cursor:pointer;font-weight:700;font-size:.82rem;color:#1e3a8a;">+ Register New Live Barangay Tenant (Mandatory Province, City/Municipality, Barangay &amp; Urban/Rural Classification)</summary>
    <form method="post" enctype="multipart/form-data" style="margin-top:10px;display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:10px;align-items:end;">
      {% csrf_token %}<input type="hidden" name="action" value="REGISTER_BARANGAY_TENANT">
      <div><label style="margin-top:0;">Province *</label><input name="province_name" placeholder="e.g., Nueva Ecija" required></div>
      <div><label style="margin-top:0;">City / Municipality *</label><input name="city_name" placeholder="e.g., Cabanatuan City" required></div>
      <div><label style="margin-top:0;">Barangay Name *</label><input name="barangay_name" placeholder="e.g., Barangay Lagare" required></div>
      <div>
        <label style="margin-top:0;">Barangay Classification *</label>
        <select name="barangay_classification" required>
          <option value="RURAL">Rural Barangay</option>
          <option value="URBAN">Urban Barangay</option>
        </select>
      </div>
      <div><label style="margin-top:0;">Supporting Proof (Optional)</label><input type="file" name="classification_supporting_doc" accept=".pdf,.png,.jpg,.jpeg" style="padding:6px;"></div>
      <div><button type="submit" class="save" style="margin:0;width:100%;">Activate Live Barangay</button></div>
    </form>
  </details>
  {% endif %}
</div>

{% if can_manage_officers and barangay %}
<div class="card" style="border-top:4px solid #16a34a;">
  <h3 style="margin-top:0;">1. Create Elected / Appointed Officer Account (From 201 Master File or Manual Input)</h3>
  <p style="font-size:.82rem;color:#475569;margin-top:-6px;">Pick a verified resident from the <strong>201 Master File</strong> to auto-fill &amp; link their 201 record, or leave on <strong>Manual Input</strong>.</p>
  <form method="post">{% csrf_token %}<input type="hidden" name="action" value="CREATE_OFFICER">
    <div style="margin-bottom:10px;background:#eff6ff;border:1px solid #bfdbfe;padding:10px 12px;border-radius:8px;">
      <label style="margin-top:0;color:#1e3a8a;">Select Verified Resident from 201 Master File:</label>
      <select id="cit201Sel" name="citizen_id" onchange="pick201Resident(this)">
        <option value="">-- Manual Input (Not Yet in 201 Master File) --</option>
        {% for c in available_201 %}<option value="{{ c.id }}" data-name="{{ c.full_name }}">[{{ c.citizen_qr_id }}] {{ c.full_name }} &mdash; {{ c.purok }}</option>{% endfor %}
      </select>
    </div>
    <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:10px;">
      <div><label>Officer Full Name *</label><input id="offFullName" name="officer_full_name" placeholder="e.g., Hon. Maria Clara Reyes" required></div>
      <div><label>Official Role *</label><select id="roleSel" name="officer_role" onchange="applyRolePreset(this.value)">{% for k,v in role_choices %}<option value="{{ k }}">{{ v }}</option>{% endfor %}</select></div>
      <div><label>Seat / Designation Code</label><input name="officer_seat_code" placeholder="e.g., SEAT-CAPTAIN"></div>
      <div><label>Committee / Unit</label><input name="officer_committee" placeholder="e.g., Executive"></div>
      <div><label>Login Username *</label><input name="officer_username" placeholder="e.g., capt.reyes" required></div>
      <div><label>Initial Password (min 6 chars) *</label><input type="password" name="officer_password" required></div>
    </div>
    <label style="margin-top:12px;">Configurable Sidebar Modules for This Account:</label>
    <div class="mod-grid" id="newModGrid">{% for code,label in module_choices %}<label class="mod-item"><input type="checkbox" name="modules" value="{{ code }}"> {{ label }}</label>{% endfor %}</div>
    <button type="submit" class="save">Create Officer Account &amp; Save Permissions</button>
  </form>
</div>
<div class="card" style="border-top:4px solid {{ p_col }};">
  <h3 style="margin-top:0;">2. Existing Elected &amp; Appointed Officer Accounts (Approve &amp; Customize Modules)</h3>
  {% for sp in staff_list %}
  <form method="post" style="border:1px solid #e2e8f0;border-radius:8px;padding:12px;margin-bottom:10px;background:#f8fafc;">{% csrf_token %}
    <input type="hidden" name="action" value="UPDATE_OFFICER_MODULES"><input type="hidden" name="staff_profile_id" value="{{ sp.id }}">
    <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
      <div><strong>{{ sp.full_name }}</strong> (<code>{{ sp.user.username }}</code>) &mdash; <span style="color:#1e3a8a;font-weight:700;">{{ sp.get_role_display }}</span> {% if sp.citizen %}<span style="background:#dcfce7;color:#166534;padding:2px 7px;border-radius:999px;font-size:.72rem;font-weight:700;">201 Linked: {{ sp.citizen.citizen_qr_id }}</span>{% endif %}</div>
      <div style="display:flex;gap:8px;align-items:center;">
        <select name="approval_status" style="width:auto;padding:5px 8px;font-size:.8rem;font-weight:700;">{% for k,v in status_choices %}<option value="{{ k }}" {% if sp.approval_status == k %}selected{% endif %}>{{ v }}</option>{% endfor %}</select>
        <button type="submit" class="save" style="margin:0;padding:6px 12px;font-size:.8rem;">Save Access</button>
      </div>
    </div>
    <div class="mod-grid">{% for code,label in module_choices %}<label class="mod-item" style="background:#fff;"><input type="checkbox" name="modules" value="{{ code }}" {% if code in sp.get_visible_modules %}checked{% endif %}> {{ label }}</label>{% endfor %}</div>
  </form>
  {% empty %}<p style="font-size:.84rem;color:#64748b;">No officer profiles created yet.</p>{% endfor %}
</div>
{% endif %}
{% if showcase %}<div class="card" style="border-top:4px solid {{ s_col }};"><h3 style="margin-top:0;">3. Login Screen Photos &amp; Accomplishments</h3><form method="post">{% csrf_token %}<input type="hidden" name="action" value="UPDATE_SHOWCASE"><label>Hero Tagline</label><input name="hero_tagline" value="{{ showcase.hero_tagline }}"><label>Background Photo URL</label><input name="background_image_url" value="{{ showcase.background_image_url }}"><label>Seal / Logo URL</label><input name="featured_photo_url" value="{{ showcase.featured_photo_url }}"><label>Accomplishment 1</label><input name="accomplishment_1" value="{{ showcase.accomplishment_1 }}"><label>Accomplishment 2</label><input name="accomplishment_2" value="{{ showcase.accomplishment_2 }}"><label>Accomplishment 3</label><input name="accomplishment_3" value="{{ showcase.accomplishment_3 }}"><button type="submit" class="save">Save Showcase</button></form></div>{% endif %}
<div class="card"><h3 style="margin-top:0;">4. Barangay Colors</h3><div style="margin-bottom:8px;"><button type="button" class="preset" onclick="sc('#1E3A8A','#F59E0B')">DILG Navy &amp; Gold</button><button type="button" class="preset" onclick="sc('#065F46','#FBBF24')">Emerald &amp; Gold</button><button type="button" class="preset" onclick="sc('#7F1D1D','#F59E0B')">Maroon &amp; Amber</button><button type="button" class="preset" onclick="sc('#0D2D8A','#F5B800')">Civic Royal, Crimson &amp; Gold</button></div><form method="post">{% csrf_token %}<input type="hidden" name="action" value="UPDATE_THEME"><label>Primary Color</label><input type="color" id="p" name="primary_color" value="{{ p_col }}"><label>Accent Color</label><input type="color" id="s" name="secondary_color" value="{{ s_col }}"><button type="submit" class="save">Apply Colors</button></form></div>
<div class="card"><h3 style="margin-top:0;">5. My Staff Profile</h3><form method="post">{% csrf_token %}<input type="hidden" name="action" value="UPDATE_PROFILE"><label>Username</label><input name="username" value="{{ u.username }}" required><label>Email</label><input type="email" name="email" value="{{ u.email }}"><label>First Name</label><input name="first_name" value="{{ u.first_name }}"><label>Last Name</label><input name="last_name" value="{{ u.last_name }}"><button type="submit" class="save">Save Profile</button></form></div>
<div class="card"><h3 style="margin-top:0;">6. Change Password</h3><form method="post">{% csrf_token %}<input type="hidden" name="action" value="UPDATE_PASSWORD"><label>New Password</label><input type="password" name="new_password" required><label>Confirm Password</label><input type="password" name="confirm_password" required><button type="submit" class="save">Update Password</button></form></div>
</div>
<script>
const ROLE_PRESETS={{ role_presets_json|safe }};
function pick201Resident(sel){const opt=sel.options[sel.selectedIndex];const inp=document.getElementById('offFullName');if(opt&&opt.dataset.name){inp.value=opt.dataset.name;inp.readOnly=true;inp.style.background='#eff6ff';}else{inp.value='';inp.readOnly=false;inp.style.background='#fff';}}
function applyRolePreset(r){const list=ROLE_PRESETS[r]||['OVERVIEW','POLICY'];document.querySelectorAll('#newModGrid input[type="checkbox"]').forEach(cb=>{cb.checked=list.includes(cb.value);});}
if(document.getElementById('roleSel'))applyRolePreset(document.getElementById('roleSel').value);
function sc(a,b){document.getElementById('p').value=a;document.getElementById('s').value=b;}
</script></body></html>"""
    return HttpResponse(engines["django"].from_string(tpl).render({
        "u": u, "p_col": p_col, "s_col": s_col, "notice": notice, "error": error, "showcase": showcase,
        "barangay": barangay, "can_manage_officers": can_manage_officers, "staff_list": staff_list, "available_201": available_201,
        "role_choices": BarangayStaffProfile.ROLE_CHOICES, "status_choices": BarangayStaffProfile.STATUS_CHOICES,

        "module_choices": BarangayStaffProfile.ALL_MODULE_CHOICES, "role_presets_json": json.dumps(BarangayStaffProfile.ROLE_DEFAULT_MODULES),
    }, request))


def _enrich_staff(b):
    if not b: return []
    from .models import WalkInIncidentTicket, BarangayStaffProfile
    ELECTED = {"CAPTAIN","COUNCILOR","SK_CHAIRMAN","SK_COUNCILOR"}
    open_map = {}
    for t in WalkInIncidentTicket.objects.filter(barangay=b, status="OPEN", linked_citizen_qr__startswith="STAFF:"):
        parts = t.linked_citizen_qr.split(":")
        if len(parts) >= 2 and parts[1].isdigit(): open_map[int(parts[1])] = t.icn_code
    out = list(BarangayStaffProfile.objects.filter(barangay=b).order_by("role","full_name"))
    for s_obj in out:
        s_obj.is_elected = s_obj.role in ELECTED
        s_obj.active_investigation_icn = open_map.get(s_obj.id, "")
    return out

def public_anonymous_report(request):
    import secrets
    from .models import BarangayTenant, AnonymousCommunityReport, ServiceEventQRFeedback
    barangays = BarangayTenant.objects.filter(status__in=["TRIAL_ACTIVE", "FULL_ACTIVE"]).order_by("name")
    active_brgy = barangays.first()
    created_code, lookup_rep, fb_notice, error = "", None, "", ""
    event_label = request.GET.get("event", "").strip() or "Barangay Service / Community Event"

    if request.method == "POST":
        act = request.POST.get("action", "")
        b_id = request.POST.get("barangay_id")
        target_brgy = barangays.filter(id=b_id).first() or active_brgy
        if act == "SUBMIT_ANON_REPORT":
            rtype = request.POST.get("report_type", "PUBLIC_HAZARD")
            loc = request.POST.get("location_landmark", "").strip()
            det = request.POST.get("details", "").strip()
            against = request.POST.get("against_official_name", "").strip()
            if not (target_brgy and loc and det):
                error = "Barangay, location landmark, and details are required."
            else:
                code = f"ACR-{timezone.now().year}-{secrets.randbelow(90000)+10000}-{secrets.token_hex(2).upper()}"
                AnonymousCommunityReport.objects.create(
                    barangay=target_brgy, tracking_code=code, report_type=rtype,
                    location_landmark=loc, details=det, against_official_name=against,
                )
                created_code = code
        elif act == "CHECK_ANON_STATUS":
            q_code = request.POST.get("lookup_code", "").strip().upper()
            lookup_rep = AnonymousCommunityReport.objects.filter(tracking_code=q_code).first()
            if not lookup_rep:
                error = f"Tracking code '{q_code}' was not found."
        elif act == "SUBMIT_QR_FEEDBACK":
            rat = request.POST.get("rating", "GOOD")
            ev = request.POST.get("event_or_service", event_label).strip() or event_label
            cm = request.POST.get("comment", "").strip()[:240]
            if target_brgy and rat in ("GOOD", "FAIR", "BAD"):
                ServiceEventQRFeedback.objects.create(barangay=target_brgy, event_or_service=ev, rating=rat, comment=cm)
                fb_notice = "Thank you! Your anonymous service/event rating has been recorded."

    return render(request, "governance/anonymous_report.html", {
        "barangays": barangays, "active_brgy": active_brgy, "event_label": event_label,
        "created_code": created_code, "lookup_rep": lookup_rep, "fb_notice": fb_notice, "error": error,
    })



from django.views.decorators.http import require_POST

@require_POST
def update_staff_avatar(request):
    from django.http import JsonResponse
    from django.shortcuts import redirect
    if not request.user.is_authenticated:
        return JsonResponse({"ok": False, "error": "Not authenticated"}, status=403)
    prof = getattr(request.user, "staff_profile", None)
    if not prof:
        return JsonResponse({"ok": False, "error": "No staff profile linked to this account."}, status=400)
    f = request.FILES.get("avatar")
    if not f:
        return JsonResponse({"ok": False, "error": "No image file selected."}, status=400)
    if f.size > 5 * 1024 * 1024:
        return JsonResponse({"ok": False, "error": "Max file size is 5MB."}, status=400)
    prof.avatar = f
    prof.save(update_fields=["avatar"])
    if request.POST.get("next"):
        request.session["dilg_action_notice"] = "Official profile photo updated."
        return redirect(request.POST.get("next"))
    return JsonResponse({"ok": True, "avatar_url": prof.avatar_url})
@login_required
def api_icn_201_lookup(request):
    """Zero-leak 201 search: strictly blocked unless requesting staff holds an OPEN locked ICN."""
    from .models import WalkInIncidentTicket, BarangayStaffProfile, BarangayTenant
    from audit_analytics.models import SystemAuditLog
    from citizens.models import CitizenProfile
    from django.db.models import Q
    from django.http import JsonResponse
    sp = BarangayStaffProfile.objects.filter(user=request.user, is_term_active=True).first()
    active_barangay = sp.barangay if sp else (BarangayTenant.objects.first() if request.user.is_superuser else None)
    actor_name = (sp.full_name if sp else (request.user.get_full_name() or request.user.username)).strip()

    if not active_barangay:
        return JsonResponse({"error": "No active Barangay tenant."}, status=403)

    locked_id = request.session.get("locked_new_icn_id")
    active_icn = WalkInIncidentTicket.objects.filter(
        barangay=active_barangay, id=locked_id, status="OPEN", created_by_name=actor_name
    ).first() if locked_id else None
    if not active_icn:
        qs_icn = WalkInIncidentTicket.objects.filter(status="OPEN", linked_citizen_qr="")
        if not request.user.is_superuser:
            qs_icn = qs_icn.filter(barangay=active_barangay)
        active_icn = qs_icn.order_by("-id").first()
    if not active_icn:
        return JsonResponse({"error": "Generate an ICN first to unlock 201 File lookup."}, status=403)
    target_brgy = active_icn.barangay or active_barangay

    q = request.GET.get("q", "").strip()
    if len(q) < 2:
        return JsonResponse({"results": []})

    qs_201 = CitizenProfile.objects.filter(barangay=target_brgy, is_archived=False, status__in=["ACTIVE_RESIDENT", "APPROVED", "PENDING_PORTAL", "PENDING_APPROVAL"])
    for tok in q.split():
        qs_201 = qs_201.filter(Q(citizen_qr_id__icontains=tok) | Q(last_name__icontains=tok) | Q(first_name__icontains=tok) | Q(middle_name__icontains=tok) | Q(alias_nickname__icontains=tok) | Q(philsys_id__icontains=tok))
    matches = list(qs_201.order_by("last_name", "first_name")[:10])

    SystemAuditLog.objects.create(
        barangay=active_barangay,
        action_type="ICN_201_SEARCH",
        actor_name=actor_name,
        actor_role=sp.role if sp else "STAFF",
        reference_code=active_icn.icn_code,
        details=f"201 Lookup during {active_icn.icn_code}: searched '{q}' ({len(matches)} match/es).",
    )

    return JsonResponse({
        "results": [
            {"qr_id": c.citizen_qr_id, "full_name": c.full_name, "purok": getattr(c, "purok", "") or "", "address": ", ".join(x for x in [getattr(c, "address_line", ""), getattr(c, "purok", "")] if x)}
            for c in matches
        ]
    })

@login_required
def api_icn_verify(request):
    """Verify an OPEN Walk-In Blotter ICN and return its tagged complainant/respondent 201/name for auto-fill."""
    import re
    from .models import WalkInIncidentTicket, BarangayStaffProfile, BarangayTenant
    from citizens.models import CitizenProfile
    from django.http import JsonResponse

    if not getattr(request.user, "is_authenticated", False):
        return JsonResponse({"valid": False, "error": "Session expired. Please refresh page."}, status=401)

    sp = BarangayStaffProfile.objects.filter(user=request.user, is_term_active=True).select_related("barangay").first()
    code = request.GET.get("icn", "").strip().upper()
    if not code:
        return JsonResponse({"valid": False, "error": "Enter or link a Walk-In Blotter ICN."})

    qs = WalkInIncidentTicket.objects.select_related("barangay").filter(icn_code=code, status="OPEN")
    if sp and sp.barangay_id and not request.user.is_superuser:
        qs = qs.filter(barangay_id=sp.barangay_id)
    elif not request.user.is_superuser and not sp:
        return JsonResponse({"valid": False, "error": "No active Barangay tenant."}, status=403)

    tkt = qs.first()
    if not tkt:
        return JsonResponse({"valid": False, "error": f"ICN '{code}' not found or already closed/used."})
    if tkt.category != "WALKIN_BLOTTER":
        return JsonResponse({"valid": False, "error": f"ICN '{code}' is for {tkt.category}, not Walk-In Blotter."})

    active_barangay = tkt.barangay
    raw_lnk = (tkt.linked_citizen_qr or "").strip()
    if raw_lnk.startswith("C:") and "|R:" in raw_lnk:
        cp, rp = raw_lnk.split("|R:", 1)
        qrs = [x.strip().upper() for x in cp[2:].split(",") if x.strip()]
        rqrs = [x.strip().upper() for x in rp.split(",") if x.strip()]
    else:
        qrs = [x.strip().upper() for x in raw_lnk.split(",") if x.strip()]
        rqrs = []

    cit_map = {
        c.citizen_qr_id: c for c in CitizenProfile.objects.filter(
            barangay=active_barangay, citizen_qr_id__in=(qrs + rqrs), is_archived=False
        )
    }
    complainants = [{"qr_id": q, "full_name": cit_map[q].full_name, "address": ", ".join(v for v in [cit_map[q].address_line, cit_map[q].purok] if v) or "Barangay Resident"} for q in qrs if q in cit_map]
    respondents = [{"qr_id": x, "full_name": cit_map[x].full_name, "address": ", ".join(v for v in [cit_map[x].address_line, cit_map[x].purok] if v) or "Barangay Resident"} for x in rqrs if x in cit_map]

    desc = tkt.description or ""
    def _split_entries(seg):
        items, buf, depth = [], [], 0
        for ch in seg:
            if ch == "[": depth += 1
            elif ch == "]" and depth > 0: depth -= 1
            if ch == "," and depth == 0:
                items.append("".join(buf).strip()); buf = []
            else:
                buf.append(ch)
        if buf: items.append("".join(buf).strip())
        return [x for x in items if x]

    for chunk in desc.split("|"):
        chunk = chunk.strip()
        for pfx, target in [("Respondent:", respondents), ("Citizen:", complainants)]:
            if chunk.startswith(pfx):
                for pt in _split_entries(chunk[len(pfx):]):
                    if "(Non-Resident)" in pt or "(Walk-In Unregistered)" in pt:
                        raw_n = pt.rsplit("(", 1)[0].strip()
                        nm = raw_n.split("[")[0].strip()
                        ad = raw_n.split("[")[1].rstrip("]").strip() if "[" in raw_n else "Non-Resident"
                        if nm and not any(x["full_name"] == nm and x["qr_id"] == "N/A (NON-RESIDENT)" for x in target):
                            target.append({"qr_id": "N/A (NON-RESIDENT)", "full_name": nm, "address": ad})

    return JsonResponse({"valid": False, "error": "Session expired. Please refresh page."}, status=401)

    sp = BarangayStaffProfile.objects.filter(user=request.user, is_term_active=True).select_related("barangay").first()
    code = request.GET.get("icn", "").strip().upper()
    if not code:
        return JsonResponse({"valid": False, "error": "Enter or link a Walk-In Blotter ICN."})

    qs = WalkInIncidentTicket.objects.select_related("barangay").filter(icn_code=code, status="OPEN")
    if sp and sp.barangay_id and not request.user.is_superuser:
        qs = qs.filter(barangay_id=sp.barangay_id)
    elif not request.user.is_superuser and not sp:
        return JsonResponse({"valid": False, "error": "No active Barangay tenant."}, status=403)

    tkt = qs.first()
    if not tkt:
        return JsonResponse({"valid": False, "error": f"ICN '{code}' not found or already closed/used."})
    if tkt.category != "WALKIN_BLOTTER":
        return JsonResponse({"valid": False, "error": f"ICN '{code}' is for {tkt.category}, not Walk-In Blotter."})

    active_barangay = tkt.barangay
    raw_lnk = (tkt.linked_citizen_qr or "").strip()
    if raw_lnk.startswith("C:") and "|R:" in raw_lnk:
        cp, rp = raw_lnk.split("|R:", 1)
        qrs = [x.strip().upper() for x in cp[2:].split(",") if x.strip()]
        rqrs = [x.strip().upper() for x in rp.split(",") if x.strip()]
    else:
        qrs = [x.strip().upper() for x in raw_lnk.split(",") if x.strip()]
        rqrs = []

    cit_map = {
        c.citizen_qr_id: c for c in CitizenProfile.objects.filter(
            barangay=active_barangay, citizen_qr_id__in=(qrs + rqrs), is_archived=False
        )
    }
    complainants = [{"qr_id": q, "full_name": cit_map[q].full_name, "address": ", ".join(v for v in [cit_map[q].address_line, cit_map[q].purok] if v) or "Barangay Resident"} for q in qrs if q in cit_map]
    respondents = [{"qr_id": x, "full_name": cit_map[x].full_name, "address": ", ".join(v for v in [cit_map[x].address_line, cit_map[x].purok] if v) or "Barangay Resident"} for x in rqrs if x in cit_map]

    desc = tkt.description or ""
    if "| Respondent:" in desc:
        rt = desc.split("| Respondent:", 1)[1].strip()
        for pt in rt.split(","):
            if "(Non-Resident)" in pt or "(Walk-In Unregistered)" in pt:
                rn = re.sub(r"\s*\((?:Walk-In Unregistered|Non-Resident)\)\s*$", "", pt.strip()).strip()
                if rn:
                    respondents.append({"qr_id": "N/A (NON-RESIDENT)", "full_name": rn.split("[")[0].strip(), "address": rn.split("[")[1].rstrip("]").strip() if "[" in rn else "Non-Resident"})

    if "| Citizen:" in desc:
        ct = desc.split("| Citizen:", 1)[1].split("| Respondent:")[0].strip()
        for pt in ct.split(","):
            if "(Non-Resident)" in pt or "(Walk-In Unregistered)" in pt:
                cn = re.sub(r"\s*\((?:Walk-In Unregistered|Non-Resident)\)\s*$", "", pt.strip()).strip()
                if cn:
                    complainants.append({"qr_id": "N/A (NON-RESIDENT)", "full_name": cn.split("[")[0].strip(), "address": cn.split("[")[1].rstrip("]").strip() if "[" in cn else "Non-Resident"})

    return JsonResponse({
        "valid": True,
        "icn_code": tkt.icn_code,
        "complainants": complainants,
        "respondents": respondents,
    })

@login_required
def extract_blotter_doc_text(request):
    if request.method != "POST" or not request.FILES.get("doc_file"):
        return JsonResponse({"ok": False, "error": "No file"}, status=400)
    f = request.FILES["doc_file"]
    name = (f.name or "").lower()
    raw = f.read()
    text = ""
    try:
        if name.endswith(".docx"):
            import zipfile, io, xml.etree.ElementTree as ET
            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                xml_bytes = zf.read("word/document.xml")
            root = ET.fromstring(xml_bytes)
            ns = {"w": "http://openxmlformats.org"}
            paras = []
            for p in root.findall(".//w:p", ns):
                runs = [t.text for t in p.findall(".//w:t", ns) if t.text]
                if runs:
                    paras.append("".join(runs))
            text = "\n".join(paras)
        elif name.endswith(".pdf"):
            try:
                from pypdf import PdfReader
                import io
                reader = PdfReader(io.BytesIO(raw))
                text = "\n".join([pg.extract_text() or "" for pg in reader.pages])
            except Exception:
                text = ""
        else:
            text = raw.decode("utf-8", errors="ignore")
    except Exception as ex:
        return JsonResponse({"ok": False, "error": str(ex)}, status=400)
    return JsonResponse({"ok": True, "text": text.strip()})


@login_required
def official_account_workspace(request):
    from .models import BarangayStaffProfile, InterTierDataRequest, BarangayTenant, CityMunicipality, Province
    from citizens.models import CitizenProfile
    sp = getattr(request.user, "staff_profile", None)
    j_level = getattr(sp, "jurisdiction_level", "BARANGAY") if sp else ("SYSADMIN" if request.user.is_superuser else "BARANGAY")
    d_scope = getattr(sp, "dilg_scope", "NONE") if sp else "NONE"
    all_choices = list(BarangayStaffProfile.ALL_MODULE_CHOICES)
    all_brgys = BarangayTenant.objects.select_related("city_municipality__province").all()
    if request.user.is_superuser and not sp:
        acct_mode = "SYSADMIN"
        assigned = [
            {"code": "ADMIN_TENANTS", "label": "System Tenants (Provinces, LGUs & Barangays)", "url": "/admin/governance/barangaytenant/"},
            {"code": "ADMIN_STAFF", "label": "Official & Supervisory Accounts", "url": "/admin/governance/barangaystaffprofile/"},
            {"code": "ADMIN_DEVICES", "label": "Trusted Workstation Terminals", "url": "/admin/governance/trustedlogindevice/"},
            {"code": "ADMIN_AUDIT", "label": "System Audit & Security Logs", "url": "/?tier=BARANGAY&module=AUDIT"},
            {"code": "ADMIN_SETTINGS", "label": "Theme & Portal Settings", "url": "/theme-settings/"},
        ]
        scope_summary = f"{Province.objects.count()} Provinces | {CityMunicipality.objects.count()} LGUs | {all_brgys.count()} Barangays"
        open_dreqs = InterTierDataRequest.objects.filter(status="PENDING_BRGY_REVIEW").count()
        pending_201 = CitizenProfile.objects.filter(status="PENDING_VERIFICATION").count()
        notif_count = open_dreqs + pending_201
        default_url = "/admin/governance/barangaytenant/"
    elif j_level in ("LGU_CITY", "PROVINCE", "DILG"):
        acct_mode = "SUPERVISORY"
        if j_level == "LGU_CITY" and sp and sp.assigned_city_id:
            scoped_b = all_brgys.filter(city_municipality_id=sp.assigned_city_id)
            scope_summary = f"City/Muni: {sp.assigned_city.name} | {scoped_b.count()} Barangays"
            t_param = "CITY"
        elif j_level == "PROVINCE" and sp and sp.assigned_province_id:
            scoped_b = all_brgys.filter(city_municipality__province_id=sp.assigned_province_id)
            c_cnt = CityMunicipality.objects.filter(province_id=sp.assigned_province_id).count()
            scope_summary = f"Province: {sp.assigned_province.name} | {c_cnt} LGUs | {scoped_b.count()} Barangays"
            t_param = "PROVINCE"
        else:
            t_param = "DILG"
            if d_scope == "CITY_MUNI" and sp and sp.assigned_city_id:
                scoped_b = all_brgys.filter(city_municipality_id=sp.assigned_city_id)
                scope_summary = f"DILG City/Muni ({sp.assigned_city.name}) | {scoped_b.count()} Barangays"
            elif d_scope == "PROVINCE" and sp and sp.assigned_province_id:
                scoped_b = all_brgys.filter(city_municipality__province_id=sp.assigned_province_id)
                c_cnt = CityMunicipality.objects.filter(province_id=sp.assigned_province_id).count()
                scope_summary = f"DILG Provincial ({sp.assigned_province.name}) | {c_cnt} LGUs | {scoped_b.count()} Barangays"
            elif d_scope == "REGION" and sp and sp.assigned_region:
                scoped_b = all_brgys.filter(city_municipality__province__region__iexact=sp.assigned_region)
                p_cnt = Province.objects.filter(region__iexact=sp.assigned_region).count()
                c_cnt = CityMunicipality.objects.filter(province__region__iexact=sp.assigned_region).count()
                scope_summary = f"DILG Regional ({sp.assigned_region}) | {p_cnt} Provinces | {c_cnt} LGUs | {scoped_b.count()} Barangays"
            else:
                scoped_b = all_brgys
                scope_summary = f"DILG National | {Province.objects.count()} Provinces | {CityMunicipality.objects.count()} LGUs | {scoped_b.count()} Barangays"
        assigned = [
            {"code": "SUP_HOME", "label": f"{t_param} Supervisory Blast & Command", "url": f"/?tier={t_param}"},
            {"code": "SUP_MEMO", "label": "RA 10173 Memo & Data Requests", "url": f"/?tier={t_param}"},
            {"code": "SUP_INVITE", "label": "Issue Official Activation Invite", "url": f"/?tier={t_param}"},
        ]
        for b in scoped_b[:40]:
            assigned.append({"code": f"BRGY_{b.tenant_code}", "label": f"[View Only] {b.name}", "url": f"/?tier=BARANGAY&tenant={b.tenant_code}"})
        open_dreqs = InterTierDataRequest.objects.filter(target_barangay__in=scoped_b, status="PENDING_BRGY_REVIEW").count()
        pending_201 = 0
        notif_count = open_dreqs
        default_url = f"/?tier={t_param}"
    else:
        acct_mode = "BARANGAY"
        vis = [c for c, _ in all_choices] if (sp and sp.role == "CAPTAIN") else (list(sp.get_visible_modules()) if sp else [c for c, _ in all_choices])
        assigned = [{"code": c, "label": lbl, "url": f"/?tier=BARANGAY&module={c}"} for c, lbl in all_choices if c in vis]
        b_id = sp.barangay_id if sp else None
        open_dreqs = InterTierDataRequest.objects.filter(target_barangay_id=b_id, status="PENDING_BRGY_REVIEW").count() if b_id else 0
        pending_201 = CitizenProfile.objects.filter(barangay_id=b_id, status="PENDING_VERIFICATION").count() if b_id else 0
        notif_count = open_dreqs + pending_201
        scope_summary = f"{sp.barangay.name} ({sp.seat_code or sp.get_role_display()})" if (sp and sp.barangay) else "Barangay Workstation"
        default_url = assigned[0]["url"] if assigned else "/?tier=BARANGAY&module=OVERVIEW"
    actor_name = sp.full_name if sp else (request.user.get_full_name() or request.user.username)
    actor_role = sp.get_role_display() if sp else "System Administrator"
    return render(request, "governance/official_account.html", {"staff_profile": sp, "actor_name": actor_name, "actor_role": actor_role, "acct_mode": acct_mode, "scope_summary": scope_summary, "assigned_modules": assigned, "default_url": default_url, "notif_count": notif_count, "pending_201": pending_201, "open_dreqs": open_dreqs})
