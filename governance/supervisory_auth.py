from django.db import transaction
import pathlib
import hashlib, random, secrets, time
from django.conf import settings as dj_settings
from django.contrib.auth import authenticate, login, get_user_model
from django.core.cache import cache
from django.core.mail import send_mail
from django.shortcuts import render, redirect
from django.utils import timezone
from django.views.decorators.cache import never_cache
from .models import BarangayStaffProfile, TrustedLoginDevice, OfficialInviteToken

def _dev_ctx(request):
    raw_tok = request.COOKIES.get('bioas_dev_tok', '')
    dev_tok = raw_tok or secrets.token_urlsafe(32)
    ua_str = request.META.get('HTTP_USER_AGENT', '')[:160]
    xff = request.META.get('HTTP_X_FORWARDED_FOR', '')
    client_ip = (xff.split(',')[0].strip() if xff else request.META.get('REMOTE_ADDR', '')) or '0.0.0.0'
    ip_prefix = '.'.join(client_ip.split('.')[:2]) if '.' in client_ip else client_ip[:24]
    dev_hash = hashlib.sha256((dev_tok + '|' + ua_str[:80]).encode('utf-8')).hexdigest()
    is_mobile = any(m in ua_str.lower() for m in ('mobile', 'android', 'iphone', 'ipad', 'ipod', 'windows phone'))
    return raw_tok, dev_tok, ua_str, client_ip, ip_prefix, dev_hash, is_mobile

@never_cache
def supervisory_login(request):
    if request.user.is_authenticated:
        sp = getattr(request.user, "staff_profile", None)
        if sp and sp.jurisdiction_level in ("LGU_CITY", "PROVINCE", "DILG"):
            t_map = {"LGU_CITY": "CITY", "PROVINCE": "PROVINCE", "DILG": "DILG"}
            return redirect(f"/?tier={t_map.get(sp.jurisdiction_level, 'DILG')}")
        return redirect("/")
    error, notice, otp_pending, otp_masked_email = "", "", False, ""
    ref_code = (request.POST.get("ref_code") or "").strip().upper()
    sup_tier_sel = (request.POST.get("sup_tier_sel") or "").strip().upper()
    username_in = (request.POST.get("username") or "").strip()
    raw_tok, dev_tok, ua_str, client_ip, ip_prefix, dev_hash, is_mobile = _dev_ctx(request)
    bf_ip = f"bioas_sup_ip:{client_ip}"
    if request.method == "POST":
        if request.POST.get("login_step") == "VERIFY_LOGIN_OTP":
            pend = request.session.get("bioas_sup_2fa")
            if not pend or time.time() > pend.get("expires_at", 0):
                request.session.pop("bioas_sup_2fa", None)
                error = "Your 6-digit OTP has expired. Please sign in again."
            elif request.POST.get("login_otp_code", "").strip() != pend.get("code"):
                pend["attempts"] = pend.get("attempts", 0) + 1
                if pend["attempts"] >= 3:
                    request.session.pop("bioas_sup_2fa", None)
                    error = "Maximum 3 OTP attempts exceeded."
                else:
                    request.session["bioas_sup_2fa"] = pend
                    otp_pending, otp_masked_email = True, pend.get("masked_email", "")
                    error = f"Invalid 6-digit OTP ({3 - pend['attempts']} attempt(s) left)."
            else:
                request.session.pop("bioas_sup_2fa", None)
                TrustedLoginDevice.objects.update_or_create(account_key=pend["acct_key"], device_token_hash=dev_hash, defaults={"device_label": ua_str, "ip_prefix": ip_prefix, "is_approved_workstation": True})
                u_obj = get_user_model().objects.filter(id=pend["obj_id"]).first()
                if u_obj:
                    login(request, u_obj)
                resp = redirect(pend.get("next_url", "/?tier=DILG"))
                resp.set_cookie("bioas_dev_tok", dev_tok, max_age=7776000, httponly=True, samesite="Lax")
                return resp
        elif cache.get(bf_ip, 0) >= 5:
            error = "Security Lockout: Too many failed attempts. Wait 15 minutes."
        elif is_mobile:
            error = "Security Policy: Upper-tier Supervisory sign-in is restricted to official desktop workstations."
        else:
            pw_in = request.POST.get("password", "")
            user = authenticate(request, username=username_in, password=pw_in)
            if not user and ref_code:
                cand = BarangayStaffProfile.objects.select_related("user").filter(official_code__iexact=ref_code).first()
                if cand and cand.user.username.lower().endswith("_" + username_in.lower()):
                    user = authenticate(request, username=cand.user.username, password=pw_in)
            prof = getattr(user, "staff_profile", None) if user else None
            if not user or not prof or prof.jurisdiction_level not in ("LGU_CITY", "PROVINCE", "DILG"):
                cache.set(bf_ip, cache.get(bf_ip, 0) + 1, 900)
                error = "Invalid Supervisory Official Code, Username, or Password (Tier 2-4 accounts only)."
            elif not ref_code or (prof.official_code or "").upper() != ref_code:
                cache.set(bf_ip, cache.get(bf_ip, 0) + 1, 900)
                error = "Invalid Supervisory Official Code, Username, or Password."
            elif False and sup_tier_sel == "LGU_CITY" and prof.jurisdiction_level != "LGU_CITY":
                error = "Scope Mismatch: This account is not a Tier 2 City/Municipal LGU official."
            elif False and sup_tier_sel == "PROVINCE" and prof.jurisdiction_level != "PROVINCE":
                error = "Scope Mismatch: This account is not a Tier 3 Provincial Government official."
            elif False and sup_tier_sel.startswith("DILG:") and (prof.jurisdiction_level != "DILG" or prof.dilg_scope != sup_tier_sel.split(":")[1]):
                error = f"Scope Mismatch: Selected DILG scope ({sup_tier_sel.split(chr(58))[1]}) does not match your credential ({prof.get_dilg_scope_display()})."
            elif not prof.is_term_active or prof.approval_status != "ACTIVE":
                error = "This supervisory seat term has ended or is inactive."
            else:
                cache.delete(bf_ip)
                t_map = {"LGU_CITY": "CITY", "PROVINCE": "PROVINCE", "DILG": "DILG"}
                next_url = f"/?tier={t_map.get(prof.jurisdiction_level, 'DILG')}"
                acct_key = f"OFF:{user.id}"
                tr = TrustedLoginDevice.objects.filter(account_key=acct_key, device_token_hash=dev_hash, is_approved_workstation=True).first()
                em = (user.email or "").strip()
                has_smtp = bool(getattr(dj_settings, "EMAIL_HOST_USER", "").strip()) and bool(em)
                if tr or not has_smtp:
                    TrustedLoginDevice.objects.update_or_create(account_key=acct_key, device_token_hash=dev_hash, defaults={"device_label": ua_str, "ip_prefix": ip_prefix, "is_approved_workstation": True})
                    login(request, user)
                    resp = redirect(next_url)
                    resp.set_cookie("bioas_dev_tok", dev_tok, max_age=7776000, httponly=True, samesite="Lax")
                    return resp
                code = f"{random.SystemRandom().randint(100000, 999999)}"
                masked = (em[:2] + "***" + em[em.find("@"):]) if "@" in em else "your official email"
                request.session["bioas_sup_2fa"] = {"code": code, "acct_key": acct_key, "obj_id": user.id, "masked_email": masked, "attempts": 0, "expires_at": int(time.time()) + 300, "next_url": next_url}
                try:
                    _send_dilg_gov_email("[DILG | BIOAS] Supervisory Workstation Security OTP", "SUPERVISORY WORKSTATION 2FA VERIFICATION", prof.full_name, [("One-Time Passcode", code), ("Workstation IP", client_ip)], "A sign-in from an unrecognized workstation requires one-time passcode verification.", None, [em], fail_silently=False)
                except Exception as err:
                    print("BIOAS_SUP_OTP_ERR:", repr(err))
                otp_pending, otp_masked_email, notice = True, masked, f"Workstation verification OTP sent to {masked}."
    resp = render(request, "governance/supervisory_login.html", {"error": error, "notice": notice, "ref_code": ref_code, "username_in": username_in, "otp_pending": otp_pending, "otp_masked_email": otp_masked_email})
    if not raw_tok:
        resp.set_cookie("bioas_dev_tok", dev_tok, max_age=7776000, httponly=True, samesite="Lax")
    return resp


@never_cache
def activate_official_invite(request, token):
    inv = OfficialInviteToken.objects.select_related("barangay", "assigned_city", "assigned_province").filter(token=token).first()
    error, done_prof = "", None
    raw_tok, dev_tok, ua_str, client_ip, ip_prefix, dev_hash, is_mobile = _dev_ctx(request)
    if inv and inv.is_used:
        existing_p = BarangayStaffProfile.objects.select_related("user").filter(user__email__iexact=inv.email).order_by("-id").first()
        if existing_p:
            return render(request, "governance/activate_official.html", {"inv": inv, "done_prof": existing_p, "awaiting_email_confirm": (existing_p.approval_status == "PENDING_EMAIL"), "audit_ts": timezone.localtime(timezone.now()).strftime("%B %d, %Y at %I:%M %p PST"), "audit_ip": client_ip})
    if not inv or inv.is_used or inv.expires_at < timezone.now():
        error = "This activation link is invalid, already used, or has expired (48-hour limit)."
    elif is_mobile:
        error = "Security Policy: Official account activation must be completed on an office desktop computer."
    elif request.method == "POST":
        raw_user = (request.POST.get("username") or "").strip().lower()
        pwd1 = request.POST.get("password1") or ""
        pwd2 = request.POST.get("password2") or ""
        prefix = (inv.barangay.tenant_code if inv.barangay else (inv.assigned_city.code if inv.assigned_city else (inv.assigned_province.code if inv.assigned_province else inv.jurisdiction_level))).lower().replace(" ", "_")
        final_user = raw_user if raw_user.startswith(prefix + "_") else f"{prefix}_{raw_user}"
        User = get_user_model()
        if len(raw_user) < 4:
            error = "Username must be at least 4 characters."
        elif len(pwd1) < 8 or pwd1 != pwd2:
            error = "Passwords must match and be at least 8 characters long."
        elif User.objects.filter(username__iexact=final_user, is_active=True).exists() or User.objects.filter(username__iexact=final_user, staff_profile__isnull=False).exists():
            error = f"Username '{final_user}' is already taken. Choose another."
        else:
            parts = inv.full_name.split()
            User.objects.filter(username__iexact=final_user, is_active=False, staff_profile__isnull=True).delete()
            u = User.objects.create_user(username=final_user, email=inv.email, password=pwd1, first_name=parts[0] if parts else "", last_name=" ".join(parts[1:]))
            is_nat = (inv.dilg_scope == "NATIONAL")
            if is_nat:
                u.is_active = False
                u.save(update_fields=["is_active"])
            done_prof = BarangayStaffProfile.objects.create(
                user=u, barangay=inv.barangay, jurisdiction_level=inv.jurisdiction_level, dilg_scope=inv.dilg_scope,
                assigned_city=inv.assigned_city, assigned_province=inv.assigned_province, assigned_region=inv.assigned_region,
                full_name=inv.full_name, role=inv.role, approval_status=("PENDING_EMAIL" if is_nat else "ACTIVE"), is_term_active=(not is_nat)
            )
            inv.is_used = True
            inv.save(update_fields=["is_used"])
            app_rec = SupervisorySeatApplication.objects.filter(invite_token=inv).first()
            if app_rec:
                app_rec.status = "ACTIVATED"
                app_rec.save(update_fields=["status"])
                if app_rec.target_tier == "DILG_NATIONAL":
                    prior_emails = list(SupervisorySeatApplication.objects.filter(target_tier="DILG_NATIONAL", seat_role_code=app_rec.seat_role_code, status="ACTIVATED").exclude(id=app_rec.id).values_list("applicant_email", flat=True))
                    for old_p in BarangayStaffProfile.objects.filter(jurisdiction_level="DILG", dilg_scope="NATIONAL", user__email__in=prior_emails, is_term_active=True).exclude(id=done_prof.id):
                        old_p.is_term_active = False
                        old_p.approval_status = "ARCHIVED_TRANSITION"
                        old_p.save(update_fields=["is_term_active", "approval_status"])
                if app_rec.tenure_type == "ELECTED_TERM":
                    for old_p in BarangayStaffProfile.objects.filter(jurisdiction_level=inv.jurisdiction_level, role=inv.role, barangay=inv.barangay, assigned_city=inv.assigned_city, assigned_province=inv.assigned_province, is_term_active=True).exclude(id=done_prof.id):
                        old_p.is_term_active = False
                        old_p.approval_status = "TERM_ENDED"
                        old_p.save(update_fields=["is_term_active", "approval_status"])
            TrustedLoginDevice.objects.update_or_create(account_key=f"OFF:{u.id}", device_token_hash=dev_hash, defaults={"device_label": ua_str, "ip_prefix": ip_prefix, "is_approved_workstation": True})
            try:
                portal_url = request.build_absolute_uri("/supervisory-login/" if inv.jurisdiction_level != "BARANGAY" else "/login/")
                ts_str = timezone.localtime(timezone.now()).strftime("%B %d, %Y at %I:%M %p PST")
                confirm_url = request.build_absolute_uri(f"/confirm-official-email/{token}/") if is_nat else portal_url
                _send_dilg_gov_email("[DILG | BIOAS] Confirm & Activate Official National Account" if is_nat else "[DILG | BIOAS] Official Supervisory Account Activated", "FINAL EMAIL CONFIRMATION & WORKSTATION AUDIT TRAIL" if is_nat else "OFFICIAL CREDENTIAL ACTIVATION CONFIRMATION", done_prof.full_name, [("Assigned Username", u.username), ("Supervisory Official Code", done_prof.official_code), ("Registration Date & Time", ts_str), ("Originating IP Address", client_ip), ("Workstation Browser", (ua_str or "Desktop")[:60])], "Please click the official verification button below to confirm this registration audit trail and activate your DILG National account." if is_nat else "Your official BIOAS account and workstation registration are now active.", confirm_url, [inv.email])
            except Exception:
                pass
    resp = render(request, "governance/activate_official.html", {"inv": inv, "error": error, "done_prof": done_prof, "awaiting_email_confirm": (done_prof.approval_status == "PENDING_EMAIL" if done_prof else False), "audit_ts": timezone.localtime(timezone.now()).strftime("%B %d, %Y at %I:%M %p PST"), "audit_ip": client_ip})
    if not raw_tok:
        resp.set_cookie("bioas_dev_tok", dev_tok, max_age=7776000, httponly=True, samesite="Lax")
    return resp


def download_inter_tier_vault(request, dreq_id):
    from django.http import FileResponse, Http404, HttpResponseForbidden
    from django.contrib.auth import logout as auth_logout
    from .models import InterTierDataRequest
    from audit_analytics.models import SystemAuditLog
    if not request.user.is_authenticated:
        return HttpResponseForbidden("Authentication required to access RA 10173 Inter-Tier Vault.")
    dreq = InterTierDataRequest.objects.select_related("target_barangay__city_municipality__province").filter(id=dreq_id).first()
    if not dreq or not dreq.response_attachment:
        raise Http404("Verified attachment not found.")
    sp = getattr(request.user, "staff_profile", None)
    j_lvl = getattr(sp, "jurisdiction_level", "BARANGAY") if sp else ("DILG" if request.user.is_superuser else "BARANGAY")
    allowed = bool(request.user.is_superuser or j_lvl == "DILG")
    if not allowed and sp:
        if j_lvl == "BARANGAY" and sp.barangay_id == dreq.target_barangay_id:
            allowed = True
        elif j_lvl == "LGU_CITY" and sp.assigned_city_id == dreq.target_barangay.city_municipality_id:
            allowed = True
        elif j_lvl == "PROVINCE" and sp.assigned_province_id == dreq.target_barangay.city_municipality.province_id:
            allowed = True
    if not allowed:
        return HttpResponseForbidden("Access Denied: Outside your RA 10173 jurisdiction scope.")
    SystemAuditLog.objects.create(
        barangay=dreq.target_barangay,
        action_type="INTER_TIER_VAULT_DOWNLOADED",
        actor_name=(sp.full_name if sp else request.user.username),
        actor_role=(sp.get_role_display() if sp else "System Admin"),
        reference_code=dreq.request_code,
        details=f"Downloaded RA 10173 compliance attachment for {dreq.request_code}."
    )
    return FileResponse(dreq.response_attachment.open("rb"), as_attachment=True, filename=pathlib.Path(dreq.response_attachment.name).name)

import hashlib, random, json
from django.http import JsonResponse
from django.core.mail import send_mail
from django.shortcuts import render
from datetime import timedelta
from governance.models import SupervisorySeatApplication, BarangayStaffProfile, Province, CityMunicipality, BarangayTenant

DILG_ROOT_OTP_TO = "blgs@dilg.gov.ph"
DILG_ROOT_OTP_CC = "publicassistance@dilg.gov.ph"

def _send_dilg_gov_email(subj, heading, recip, rows, note, url, to_list, fail_silently=True):
    txt = "REPUBLIC OF THE PHILIPPINES\nDEPARTMENT OF THE INTERIOR AND LOCAL GOVERNMENT (DILG)\nBIOAS Institutional Portal\n" + "-"*50 + f"\n{heading}\n\nDear {recip},\n\n{note}\n\n" + "\n".join(f"{k}: {v}" for k, v in rows) + (f"\n\nOfficial Portal Link: {url}" if url else "") + "\n\nDILG-NAPOLCOM Center, EDSA cor. Quezon Ave., Quezon City 1104 | RA 10173 Confidential"
    tr = "".join(f"<tr><td style='padding:6px 10px;border-bottom:1px solid #e2e8f0;font-weight:700;color:#334155'>{k}</td><td style='padding:6px 10px;border-bottom:1px solid #e2e8f0;color:#0f172a'>{v}</td></tr>" for k, v in rows)
    btn = f"<p style='margin:16px 0'><a href='{url}' style='background:#1e3a8a;color:#fff;padding:10px 18px;border-radius:6px;text-decoration:none;font-weight:700'>Open Official DILG Portal &rarr;</a></p>" if url else ""
    htm = f"<div style='font-family:Segoe UI,Arial,sans-serif;max-width:600px;margin:0 auto;border:1px solid #cbd5e1;border-radius:8px;overflow:hidden'><div style='background:#0f172a;color:#fff;padding:14px 20px;border-bottom:4px solid #eab308'><small style='color:#93c5fd;letter-spacing:1px'>REPUBLIC OF THE PHILIPPINES</small><div style='font-size:15px;font-weight:800'>Department of the Interior and Local Government (DILG)</div><small style='color:#cbd5e1'>Barangay Institutional Operations &amp; Accountability System (BIOAS)</small></div><div style='padding:20px'><h3 style='margin:0 0 10px;color:#1e3a8a'>{heading}</h3><p style='font-size:13px;color:#334155'>Dear <strong>{recip}</strong>,<br><br>{note}</p><table style='width:100%;border-collapse:collapse;font-size:12.5px;background:#f8fafc'>{tr}</table>{btn}<small style='display:block;margin-top:14px;color:#64748b'>R.A. 10173 Data Privacy Advisory: Official system-generated notice. Report unauthorized claims to blgs.pcmd@dilg.gov.ph.</small></div><div style='background:#f1f5f9;padding:10px 20px;font-size:11px;color:#475569'>DILG-NAPOLCOM Center, EDSA cor. Quezon Ave., Quezon City 1104 | Matino, Mahusay at Maaasahan</div></div>"
    send_mail(subj, txt, getattr(dj_settings, "DEFAULT_FROM_EMAIL", None), to_list, html_message=htm, fail_silently=fail_silently)

ROLE_MAPOUG = {
    "OSEC": ("DILG_NATIONAL", "Secretary of the Interior and Local Government (OSEC)", "COTERMINOUS", "DILG_ROLE"),
    "USLG": ("DILG_NATIONAL", "Undersecretary for Local Government (USLG)", "PERMANENT_CAREER", "DILG_USLG"),
    "BLGS": ("DILG_NATIONAL", "Bureau of Local Government Supervision (BLGS) Director", "PERMANENT_CAREER", "DILG_BLGS"),
    "BLGS_LGRD": ("DILG_NATIONAL", "BLGS - Local Governance Relations Division (LGRD)", "CAREER_PERMANENT", "DILG_BLGS"),
    "BLGS_PCMD": ("DILG_NATIONAL", "BLGS - Policy Compliance Monitoring Division (PCMD)", "CAREER_PERMANENT", "DILG_BLGS"),
    "BLGD": ("DILG_NATIONAL", "Bureau of Local Government Development (BLGD)", "CAREER_PERMANENT", "DILG_BLGS"),
    "PACS": ("DILG_NATIONAL", "Public Assistance & Communication Service (PACS)", "PERMANENT_CAREER", "DILG_ROLE"),
    "RD_DILG": ("DILG_FIELD", "DILG Regional Director", "PERMANENT_CAREER", "DILG_ROLE"),
    "PD_DILG": ("DILG_FIELD", "DILG Provincial Director", "PERMANENT_CAREER", "DILG_ROLE"),
    "CMLGOO": ("DILG_FIELD", "City / Municipal Local Government Operations Officer (C/MLGOO)", "PERMANENT_CAREER", "DILG_ROLE"),
    "GOVERNOR": ("PROVINCE", "Provincial Governor (Tier 3)", "ELECTED_TERM", "GOVERNOR"),
    "MAYOR": ("CITY", "City / Municipal Mayor (Tier 2)", "ELECTED_TERM", "MAYOR"),
    "PUNONG_BARANGAY": ("BARANGAY", "Punong Barangay (Tier 1)", "ELECTED_TERM", "PUNONG_BARANGAY"),
    "SK_CHAIR": ("BARANGAY", "SK Chairperson (Tier 1)", "ELECTED_TERM", "SK_CHAIR"),
}

def _check_psgc_occupancy(psgc_code, seat_role_code):
    pscg_code = (psgc_code or "").strip().upper()
    seat_role_code = (seat_role_code or "").strip().upper()
    active_app = SupervisorySeatApplication.objects.filter(psgc_code=psgc_code, seat_role_code=seat_role_code, status__in=["APPROVED_INVITE_SENT", "RESENT_INVITE", "ACTIVATED"]).first()
    if active_app:
        return True, f"Seat Locked ({active_app.get_status_display()} - Ref {active_app.application_ref})"
    return False, "Open for Official Claim & Verification"

def _resolve_upstream_dilg():
    qs=BarangayStaffProfile.objects.filter(jurisdiction_level=chr(68)+chr(73)+chr(76)+chr(71),is_term_active=True,approval_status=chr(65)+chr(67)+chr(84)+chr(73)+chr(86)+chr(69)).select_related(chr(117)+chr(115)+chr(101)+chr(114)).filter(user__email__iendswith=chr(64)+chr(100)+chr(105)+chr(108)+chr(103)+chr(46)+chr(103)+chr(111)+chr(118)+chr(46)+chr(112)+chr(104))
    ap=SupervisorySeatApplication.objects.filter(target_tier__in=[chr(68)+chr(73)+chr(76)+chr(71)+chr(95)+chr(78)+chr(65)+chr(84)+chr(73)+chr(79)+chr(78)+chr(65)+chr(76),chr(68)+chr(73)+chr(76)+chr(71)+chr(95)+chr(70)+chr(73)+chr(69)+chr(76)+chr(68)],status=chr(65)+chr(67)+chr(84)+chr(73)+chr(86)+chr(65)+chr(84)+chr(69)+chr(68),applicant_email__iendswith=chr(64)+chr(100)+chr(105)+chr(108)+chr(103)+chr(46)+chr(103)+chr(111)+chr(118)+chr(46)+chr(112)+chr(104)).first()
    ok=qs.exists() or bool(ap)
    sp=qs.filter(dilg_scope=chr(78)+chr(65)+chr(84)+chr(73)+chr(79)+chr(78)+chr(65)+chr(76)).first() or qs.first()
    em=(sp.user.email if sp and sp.user else (ap.applicant_email if ap else (DILG_ROOT_OTP_TO if ok else str()))).strip().lower()
    return ok, em

def api_seat_occupancy(request):
    psgc = request.GET.get("psgc", "")
    role = request.GET.get("role", "")
    locked, msg = _check_psgc_occupancy(psgc, role)
    pending_qs = SupervisorySeatApplication.objects.filter(psgc_code=psgc.strip().upper(), seat_role_code=role.strip().upper(), status__in=["OTP_PENDING", "PENDING_REVIEW"]).order_by("-created_at")
    pending_count = pending_qs.count()
    pending_refs = list(pending_qs.values_list("application_ref", flat=True)[:5])
    city_q = (request.GET.get("city") or "").strip()
    if city_q:
        bgys = list(BarangayTenant.objects.filter(city_municipality__code=city_q).values("tenant_code", "name").order_by("name"))
        return JsonResponse({"barangays": bgys})
    ctok = (request.GET.get("confirm_token") or "").strip()
    if ctok:
        cinv = OfficialInviteToken.objects.filter(token=ctok).first()
        cprof = BarangayStaffProfile.objects.filter(user__email__iexact=cinv.email, approval_status="ACTIVE").first() if cinv else None
        return JsonResponse({"confirmed": bool(cprof)})
    ref = (request.GET.get("ref") or "").strip().upper()
    ref_info = ""
    if ref:
        rec = SupervisorySeatApplication.objects.filter(application_ref=ref).first()
        ref_info = f"{rec.application_ref}: {rec.get_status_display()} ({rec.seat_role_title} - {rec.jurisdiction_label})" if rec else "Reference number not found."
    return JsonResponse({"locked": locked, "message": msg, "pending_claims": pending_count, "pending_refs": pending_refs, "ref_info": ref_info, "has_seated_dilg": _resolve_upstream_dilg()[0], "upstream_approver_email": _resolve_upstream_dilg()[1]})

@never_cache
def apply_seat_wizard(request):

    raw_tok, dev_tok, ua_str, client_ip, ip_prefix, dev_hash, is_mobile = _dev_ctx(request)
    res_ref = (request.GET.get("resume_ref") or "").strip().upper()
    error, success, otp_app = "", "", (SupervisorySeatApplication.objects.filter(application_ref=res_ref, status="OTP_PENDING").first() if res_ref else None)
    national_live = BarangayStaffProfile.objects.filter(jurisdiction_level="DILG", dilg_scope="NATIONAL", is_term_active=True).exists()
    if request.method == "POST":
        action = (request.POST.get("action") or "submit").strip()
        if action == "resend_otp":
            app_ref = (request.POST.get("app_ref") or "").strip().upper()
            otp_app = SupervisorySeatApplication.objects.filter(application_ref=app_ref, status="OTP_PENDING").first()
            if not otp_app:
                error = "Invalid or expired DILG root OTP session."
            else:
                otp_plain = f"{secrets.randbelow(900000)+100000}"
                otp_app.otp_hash = hashlib.sha256(f"{otp_app.application_ref}:{otp_plain}".encode()).hexdigest()
                otp_app.last_invite_sent_at = timezone.now()
                otp_app.save(update_fields=["otp_hash", "last_invite_sent_at"])
                _send_dilg_gov_email(f"[DILG | BIOAS] Re-Issued Official Verification OTP - {otp_app.application_ref}", "RE-ISSUED ROOT OTP VERIFICATION (5-MIN VALIDITY)", "Bureau of Local Government Supervision (BLGS)", [("Application Ref", otp_app.application_ref), ("Applicant", f"{otp_app.applicant_full_name} ({otp_app.applicant_email})"), ("New 6-Digit OTP", otp_plain)], "A fresh 6-digit One-Time Passcode (valid for 5 minutes) has been generated.", None, [DILG_ROOT_OTP_TO, DILG_ROOT_OTP_CC])
                success = f"A new 6-digit OTP (valid for 5 minutes) has been dispatched for {otp_app.application_ref}."
        elif action == "verify_otp":
            app_ref = (request.POST.get("app_ref") or "").strip().upper()
            otp_code = (request.POST.get("otp_code") or "").strip()
            otp_app = SupervisorySeatApplication.objects.filter(application_ref=app_ref, status="OTP_PENDING").first()
            if not otp_app:
                error = "Invalid or expired DILG root OTP session."
            elif timezone.now() > (otp_app.last_invite_sent_at or otp_app.created_at) + timedelta(minutes=5):
                error = "This 6-digit OTP has expired (5-minute validity limit). Click Generate New 6-Digit OTP below."
            elif hashlib.sha256(f"{otp_app.application_ref}:{otp_code}".encode()).hexdigest() != otp_app.otp_hash:
                error = "Incorrect 6-digit OTP from blgs@dilg.gov.ph inbox. No next steps will follow until verified."
            else:
                otp_app.otp_verified_at = timezone.now()
                if otp_app.seat_role_code in ("USLG", "BLGS", "BLGS_LGRD", "BLGS_PCMD"):
                    meta = ROLE_MAPOUG.get(otp_app.seat_role_code, ("DILG_NATIONAL", otp_app.seat_role_title, "CAREER_PERMANENT", "DILG_BLGS"))
                    tok_str = secrets.token_urlsafe(32)
                    inv = OfficialInviteToken.objects.create(token=tok_str, full_name=otp_app.applicant_full_name, email=otp_app.applicant_email, role=meta[3], jurisdiction_level="DILG", dilg_scope="NATIONAL", invited_by="DILG Root OTP Bootstrap", expires_at=timezone.now() + timedelta(hours=48))
                    otp_app.status = "APPROVED_INVITE_SENT"
                    otp_app.approvedBy = "DILG Root OTP Bootstrap"
                    otp_app.invite_token = inv
                    otp_app.last_invite_sent_at = timezone.now()
                    otp_app.save()
                    act_url = request.build_absolute_uri(f"/activate-official/{tok_str}/")
                    _send_dilg_gov_email(f"[DILG | BIOAS] Root Credential Activation Notice - {otp_app.application_ref}", "DILG NATIONAL SUPERVISION CREDENTIAL ACTIVATION", otp_app.applicant_full_name, [("Application Ref", otp_app.application_ref), ("Designated Seat", otp_app.seat_role_title)], "Your DILG Root OTP has been verified. Please establish your login credentials within 48 hours.", act_url, [otp_app.applicant_email])
                    return redirect(f"/activate-official/{tok_str}/")
                otp_app.status = "PENDING_REVIEW"
                otp_app.save(update_fields=["otp_verified_at", "status"])
                success = f"DILG National OTP Verified {otp_app.application_ref}! Your claim is now queued for root invite dispatch."
                res_ref = (request.GET.get("resume_ref") or "").strip().upper()
                otp_app = SupervisorySeatApplication.objects.filter(application_ref=res_ref, status="OTP_PENDING").first() if res_ref else None
        else:
            role_code = (request.POST.get("seat_role_code") or "").strip().upper()
            psgc_code = (request.POST.get("psgc_code") or "").strip().upper()
            j_label = (request.POST.get("jurisdiction_label") or "").strip()
            full_name = (request.POST.get("applicant_full_name") or "").strip()
            email = (request.POST.get("applicant_email") or "").strip().lower()
            mobile = (request.POST.get("applicant_mobile") or "").strip()
            proof_type = (request.POST.get("proof_doc_type") or request.POST.get("proof_document_type") or "COMELEC Proclamation / DILG Special Order").strip()
            proof_files = request.FILES.getlist("proof_file")
            proof_file = proof_files[0] if len(proof_files) == 1 else None
            if len(proof_files) > 1:
                import io, zipfile
                from django.core.files.base import ContentFile
                zbuf = io.BytesIO()
                with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as zf:
                    for idx, pf in enumerate(proof_files, 1):
                        zf.writestr(f"{idx}_{pf.name}", pf.read())
                proof_file = ContentFile(zbuf.getvalue(), name="Compiled_Supporting_Proofs.zip")
            meta = ROLE_MAPOUG.get(role_code)
            locked, lock_msg = _check_psgc_occupancy(psgc_code, role_code)
            cutoff = timezone.now() - timedelta(hours=24)
            flooded = SupervisorySeatApplication.objects.filter(created_at__gte=cutoff, client_ip=client_ip).exists() or SupervisorySeatApplication.objects.filter(created_at__gte=cutoff, applicant_email=email).exists()
            if not meta or not psgc_code or not full_name or not email:
                error = "Please complete the PSGC jurisdiction, seat role, full name, and official email."
            elif meta[0] != "DILG_NATIONAL" and not _resolve_upstream_dilg()[0]:
                error = "No Approver Yet: There is currently no existing seated DILG supervisory account to verify this tier. Please contact DILG Central or your Field Office for system activation assistance."
            elif locked:
                error = lock_msg
            elif flooded:
                error = "Anti-Flood Guard: Only 1 seat application is permitted per 24 hours from this device/IP or email."
            elif not _is_desktop_workstation(request):
                error = "Security Policy: Supervisory & Elected Seat Applications require a physical Desktop Workstation (mobile/tablet browsers blocked)."
            elif meta[0] in ("DILG_NATIONAL", "DILG_FIELD") and not (email.count("@") == 1 and email.endswith("@dilg.gov.ph")):
                error = "All Tier 4 DILG roles require an official @dilg.gov.ph email address."
            else:
                is_strict_dilg = (email.count("@") == 1 and email.endswith("@dilg.gov.ph"))
                is_nat = (meta[0] == "DILG_NATIONAL" and is_strict_dilg)
                is_manual_rev = (email == "paccrecords@gmail.com" or email.endswith("@gmail.com") or email.endswith("@yahoo.com"))
                otp_plain = str(random.randint(100000, 999999)) if is_nat else ""
                app = SupervisorySeatApplication.objects.create(target_tier=meta[0], review_notes=("MANUAL_ADMIN_REVIEW" if is_manual_rev else ""), psgc_code=psgc_code, jurisdiction_label=j_label or psgc_code, seat_role_code=role_code, seat_role_title=meta[1], tenure_type=meta[2], applicant_full_name=full_name, applicant_email=email, applicant_mobile=mobile, proof_document_type=proof_type, proof_file=proof_file, proof_pdf_blob=proof_pdf_bytes, client_ip=client_ip, device_fingerprint=ua_str[:250], geolocation_hint=_ip_geo_hint(client_ip), status="OTP_PENDING" if is_nat else "PENDING_REVIEW")
                if is_nat:
                    app.otp_hash = hashlib.sha256(f"{app.application_ref}:{otp_plain}".encode()).hexdigest()
                    app.save(update_fields=["otp_hash"])
                    _send_dilg_gov_email(f"[DILG | BIOAS] Official Seat Verification OTP - {app.application_ref}", "OFFICIAL SEAT CLAIM & ROOT OTP VERIFICATION", "Bureau of Local Government Supervision (BLGS)", [("Application Ref", app.application_ref), ("Claimed Seat", app.seat_role_title), ("Applicant", f"{full_name} ({email})"), ("Originating IP", client_ip), ("6-Digit Verification OTP", otp_plain)], "An official seat claim under DILG National Supervision requires root OTP verification.", None, [DILG_ROOT_OTP_TO, DILG_ROOT_OTP_CC])
                    otp_app = app
                else:
                    success = f"Application {app.application_ref} submitted! Routed to supervising DILG office for verification."
    provinces = list(Province.objects.values("code", "name", "region").order_by("region", "name"))
    cities = list(CityMunicipality.objects.values("code", "name", "province__code").order_by("name"))
    barangays = []
    return render(request, "governance/apply_seat.html", {"error": error, "success": success, "otp_app": otp_app, "national_live": _resolve_upstream_dilg()[0], "has_seated_dilg": _resolve_upstream_dilg()[0], "upstream_approver_email": _resolve_upstream_dilg()[1], "provinces_json": json.dumps(provinces), "cities_json": json.dumps(cities), "barangays_json": json.dumps(barangays)})

import urllib.request

def _ip_geo_hint(ip_str):
    if not ip_str or ip_str.startswith(("127.", "10.", "192.168.", "172.")):
        return "Local / Private Network"
    try:
        url = f"http://ip-api.com/json/{ip_str}?fields=status,country,regionName,city,isp"
        with urllib.request.urlopen(url, timeout=2) as r:
            d = json.loads(r.read().decode())
            if d.get("status") == "success":
                return f"{d.get('city','')}, {d.get('regionName','')}, {d.get('country','')} [{d.get('isp','')}]"
    except Exception:
        pass
    return "Region Unresolved"

def _is_desktop_workstation(request):
    ua = (request.META.get("HTTP_USER_AGENT") or "").lower()
    sec_mob = (request.META.get("HTTP_SEC_CH_UA_MOBILE") or "").strip()
    client_hw = (request.POST.get("client_hw_mode") or "").strip().lower()
    if sec_mob == "?1" or client_hw == "mobile":
        return False
    for k in ("android", "iphone", "ipad", "ipod", "mobile", "tablet"):
        if k in ua:
            return False
    return True

import secrets
from django.shortcuts import redirect
from governance.models import OfficialInviteToken


SEAT_ID_MAP = {"OSEC":("SEAT_DILG_OSEC",4.1,"COTERMINOUS"),"USLG":("SEAT_DILG_USLG",4.2,"PERMANENT_CESO"),"BLGS":("SEAT_DILG_BLGS",4.3,"PERMANENT_CESO"),"PACS":("SEAT_DILG_PACS",4.4,"PERMANENT_UNIT")}
RBAC_MATRIX = {"INTAKE_SCREEN":{"PACS"},"PUBLISH_ADVISORY":{"PACS"},"STAGE_GEO":{"BLGS"},"AUDIT_PSGC":{"BLGS"},"DRAFT_MC":{"BLGS","USLG"},"ENDORSE_USLG":{"USLG"},"BOUNDARY_MEDIATE":{"USLG","OSEC"},"PSGC_ATTEST":{"USLG","OSEC"},"FINAL_APPROVE_GEO":{"OSEC"},"SIGN_DIRECTIVE":{"OSEC"},"LCE_DISCIPLINARY":{"OSEC"},"APPROVE_TIER4_SEATS":{"OSEC"}}
def get_dilg_seat_context(request):
    u = getattr(request, "user", None)
    osec_live = BarangayStaffProfile.objects.filter(jurisdiction_level="DILG", dilg_scope="NATIONAL", approval_status="ACTIVE", is_term_active=True, user__email__in=SupervisorySeatApplication.objects.filter(seat_role_code="OSEC", status="ACTIVATED").values_list("applicant_email", flat=True)).exists()
    oic_active = not osec_live
    if not u or not u.is_authenticated:
        return {"seat_code":"","seat_id":"","rank":9.9,"tenure":"","oic_active":oic_active,"osec_live":osec_live}
    if u.is_superuser:
        return {"seat_code":"OSEC","seat_id":"SEAT_DILG_OSEC","rank":4.1,"tenure":"COTERMINOUS","oic_active":oic_active,"osec_live":osec_live}
    app = SupervisorySeatApplication.objects.filter(target_tier="DILG_NATIONAL", applicant_email__iexact=u.email, status="ACTIVATED").order_by("-created_at").first()
    sc = app.seat_role_code if app else ""
    sid, rnk, ten = SEAT_ID_MAP.get(sc, ("", 9.9, ""))
    return {"seat_code":sc,"seat_id":sid,"rank":rnk,"tenure":ten,"oic_active":oic_active,"osec_live":osec_live}
def dilg_can(request, cap):
    ctx = get_dilg_seat_context(request)
    sc = ctx["seat_code"]
    if sc in RBAC_MATRIX.get(cap, set()): return True
    if sc == "USLG" and ctx["oic_active"] and cap in ("FINAL_APPROVE_GEO","SIGN_DIRECTIVE"): return True
    if cap == "APPROVE_TIER4_SEATS" and not ctx["osec_live"] and sc in ("USLG","BLGS"): return True
    return False

def supervisory_seat_action(request):
    if not request.user.is_authenticated or request.method != "POST":
        return redirect("/?tier=DILG")
    app_id = request.POST.get("app_id")
    action = (request.POST.get("action") or "").strip()
    if action == "provision_dilg_subrole":
        sc = get_dilg_seat_context(request)
        if not (request.user.is_superuser or dilg_can(request, "APPROVE_TIER4_SEATS") or sc.get("seat_id") in ("BLGS","USLG","OSEC")):
            return redirect("/?tier=DILG")
        rcode = (request.POST.get("sub_role_code") or "BLGS_LGRD").strip()
        fname = (request.POST.get("applicant_full_name") or "").strip()
        email = (request.POST.get("applicant_email") or "").strip().lower()
        oref = (request.POST.get("order_ref") or "DILG Department Order").strip()
        if not (fname and email.count("@") == 1 and email.endswith("@dilg.gov.ph")):
            return redirect("/?tier=DILG")
        meta = ROLE_MAPOUG.get(rcode, ("DILG_NATIONAL", rcode, "CAREER_PERMANENT", "DILG_BLGS"))
        usec_sec_seated = BarangayStaffProfile.objects.filter(jurisdiction_level="DILG", role__in=["DILG_USLG","DILG_OSEC"], is_term_active=True, approval_status="ACTIVE", user__email__iendswith="@dilg.gov.ph").exists()
        is_exec = request.user.is_superuser or sc.get("seat_id") in ("USLG","OSEC") or not usec_sec_seated
        app = SupervisorySeatApplication.objects.create(target_tier="DILG_NATIONAL", seat_role_code=rcode, seat_role_title=meta[1], tenure_type=meta[2], psgc_code="0000000000", jurisdiction_label="DILG National Central Office", applicant_full_name=fname, applicant_email=email, proof_document_type=oref, proof_file=request.FILES.get("proof_file"), status="APPROVED_INVITE_SENT" if is_exec else "PENDING_REVIEW", review_notes="Provisioned by BLGS (Awaiting USEC/SEC Concurrence)" if not is_exec else "Approved & Dispatched by DILG Command")
        actor = request.user.get_full_name() or request.user.username
        if is_exec:
            tok_str = secrets.token_urlsafe(32)
            inv = OfficialInviteToken.objects.create(token=tok_str, full_name=fname, email=email, role=meta[3], jurisdiction_level="DILG", dilg_scope="NATIONAL", invited_by=actor, expires_at=timezone.now()+timedelta(hours=48))
            app.approvedBy = actor; app.invite_token = inv; app.last_invite_sent_at = timezone.now(); app.save()
            act_url = request.build_absolute_uri(f"/activate-official/{tok_str}/")
            _send_dilg_gov_email(f"[DILG | BIOAS] Division Role Designation - {app.application_ref}", "DILG CENTRAL DIVISION ROLE DESIGNATION", fname, [("Reference No.", app.application_ref), ("Assigned Division", meta[1]), ("Order Basis", oref)], "You have been designated to an official DILG division role. Please activate your account within 48 hours.", act_url, [email])
        SystemAuditLog.objects.create(action_type="DILG_SUBROLE_PROVISIONED", actor_name=actor, actor_role="DILG National", reference_code=app.application_ref, details=f"{meta[1]} ({email}) -> {app.status}")
        return redirect("/?tier=DILG")
    allowed_ids = {a.id for a in _filter_seat_apps(request)}
    app = SupervisorySeatApplication.objects.filter(id=app_id, id__in=allowed_ids).first()
    if not app:
        return redirect("/?tier=DILG")
    if app.target_tier == "DILG_NATIONAL" and not dilg_can(request, "APPROVE_TIER4_SEATS"):
        return redirect("/?tier=DILG")
    actor = request.user.get_full_name() or request.user.username
    if action == "reject":
        app.status = "REJECTED_IMPOSTOR"
        app.approvedBy = actor
        app.review_notes = (request.POST.get("review_notes") or "Rejected by DILG").strip()
        app.save(update_fields=["status", "approvedBy", "review_notes"])
    elif action == "revoke":
        app.status = "REVOKED"
        app.approvedBy = actor
        app.review_notes = (request.POST.get("review_notes") or "Seat revoked & reopened by DILG").strip()
        if app.invite_token:
            app.invite_token.is_used = True
            app.invite_token.save(update_fields=["is_used"])
        app.save(update_fields=["status", "approvedBy", "review_notes"])
        for sp in BarangayStaffProfile.objects.filter(user__email__iexact=app.applicant_email, is_term_active=True):
            sp.is_term_active = False
            sp.approval_status = "REVOKED"
            sp.save(update_fields=["is_term_active", "approval_status"])
    elif action == "blgs_endorse":
        app.review_notes = f"BLGS_ENDORSED by {actor} ({timezone.now().strftime('%Y-%m-%d %H:%M')})"
        app.save(update_fields=["review_notes"])
    elif action in ("approve", "resend"):
        has_blgs = BarangayStaffProfile.objects.filter(jurisdiction_level="DILG", role="DILG_BLGS", is_term_active=True, approval_status="ACTIVE").exists()
        has_uslg = BarangayStaffProfile.objects.filter(jurisdiction_level="DILG", role="DILG_USLG", is_term_active=True, approval_status="ACTIVE").exists()
        if not request.user.is_superuser and not (has_blgs and has_uslg):
            return redirect("/?tier=DILG")
        if not request.user.is_superuser and not (app.review_notes or "").startswith("BLGS_ENDORSED"):
            return redirect("/?tier=DILG")
        meta = ROLE_MAPOUG.get(app.seat_role_code, ("CITY", app.seat_role_title, "ELECTED_TERM", "MAYOR"))
        j_map = {"DILG_NATIONAL": "DILG", "DILG_FIELD": "DILG", "PROVINCE": "PROVINCE", "CITY": "LGU_CITY", "BARANGAY": "BARANGAY"}
        sc_map = {"OSEC": "NATIONAL", "USLG": "NATIONAL", "BLGS": "NATIONAL", "PACS": "NATIONAL", "RD_DILG": "REGIONAL", "PD_DILG": "PROVINCIAL", "CMLGOO": "CITY_MUNI"}
        tok_str = secrets.token_urlsafe(32)
        inv = OfficialInviteToken.objects.create(token=tok_str, full_name=app.applicant_full_name, email=app.applicant_email, role=meta[3], jurisdiction_level=j_map.get(app.target_tier, "LGU_CITY"), dilg_scope=sc_map.get(app.seat_role_code, "NONE"), assigned_city=CityMunicipality.objects.filter(code=app.psgc_code).first(), assigned_province=Province.objects.filter(code=app.psgc_code).first(), barangay=BarangayTenant.objects.filter(tenant_code=app.psgc_code).first(), invited_by=actor, expires_at=timezone.now() + timedelta(hours=48))
        app.invite_resend_count = (app.invite_resend_count or 0) + (1 if action == "resend" else 0)
        app.status = "RESENT_INVITE" if action == "resend" else "APPROVED_INVITE_SENT"
        app.approvedBy = actor
        app.invite_token = inv
        app.last_invite_sent_at = timezone.now()
        app.save()
        act_url = request.build_absolute_uri(f"/activate-official/{tok_str}/")
        _send_dilg_gov_email(f"[DILG | BIOAS] Approved Seat Activation - {app.application_ref}", "NOTICE OF SEAT APPROVAL & CREDENTIAL ACTIVATION", app.applicant_full_name, [("Application Ref", app.application_ref), ("Approved Seat", app.seat_role_title), ("PSGC Jurisdiction", f"{app.jurisdiction_label} ({app.psgc_code})")], "Your jurisdiction seat claim has been endorsed by BLGS and approved by USLG. Please activate your credentials within 48 hours.", act_url, [app.applicant_email])
    SystemAuditLog.objects.create(barangay=BarangayTenant.objects.filter(tenant_code=app.psgc_code).first(), action_type=f"SEAT_{action.upper()}", actor_name=actor, actor_role="DILG Oversight", reference_code=app.application_ref, details=f"{app.seat_role_title} ({app.psgc_code}) -> {app.status} | Applicant: {app.applicant_full_name}")
    return redirect("/?tier=DILG")

def _filter_seat_apps(request):
    from governance.models import SupervisorySeatApplication, BarangayStaffProfile, Province, CityMunicipality, BarangayTenant
    qs = SupervisorySeatApplication.objects.select_related("invite_token").all()
    if request.user.is_superuser:
        return list(qs[:50])
    sp = BarangayStaffProfile.objects.filter(user=request.user).select_related("assigned_city", "assigned_province").first()
    if not sp or sp.jurisdiction_level != "DILG":
        return []
    scope = (sp.dilg_scope or "").upper()
    if scope == "NATIONAL":
        return list(qs[:50])
    pscgs = set()
    if scope == "REGIONAL" and sp.assigned_region:
        provs = list(Province.objects.filter(region=sp.assigned_region).values_list("code", flat=True))
        cities = list(CityMunicipality.objects.filter(province__code__in=provs).values_list("code", flat=True))
        pscgs.update(provs + cities)
    elif scope == "PROVINCIAL" and sp.assigned_province:
        cities = list(CityMunicipality.objects.filter(province=sp.assigned_province).values_list("code", flat=True))
        brgys = list(BarangayTenant.objects.filter(city_municipality__code__in=cities).values_list("tenant_code", flat=True))
        psggs.update([sp.assigned_province.code] + cities + brgys)
    elif scope == "CITY_MUNI" and sp.assigned_city:
        brgys = list(BarangayTenant.objects.filter(city_municipality=sp.assigned_city).values_list("tenant_code", flat=True))
        pscgs.update([sp.assigned_city.code] + brgys)
    return list(qs.filter(psgc_code__in=pscgs)[:50])


@transaction.atomic
def geo_change_action(request):
    if not request.user.is_authenticated or request.method != "POST": return redirect("/?tier=DILG")
    step = (request.POST.get("step") or "").strip()
    sc = get_dilg_seat_context(request)
    stag = str(sc["seat_id"] or "DILG_FIELD") + " (UserID:" + str(request.user.id) + ")"
    if step == "submit_intake":
        sp = BarangayStaffProfile.objects.filter(user=request.user, is_term_active=True).first()
        if not (dilg_can(request, "INTAKE_SCREEN") or (sp and sp.jurisdiction_level == "DILG")): return redirect("/?tier=DILG")
        absorb = (request.POST.get("absorbed_psgc_codes") or "").strip()
        bdesc = (request.POST.get("boundary_description") or "").strip()
        if absorb: bdesc = f"[ABSORB:{absorb}] {bdesc}"
        g = GeographicChangeRequest.objects.create(change_type=request.POST.get("change_type") or "ADD_BARANGAY", status="INTAKE_SCREENED", proposed_psgc_code=(request.POST.get("proposed_psgc_code") or "").strip(), proposed_name=(request.POST.get("proposed_name") or "").strip(), target_region=(request.POST.get("target_region") or "").strip(), parent_province_id=request.POST.get("parent_province_id") or None, parent_city_id=request.POST.get("parent_city_id") or None, legal_basis=(request.POST.get("legal_basis") or "").strip(), plebiscite_certificate=request.FILES.get("plebiscite_certificate"), boundary_description=bdesc, submitted_by=request.user)
        SystemAuditLog.objects.create(action_type="GEO_INTAKE_SCREENED", actor_name=request.user.get_full_name() or request.user.username, actor_role=stag, reference_code=g.request_ref, details=g.proposed_name + " (" + g.proposed_psgc_code + ") routed to BLGS.")
        return redirect("/?tier=DILG")
    g = GeographicChangeRequest.objects.filter(id=request.POST.get("geo_id")).first()
    if not g: return redirect("/?tier=DILG")
    notes = (request.POST.get("notes") or "").strip()
    pcode = g.proposed_psgc_code.strip()
    if step == "blgs_validate" and g.status == "INTAKE_SCREENED" and dilg_can(request, "STAGE_GEO"):
        if g.change_type == "ADD_PROVINCE":
            o, _ = Province.objects.get_or_create(code=pcode[:5], defaults={"name":g.proposed_name, "region":g.target_region or "Region III", "is_active":False, "psgc_status":"STAGED"})
            g.staged_object_ref = "PROVINCE:" + str(o.id)
        elif g.change_type in ("ADD_CITY_MUNI","SPLIT_MERGE_LGU") and g.parent_province:
            o, _ = CityMunicipality.objects.get_or_create(code=pcode[:7], defaults={"province":g.parent_province, "name":g.proposed_name, "is_active":False, "psgc_status":"STAGED"})
            g.staged_object_ref = "CITY:" + str(o.id)
        elif g.change_type in ("ADD_BARANGAY","SPLIT_UNIT") and g.parent_city:
            tcode = pcode if pcode.startswith("BRGY-") else f"BRGY-{pcode.zfill(10)}"
            o, _ = BarangayTenant.objects.get_or_create(tenant_code=tcode, defaults={"city_municipality":g.parent_city, "name":g.proposed_name, "is_active":False, "psgc_status":"STAGED"})
            g.staged_object_ref = "BRGY:" + str(o.id)
        elif g.change_type in ("RURAL_TO_URBAN","URBAN_TO_RURAL"):
            tcode = pcode if pcode.startswith("BRGY-") else f"BRGY-{pcode.zfill(10)}"
            o = BarangayTenant.objects.filter(tenant_code=tcode).first() or BarangayTenant.objects.filter(name__iexact=g.proposed_name).first()
            if o: g.staged_object_ref = "BRGY:" + str(o.id)
        elif g.change_type in ("UPGRADE_CITY","UPGRADE_ICC","UPGRADE_HUC","DOWNGRADE_LGU","ABOLISH_DISSOLVE","RENAME_REASSIGN","MERGE_UNITS"):
            cm = CityMunicipality.objects.filter(code__startswith=pcode[:7]).first() or CityMunicipality.objects.filter(name__iexact=g.proposed_name).first()
            br = BarangayTenant.objects.filter(tenant_code__icontains=pcode).first()
            if cm: g.staged_object_ref = "CITY:" + str(cm.id)
            elif br: g.staged_object_ref = "BRGY:" + str(br.id)
        g.status = "BLGS_VALIDATED"; g.lgc_audit_notes = notes; g.save()
    elif step == "blgs_return" and g.status == "INTAKE_SCREENED" and dilg_can(request, "STAGE_GEO"):
        g.status = "INTAKE_SCREENED"; g.lgc_audit_notes = "RETURNED BY BLGS: " + notes; g.save()
    elif step == "uslg_endorse" and g.status == "BLGS_VALIDATED" and dilg_can(request, "ENDORSE_USLG"):
        g.status = "USLG_ENDORSED"; g.uslg_endorsement_notes = notes; g.save()
    elif step == "uslg_return" and g.status == "BLGS_VALIDATED" and dilg_can(request, "ENDORSE_USLG"):
        g.status = "BLGS_VALIDATED"; g.uslg_endorsement_notes = "RETURNED BY USLG: " + notes; g.save()
    elif step == "osec_approve" and g.status == "USLG_ENDORSED" and dilg_can(request, "FINAL_APPROVE_GEO"):
        if g.staged_object_ref.startswith("PROVINCE:"):
            pid = int(g.staged_object_ref.split(":")[1])
            upd = {"is_active": True, "psgc_status": "ACTIVE"}
            if g.proposed_name: upd["name"] = g.proposed_name
            if g.target_region: upd["region"] = g.target_region
            Province.objects.filter(id=pid).update(**upd)
        elif g.staged_object_ref.startswith("CITY:"):
            cid = int(g.staged_object_ref.split(":")[1])
            cm = CityMunicipality.objects.filter(id=cid).first()
            if cm:
                cm.is_active = True; cm.psgc_status = "ACTIVE"
                if g.proposed_name: cm.name = g.proposed_name
                if g.change_type == "UPGRADE_CITY": cm.lgu_type = "CITY"
                elif g.change_type in ("UPGRADE_HUC","UPGRADE_ICC"):
                    cm.lgu_type = "ICC" if g.change_type == "UPGRADE_ICC" else "HUC"
                    reg_n = g.target_region or (cm.province.region if cm.province else "Region III")
                    huc_p, _ = Province.objects.get_or_create(name=f"{reg_n} (Independent / HUC)", defaults={"code": f"{cm.code[:2]}HUC", "region": reg_n})
                    cm.province = huc_p
                elif g.change_type == "DOWNGRADE_LGU":
                    if g.parent_city:
                        cm.is_active = False; cm.psgc_status = f"RETIRED:SUPERSEDED_BY_{pcode}"
                        BarangayTenant.objects.update_or_create(tenant_code=f"BRGY-{pcode.zfill(10)}", defaults={"city_municipality":g.parent_city, "name":g.proposed_name, "is_active":True, "psgc_status":"ACTIVE"})
                    elif cm.lgu_type in ("HUC","ICC"):
                        cm.lgu_type = "CITY"
                        if g.parent_province: cm.province = g.parent_province
                    else:
                        cm.lgu_type = "MUNICIPALITY"
                        if g.parent_province: cm.province = g.parent_province
                elif g.change_type == "ABOLISH_DISSOLVE":
                    cm.is_active = False; cm.psgc_status = "DISSOLVED"
                elif False:
                    cm.lgu_type = "HUC"
                    reg_n = g.target_region or (cm.province.region if cm.province else "Region III")
                    huc_p, _ = Province.objects.get_or_create(name=f"{reg_n} (Independent / HUC)", defaults={"code": f"{cm.code[:2]}HUC", "region": reg_n})
                    cm.province = huc_p
                elif g.parent_province: cm.province = g.parent_province
                cm.save()
        elif g.staged_object_ref.startswith("BRGY:"):
            bid = int(g.staged_object_ref.split(":")[1])
            br = BarangayTenant.objects.filter(id=bid).first()
            if br:
                br.is_active = True; br.psgc_status = "ACTIVE"
                if g.proposed_name: br.name = g.proposed_name
                if g.parent_city: br.city_municipality = g.parent_city
                if g.change_type == "RURAL_TO_URBAN": br.barangay_classification = "URBAN"
                elif g.change_type == "URBAN_TO_RURAL": br.barangay_classification = "RURAL"
                if g.plebiscite_certificate: br.classification_supporting_doc = g.plebiscite_certificate
                br.classification_updated_at = timezone.now(); br.classification_updated_by = stag
                br.save()
        if g.boundary_description.startswith("[ABSORB:") and "]" in g.boundary_description:
            raw_abs = g.boundary_description.split("]", 1)[0].replace("[ABSORB:", "")
            for ac in [x.strip() for x in raw_abs.split(",") if x.strip()]:
                BarangayTenant.objects.filter(tenant_code__icontains=ac).update(is_active=False, psgc_status=f"RETIRED:SUPERSEDED_BY_{pcode}")
                CityMunicipality.objects.filter(code__startswith=ac[:7]).update(is_active=False, psgc_status=f"RETIRED:SUPERSEDED_BY_{pcode}")
        g.status = "OSEC_APPROVED"; g.osec_signature_meta = stag; g.save()
    SystemAuditLog.objects.create(action_type="GEO_"+step.upper(), actor_name=request.user.get_full_name() or request.user.username, actor_role=stag, reference_code=g.request_ref, details=g.proposed_name + " -> " + g.status + " | " + notes)
    return redirect("/?tier=DILG")


def serve_seat_application_proof(request, app_ref):
    from django.http import HttpResponse
    app = SupervisorySeatApplication.objects.filter(application_ref__iexact=app_ref).first()
    if not app:
        return HttpResponse("Application record not found.", status=404)
    if app.proof_pdf_blob:
        resp = HttpResponse(bytes(app.proof_pdf_blob), content_type="application/pdf")
        resp["Content-Disposition"] = f'inline; filename="DILG_Proof_{app.application_ref}.pdf"'
        return resp
    if app.proof_file:
        try:
            data = app.proof_file.read()
            ctype = "application/pdf" if app.proof_file.name.lower().endswith(".pdf") else "application/octet-stream"
            resp = HttpResponse(data, content_type=ctype)
            resp["Content-Disposition"] = f'inline; filename="{app.proof_file.name.split("/")[-1]}"'
            return resp
        except Exception:
            pass
    return HttpResponse("<div style='font-family:sans-serif;max-width:520px;margin:60px auto;padding:22px;border:1px solid #cbd5e1;border-radius:12px;background:#f8fafc'><h3 style='margin:0 0 8px;color:#1e3a8a'>Pre-Migration Ephemeral Attachment</h3><p style='margin:0;color:#475569;font-size:14px;line-height:1.6'>This test application was submitted prior to PostgreSQL PDF persistence, and its temporary container file was cleared during a Render restart. All newly submitted applications store their compiled multi-page PDF permanently in PostgreSQL.</p></div>")

def download_seat_application_pdf(request, app_ref):
    import textwrap
    from django.http import HttpResponse
    app = SupervisorySeatApplication.objects.filter(application_ref__iexact=app_ref).first()
    if not app:
        return HttpResponse("Application record not found.", status=404)
    esc = lambda t: str(t).encode("latin-1", "replace").decode("latin-1").replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    cx = lambda txt, sz, bold=False: max(105, int((595 - len(txt) * sz * (0.54 if bold else 0.50)) / 2))
    txt_op = lambda fnt, sz, x, y, val: f"BT {fnt} {sz} Tf 1 0 0 1 {x} {y} Tm ({esc(val)}) Tj ET"

    h1 = "REPUBLIC OF THE PHILIPPINES"
    h2 = "DEPARTMENT OF THE INTERIOR AND LOCAL GOVERNMENT"
    h3 = "Bureau of Local Government Supervision (BLGS) | Office of the Undersecretary (USLG)"
    h4 = "OFFICIAL SEAT VERIFICATION, ENDORSEMENT & ACTIVATION REPORT"

    ops = [
        "0.118 0.227 0.541 RG 1.8 w 45 752 46 46 re S 0.8 w 48 755 40 40 re S",
        txt_op("/F2", 7.5, 53, 777, "REP. OF"),
        txt_op("/F2", 7.0, 56, 767, "PHILS."),
        "0.118 0.227 0.541 RG 1.8 w 504 752 46 46 re S 0.8 w 507 755 40 40 re S",
        txt_op("/F2", 8.0, 517, 777, "DILG"),
        txt_op("/F2", 7.0, 517, 767, "SEAL"),
        txt_op("/F2", 10, cx(h1, 10, True), 785, h1),
        txt_op("/F2", 11, cx(h2, 11, True), 770, h2),
        txt_op("/F1", 8.5, cx(h3, 8.5, False), 757, h3),
        "0.118 0.227 0.541 RG 1.5 w 45 742 m 550 742 l S",
        txt_op("/F2", 11, cx(h4, 11, True), 722, h4),
    ]

    status_txt = app.get_status_display()
    is_pending = app.status in ("PENDING_REVIEW", "OTP_PENDING")
    badge_bg = "0.996 0.953 0.780" if is_pending else "0.863 0.988 0.906"
    badge_fg = "0.573 0.251 0.055" if is_pending else "0.086 0.396 0.204"
    st_banner = f"STATUS: {status_txt.upper()}"
    ops.append(f"{badge_bg} rg 175 698 245 17 re f {badge_fg} rg")
    ops.append(txt_op("/F2", 8.5, cx(st_banner, 8.5, True), 703, st_banner) + " 0 0 0 rg")

    has_file = bool(app.proof_pdf_blob or app.proof_file)
    role_clean = app.seat_role_title.replace(f"[{app.seat_role_code}]", "").strip()
    psgc_disp = f"{app.jurisdiction_label} (PSGC: {app.psgc_code})" if app.psgc_code and app.psgc_code != "0000000000" else f"{app.jurisdiction_label} (National Apex)"
    contact_disp = f"{app.applicant_email} | {app.applicant_mobile}" if app.applicant_mobile else app.applicant_email
    doc_clean = app.proof_document_type.replace("(Compiled PDF)", "").strip()

    sections = [
        ("1. Application & Status Summary", [
            ("Application Reference:", app.application_ref),
            ("Workflow Status:", status_txt),
            ("Submitted Timestamp:", app.created_at.strftime("%B %d, %Y at %I:%M %p")),
        ]),
        ("2. Jurisdiction & Role Details", [
            ("Governance Tier:", app.get_target_tier_display()),
            ("Official Seat Role:", role_clean),
            ("Tenure Classification:", app.get_tenure_type_display()),
            ("PSGC Jurisdiction:", psgc_disp),
        ]),
        ("3. Applicant & Technical Audit", [
            ("Applicant Legal Name:", app.applicant_full_name),
            ("Contact Information:", contact_disp),
            ("Supporting Documents:", f"{doc_clean} ({'Compiled PDF Attached' if has_file else 'No File Attached'})"),
            ("Forensic Origin Trace:", f"IP {app.client_ip or 'Recorded'} | {app.geolocation_hint or 'Philippines'}"),
        ]),
        ("4. Endorsement & Sign-Off Certification", [
            ("BLGS Endorsement Note:", app.review_notes or "Awaiting BLGS Endorsement"),
            ("USLG Final Approval:", getattr(app, "approved_by", "") or "Awaiting Undersecretary (USLG) Approval"),
        ]),
    ]

    y = 668
    for sec_title, rows in sections:
        ops.append(f"0.933 0.949 0.976 rg 45 {y-5} 505 19 re f 0.118 0.227 0.541 rg")
        ops.append(txt_op("/F2", 10, 52, y, sec_title) + " 0 0 0 rg")
        y -= 21
        for lbl, val in rows:
            wrapped = textwrap.wrap(str(val), width=62) or [""]
            ops.append(txt_op("/F2", 9.5, 58, y, lbl))
            for w_line in wrapped:
                ops.append(txt_op("/F1", 9.5, 205, y, w_line))
                y -= 15
            y -= 3
        y -= 8

    y -= 6
    ops.append(f"0.796 0.835 0.882 RG 0.8 w 45 {y+14} m 550 {y+14} l S")
    ops.append(txt_op("/F2", 9.5, 45, y, "3-TIER SIGN-OFF & INSTITUTIONAL CERTIFICATION"))
    y -= 22
    cols = [
        (45, "Screened By:", "BLGS-LGRD"),
        (220, "Endorsed By:", "Director, BLGS"),
        (395, "Approved By:", "Undersecretary (USLG)"),
    ]
    for x, top_lbl, role_lbl in cols:
        ops.append(txt_op("/F2", 9, x, y, top_lbl))
        ops.append(f"0 0 0 RG 0.9 w {x} {y-42} m {x+150} {y-42} l S")
        ops.append(txt_op("/F2", 9, x, y-55, role_lbl))
        ops.append(txt_op("/F1", 8.5, x, y-68, "Printed Name & Signature"))
        ops.append(txt_op("/F1", 8.5, x, y-81, "Date: __________________"))

    stream = "\n".join(ops).encode("latin-1")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R /F2 6 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream)} >> stream\n".encode("latin-1") + stream + b"\nendstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        b"6 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >> endobj\n",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    xref = [0]
    for o in objs:
        xref.append(len(pdf))
        pdf.extend(o)
    xp = len(pdf)
    pdf.extend(f"xref\n0 {len(xref)}\n0000000000 65535 f \n".encode("latin-1"))
    for off in xref[1:]:
        pdf.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    pdf.extend(f"trailer << /Size {len(xref)} /Root 1 0 R >>\nstartxref\n{xp}\n%%EOF".encode("latin-1"))
    resp = HttpResponse(bytes(pdf), content_type="application/pdf")
    resp["Content-Disposition"] = f'inline; filename="DILG_BIOAS_{app.application_ref}.pdf"'
    return resp
def confirm_official_email(request, token):
    raw_tok, dev_tok, ua_str, client_ip, ip_prefix, dev_hash, is_mobile = _dev_ctx(request)
    inv = OfficialInviteToken.objects.filter(token=token).first()
    prof = BarangayStaffProfile.objects.select_related("user").filter(user__email__iexact=inv.email).order_by("-id").first() if inv else None
    if not inv or not prof:
        return render(request, "governance/activate_official.html", {"error": "Invalid or unrecognized email confirmation token."})
    prof.user.is_active = True
    prof.user.save(update_fields=["is_active"])
    prof.approval_status = "ACTIVE"
    prof.is_term_active = True
    prof.save(update_fields=["approval_status", "is_term_active"])
    ts_str = timezone.localtime(timezone.now()).strftime("%B %d, %Y at %I:%M %p PST")
    try:
        from audit_analytics.models import SystemAuditLog
        SystemAuditLog.objects.create(actor=prof.user, action="DILG_NATIONAL_EMAIL_CONFIRMED", details=f"Confirmed {prof.user.username} ({prof.official_code}) from IP {client_ip} at {ts_str}", ip_address=client_ip)
    except Exception:
        pass
    return render(request, "governance/activate_official.html", {"done_prof": prof, "email_confirmed": True, "audit_ts": ts_str, "audit_ip": client_ip})

def update_supervisory_profile(request):
    from django.shortcuts import redirect
    from django.contrib.auth.decorators import login_required
    if request.method != "POST" or not request.user.is_authenticated:
        return redirect("/")
    sp = getattr(request.user, "staff_profile", None)
    tier = (request.POST.get("tier") or "DILG").strip()
    new_name = (request.POST.get("full_name") or "").strip()
    new_email = (request.POST.get("email") or "").strip().lower()
    new_contact = (request.POST.get("contact_number") or "").strip()
    reason = (request.POST.get("amendment_reason") or "").strip()
    if not sp or not new_name or not new_email or not reason:
        request.session["dilg_action_error"] = "Full Name, Official Email, and Reason for Amendment are required."
        return redirect(f"/?tier={tier}")
    old_name = sp.full_name or ""
    old_email = request.user.email or ""
    old_contact = sp.contact_number or ""
    changes = []
    if new_name != old_name:
        changes.append(f"Name: '{old_name}' -> '{new_name}'")
        sp.full_name = new_name
    if new_email != old_email:
        changes.append(f"Email: '{old_email}' -> '{new_email}'")
        request.user.email = new_email
        request.user.save(update_fields=["email"])
    if new_contact != old_contact:
        changes.append(f"Contact: '{old_contact or 'None'}' -> '{new_contact or 'None'}'")
        sp.contact_number = new_contact
    if not changes:
        request.session["dilg_action_error"] = "No changes detected between current and submitted profile fields."
        return redirect(f"/?tier={tier}")
    sp.save(update_fields=["full_name", "contact_number"])
    _, _, _, client_ip, _, _, _ = _dev_ctx(request)
    SystemAuditLog.objects.create(
        actor_name=sp.full_name or request.user.username,
        actor_role=sp.role or "SUPERVISORY_OFFICIAL",
        action_type="PROFILE_AMENDMENT",
        reference_code=request.user.username,
        details=f"[{sp.official_code or request.user.username}] {' | '.join(changes)} || Reason: {reason} (IP: {client_ip or 'Recorded'})",
    )
    request.session["dilg_action_notice"] = f"Official profile amended and recorded in Paper-Trail Audit Log ({len(changes)} field(s) updated)."
    return redirect(f"/?tier={tier}")


def download_profile_amendment_pdf(request):
    import textwrap
    from django.http import HttpResponse
    if not request.user.is_authenticated:
        return HttpResponse("Unauthorized", status=401)
    sp = getattr(request.user, "staff_profile", None)
    logs = list(SystemAuditLog.objects.filter(reference_code=request.user.username, action_type="PROFILE_AMENDMENT").order_by("-timestamp")[:18])
    esc = lambda t: str(t).encode("latin-1", "replace").decode("latin-1").replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    cx = lambda txt, sz, bold=False: max(105, int((595 - len(txt) * sz * (0.54 if bold else 0.50)) / 2))
    txt_op = lambda fnt, sz, x, y, val: f"BT {fnt} {sz} Tf 1 0 0 1 {x} {y} Tm ({esc(val)}) Tj ET"
    h1 = "REPUBLIC OF THE PHILIPPINES"
    h2 = "DEPARTMENT OF THE INTERIOR AND LOCAL GOVERNMENT"
    h3 = "BIOAS Supervisory Identity & Credential Governance Ledger"
    h4 = "OFFICIAL ACCOUNT AMENDMENT & PAPER-TRAIL AUDIT REPORT"
    ops = [
        "0.118 0.227 0.541 RG 1.8 w 45 752 46 46 re S 0.8 w 48 755 40 40 re S",
        txt_op("/F2", 7.5, 53, 777, "REP. OF"),
        txt_op("/F2", 7.0, 56, 767, "PHILS."),
        "0.118 0.227 0.541 RG 1.8 w 504 752 46 46 re S 0.8 w 507 755 40 40 re S",
        txt_op("/F2", 8.0, 517, 777, "DILG"),
        txt_op("/F2", 7.0, 517, 767, "AUDIT"),
        txt_op("/F2", 10, cx(h1, 10, True), 785, h1),
        txt_op("/F2", 11, cx(h2, 11, True), 770, h2),
        txt_op("/F1", 8.5, cx(h3, 8.5, False), 757, h3),
        "0.118 0.227 0.541 RG 1.5 w 45 742 m 550 742 l S",
        txt_op("/F2", 11, cx(h4, 11, True), 722, h4),
    ]
    y = 692
    ops.append(f"0.933 0.949 0.976 rg 45 {y-5} 505 19 re f 0.118 0.227 0.541 rg")
    ops.append(txt_op("/F2", 10, 52, y, "1. Current Verified Official Seat Credentials") + " 0 0 0 rg")
    y -= 21
    cur_rows = [
        ("Official Code / Username:", f"{getattr(sp, 'official_code', 'N/A')} ({request.user.username})"),
        ("Current Legal Name:", getattr(sp, "full_name", request.user.username)),
        ("Current Official Email:", request.user.email or "Not Set"),
        ("Current Contact Number:", getattr(sp, "contact_number", "") or "Not Set"),
        ("Jurisdiction & Scope:", f"{getattr(sp, 'jurisdiction_level', 'SUPERVISORY')} / {getattr(sp, 'dilg_scope', 'N/A')}"),
    ]
    for lbl, val in cur_rows:
        ops.append(txt_op("/F2", 9.5, 58, y, lbl))
        ops.append(txt_op("/F1", 9.5, 205, y, val))
        y -= 16
    y -= 10
    ops.append(f"0.933 0.949 0.976 rg 45 {y-5} 505 19 re f 0.118 0.227 0.541 rg")
    ops.append(txt_op("/F2", 10, 52, y, f"2. Chronological Paper-Trail Amendment Log ({len(logs)} Record(s))") + " 0 0 0 rg")
    y -= 21
    if not logs:
        ops.append(txt_op("/F1", 9.5, 58, y, "No profile amendments recorded to date. Original seat credentials remain unchanged."))
        y -= 20
    else:
        for lg in logs:
            if y < 135:
                break
            ts = lg.timestamp.strftime("%Y-%m-%d %I:%M %p")
            ops.append(txt_op("/F2", 8.5, 58, y, f"[{ts}] Ref: {lg.reference_code or request.user.username}"))
            y -= 13
            for wl in textwrap.wrap(lg.details, width=82):
                ops.append(txt_op("/F1", 8.5, 66, y, wl))
                y -= 12
            y -= 6
    y = max(110, y - 14)
    ops.append(f"0.796 0.835 0.882 RG 0.8 w 45 {y+14} m 550 {y+14} l S")
    ops.append(txt_op("/F2", 9, 45, y, "Certified Correct By (Incumbent Official):"))
    ops.append(f"0 0 0 RG 0.9 w 45 {y-36} m 245 {y-36} l S")
    ops.append(txt_op("/F2", 9, 45, y-49, getattr(sp, "full_name", request.user.username)))
    ops.append(txt_op("/F1", 8.5, 45, y-62, "Signature over Printed Name / Date"))
    stream = "\n".join(ops).encode("latin-1")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R /F2 6 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream)} >> stream\n".encode("latin-1") + stream + b"\nendstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        b"6 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >> endobj\n",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    xref = [0]
    for o in objs:
        xref.append(len(pdf))
        pdf.extend(o)
    xp = len(pdf)
    pdf.extend(f"xref\n0 {len(xref)}\n0000000000 65535 f \n".encode("latin-1"))
    for off in xref[1:]:
        pdf.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    pdf.extend(f"trailer << /Size {len(xref)} /Root 1 0 R >>\nstartxref\n{xp}\n%%EOF".encode("latin-1"))
    resp = HttpResponse(bytes(pdf), content_type="application/pdf")
    resp["Content-Disposition"] = 'inline; filename="DILG_Profile_PaperTrail_Report.pdf"'
    return resp
def custom_csrf_failure(request, reason=""):
    from django.http import HttpResponse
    return HttpResponse("<!doctype html><html><head><meta charset='utf-8'><title>Refreshing Security Token...</title></head><body style='font-family:sans-serif;display:flex;align-items:center;justify-content:center;height:100vh;background:#f8fafc;color:#0f172a'><div style='background:#fff;padding:24px 28px;border-radius:12px;border:1px solid #cbd5e1;text-align:center;max-width:420px'><h3 style='margin:0 0 8px;color:#1e3a8a'>Session Security Token Refreshed</h3><p style='margin:0 0 14px;font-size:13.5px;color:#475569'>Your security token was rotated after login or inactivity. Returning you to the form automatically...</p><script>setTimeout(function(){window.location.href=document.referrer||'/';},600);</script></div></body></html>", status=403)