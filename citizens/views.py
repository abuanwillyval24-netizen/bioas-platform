from django.views.decorators.clickjacking import xframe_options_sameorigin
import base64
from io import BytesIO
import os
import re
import uuid
import qrcode
from datetime import date
from pathlib import Path
from PIL import Image
from django.core.files.base import ContentFile
from django.http import HttpResponse
from django.template import engines
from governance.models import BarangayTenant
from documents.models import CertificateRequest
from .models import CitizenProfile, Household, CitizenCommunityReport, CitizenSupportingDocument


def make_citizen_qr_uri(payload):
    qr = qrcode.QRCode(box_size=4, border=1)
    qr.add_data(payload)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#111827", back_color="white")
    buf = BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _geo_code(raw_name, fallback="GEN"):
    cleaned = re.sub(r"^(barangay|brgy\.?|city of|municipality of|province of)\s+", "", str(raw_name or "").strip(), flags=re.I)
    words = [w for w in re.split(r"[^A-Za-z0-9]+", cleaned) if w]
    if not words:
        return fallback
    if len(words) >= 2 and len(words.__getitem__(0)) <= 4:
        return "".join(w.__getitem__(0) for w in words[:3]).upper()
    return words.__getitem__(0)[:3].upper()


def generate_national_citizen_id(barangay):
    city = getattr(barangay, "city_municipality", None)
    prov = getattr(city, "province", None)
    p_code = _geo_code(getattr(prov, "name", ""), "NE")
    c_code = _geo_code(getattr(city, "name", ""), "CAB")
    b_code = _geo_code(getattr(barangay, "name", ""), "LAG")
    yr = date.today().year
    prefix = f"{p_code}-{c_code}-{b_code}-{yr}-"
    existing_ids = CitizenProfile.objects.filter(
        barangay=barangay,
        citizen_qr_id__startswith=prefix,
    ).values_list("citizen_qr_id", flat=True)
    max_seq = 0
    import secrets
    for cid in existing_ids:
        tail = cid.replace(prefix, "").strip().split("-")[0]
        if tail.isdigit():
            max_seq = max(max_seq, int(tail))
    chk = secrets.token_hex(2).upper()
    return f"{prefix}{max_seq + 1:05d}-{chk}"


def _compress_under_300kb(raw_bytes, max_bytes=295000):
    if not raw_bytes or len(raw_bytes) <= max_bytes:
        return raw_bytes, None
    im = Image.open(BytesIO(raw_bytes)).convert("RGB")
    im.thumbnail((1280, 1280))
    out = raw_bytes
    for q in (82, 70, 58, 45, 35):
        buf = BytesIO()
        im.save(buf, format="JPEG", quality=q, optimize=True)
        out = buf.getvalue()
        if len(out) <= max_bytes:
            return out, ".jpg"
    return out, ".jpg"


def save_standardized_citizen_files(cit, photo_file=None, doc_files=None, source_channel="SELF_PORTAL", uploaded_by=""):
    cid = cit.citizen_qr_id.strip().upper()
    if photo_file:
        ext = os.path.splitext(photo_file.name).__getitem__(1).lower() or ".png"
        if ext not in (".png", ".jpg", ".jpeg", ".webp"):
            ext = ".png"
        mime = "image/jpeg" if ext in (".jpg", ".jpeg") else ("image/webp" if ext == ".webp" else "image/png")
        photo_bytes, forced_ext = _compress_under_300kb(photo_file.read())
        if forced_ext:
            ext, mime = ".jpg", "image/jpeg"
        if photo_bytes:
            photo_name = f"{cid}_2x2{ext}"
            cit.photo.save(photo_name, ContentFile(photo_bytes), save=False)
            cit.photo_data_uri = f"data:{mime};base64," + base64.b64encode(photo_bytes).decode("ascii")
            cit.save(update_fields=["photo", "photo_data_uri"])

    valid_docs = [f for f in (doc_files or []) if f]
    if valid_docs and (cit.supporting_doc_data_uri or cit.supporting_document):
        for fobj in valid_docs:
            lbl = os.path.splitext(fobj.name).__getitem__(0).replace("_", " ").title() or "Additional Supporting Document"
            append_to_citizen_master_pdf(cit, lbl, fobj, uploader=uploaded_by or cit.full_name, source_channel=source_channel)
        return
    if valid_docs:
        pdf_bytes = None
        img_pages = []
        for fobj in valid_docs:
            fn_low = fobj.name.lower()
            raw = fobj.read()
            if not raw:
                continue
            if fn_low.endswith(".pdf"):
                pdf_bytes = raw
                break
            else:
                try:
                    c_raw, _ = _compress_under_300kb(raw)
                    im = Image.open(BytesIO(c_raw)).convert("RGB")
                    img_pages.append(im)
                except Exception:
                    continue
        if pdf_bytes is None and img_pages:
            out_buf = BytesIO()
            first_im = img_pages.__getitem__(0)
            rest_ims = img_pages.__getitem__(slice(1, None))
            first_im.save(out_buf, format="PDF", resolution=96.0, save_all=True, append_images=rest_ims)
            pdf_bytes = out_buf.getvalue()
        if pdf_bytes:
            std_pdf_name = f"{cid}_supporting_doc.pdf"
            pdf_uri = "data:application/pdf;base64," + base64.b64encode(pdf_bytes).decode("ascii")
            cit.supporting_document.save(std_pdf_name, ContentFile(pdf_bytes), save=False)
            cit.supporting_doc_data_uri = pdf_uri
            cit.save(update_fields=["supporting_document", "supporting_doc_data_uri"])
            CitizenSupportingDocument.objects.create(
                citizen=cit,
                document_title=f"Standardized Supporting Proof ({std_pdf_name})",
                file=ContentFile(pdf_bytes, name=std_pdf_name),
                file_data_uri="",
                source_channel=source_channel,
                uploaded_by=uploaded_by or cit.full_name,
            )

def save_shared_201_fields(citizen, post_data):
    str_fields = (
        "relationship_to_head", "alias_nickname", "gender_identity", "civil_status", "birth_place",
        "citizenship", "religion", "blood_type", "height_cm", "weight_kg", "complexion",
        "house_lot_no", "street_name", "address_line", "current_address", "purok", "residency_status",
        "mobile_number", "email_address", "emergency_contact_name", "emergency_contact_phone", "emergency_contact_relationship",
        "inhabitant_type", "household_head_name", "father_name", "mother_maiden_name", "spouse_name", "education_level", "school_or_course", "grade_year_level",
        "employment_status", "occupation", "secondary_livelihood", "employer_or_business", "employer_address", "monthly_income",
        "philsys_id", "precinct_number", "philhealth_number", "sss_gsis_number", "tin_number", "pagibig_number",
        "osca_id_number", "pwd_id_number", "pwd_disability_type", "solo_parent_id_number", "four_ps_household_id",
        "ofw_country", "ip_group_tribe",
    )
    for f in str_fields:
        if f in post_data:
            setattr(citizen, f, post_data.get(f, "").strip())
    if "years_in_barangay" in post_data:
        try:
            citizen.years_in_barangay = max(0, int(post_data.get("years_in_barangay") or 0))
        except ValueError:
            pass
    bool_fields = (
        "currently_attending_school", "is_registered_voter", "is_senior_citizen", "is_pwd",
        "is_solo_parent", "is_4ps_beneficiary", "is_first_time_jobseeker", "is_ofw", "is_osy_osc",
        "is_indigenous_people", "is_pregnant",
    )
    if "total_household_members" in post_data:
        try: citizen.total_household_members = max(1, int(post_data.get("total_household_members") or 1))
        except ValueError: pass
    if "date_moved_in" in post_data:
        dmi = post_data.get("date_moved_in", "").strip()
        try: citizen.date_moved_in = date.fromisoformat(dmi) if dmi else None
        except ValueError: pass
    import re as _re
    if citizen.street_name:
        citizen.street_name = _re.sub(r",?\s*(Barangay\s+Lagare|Lagare|Cabanatuan\s+City|Nueva\s+Ecija|Philippines|3111).*$", "", citizen.street_name, flags=_re.I).strip(" ,-")
    for mf in ("mobile_number", "emergency_contact_phone"):
        digs = "".join(c for c in (getattr(citizen, mf) or "") if c.isdigit())
        if digs.startswith("63") and len(digs)==12: digs = "0" + digs[2:]
        elif len(digs)==10 and digs.startswith("9"): digs = "0" + digs
        if len(digs)==11: setattr(citizen, mf, f"{digs[:4]}-{digs[4:7]}-{digs[7:11]}")
    if "household_code" in post_data:
        from citizens.models import Household
        hc = post_data.get("household_code", "").strip().upper()
        if hc:
            hh_obj, _ = Household.objects.get_or_create(barangay=citizen.barangay, household_code=hc, defaults={"household_head_name": citizen.household_head_name or citizen.full_name, "purok": citizen.purok or "Purok I", "address_line": citizen.address_line or ""})
            citizen.household = hh_obj
        else:
            citizen.household = None
    if not citizen.household:
        from citizens.models import Household
        hh = None
        if citizen.household_head_name:
            hh = Household.objects.filter(barangay=citizen.barangay, household_head_name__icontains=citizen.household_head_name.strip()).first()
        if not hh and citizen.shared_contact_matches:
            for m in citizen.shared_contact_matches:
                if m.household:
                    hh = m.household; break
        if hh:
            citizen.household = hh
    if citizen.sex == "MALE": citizen.is_pregnant = False
    for bf in bool_fields:
        setattr(citizen, bf, post_data.get(bf) in ("1", "on", "true", "True"))


from django.views.decorators.cache import never_cache


@never_cache
def citizen_portal(request):
    if request.session.get("citizen_auth_id") and not request.GET.get("logout"):
        return redirect("/citizen-home/")
    import random, re
    from django.http import JsonResponse
    from django.contrib.auth.hashers import make_password
    from django.core.mail import send_mail
    from django.conf import settings as dj_settings

    if request.GET.get("check_username") is not None:
        u_q = request.GET.get("check_username", "").strip().lower()
        if len(u_q) < 4 or not re.match(r"^[a-z][a-z0-9._]{3,29}$", u_q):
            return JsonResponse({"available": False, "message": "Must start with a letter (4-30 chars: letters, numbers, . or _ only)."})
        taken = CitizenProfile.objects.filter(portal_username__iexact=u_q).exists()
        return JsonResponse({"available": not taken, "message": "Username is already taken." if taken else "Username is available!"})

    if request.GET.get("icn"):
        request.session["bioas_walkin_icn"] = request.GET.get("icn", "").strip().upper()
    if request.GET.get("icn"):
        request.session["bioas_walkin_icn"] = request.GET.get("icn", "").strip().upper()
    barangays = BarangayTenant.objects.select_related("city_municipality__province").all()
    active_barangay = barangays.first()
    submitted_citizen = None
    submitted_email = ""
    wizard_step = "STEP1"
    error, ack_notice = "", ""
    draft = request.session.get("bioas_signup_draft") or {}

    if request.method == "POST" and active_barangay:
        w_act = request.POST.get("wizard_action", "STEP1_SEND_OTP")
        if w_act == "STEP1_BACK":
            wizard_step = "STEP1"
        elif w_act == "STEP1_SEND_OTP":
            b_id = request.POST.get("barangay_id") or str(active_barangay.id)
            target_brgy = barangays.filter(id=b_id).first() or active_barangay
            uname = request.POST.get("portal_username", "").strip().lower()
            pw1 = request.POST.get("portal_password", "")
            pw2 = request.POST.get("confirm_password", "")
            em = request.POST.get("email_address", "").strip()
            mob_raw = request.POST.get("mobile_number", "").strip()
            mob_d = "".join(c for c in mob_raw if c.isdigit())
            if mob_d.startswith("63") and len(mob_d)==12: mob_d = "0" + mob_d[2:]
            elif len(mob_d)==10 and mob_d.startswith("9"): mob_d = "0" + mob_d
            from django.utils import timezone as _tz
            from datetime import timedelta as _td
            is_walkin = bool(request.session.get("bioas_walkin_icn") or request.POST.get("icn_code"))
            em_cnt = CitizenProfile.objects.filter(email_address__iexact=em).count() if em else 0
            mob_cnt = CitizenProfile.objects.filter(mobile_number__icontains=mob_d[-9:]).count() if len(mob_d)>=9 else 0
            day_cnt = CitizenProfile.objects.filter(created_at__gte=_tz.now()-_td(hours=24), email_address__iexact=em).count() if em else 0
            if not is_walkin and (em_cnt >= 5 or mob_cnt >= 5):
                error = "Shared Household Contact Limit (Max 5 family members per email/mobile) reached. For additional household members, please visit the Barangay Hall Walk-In Desk."
            elif not is_walkin and (day_cnt >= 2 or len([x for x in request.session.get("bioas_24h_signups", []) if x > _tz.now().timestamp() - 86400]) >= 2):
                error = "Anti-Spam Security Limit: Maximum of 2 online self-registrations allowed per contact/device within 24 hours. Please try again tomorrow or visit the Barangay Hall."
            if error:
                return render(request, "governance/citizen_portal.html", {"barangays": barangays, "active_barangay": target_brgy, "error": error, "wizard_step": "STEP1", "draft": request.POST})
            draft = {
                "barangay_id": target_brgy.id,
                "last_name": request.POST.get("last_name", "").strip(),
                "first_name": request.POST.get("first_name", "").strip(),
                "middle_name": request.POST.get("middle_name", "").strip(),
                "suffix": request.POST.get("suffix", "").strip(),
                "alias_nickname": request.POST.get("alias_nickname", "").strip(),
                "sex": request.POST.get("sex", "").strip(),
                "civil_status": request.POST.get("civil_status", "SINGLE").strip(),
                "birth_date": request.POST.get("birth_date", "").strip(),
                "purok": request.POST.get("purok", "").strip(),
                "address_line": request.POST.get("address_line", "").strip(), "current_address": request.POST.get("current_address", "").strip(),
                "email_address": em,
                "mobile_number": request.POST.get("mobile_number", "").strip(),
                "portal_username": uname,
                "agree_terms": bool(request.POST.get("agree_terms_privacy")),
            }
            if not (draft["last_name"] and draft["first_name"] and draft["birth_date"] and draft["purok"] and draft["address_line"] and em and draft["mobile_number"]):
                error = "Please complete all required personal and contact fields."
            elif len(uname) < 4 or CitizenProfile.objects.filter(portal_username__iexact=uname).exists():
                error = "Please choose a valid, available Portal Username (at least 4 characters)."
            elif not re.match(r"^(?=.*[a-z])(?=.*[A-Z])(?=.*[0-9])(?=.*[^A-Za-z0-9]).{8,}$", pw1):
                error = "Password must be at least 8 characters with 1 uppercase letter, 1 lowercase letter, 1 number, and 1 special character."
            elif pw1 != pw2:
                error = "Password and Confirm Password do not match."
            elif not draft["agree_terms"]:
                error = "You must agree to the Data Privacy Policy and Terms of Use before proceeding."
            else:
                otp_code = f"{random.randint(100000, 999999)}"
                draft["password_hash"] = make_password(pw1)
                draft["otp_code"] = otp_code
                draft["otp_verified"] = False
                request.session["bioas_signup_draft"] = draft
                try:
                    send_mail(
                        subject=f"[{target_brgy.name}] Citizen Registration 6-Digit Verification OTP",
                        message=f"Good day {draft['first_name']} {draft['last_name']},\n\nYour 6-digit One-Time Password (OTP) to verify your email for BIOAS Citizen Registration is:\n\n{otp_code}\n\nEnter this code on the verification screen to continue.",
                        from_email=getattr(dj_settings, "DEFAULT_FROM_EMAIL", None),
                        recipient_list=[em],
                        fail_silently=False,
                    )
                except Exception as mail_err:
                    print("BIOAS_SIGNUP_OTP_EMAIL_ERROR:", repr(mail_err))
                wizard_step = "STEP2A"
                ack_notice = f"A 6-digit verification OTP has been sent to {em}. Please enter it below to verify your email."
        elif w_act == "STEP2A_RESEND_OTP" and draft:
            otp_code = f"{random.randint(100000, 999999)}"
            draft["otp_code"] = otp_code
            request.session["bioas_signup_draft"] = draft
            target_brgy = barangays.filter(id=draft.get("barangay_id")).first() or active_barangay
            try:
                send_mail(
                    subject=f"[{target_brgy.name}] New 6-Digit Verification OTP",
                    message=f"Good day {draft.get('first_name', '')},\n\nYour new 6-digit verification OTP is: {otp_code}",
                    from_email=getattr(dj_settings, "DEFAULT_FROM_EMAIL", None),
                    recipient_list=[draft.get("email_address", "")],
                    fail_silently=False,
                )
            except Exception as mail_err:
                print("BIOAS_SIGNUP_RESEND_OTP_ERROR:", repr(mail_err))
            wizard_step = "STEP2A"
            ack_notice = f"A fresh 6-digit verification OTP has been resent to {draft.get('email_address', '')}."
        elif w_act == "STEP2A_VERIFY_OTP" and draft:
            entered = request.POST.get("otp_code", "").strip()
            if not entered or entered != draft.get("otp_code"):
                error = "Invalid 6-digit OTP code. Please check your email or click Resend Code."
                wizard_step = "STEP2A"
            else:
                draft["otp_verified"] = True
                request.session["bioas_signup_draft"] = draft
                wizard_step = "STEP2B"
                ack_notice = "Email verified successfully! Please upload your 2x2 Official Photo and Supporting Document to finish."
        elif w_act == "STEP2B_COMPLETE_SIGNUP" and draft and draft.get("otp_verified"):
            target_brgy = barangays.filter(id=draft.get("barangay_id")).first() or active_barangay
            if CitizenProfile.objects.filter(barangay=target_brgy, status="PENDING_APPROVAL", is_archived=False).count() >= 150:
                error = "The Barangay online verification queue is temporarily full (150 pending applications). Please visit the Barangay Hall Walk-In Desk."
                return render(request, "governance/citizen_portal.html", {"barangays": barangays, "active_barangay": active_barangay, "wizard_step": "STEP2", "draft": draft, "error": error})
            raw_sex = draft.get("sex", "MALE").upper()
            norm_sex = "FEMALE" if ("FEMALE" in raw_sex or raw_sex.startswith("F")) else "MALE"
            g_id = raw_sex if raw_sex in ("LGBTQ_MALE", "LGBTQ_FEMALE") else norm_sex
            from django.db import transaction
            submitted_email = draft.get("email_address", "")
            dup_exists = CitizenProfile.objects.filter(barangay=target_brgy, first_name__iexact=draft["first_name"].strip(), last_name__iexact=draft["last_name"].strip(), birth_date=date.fromisoformat(draft["birth_date"])).exists() or CitizenProfile.objects.filter(portal_username__iexact=draft["portal_username"].strip()).exists()
            if dup_exists:
                error = "Duplicate registration blocked: A citizen profile with the same Full Name & Birthdate or Username already exists in the registry."
                wizard_step = "STEP2B"
            else:
              with transaction.atomic():
                    submitted_citizen = CitizenProfile.objects.create(
                        barangay=target_brgy,
                        citizen_qr_id=generate_national_citizen_id(target_brgy),
                        last_name=draft["last_name"],
                        first_name=draft["first_name"],
                        middle_name=draft.get("middle_name", ""),
                        suffix=draft.get("suffix", ""),
                        alias_nickname=draft.get("alias_nickname", ""),
                        sex=norm_sex,
                        gender_identity=g_id,
                        birth_date=date.fromisoformat(draft["birth_date"]),
                        civil_status=draft.get("civil_status", "SINGLE"),
                        address_line=draft["address_line"], current_address=draft.get("current_address", "") or draft["address_line"],
                        purok=draft["purok"],
                        mobile_number=draft["mobile_number"],
                        email_address=submitted_email,
                        data_privacy_consent=True,
                        portal_username=draft["portal_username"],
                        portal_password_hash=draft["password_hash"],
                        encoded_by="Citizen Self-Registration Portal",
                        status="PENDING_APPROVAL",
                    )
                    save_standardized_citizen_files(
                        submitted_citizen,
                        photo_file=request.FILES.get("photo"),
                        doc_files=request.FILES.getlist("supporting_document"),
                        source_channel="PORTAL_SIGNUP",
                        uploaded_by=submitted_citizen.full_name,
                    )
                    if submitted_email:
                        try:
                            send_mail(
                                subject=f"[{target_brgy.name}] BIOAS Registration Received ? Ref ID: {submitted_citizen.citizen_qr_id}",
                                message=(
                                    f"Mabuhay {submitted_citizen.full_name}!\n\n"
                                    f"Your Citizen 201 Registration for {target_brgy.name} has been received and is currently PENDING OFFICIAL BARANGAY VERIFICATION.\n\n"
                                    f"Please save your permanent Citizen Reference Number for future sign-ins and Barangay transactions:\n"
                                    f"? Reference ID: {submitted_citizen.citizen_qr_id}\n"
                                    f"? Portal Username: {submitted_citizen.portal_username}\n"
                                    f"? Status: Pending Official Barangay Verification\n\n"
                                    f"You can sign in anytime at the BIOAS Portal using your Reference ID, Username, and Password to check your verification status or update your documents.\n\n"
                                    f"? {target_brgy.name} Digital Governance Desk"
                                ),
                                from_email=getattr(dj_settings, "DEFAULT_FROM_EMAIL", "noreply@bioas.gov.ph"),
                                recipient_list=[submitted_email],
                                fail_silently=True,
                            )
                        except Exception:
                            pass
                    icn_val = (request.POST.get("icn_code") or request.session.pop("bioas_walkin_icn", "")).strip().upper()
                    if icn_val:
                        from governance.models import WalkInIncidentTicket; from audit_analytics.models import SystemAuditLog
                        tkt = WalkInIncidentTicket.objects.filter(icn_code=icn_val, status="OPEN").first()
                        if tkt:
                            tkt.linked_citizen_qr = submitted_citizen.citizen_qr_id
                            tkt.save(update_fields=["linked_citizen_qr"])
                            submitted_citizen.encoded_by = f"Walk-In Desk (ICN: {icn_val}) ? Facilitated by {tkt.created_by_name}"
                            submitted_citizen.save(update_fields=["encoded_by"])
                            SystemAuditLog.objects.create(barangay=target_brgy, action_type="PORTAL_SYNC_APPROVED", actor_name=tkt.created_by_name, actor_role=tkt.created_by_role or "OFFICIAL", reference_code=submitted_citizen.citizen_qr_id, details=f"Walk-In registration completed under {icn_val} for {submitted_citizen.full_name}.")
                    request.session.pop("bioas_signup_draft", None)
                    wizard_step = "STEP2C"
                    ack_notice = f"Registration submitted! Your Reference Citizen ID ({submitted_citizen.citizen_qr_id}) is now staged for Barangay 201 Verification."

    html_path = Path(__file__).resolve().parent.parent / "bioas_core" / "templates" / "governance" / "portal.html"
    template = engines["django"].from_string(html_path.read_text(encoding="utf-8"))
    return HttpResponse(template.render({
        "barangays": barangays,
        "active_barangay": active_barangay,
        "submitted_citizen": submitted_citizen,
        "submitted_email": submitted_email,
        "privacy_policy_tpl": __import__("governance.models", fromlist=["OfficialFormTemplate"]).OfficialFormTemplate.objects.filter(barangay=active_barangay, category="DATA_PRIVACY_POLICY").first() if active_barangay else None,
        "wizard_step": wizard_step,
        "draft": draft,
        "error": error,
        "ack_notice": ack_notice,
    }, request))


@never_cache
def citizen_home(request):
    from django.contrib.auth.hashers import check_password, make_password
    from audit_analytics.models import SystemAuditLog
    import random
    qr_id = (request.POST.get("qr_id") or request.GET.get("qr_id") or "").strip().upper()
    login_username = (request.POST.get("portal_username") or "").strip().lower()
    rec_qr_id = (request.POST.get("rec_qr_id") or "").strip().upper()
    rec_email = (request.POST.get("rec_email") or "").strip()
    _flash_n = request.session.pop("bioas_flash_notice", "")
    active_tab = ""
    otp_stage, notice, error, citizen, is_flash_notice = "", _flash_n, "", None, bool(_flash_n)
    if request.session.get("citizen_auth_id") and not request.GET.get("logout"):
        citizen = CitizenProfile.objects.select_related("barangay", "household").filter(id=request.session["citizen_auth_id"]).first()
        for k in list(request.session.keys()):
            if "otp" in k.lower():
                request.session.pop(k, None)
    top_act = request.POST.get("action") if request.method == "POST" else ""
    if top_act == "CITIZEN_LOGIN":
        cand = CitizenProfile.objects.select_related("barangay", "household").filter(portal_username__iexact=login_username).first() if login_username else None
        if not cand or not cand.portal_password_hash or not check_password(request.POST.get("portal_password", ""), cand.portal_password_hash):
            error = "Invalid Portal Username or Password. Try again or use Forgot Password below."
        else:
            request.session["citizen_auth_id"] = cand.id
            citizen = cand
    elif top_act == "SEND_RECOVERY_OTP":
        import time
        from django.db.models import Q
        q_em = Q(email_address__iexact=rec_email) | Q(recovery_email__iexact=rec_email)
        cands = list(CitizenProfile.objects.filter(q_em).order_by("-id")[:5]) if rec_email else []
        otp_stage = "VERIFY"
        if cands:
            code = str(random.randint(100000, 999999))
            request.session["citizen_otp_code"] = code
            request.session["citizen_otp_cids"] = [c.id for c in cands]
            request.session["citizen_otp_choices"] = [{"qr": c.citizen_qr_id, "user": c.portal_username or "", "name": c.full_name} for c in cands]
            request.session["citizen_otp_expires"] = int(time.time()) + 300
            request.session["citizen_otp_attempts"] = 0
            acct_txt = chr(10).join(f"- {c.full_name} | Ref: {c.citizen_qr_id} | User: {c.portal_username}" for c in cands)
            try:
                from django.core.mail import send_mail
                from django.conf import settings as djs
                send_mail(f"[{cands[0].barangay.name}] Account Recovery OTP: {code}", f"Accounts:{chr(10)}{acct_txt}{chr(10)}OTP (5 mins): {code}", getattr(djs, "DEFAULT_FROM_EMAIL", None), [rec_email], fail_silently=False)
            except Exception as me:
                print("OTP_MAIL_ERR:", repr(me))
        notice = "6-digit OTP and account credentials sent to your email! Enter the OTP and your new password below."
    elif top_act == "RESET_PASSWORD_OTP":
        import time, re, hashlib, secrets
        from governance.models import TrustedLoginDevice
        from audit_analytics.models import SystemAuditLog
        exp_t = request.session.get("citizen_otp_expires", 0)
        att_n = request.session.get("citizen_otp_attempts", 0)
        cids = request.session.get("citizen_otp_cids") or []
        t_ref = re.sub(r"[\u2010-\u2015\s]+", "-", request.POST.get("target_ref_or_user", "").strip()).strip("-").upper()
        new_pw = request.POST.get("new_password", "").strip()
        if not request.session.get("citizen_otp_code") or time.time() > exp_t:
            error, otp_stage = "Your 6-digit OTP expired (5-minute limit). Please request a new OTP.", "VERIFY"
        elif att_n >= 5:
            error, otp_stage = "Maximum 5 OTP attempts exceeded. Please request a new OTP.", "VERIFY"
        elif request.POST.get("otp_code", "").strip() != request.session.get("citizen_otp_code"):
            request.session["citizen_otp_attempts"] = att_n + 1
            error, otp_stage = f"Invalid 6-digit OTP ({4 - att_n} attempt(s) left).", "VERIFY"
        elif not re.match(r"^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[^A-Za-z0-9]).{8,}$", new_pw):
            error, otp_stage = "Password needs 8+ chars, Uppercase, Lowercase, Number & Symbol.", "VERIFY"
        else:
            qs_c = CitizenProfile.objects.filter(id__in=cids)
            cand = (qs_c.filter(citizen_qr_id__iexact=t_ref).first() or qs_c.filter(portal_username__iexact=t_ref).first()) if t_ref else (qs_c.first() if qs_c.count() == 1 else None)
            if not cand:
                error, otp_stage = "Please select or enter which Citizen Account you are resetting.", "VERIFY"
            else:
                cand.portal_password_hash = make_password(new_pw)
                cand.save(update_fields=["portal_password_hash"])
                for k in ("citizen_otp_code","citizen_otp_cids","citizen_otp_choices","citizen_otp_expires","citizen_otp_attempts"): request.session.pop(k, None)
                request.session["citizen_auth_id"] = cand.id
                request.session["bioas_flash_notice"] = f"Account recovered & password updated! Welcome back, {cand.full_name} ({cand.portal_username or cand.citizen_qr_id})."
                dtok = request.COOKIES.get("bioas_dev_tok") or secrets.token_urlsafe(32)
                uas = request.META.get("HTTP_USER_AGENT", "")[:160]
                dh = hashlib.sha256(f"{dtok}|{uas[:80]}".encode("utf-8")).hexdigest()
                TrustedLoginDevice.objects.update_or_create(account_key=f"CIT:{cand.id}", device_token_hash=dh, defaults={"device_label": uas, "ip_prefix": "RECOVERED"})
                SystemAuditLog.objects.create(barangay=cand.barangay, action_type="CITIZEN_ACCOUNT_RECOVERED", actor_name=cand.full_name, actor_role="Citizen Recovery (Email OTP)", reference_code=cand.citizen_qr_id, details="Recovered account via Email OTP.")
                resp = redirect("/citizen-home/")
                resp.set_cookie("bioas_dev_tok", dtok, max_age=7776000, httponly=True, samesite="Lax")
                return resp
    elif top_act == "RECOVER_VIA_SECRET_QA":
        import re
        from django.core.cache import cache
        r_qr = re.sub(r"[\u2010-\u2015\s]+", "-", request.POST.get("rec_qr_id", "").strip()).strip("-").upper()
        r_un = request.POST.get("rec_username", "").strip()
        r_sq = request.POST.get("security_question", "").strip()
        r_sa = request.POST.get("security_answer", "").strip()
        bf_k = f"bioas_sqa_bf:{r_qr}:{r_un.lower()}"
        if cache.get(bf_k, 0) >= 5:
            error = "Too many failed Secret Question attempts. Wait 15 minutes or use Email OTP."
        else:
            cand = CitizenProfile.objects.filter(citizen_qr_id__iexact=r_qr, portal_username__iexact=r_un).first() if (r_qr and r_un) else None
            saved_a = (cand.get_security_answer() if cand else "").strip()
            if not cand or not cand.security_question or not saved_a or cand.security_question != r_sq or saved_a.lower() != r_sa.lower():
                cache.set(bf_k, cache.get(bf_k, 0) + 1, 900)
                error = "Reference Number, Username, Secret Question, or Secret Answer did not match."
            else:
                cache.delete(bf_k)
                request.session["sqa_verified_cid"] = cand.id
                otp_stage = "SECRET_QA_RESET"
                notice = f"Identity verified for {cand.full_name}! Set your new strong password below."
    elif top_act == "RESET_PASSWORD_SECRET_QA":
        import re, hashlib, secrets
        from django.db.models import Q
        from governance.models import TrustedLoginDevice
        from audit_analytics.models import SystemAuditLog
        cid_v = request.session.get("sqa_verified_cid")
        new_pw = request.POST.get("new_password", "").strip()
        cfm_pw = request.POST.get("confirm_password", "").strip()
        new_em = request.POST.get("new_email", "").strip().lower()
        cand = CitizenProfile.objects.filter(id=cid_v).first() if cid_v else None
        if not cand:
            error = "Recovery session expired. Please verify your Secret Question again."
        elif new_pw != cfm_pw:
            error, otp_stage = "Passwords do not match.", "SECRET_QA_RESET"
        elif not re.match(r"^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[^A-Za-z0-9]).{8,}$", new_pw):
            error, otp_stage = "Password needs 8+ chars, Uppercase, Lowercase, Number & Symbol.", "SECRET_QA_RESET"
        elif new_em and CitizenProfile.objects.filter(Q(email_address__iexact=new_em)|Q(recovery_email__iexact=new_em)).exclude(id=cand.id).count() >= 5:
            error, otp_stage = f"Email {new_em} already reached the 5-account limit.", "SECRET_QA_RESET"
        else:
            cand.portal_password_hash = make_password(new_pw)
            up_f = ["portal_password_hash"]
            if new_em:
                cand.email_address = new_em
                up_f.append("email_address")
            cand.save(update_fields=up_f)
            request.session.pop("sqa_verified_cid", None)
            request.session["citizen_auth_id"] = cand.id
            dtok = request.COOKIES.get("bioas_dev_tok") or secrets.token_urlsafe(32)
            uas = request.META.get("HTTP_USER_AGENT", "")[:160]
            dh = hashlib.sha256(f"{dtok}|{uas[:80]}".encode("utf-8")).hexdigest()
            TrustedLoginDevice.objects.update_or_create(account_key=f"CIT:{cand.id}", device_token_hash=dh, defaults={"device_label": uas, "ip_prefix": "RECOVERED"})
            SystemAuditLog.objects.create(barangay=cand.barangay, action_type="CITIZEN_ACCOUNT_RECOVERED", actor_name=cand.full_name, actor_role="Citizen Recovery (Secret Q&A)", reference_code=cand.citizen_qr_id, details="Recovered account via Secret Question.")
            citizen, notice = cand, f"Password reset via Secret Question! Signed in as {cand.portal_username or cand.citizen_qr_id}."
    else:
        if request.GET.get("logout") == "1":
            request.session.pop("citizen_auth_id", None)
            request.session.pop("bioas_2fa_pending", None)
            request.session.flush()
            return redirect("/login/?role=CITIZEN")
        auth_cid = request.session.get("citizen_auth_id")
        if auth_cid:
            citizen = CitizenProfile.objects.select_related("barangay", "household").filter(id=auth_cid, is_archived=False).first()

    if not citizen and not otp_stage and request.method == "GET" and request.GET.get("recover") != "1":
        return redirect("/login/?role=CITIZEN")
    if qr_id and not citizen:
        error = f"Citizen QR ID '{qr_id}' not found."
    elif citizen and citizen.status == "PENDING_APPROVAL":
        error = "Account Status: Pending Administrator Approval. You will receive access within 24 hours once verified by the Barangay Secretary."
        citizen = None
    elif citizen and citizen.status == "REJECTED_RETURNED":
        error = f"Application Returned for Revision ? Reason: {citizen.rejection_reason or 'Incomplete or unverified supporting documents'}. Please fix your details or re-upload a clear 2x2 Photo / Supporting Document below and click Save to resubmit for 201 verification."
    elif citizen and citizen.status != "ACTIVE_RESIDENT":
        error = f"Account Status: {citizen.get_status_display()}."
        citizen = None


    if request.method == "POST" and citizen:
        if citizen.status != "ACTIVE_RESIDENT" and request.POST.get("action") not in ("UNLOCK_STAGING_EDIT", "RESUBMIT_201_APPLICATION", "CHANGE_PASSWORD"):
            return redirect("/citizen-home/")
        act = request.POST.get("action")
        if act == "REQUEST_BLOTTER_WITHDRAWAL":
            from django.utils import timezone
            from blotter.models import BlotterCase, BlotterInternalAnnex
            bid = (request.POST.get("blotter_id") or "").strip()
            w_reason = (request.POST.get("withdrawal_reason") or "").strip()
            vol_ok = request.POST.get("voluntary_confirm") == "1"
            bc_w = BlotterCase.objects.filter(id=bid, complainant_citizen=citizen).first() if bid.isdigit() else None
            if not bc_w:
                error = "Case not found or you are not the complainant on record."
            elif bc_w.stage in ("SETTLED_AMICABLE", "RESOLVED_INFORMAL", "DISMISSED_INFORMAL", "CFA_ISSUED", "CLOSED_ARCHIVED"):
                error = "This case is already closed or archived and can no longer be withdrawn."
            elif not vol_ok or not w_reason:
                error = "Please provide your withdrawal reason and confirm that your desistance is completely voluntary."
            else:
                ts = timezone.localtime().strftime("%Y-%m-%d %I:%M %p")
                uf = request.FILES.get("desistance_file")
                if uf:
                    rb = uf.read(); uf.seek(0)
                    BlotterInternalAnnex.objects.create(
                        blotter_case=bc_w,
                        title=f"Complainant Affidavit of Desistance / Withdrawal - {uf.name}"[:160],
                        file=uf,
                        file_data=rb,
                        content_type=getattr(uf, "content_type", "") or "application/octet-stream",
                        uploaded_by=f"{citizen.full_name} (Complainant Portal)",
                    )
                bc_w.reopen_reason = ((bc_w.reopen_reason or "") + f"\n[WITHDRAWAL_REQUESTED] {ts} by {citizen.full_name}: {w_reason}").strip()
                bc_w.narrative_summary = (bc_w.narrative_summary or "") + f"\n\n[Complainant Withdrawal / Desistance Requested - {ts} via Citizen Portal]: {w_reason}" + (f" (Attached: {uf.name})" if uf else "")
                bc_w.save(update_fields=["reopen_reason", "narrative_summary", "updated_at"])
                request.session["bioas_flash_notice"] = f"Withdrawal / Desistance request submitted for {bc_w.case_number}. The Lupon Secretary will verify your voluntary desistance and lift any clearance hold."
                return redirect("/citizen-home/")
        if act == "UNLOCK_STAGING_EDIT" and citizen.status == "REJECTED_RETURNED":
            from django.contrib.auth.hashers import check_password
            if check_password(request.POST.get("verify_password", ""), citizen.portal_password_hash):
                request.session[f"stg_unlocked_{citizen.id}"] = True
                notice = "Security verified! Your 201 revision fields and attachments are now unlocked for editing."
            else:
                error = "Incorrect password. Please re-enter your portal password to unlock editing."
        elif act == "RESUBMIT_201_APPLICATION" and citizen.status == "REJECTED_RETURNED":
            from django.core.mail import send_mail
            from django.conf import settings as dj_settings
            if not request.session.get(f"stg_unlocked_{citizen.id}"):
                error = "Security lock active: Click 'Edit My Profile' and verify your password first."
            elif request.POST.get("privacy_agree") != "1":
                error = "Please check the Data Privacy Agreement (RA 10173) box before submitting."
            else:
                for fld in ("last_name", "first_name", "middle_name", "suffix", "sex", "civil_status", "purok", "address_line", "current_address", "mobile_number", "email_address", "occupation"):
                    val = request.POST.get(fld, "").strip()
                    if val or fld in ("middle_name", "suffix", "current_address", "occupation"):
                        setattr(citizen, fld, val)
                if request.POST.get("birth_date"):
                    citizen.birth_date = date.fromisoformat(request.POST.get("birth_date"))
                if request.POST.get("clear_photo") == "1":
                    citizen.photo_data_uri = ""
                    if citizen.photo:
                        citizen.photo.delete(save=False)
                if request.POST.get("clear_supporting_doc") == "1":
                    citizen.supporting_doc_data_uri = ""
                    if citizen.supporting_document:
                        citizen.supporting_document.delete(save=False)
                    citizen.repository_docs.all().delete()
                citizen.status = "PENDING_APPROVAL"
                citizen.rejection_remarks = ""
                citizen.save()
                save_standardized_citizen_files(citizen, photo_file=request.FILES.get("photo"), doc_files=request.FILES.getlist("supporting_document"), source_channel="PORTAL_RESUBMIT", uploaded_by=citizen.full_name)
                request.session.pop(f"stg_unlocked_{citizen.id}", None)
                if citizen.email_address:
                    try:
                        send_mail(subject=f"[{citizen.barangay.name}] Revised 201 Application Resubmitted ? Ref: {citizen.citizen_qr_id}", message=f"Mabuhay {citizen.full_name}!\n\nYour revised 201 registration ({citizen.citizen_qr_id}) has been resubmitted and is now WAITING FOR OFFICIAL BARANGAY APPROVAL.\n\nYou will be notified once verified.\n? {citizen.barangay.name}", from_email=getattr(dj_settings, "DEFAULT_FROM_EMAIL", "noreply@bioas.gov.ph"), recipient_list=[citizen.email_address], fail_silently=True)
                    except Exception:
                        pass
                notice = f"Application ({citizen.citizen_qr_id}) resubmitted! Confirmation email sent. Your account is now locked in Waiting for Approval mode until verified by the Barangay Secretary."
        if act == "UPDATE_201_PROFILE":
            save_shared_201_fields(citizen, request.POST)
            citizen.save()
            ph_f = request.FILES.get("photo")
            up_docs = [f for f in request.FILES.getlist("supporting_document") if f]
            msgs = ["201 Master File Updated!"]
            if ph_f:
                if not citizen.can_change_photo_now:
                    from django.utils import timezone
                    lk_dt = timezone.localtime(citizen.next_allowed_photo_change).strftime("%B %d, %Y")
                    error = f"Your official 2x2 photo is locked until {lk_dt} (1 change allowed per quarter)."
                else:
                    try:
                        normalize_official_2x2_photo(citizen, ph_f)
                        msgs.append("Your 2x2 photo has been submitted and is now pending Barangay Secretary approval.")
                    except Exception as pe:
                        error = f"2x2 Photo Error: {pe}"
            if up_docs and not error:
                d_cat = request.POST.get("doc_category", "").strip() or "Supporting Document"
                d_lbl = request.POST.get("doc_label", "").strip()
                if not d_lbl:
                    error = "Please enter a Document Label / Description before uploading supporting files."
                else:
                    for df in up_docs:
                        pg_n, tot_n = append_to_citizen_master_pdf(citizen, f"{d_cat} — {d_lbl}", df, uploader=citizen.full_name, source_channel="SELF_PORTAL")
                    msgs.append(f"Document '{d_cat} — {d_lbl}' uploaded and merged into your Barangay Vault (Page {pg_n} of {tot_n}).")
            if not error:
                request.session["bioas_201_unlocked"] = False
                notice = " ".join(msgs)
        elif act == "LEGACY_UPDATE_201_PROFILE":
            citizen.birth_place = request.POST.get("birth_place", citizen.birth_place).strip()
            citizen.religion = request.POST.get("religion", citizen.religion).strip()
            citizen.blood_type = request.POST.get("blood_type", citizen.blood_type).strip()
            citizen.height_cm = request.POST.get("height_cm", citizen.height_cm).strip()
            citizen.weight_kg = request.POST.get("weight_kg", citizen.weight_kg).strip()
            citizen.complexion = request.POST.get("complexion", citizen.complexion).strip()
            g_self = request.POST.get("gender_identity", citizen.gender_identity).strip()
            if g_self in ("MALE", "FEMALE", "LGBTQ_MALE", "LGBTQ_FEMALE", "NON_BINARY"):
                citizen.gender_identity = g_self
            citizen.civil_status = request.POST.get("civil_status", citizen.civil_status)
            citizen.address_line = request.POST.get("address_line", citizen.address_line).strip()
            citizen.current_address = request.POST.get("current_address", citizen.current_address).strip()
            citizen.purok = request.POST.get("purok", citizen.purok).strip() or "Purok I"
            citizen.residency_status = request.POST.get("residency_status", citizen.residency_status)
            try:
                citizen.years_in_barangay = max(0, int(request.POST.get("years_in_barangay", citizen.years_in_barangay) or 0))
            except ValueError:
                pass
            citizen.mobile_number = request.POST.get("mobile_number", citizen.mobile_number).strip()
            citizen.email_address = request.POST.get("email_address", citizen.email_address).strip()
            citizen.emergency_contact_name = request.POST.get("emergency_contact_name", citizen.emergency_contact_name).strip()
            citizen.emergency_contact_phone = request.POST.get("emergency_contact_phone", citizen.emergency_contact_phone).strip()
            citizen.emergency_contact_relationship = request.POST.get("emergency_contact_relationship", citizen.emergency_contact_relationship).strip()
            citizen.employer_address = request.POST.get("employer_address", citizen.employer_address).strip()
            citizen.philhealth_number = request.POST.get("philhealth_number", citizen.philhealth_number).strip()
            citizen.sss_gsis_number = request.POST.get("sss_gsis_number", citizen.sss_gsis_number).strip()
            citizen.tin_number = request.POST.get("tin_number", citizen.tin_number).strip()
            citizen.pagibig_number = request.POST.get("pagibig_number", citizen.pagibig_number).strip()
            citizen.is_senior_citizen = bool(request.POST.get("is_senior_citizen"))
            citizen.is_pwd = bool(request.POST.get("is_pwd"))
            citizen.is_solo_parent = bool(request.POST.get("is_solo_parent"))
            citizen.is_4ps_beneficiary = bool(request.POST.get("is_4ps_beneficiary"))
            citizen.is_first_time_jobseeker = bool(request.POST.get("is_first_time_jobseeker"))
            citizen.father_name = request.POST.get("father_name", citizen.father_name).strip()
            citizen.mother_maiden_name = request.POST.get("mother_maiden_name", citizen.mother_maiden_name).strip()
            citizen.spouse_name = request.POST.get("spouse_name", citizen.spouse_name).strip()
            citizen.education_level = request.POST.get("education_level", citizen.education_level)
            citizen.school_or_course = request.POST.get("school_or_course", citizen.school_or_course).strip()
            citizen.occupation = request.POST.get("occupation", citizen.occupation).strip()
            citizen.employer_or_business = request.POST.get("employer_or_business", citizen.employer_or_business).strip()
            citizen.monthly_income = request.POST.get("monthly_income", citizen.monthly_income).strip()
            citizen.philsys_id = request.POST.get("philsys_id", citizen.philsys_id).strip()
            citizen.precinct_number = request.POST.get("precinct_number", citizen.precinct_number).strip()
            citizen.osca_id_number = request.POST.get("osca_id_number", citizen.osca_id_number).strip()
            citizen.pwd_id_number = request.POST.get("pwd_id_number", citizen.pwd_id_number).strip()
            citizen.pwd_disability_type = request.POST.get("pwd_disability_type", citizen.pwd_disability_type).strip()
            citizen.solo_parent_id_number = request.POST.get("solo_parent_id_number", citizen.solo_parent_id_number).strip()
            citizen.four_ps_household_id = request.POST.get("four_ps_household_id", citizen.four_ps_household_id).strip()
            citizen.is_ofw = bool(request.POST.get("is_ofw"))
            citizen.is_pregnant = bool(request.POST.get("is_pregnant"))
            hh_code = request.POST.get("household_code", "").strip().upper()
            if hh_code:
                hh = Household.objects.filter(barangay=citizen.barangay, household_code=hh_code).first()
                if not hh:
                    hh = Household.objects.create(
                        barangay=citizen.barangay,
                        household_code=hh_code,
                        household_head_name=citizen.full_name,
                        purok=citizen.purok,
                        address_line=citizen.address_line,
                    )
                citizen.household = hh
                citizen.relationship_to_head = request.POST.get("relationship_to_head", citizen.relationship_to_head)
            was_returned = (citizen.status == "REJECTED_RETURNED")
            if was_returned:
                citizen.status = "PENDING_APPROVAL"
                citizen.rejection_reason = ""
            citizen.save()
            save_standardized_citizen_files(
                citizen,
                photo_file=request.FILES.get("photo"),
                doc_files=request.FILES.getlist("supporting_document"),
                source_channel="SELF_PORTAL",
                uploaded_by=citizen.full_name,
            )
            if was_returned:
                notice = "Your corrected 201 profile and supporting documents have been resubmitted to the Barangay Secretary for verification!"
                citizen = None

        elif act == "SUBMIT_REPORT":
            rep = CitizenCommunityReport.objects.create(
                barangay=citizen.barangay,
                citizen=citizen,
                tracking_code=f"RPT-{uuid.uuid4().hex[:6].upper()}",
                category=request.POST["category"],
                location_landmark=request.POST["location_landmark"].strip(),
                description=request.POST["description"].strip(),
            )
            notice = f"Report Submitted! Tracking Code: {rep.tracking_code}."

        elif act == "TOGGLE_ADV_LIKE":
            from governance.models import BarangayBlastAdvisory
            adv = BarangayBlastAdvisory.objects.filter(id=request.POST.get("advisory_id"), barangay=citizen.barangay).first()
            if adv:
                ids = adv.like_ids_list
                cid_s = str(citizen.id)
                if cid_s in ids:
                    ids.remove(cid_s)
                else:
                    ids.append(cid_s)
                adv.liked_citizen_ids = ",".join(ids)
                adv.save(update_fields=["liked_citizen_ids"])
        elif act == "UPDATE_ACCOUNT_CONTACT":
            active_tab = "tabAccountSettings"
            from django.db.models import Q
            cur_pw = request.POST.get("current_password", "")
            new_em = request.POST.get("email_address", "").strip().lower()
            new_rec = request.POST.get("recovery_email", "").strip().lower()
            new_mob = request.POST.get("mobile_number", "").strip()
            if not (check_password(cur_pw, citizen.portal_password_hash or "") or check_password(cur_pw.strip(), citizen.portal_password_hash or "")):
                error = "Current portal password is incorrect."
            elif not new_em:
                error = "Primary Email Address is required."
            elif new_rec and new_rec == new_em:
                error = "Backup Recovery Email must be different from your Primary Email Address."
            else:
                pri_cnt = CitizenProfile.objects.filter(Q(email_address__iexact=new_em)|Q(recovery_email__iexact=new_em)).exclude(id=citizen.id).count()
                rec_cnt = CitizenProfile.objects.filter(Q(email_address__iexact=new_rec)|Q(recovery_email__iexact=new_rec)).exclude(id=citizen.id).count() if new_rec else 0
                if pri_cnt >= 5: error = f"Primary email {new_em} reached the 5-account limit."
                elif new_rec and rec_cnt >= 5: error = f"Recovery email {new_rec} reached the 5-account limit ({rec_cnt}/5)."
                else:
                    citizen.email_address, citizen.recovery_email, citizen.mobile_number = new_em, new_rec, new_mob
                    citizen.save(update_fields=["email_address", "recovery_email", "mobile_number"])
                    SystemAuditLog.objects.create(barangay=citizen.barangay, action_type="CITIZEN_CONTACT_UPDATED", actor_name=citizen.full_name, actor_role="Citizen Portal", reference_code=citizen.citizen_qr_id, details=f"Updated email ({new_em}), recovery ({new_rec or chr(45)}), mobile ({new_mob or chr(45)}).")
                    notice = "Associated Email, Recovery Email & Contact Number updated!"
        elif act == "SAVE_SECURITY_QUESTION":
            active_tab = "tabAccountSettings"
            cur_pw = request.POST.get("current_password", "")
            sq = request.POST.get("security_question", "").strip()
            sa = request.POST.get("security_answer", "").strip()
            if not (check_password(cur_pw, citizen.portal_password_hash or "") or check_password(cur_pw.strip(), citizen.portal_password_hash or "")):
                error = "Current portal password is incorrect. Please enter your active login password."
            elif sq not in {k for k,_ in CitizenProfile.SECURITY_QUESTION_CHOICES}:
                error = "Please select a valid Security Secret Question."
            elif len(sa) < 2 and not citizen.security_answer_encrypted:
                error = "Please enter a Secret Answer (at least 2 characters)."
            else:
                citizen.security_question = sq
                up_sq = ["security_question"]
                if len(sa) >= 2:
                    citizen.set_security_answer(sa)
                    up_sq.append("security_answer_encrypted")
                citizen.save(update_fields=up_sq)
                notice = "Secret Question & Masked Answer saved to your account profile!"
        elif act == "SEND_INPLACE_RESET_OTP":
            active_tab = "tabAccountSettings"
            import random
            ems = list({x for x in [citizen.email_address, citizen.recovery_email] if x})
            if not ems: error = "No email or recovery email is linked to your account yet."
            else:
                code = f"{random.randint(100000,999999)}"
                request.session["inplace_reset_otp"], request.session["inplace_reset_cid"], request.session["inplace_reset_open"] = code, citizen.id, True
                try:
                    from django.core.mail import send_mail
                    from django.conf import settings as djs
                    send_mail(subject=f"[{citizen.barangay.name}] Password Reset OTP: {code}", message=f"Your 6-digit OTP is: {code}", from_email=getattr(djs,"DEFAULT_FROM_EMAIL",None), recipient_list=ems, fail_silently=False)
                except Exception as me: print("OTP_ERR:", repr(me))
                notice = f"6-digit OTP sent to {chr(44).join(ems)}. Enter it in Account Settings below."
        elif act == "VERIFY_INPLACE_RESET_OTP":
            active_tab = "tabAccountSettings"
            import re
            if not request.session.get("inplace_reset_otp") or request.POST.get("otp_code","").strip()!=request.session.get("inplace_reset_otp"): request.session["inplace_reset_open"]=True; error="Invalid 6-digit OTP."
            elif request.POST.get("new_password","").strip()!=request.POST.get("confirm_password","").strip(): request.session["inplace_reset_open"]=True; error="Passwords do not match."
            elif not re.match(r"^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[^A-Za-z0-9]).{8,}$", request.POST.get("new_password","").strip()): request.session["inplace_reset_open"]=True; error="Password needs 8+ chars, Upper, Lower, Number & Symbol."
            else:
                citizen.portal_password_hash = make_password(request.POST.get("new_password","").strip()); citizen.save(update_fields=["portal_password_hash"])
                for k in ("inplace_reset_otp","inplace_reset_cid","inplace_reset_open"): request.session.pop(k,None)
                SystemAuditLog.objects.create(barangay=citizen.barangay, action_type="CITIZEN_PASSWORD_CHANGED", actor_name=citizen.full_name, actor_role="Citizen Portal (In-Place OTP)", reference_code=citizen.citizen_qr_id, details="Citizen reset password via in-place Email OTP.")
                request.session["show_pw_session_choice"] = True; notice = "Password reset via Email OTP!"
        elif act == "CHANGE_CITIZEN_PASSWORD":
            active_tab = "tabAccountSettings"
            import re
            cur_pw, new_pw, cfm_pw = request.POST.get("current_password",""), request.POST.get("new_password","").strip(), request.POST.get("confirm_password","").strip()
            if not (check_password(cur_pw, citizen.portal_password_hash or "") or check_password(cur_pw.strip(), citizen.portal_password_hash or "")):
                error = "Current password is incorrect."
            elif new_pw != cfm_pw:
                error = "New password and confirmation do not match."
            elif not re.match(r"^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[^A-Za-z0-9]).{8,}$", new_pw):
                error = "Password needs 8+ chars, Uppercase, Lowercase, Number & Symbol."
            elif check_password(new_pw, citizen.portal_password_hash or ""):
                error = "New password must be different from your current password."
            else:
                citizen.portal_password_hash = make_password(new_pw)
                citizen.save(update_fields=["portal_password_hash"])
                SystemAuditLog.objects.create(barangay=citizen.barangay, action_type="CITIZEN_PASSWORD_CHANGED", actor_name=citizen.full_name, actor_role="Citizen Portal", reference_code=citizen.citizen_qr_id, details="Citizen updated portal password in Account Settings.")
                request.session["show_pw_session_choice"] = True
                notice = "Portal password updated successfully!"
        elif act == "POST_ADV_COMMENT":
            from governance.models import BarangayBlastAdvisory, BarangayAdvisoryComment
            adv = BarangayBlastAdvisory.objects.filter(id=request.POST.get("advisory_id"), barangay=citizen.barangay).first()
            c_txt = request.POST.get("comment_text", "").strip()
            if adv and c_txt:
                BarangayAdvisoryComment.objects.create(advisory=adv, citizen=citizen, comment_text=c_txt)
                notice = "Your question / comment has been posted to the Barangay Office!"
        elif act == "RESUBMIT_CERT_CORRECTION":
            c_obj = CertificateRequest.objects.filter(id=request.POST.get("cert_id"), citizen=citizen).first()
            new_purp = (request.POST.get("updated_purpose") or "").strip()
            res_note = (request.POST.get("resubmit_note") or "").strip()
            if c_obj and c_obj.status in ("RETURNED_FOR_CORRECTION", "REJECTED_HOLD"):
                if new_purp:
                    c_obj.purpose = new_purp
                up_f = request.FILES.get("resubmit_doc")
                if up_f:
                    from citizens.models import CitizenSupportingDocument
                    import base64
                    raw_b = up_f.read(); up_f.seek(0)
                    d_uri = f"data:{up_f.content_type or 'application/octet-stream'};base64,{base64.b64encode(raw_b).decode('ascii')}" if len(raw_b) <= 4_500_000 else ""
                    CitizenSupportingDocument.objects.create(citizen=citizen, document_title=f"Resubmission - {c_obj.control_number}", source_channel="CERTIFICATE_REQ", file=up_f, file_data_uri=d_uri, uploaded_by=citizen.full_name)
                c_obj.status = "PENDING_REVIEW"
                c_obj.hold_or_delay_reason = ""
                c_obj.assessment_remarks = f"Citizen Resubmitted: {res_note or 'Updated and resubmitted via Citizen Portal'}"
                c_obj.save(update_fields=["purpose", "status", "hold_or_delay_reason", "assessment_remarks"])
                notice = f"Resubmitted {c_obj.control_number} to Barangay Office for re-assessment!"
        elif act == "SUBMIT_CERT_DISPUTE":
            c_obj = CertificateRequest.objects.filter(id=request.POST.get("cert_id"), citizen=citizen).first()
            d_note = request.POST.get("dispute_note", "").strip()
            if c_obj and d_note:
                c_obj.citizen_dispute_note = d_note
                c_obj.dispute_status = "DISPUTE_OPEN"
                c_obj.last_moved_at = timezone.now()
                c_obj.save(update_fields=["citizen_dispute_note", "dispute_status", "last_moved_at"])
                notice = f"Dispute / Hold inquiry logged for {c_obj.control_number}. The Barangay Secretary has been notified."
        elif act == "BOOK_FACILITY_EQUIPMENT":
            import secrets
            from assets_fleet.models import FacilityEquipmentReservation
            try:
                b_code = f"RES-{uuid.uuid4().hex[:6].upper()}-{secrets.token_hex(2).upper()}"
                r_from = request.POST.get("reservation_date")
                r_to = (request.POST.get("end_date") or "").strip() or r_from
                FacilityEquipmentReservation.objects.create(
                    barangay=citizen.barangay, citizen=citizen, booking_code=b_code,
                    facility_or_item=request.POST.get("facility_or_item", "COVERED_COURT"),
                    schedule_pattern=request.POST.get("schedule_pattern", "SINGLE_DAY"),
                    quantity_note=(request.POST.get("quantity_note") or "").strip() or "1 Unit / Full Facility",
                    reservation_date=r_from, end_date=r_to,
                    start_time=request.POST.get("start_time"), end_time=request.POST.get("end_time"),
                    purpose=request.POST.get("purpose", "").strip(),
                )
                notice = f"Reservation {b_code} submitted and time-slot locked! Pending Property Custodian approval."
            except Exception as res_err:
                error = str(res_err)
        elif act == "REQUEST_OFFICIAL_ID_CARD":
            import secrets
            from django.http import JsonResponse
            from django.utils import timezone
            from governance.models import CitizenServiceTicket
            try:
                existing_req = CitizenServiceTicket.objects.filter(barangay=citizen.barangay, citizen=citizen, ticket_type="Official Barangay ID Card Request").exclude(status__in=["RESOLVED", "CLOSED"]).order_by("-created_at").first()
                if existing_req:
                    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                        return JsonResponse({"ok": False, "duplicate": True, "ticket_code": existing_req.ticket_code, "status": existing_req.get_status_display()}, status=409)
                    error = f"You already have a pending Official Barangay ID Card request ({existing_req.ticket_code} - {existing_req.get_status_display()})."
                else:
                    req_reason = request.POST.get("id_request_reason", "First-Time Official ID Issuance").strip()
                    req_note = request.POST.get("id_request_note", "").strip()
                    has_esig = bool(getattr(citizen, "electronic_signature", None))
                    missing = []
                    if not (getattr(citizen, "photo", None) or (getattr(citizen, "photo_data_uri", "") or "").strip()): missing.append("2x2 ID Photo")
                    if not has_esig: missing.append("E-Signature Upload")
                    if not getattr(citizen, "birth_date", None): missing.append("Date of Birth")
                    if not (getattr(citizen, "blood_type", "") or "").strip(): missing.append("Blood Type")
                    if not (getattr(citizen, "mobile_number", "") or "").strip(): missing.append("Mobile Number")
                    if not (getattr(citizen, "purok_id", None) or (getattr(citizen, "address_line", "") or "").strip() or (getattr(citizen, "current_address", "") or "").strip()): missing.append("Purok / Address")
                    if not ((getattr(citizen, "emergency_contact_name", "") or "").strip() and (getattr(citizen, "emergency_contact_phone", "") or "").strip()): missing.append("Emergency Contact")
                    tcode = f"BID-{timezone.now().year}-{secrets.randbelow(90000)+10000}"
                    esig_flag = "UPLOADED (Verified on 201)" if has_esig else "MISSING (Not Uploaded)"
                    miss_line = ", ".join(missing) if missing else "None - All 201 ID requirements complete"
                    det = f"Request Type: {req_reason}\nE-Signature Status: {esig_flag}\nMissing 201 Data: {miss_line}" + (f"\nCitizen Note: {req_note}" if req_note else "")
                    CitizenServiceTicket.objects.create(barangay=citizen.barangay, citizen=citizen, ticket_code=tcode, service_group="REGISTRY_ACCOUNT", ticket_type="Official Barangay ID Card Request", subject=f"Official ID Card Request - {req_reason}"[:155], details=det, location_or_ref=(citizen.citizen_qr_id or "")[:120])
                    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                        return JsonResponse({"ok": True, "ticket_code": tcode})
                    notice = f"Official Barangay ID Card Request ({tcode}) submitted to the Office of the Punong Barangay."
            except Exception as id_err:
                if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                    return JsonResponse({"ok": False, "error": str(id_err)}, status=400)
                error = str(id_err)
        elif act == "SUBMIT_MOVEOUT_TRANSFER":
            active_tab = "tabMoveOut"
            import secrets
            from django.utils import timezone
            from governance.models import BarangayTenant, CitizenServiceTicket
            from blotter.models import BlotterCase
            t_mode = request.POST.get("transfer_mode", "BIOAS_BRGY").strip()
            dest_id = request.POST.get("dest_barangay_id", "").strip()
            ext_dest = request.POST.get("external_destination", "").strip()
            new_addr = request.POST.get("new_address", "").strip()
            eff_date = request.POST.get("effective_date", "").strip()
            reason = request.POST.get("transfer_reason", "").strip()
            holds = BlotterCase.objects.filter(barangay=citizen.barangay, respondent_citizen=citizen, blocks_clearance=True).count()
            dest_brgy = BarangayTenant.objects.filter(id=dest_id).exclude(status="SUSPENDED").exclude(id=citizen.barangay_id).first() if (t_mode == "BIOAS_BRGY" and dest_id.isdigit()) else None
            if t_mode == "BIOAS_BRGY" and not dest_brgy:
                error = "Please select a valid Destination Barangay on the BIOAS network."
            elif t_mode != "BIOAS_BRGY" and not ext_dest:
                error = "Please enter your Destination Barangay, City/Municipality, and Province."
            elif not new_addr or not reason:
                error = "New Street/Purok Address and Reason for Move-Out / Transfer are required."
            else:
                dest_lbl = f"{dest_brgy.name}, {dest_brgy.city_municipality}, {dest_brgy.province}" if dest_brgy else ext_dest
                ref_tag = f"DEST_BRGY_ID:{dest_brgy.id} | {dest_lbl}" if dest_brgy else f"EXTERNAL_MOVEOUT | {dest_lbl}"
                tcode = f"TRF-{timezone.now().year}-{secrets.randbelow(90000)+10000}"
                det = f"Mode: {t_mode}\nDestination: {dest_lbl}\nNew Address: {new_addr}\nEffective Move-Out Date: {eff_date or str(timezone.localdate())}\nClearance Check: {holds} active blotter hold(s)\nReason: {reason}"
                CitizenServiceTicket.objects.create(barangay=citizen.barangay, citizen=citizen, ticket_code=tcode, service_group="REGISTRY_ACCOUNT", ticket_type="Move-Out / Transfer of Residence Filing", subject=f"201 Transfer / Move-Out to {dest_lbl}"[:180], location_or_ref=ref_tag[:140], details=det, supporting_file=request.FILES.get("transfer_proof"))
                SystemAuditLog.objects.create(barangay=citizen.barangay, action_type="CITIZEN_MOVEOUT_FILED", actor_name=citizen.full_name, actor_role="Citizen Portal", reference_code=tcode, details=f"Filed Move-Out / 201 Transfer ({tcode}) -> {dest_lbl}")
                notice = f"Move-Out / Inter-Barangay 201 Transfer Request ({tcode}) submitted to {citizen.barangay.name} Office for clearance & transfer approval!"
        elif act == "SUBMIT_BLOTTER_INTERVIEW":
            active_tab = "tabBlotter"
            from django.utils import timezone
            from blotter.models import BlotterCase
            bc_iv = BlotterCase.objects.filter(barangay=citizen.barangay, complainant_citizen=citizen, id=request.POST.get("blotter_id")).first()
            ans = request.POST.get("interview_reply", "").strip()
            if not bc_iv or not ans:
                error = "Please write your detailed statement before submitting your interview response."
            elif bc_iv.case_number.startswith("BLT-") or bc_iv.stage in ("RESOLVED_INFORMAL", "DISMISSED_INFORMAL", "SETTLED_AMICABLE"):
                error = f"No-Edit Policy: Formal KP Blotter ({bc_iv.case_number}) is permanently locked against text edits. Submit any additional statement or counter-affidavit as a Supporting Document at the Barangay Lupon Office."
            else:
                import re as _re
                for _k, _v in (("\\u000D\\u000A", "\n"), ("\\u000d\\u000a", "\n"), ("\\u000A", "\n"), ("\\u000a", "\n"), ("\\u000D", "\n"), ("\\u000d", "\n"), ("\\u0009", " "), ("\\r\\n", "\n"), ("\\t", " ")):
                    ans = ans.replace(_k, _v)
                ans = _re.sub(r" +", " ", ans.replace("\r\n", "\n").replace("\r", "\n")).strip()
                ts = timezone.localtime().strftime("%b %d, %Y %I:%M %p")
                is_edit = (request.POST.get("edit_mode", "0").strip() == "1")
                edit_target = request.POST.get("edit_target", "").strip().upper()
                ns = bc_iv.narrative_summary or ""
                is_phase3_locked = ("BLT-" in (bc_iv.case_number or "")) or (bc_iv.stage not in ("ASSESSING", "FILED_INTAKE"))
                has_iv = bc_iv.has_interview_activity
                if is_phase3_locked:
                    notice = f"Case {bc_iv.case_number} is locked at the KP Blotter / Mediation stage. Submit additional evidence to the Barangay for Annex attachment."
                elif not is_edit:
                    n = len(_re.findall(r"\[Complainant Interview (?:Answer|Statement)", ns)) + 1
                    bc_iv.narrative_summary = ns.rstrip() + f"\n\n[Complainant Interview Answer #{n} - {citizen.full_name} ({ts})]:\n{ans}"
                    bc_iv.reopen_reason = f"[Interview Statement Submitted - Round #{n} ({ts})] {ans}"
                    bc_iv.save()
                    SystemAuditLog.objects.create(barangay=citizen.barangay, action_type="BLOTTER_INTERVIEW_REPLIED", actor_name=citizen.full_name, actor_role="Citizen Portal", reference_code=bc_iv.case_number, details=f"Submitted interview response #{n} for {bc_iv.case_number}.")
                    notice = f"Your official interview response (Round #{n}) for {bc_iv.case_number} has been recorded!"
                elif edit_target == "INITIAL" or not has_iv:
                    if has_iv:
                        notice = f"Initial Complaint Statement for {bc_iv.case_number} is locked because an Online Complainant Interview is active."
                    else:
                        cur = bc_iv.initial_statement_text
                        if cur != ans:
                            rn = len(_re.findall(r"\[Initial Complaint Revision #", ns)) + 1
                            arch = f"\n\n[Initial Complaint Revision #{rn} - Prior Version ({ts})]:\n{cur}"
                            mp = "".join(m.group(0) for p in (r"\[Additional Involved Parties:[^\]]+\]\s*", r"\[ICN Assigned:[^\]]+\]\s*", r"\[Tagged 201 Respondents:[^\]]+\]\s*") if (m := _re.search(p, ns)))
                            oa = "".join(_re.findall(r"\n*\[(?:Initial Complaint|Interview Answer(?: #\d+)?) Revision #[^\]]+\]:\n[\s\S]*?(?=\n\n\[|$)", ns))
                            bc_iv.narrative_summary = f"{mp}{ans}{oa}{arch}"
                            bc_iv.save()
                            SystemAuditLog.objects.create(barangay=citizen.barangay, action_type="BLOTTER_INITIAL_STATEMENT_EDITED", actor_name=citizen.full_name, actor_role="Citizen Portal", reference_code=bc_iv.case_number, details=f"Edited initial complaint (Rev #{rn}) on {bc_iv.case_number}.")
                        notice = f"Your updated Initial Complaint Statement for {bc_iv.case_number} has been saved and logged."
                else:
                    ims = list(_re.finditer(r"(\[Complainant Interview (?:Answer|Statement)[^\]]*\]:)\s*([\s\S]*?)(?=\n\n\[|$)", ns))
                    if ims:
                        lm, ir = ims[-1], len(ims)
                        oa = bc_iv._clean_stmt_text(lm.group(2))
                        if oa != ans:
                            rn = len(_re.findall(rf"\[Interview Answer #{ir} Revision #", ns)) + 1
                            arch = f"\n\n[Interview Answer #{ir} Revision #{rn} - Prior Version ({ts})]:\n{oa}"
                            bc_iv.narrative_summary = ns[:lm.start(2)] + ans + ns[lm.end(2):] + arch
                            bc_iv.reopen_reason = f"[Interview Statement Submitted - Round #{ir} Edited Rev #{rn} ({ts})] {ans}"
                            bc_iv.save()
                            SystemAuditLog.objects.create(barangay=citizen.barangay, action_type="BLOTTER_INTERVIEW_EDITED", actor_name=citizen.full_name, actor_role="Citizen Portal", reference_code=bc_iv.case_number, details=f"Edited interview response #{ir} (Rev #{rn}) on {bc_iv.case_number}.")
                        notice = f"Your edited Interview Answer for {bc_iv.case_number} has been saved and logged."
        elif act == "SUBMIT_PORTAL_BLOTTER":
            active_tab = "tabBlotter"
            import secrets
            from django.utils import timezone
            from blotter.models import BlotterCase
            from audit_analytics.models import SystemAuditLog
            b_cat = request.POST.get("blotter_category", "KP_CIVIL_DISPUTE").strip()
            resp_name = request.POST.get("respondent_name", "").strip()
            resp_qr = request.POST.get("respondent_qr", "").strip().upper()
            inc_loc = request.POST.get("incident_location", "").strip() or (citizen.purok or citizen.barangay.name)
            narr = request.POST.get("narrative_summary", "").strip()
            if not resp_name or not narr:
                error = "Respondent Full Name and Incident Narrative are required to file a formal Blotter / KP case."
            else:
                prefix = "VAWC" if b_cat in ("VAWC_RA9262", "CHILD_PROTECTION") else "REF"
                c_no = f"{prefix}-{timezone.now().year}-{secrets.token_hex(3).upper()}"
                resp_cit = CitizenProfile.objects.filter(barangay=citizen.barangay, citizen_qr_id=resp_qr, is_archived=False).first() if resp_qr else None
                ex_roles, ex_names, ex_qrs = request.POST.getlist("extra_party_role[]"), request.POST.getlist("extra_party_name[]"), request.POST.getlist("extra_party_qr[]")
                ex_lines = [f"{r}: {n.strip()}" + (f" (QR: {q.strip().upper()})" if q.strip() else "") for r, n, q in zip(ex_roles, ex_names, ex_qrs) if n.strip()]
                full_narr = (f"[Additional Involved Parties: {chr(44).join(ex_lines)}]\n" + narr) if ex_lines else narr
                bc_obj = BlotterCase.objects.create(barangay=citizen.barangay, case_number=c_no, category=b_cat, is_vawc_confidential=(b_cat in ("VAWC_RA9262", "CHILD_PROTECTION")), complainant_citizen=citizen, complainant_name=citizen.full_name, respondent_citizen=resp_cit, respondent_name=(resp_cit.full_name if resp_cit else resp_name), incident_location=inc_loc, narrative_summary=full_narr, stage="ASSESSING")
                SystemAuditLog.objects.create(barangay=citizen.barangay, action_type="PORTAL_BLOTTER_FILED", actor_name=citizen.full_name, actor_role="Citizen Portal", reference_code=c_no, details=f"Citizen Portal formal two-party filing {c_no} ({bc_obj.get_category_display()}) routed strictly to Module 04/16.")
                notice = f"Report Submitted (Filing Reference: {c_no})! Your Barangay Incident Control Number (ICN) will be assigned upon Barangay Pre-Assessment."
        elif act == "SUBMIT_ANONYMOUS_CONCERN":
            import secrets
            from django.utils import timezone
            from governance.models import AnonymousCommunityReport
            acode = f"ACR-{timezone.now().year}-{secrets.randbelow(90000)+10000}"
            AnonymousCommunityReport.objects.create(barangay=citizen.barangay, tracking_code=acode, report_type=request.POST.get("anon_type", "PEACE_ORDER"), location_landmark=request.POST.get("location", "").strip() or "Barangay Area", details=(("[Involved / Witnesses: " + ", ".join([f"{r}: {n.strip()}" for r, n in zip(request.POST.getlist("rep_party_role[]"), request.POST.getlist("rep_party_name[]")) if n.strip()]) + "]\n" if any(n.strip() for n in request.POST.getlist("rep_party_name[]")) else "") + request.POST.get("description", "").strip()))
            notice = f"Anonymous Community Report ({acode}) submitted with your identity completely hidden! Save Tracking Code {acode} to check replies."
        elif act == "ACKNOWLEDGE_SUMMON":
            from blotter.models import LuponSummonNotice
            from django.db.models import Q as _Q; sm = LuponSummonNotice.objects.filter(_Q(recipient_citizen=citizen)|_Q(recipient_citizen__barangay=citizen.barangay,recipient_citizen__first_name__iexact=citizen.first_name,recipient_citizen__last_name__iexact=citizen.last_name), id=request.POST.get("summon_id")).first()
            if sm:
                sm.status = "ACKNOWLEDGED"
                sm.acknowledged_at = timezone.now()
                sm.citizen_note = request.POST.get("citizen_note", "").strip()[:200]
                sm.save(update_fields=["status", "acknowledged_at", "citizen_note"])
                notice = f"e-Summon {sm.summon_code} digitally acknowledged. Please appear on {sm.hearing_date} at {sm.hearing_time.strftime('%H:%M')}."
        elif act == "REQUEST_WELFARE_AID":
            from social_welfare.models import SocialAidDistribution
            pcat = request.POST.get("program_category", "BURIAL_AICS_ENDORSEMENT")
            rsn = request.POST.get("aid_reason", "").strip()
            cyc = f"PORTAL-{timezone.localdate().strftime('%Y-%m')}-{uuid.uuid4().hex[:4].upper()}"
            SocialAidDistribution.objects.create(
                barangay=citizen.barangay, citizen=citizen, program_category=pcat,
                distribution_cycle=cyc, item_description=rsn[:140] or "Citizen Portal Assistance Request",
                status="PENDING_REVIEW", remarks=f"Citizen Portal Request: {rsn[:210]}"
            )
            notice = f"Social Assistance Application ({cyc}) submitted to Barangay Social Welfare & Ayuda!"
        elif act == "SUBMIT_SERVICE_TICKET":
            from governance.models import CitizenServiceTicket
            raw_tt = request.POST.get("ticket_type", "General Inquiry").strip()
            if "Barangay Citizen ID" in raw_tt:
                pend_id = CitizenServiceTicket.objects.filter(barangay=citizen.barangay, citizen=citizen, ticket_type="Official Barangay ID Card Request").exclude(status__in=["RESOLVED", "CLOSED"]).order_by("-created_at").first()
                if pend_id:
                    error = f"Pending Official Barangay ID Card Request ({pend_id.ticket_code}) is already active. Please wait for Barangay Desk review."
                else:
                    error = "Official Barangay ID requests must be submitted through the My ID tab."
                return redirect(request.path)
            is_anon = request.POST.get("is_anonymous") == "1"
            tkt = CitizenServiceTicket.objects.create(
                barangay=citizen.barangay,
                citizen=None if is_anon else citizen,
                ticket_code=f"TKT-{uuid.uuid4().hex[:6].upper()}",
                service_group=request.POST.get("service_group", "REGISTRY_ACCOUNT"),
                ticket_type=request.POST.get("ticket_type", "General Inquiry")[:64],
                subject=request.POST.get("subject", "").strip()[:160],
                details=request.POST.get("details", "").strip(),
                location_or_ref=request.POST.get("location_or_ref", "").strip()[:160],
                supporting_file=request.FILES.get("supporting_file"),
                is_anonymous=is_anon,
                allow_recognition=(not is_anon and request.POST.get("allow_recognition") == "1"),
            )
            anon_ids = list(request.session.get("my_anon_ticket_ids", []))
            if tkt.id not in anon_ids:
                anon_ids.append(tkt.id)
                request.session["my_anon_ticket_ids"] = anon_ids[-50:]
            notice = f"Service Ticket {tkt.ticket_code} logged with {citizen.barangay.name}! Save this code to trace official action."
        elif act == "REPLY_SERVICE_TICKET":
            from governance.models import CitizenServiceTicket
            tkt = CitizenServiceTicket.objects.filter(id=request.POST.get("ticket_id"), citizen=citizen).first()
            msg = request.POST.get("followup_note", "").strip()
            up_f = request.FILES.get("followup_file")
            if tkt and (msg or up_f):
                if msg:
                    tkt.details = f"{tkt.details}\n[Citizen Follow-Up {timezone.localdate()}]: {msg}"
                if up_f:
                    tkt.supporting_file = up_f
                if tkt.status == "NEEDS_INFO":
                    tkt.status = "SUBMITTED"
                tkt.save()
                notice = f"Follow-up / requirement attached to {tkt.ticket_code} for Barangay review."
        elif act == "VERIFY_201_PASSWORD":
            from django.contrib.auth.hashers import check_password
            pw = request.POST.get("verify_201_password", "")
            if check_password(pw, citizen.portal_password_hash or ""):
                request.session["bioas_201_unlocked"] = True
                notice = "201 Master Profile verified and unlocked for this session."
            else:
                error = "Incorrect password. Please enter your Citizen Portal password to access your 201 Profile."
        elif act == "REQUEST_CERT":
            ctype = request.POST["cert_type"]
            purp_txt = request.POST["purpose"].strip()
            exempt = ctype in ("INDIGENCY", "FIRST_TIME_JOBSEEKER")
            desk = "SOCIAL_WELFARE" if ctype in ("INDIGENCY", "SOLO_PARENT") else ("LUPON_VAWC" if ctype == "LUPON_CFA" else ("HEALTH_BHS" if any(w in purp_txt.lower() for w in ("health", "medical", "hospital", "clinic")) else "SECRETARY_ADMIN"))
            def_fee = 0.00 if exempt else (150.00 if ctype == "BUSINESS_CLEARANCE" else float(getattr(citizen.barangay, "default_clearance_fee", 50.00) or 50.00))
            cert = CertificateRequest.objects.create(
                barangay=citizen.barangay,
                citizen=citizen,
                control_number=f"CERT-{uuid.uuid4().hex[:6].upper()}-{__import__('secrets').token_hex(2).upper()}",
                cert_type=ctype,
                purpose=purp_txt,
                is_fee_exempt=exempt,
                fee_amount=def_fee,
                source_channel="CITIZEN_PORTAL",
                intake_desk=desk,
                status="PENDING_REVIEW",
            )
            notice = f"Certificate Requested! Control No.: {cert.control_number} ({cert.get_status_display()})."

    if request.method == "POST" and citizen and top_act in ("RESPONDENT_ACK_SUMMON", "RESPONDENT_SETTLEMENT_OFFER"):
        from blotter.models import BlotterCase
        from django.db.models import Q
        b_id = request.POST.get("blotter_id", "").strip()
        target_bc = BlotterCase.objects.filter(
            Q(respondent_citizen=citizen) | Q(narrative_summary__icontains=citizen.citizen_qr_id),
            id=b_id,
            barangay=citizen.barangay,
        ).first() if b_id.isdigit() else None
        if not target_bc:
            error = "Unable to locate that Barangay Blotter / e-Summon record."
        else:
            from django.utils import timezone
            ts = timezone.localtime().strftime("%b %d, %Y %I:%M %p")
            if top_act == "RESPONDENT_ACK_SUMMON":
                ack_line = f"[Respondent Acknowledged Receipt — {citizen.full_name} ({citizen.citizen_qr_id}) • {ts}]"
                if ack_line not in (target_bc.narrative_summary or ""):
                    target_bc.narrative_summary = (target_bc.narrative_summary or "") + f"\n\n{ack_line}"
                    target_bc.save(update_fields=["narrative_summary"])
                SystemAuditLog.objects.create(
                    barangay=citizen.barangay, action_type="RESPONDENT_SUMMON_ACKNOWLEDGED",
                    actor_name=citizen.full_name, actor_role="CITIZEN_RESPONDENT",
                    reference_code=target_bc.case_number,
                    details=f"Respondent {citizen.full_name} ({citizen.citizen_qr_id}) acknowledged receipt of blotter/e-summon notice.",
                )
                notice = f"Receipt acknowledged for Blotter Case {target_bc.case_number}. The Barangay Lupon Desk has been notified."
            elif top_act == "RESPONDENT_SETTLEMENT_OFFER":
                s_note = (request.POST.get("settlement_note") or "").strip()
                if not s_note:
                    error = "Please enter your apology or amicable settlement message before sending."
                else:
                    prop_line = f"[Respondent Apology / Amicable Settlement Proposal — {citizen.full_name} ({citizen.citizen_qr_id}) • {ts}]:\n{s_note}"
                    target_bc.narrative_summary = (target_bc.narrative_summary or "") + f"\n\n{prop_line}"
                    target_bc.save(update_fields=["narrative_summary"])
                    SystemAuditLog.objects.create(
                        barangay=citizen.barangay, action_type="RESPONDENT_SETTLEMENT_PROPOSED",
                        actor_name=citizen.full_name, actor_role="CITIZEN_RESPONDENT",
                        reference_code=target_bc.case_number,
                        details=f"Respondent {citizen.full_name} submitted apology/settlement proposal: {s_note[:140]}",
                    )
                    notice = f"Your apology / amicable settlement message for {target_bc.case_number} has been transmitted to the Barangay Lupon & Complainant."

    if request.method == "POST" and notice:
        request.session["bioas_cit_notice"] = notice
        return redirect("/citizen-home/")
    if request.method == "GET" and not notice:
        notice = request.session.pop("bioas_cit_notice", "")
    citizen_qr_uri = make_citizen_qr_uri(request.build_absolute_uri(f"/citizen-home/?qr_id={citizen.citizen_qr_id}")) if citizen else ""
    family_members = citizen.household.members.all() if (citizen and citizen.household) else []
    recent_certs = CertificateRequest.objects.filter(citizen=citizen) if citizen else []
    recent_reports = CitizenCommunityReport.objects.filter(citizen=citizen)[:5] if citizen else []
    if citizen:
        from django.db.models import Q
        from blotter.models import BlotterCase
        my_blotter_cases = list(BlotterCase.objects.filter(complainant_citizen=citizen).order_by("-id")[:25])
        respondent_blotters = list(
            BlotterCase.objects.filter(
                Q(respondent_citizen=citizen) | Q(narrative_summary__icontains=citizen.citizen_qr_id),
                barangay=citizen.barangay,
            ).exclude(complainant_citizen=citizen).distinct().order_by("-id")[:25]
        )
        for _rb_item in respondent_blotters:
            _rb_item.is_acked_by_me = bool(__import__("re").search(r"\[Respondent Acknowledged Receipt[^\]]*\(" + __import__("re").escape(citizen.citizen_qr_id) + r"\)", _rb_item.narrative_summary or "", flags=__import__("re").I))
    else:
        my_blotter_cases = []
        respondent_blotters = []

    vault_items = list(CitizenPersonalVaultItem.objects.filter(citizen=citizen)) if citizen else []
    vault_photos = {v.category: v for v in vault_items if v.category in ("PHOTO_2X2", "PHOTO_1X1", "PHOTO_PASSPORT", "PHOTO_WHOLE_BODY")}
    vault_sig = next((v for v in vault_items if v.category == "E_SIGNATURE"), None)
    vault_docs = [v for v in vault_items if v.category == "SCANNED_DOC"]
   

    vault_ids = {v.id_type: v for v in vault_items if v.category == "VALID_ID"}
    vault_id_choices = [c for c in CitizenPersonalVaultItem.ID_TYPE_CHOICES if c[0] != "NONE"]

    html_path = Path(__file__).resolve().parent.parent / "bioas_core" / "templates" / "governance" / "citizen_home.html"
    tpl = engines["django"].from_string(html_path.read_text(encoding="utf-8"))
    resp = HttpResponse(tpl.render({
                "vault_photos": vault_photos,
        "vault_sig": vault_sig,
        "vault_docs": vault_docs,
        "vault_ids": vault_ids,
        "vault_id_choices": vault_id_choices,
        "vault_id_count": len(vault_ids),

        "citizen": citizen, "qr_id": qr_id, "notice": notice, "error": error,
        "citizen_qr_uri": citizen_qr_uri, "family_members": family_members,
        "recent_certs": recent_certs, "recent_reports": recent_reports, "my_blotter_cases": my_blotter_cases, "respondent_blotters": respondent_blotters, "unacked_respondent_blotters_count": sum(1 for _x in respondent_blotters if not getattr(_x, "is_acked_by_me", False)), "my_service_tickets": (list(__import__("governance.models", fromlist=["CitizenServiceTicket"]).CitizenServiceTicket.objects.filter(__import__("django.db.models", fromlist=["Q"]).Q(citizen=citizen) | __import__("django.db.models", fromlist=["Q"]).Q(id__in=request.session.get("my_anon_ticket_ids", []))).order_by("-id")[:25]) if citizen else []), "profile_201_unlocked": bool(request.session.pop("bioas_201_unlocked", False) if request.method == "GET" else request.session.get("bioas_201_unlocked", False)), "staging_unlocked": bool(request.session.get(f"stg_unlocked_{citizen.id}")) if citizen else False, "my_summons": ([_s for _s in __import__("blotter.models",fromlist=["LuponSummonNotice"]).LuponSummonNotice.objects.select_related("blotter_case","recipient_citizen").filter(__import__("django.db.models",fromlist=["Q"]).Q(recipient_citizen=citizen)|__import__("django.db.models",fromlist=["Q"]).Q(recipient_citizen__barangay=citizen.barangay,recipient_citizen__first_name__iexact=citizen.first_name,recipient_citizen__last_name__iexact=citizen.last_name)).distinct().order_by("-attempt_number","-id")[:40] if _s.attempt_number == _s.blotter_case.current_attempt_number] if citizen else []), "my_reservations": list(citizen.facility_reservations.all()[:15]) if citizen else [], "active_sk_seat": __import__("sk_youth.models", fromlist=["SKOfficialSeat"]).SKOfficialSeat.objects.filter(citizen=citizen, term_status="ACTIVE").first() if citizen else None, "social_assistance_records": next((list(m.objects.filter(citizen=citizen).order_by("-id")[:15]) for m in __import__("django.apps", fromlist=["apps"]).apps.get_models() if "Social" in m.__name__ or "Aid" in m.__name__ or "Welfare" in m.__name__), []) if citizen else [], "blast_advisories": list(__import__("governance.models", fromlist=["BarangayBlastAdvisory"]).BarangayBlastAdvisory.objects.filter(barangay=citizen.barangay, target_purok__in=["ALL", citizen.purok])[:15]) if citizen else [], "theme": (citizen.barangay.get_active_theme() if (citizen and citizen.barangay and hasattr(citizen.barangay, "get_active_theme")) else None), "cascaded_directives": list(__import__("governance.models", fromlist=["HierarchicalAnnouncement"]).HierarchicalAnnouncement.objects.filter(cascade_to_citizens=True)[:10]) if citizen else [], "login_username": login_username, "rec_qr_id": rec_qr_id, "rec_email": rec_email, "otp_stage": otp_stage, "active_tab": active_tab, "is_flash_notice": is_flash_notice, "citizen_otp_choices": request.session.get("citizen_otp_choices", []), "security_question_choices": CitizenProfile.SECURITY_QUESTION_CHOICES, "saved_security_answer": (citizen.get_security_answer() if citizen else ""), "recovery_email_usage_count": (CitizenProfile.objects.filter(__import__("django.db.models",fromlist=["Q"]).Q(email_address__iexact=citizen.recovery_email)|__import__("django.db.models",fromlist=["Q"]).Q(recovery_email__iexact=citizen.recovery_email)).count() if (citizen and citizen.recovery_email) else 0), "last_pw_changed_at": (__import__("audit_analytics.models", fromlist=["SystemAuditLog"]).SystemAuditLog.objects.filter(reference_code=citizen.citizen_qr_id, action_type__in=["CITIZEN_PASSWORD_CHANGED", "CITIZEN_ACCOUNT_RECOVERED"]).order_by("-id").values_list("timestamp", flat=True).first() if citizen else None), "available_transfer_barangays": (list(__import__("governance.models", fromlist=["BarangayTenant"]).BarangayTenant.objects.exclude(status="SUSPENDED").exclude(id=citizen.barangay_id).select_related("city_municipality","city_municipality__province").order_by("city_municipality__province__name","city_municipality__name","name")) if citizen else []), "pending_blotter_interviews_count": (__import__("blotter.models", fromlist=["BlotterCase"]).BlotterCase.objects.filter(complainant_citizen=citizen, reopen_reason__startswith="[Interview Requested]").count() if citizen else 0), "active_blotter_holds_count": (__import__("blotter.models", fromlist=["BlotterCase"]).BlotterCase.objects.filter(barangay=citizen.barangay, respondent_citizen=citizen, blocks_clearance=True).count() if citizen else 0), "inplace_reset_open": bool(request.session.pop("inplace_reset_open", False)), "show_pw_session_choice": bool(request.session.pop("show_pw_session_choice", False)),
    }, request))
    resp["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    resp["Pragma"] = "no-cache"
    return resp

from django.shortcuts import get_object_or_404, redirect
from django.contrib.auth.decorators import login_required


def normalize_official_2x2_photo(cit, photo_file):
    im = Image.open(photo_file).convert("RGB")
    w, h = im.size
    if w < 120 or h < 120:
        raise ValueError("Photo resolution is too low. Please upload a clear head-and-shoulders photo.")
    side = min(w, h)
    left = max(0, (w - side) // 2)
    top = max(0, int((h - side) * 0.18)) if h > w else 0
    im = im.crop((left, top, left + side, top + side)).resize((600, 600), Image.Resampling.LANCZOS)
    buf = BytesIO()
    im.save(buf, format="JPEG", quality=88, dpi=(300, 300), optimize=True)
    uri_val = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    CitizenProfile.objects.filter(id=cit.id).update(pending_photo_data_uri=uri_val, photo_review_status="PENDING", photo_rejection_reason="")
    cit.pending_photo_data_uri = uri_val
    cit.photo_review_status = "PENDING"
    cit.photo_rejection_reason = ""
    try:
        cit.user = None
        CitizenSupportingDocument.objects.create(citizen=cit, document_title="2x2 Official ID Photo Submission (Pending Secretary Approval)", source_channel="SELF_PORTAL", uploaded_by=cit.full_name)
    except Exception:
        pass


@login_required(login_url="/login/")
def review_citizen_photo(request, citizen_id):
    from datetime import timedelta
    from django.utils import timezone
    cit = get_object_or_404(CitizenProfile, id=citizen_id)
    if request.method == "POST":
        dec = request.POST.get("decision", "").strip().upper()
        if dec == "APPROVE" and cit.pending_photo_data_uri:
            cit.photo_data_uri = cit.pending_photo_data_uri
            cit.pending_photo_data_uri = ""
            cit.photo_review_status = "APPROVED"
            cit.photo_rejection_reason = ""
            now_dt = timezone.now()
            cit.photo_approved_at = now_dt
            cit.next_allowed_photo_change = now_dt + timedelta(days=90)
            CitizenProfile.objects.filter(id=cit.id).update(photo_data_uri=cit.photo_data_uri, pending_photo_data_uri="", photo_review_status="APPROVED", photo_rejection_reason="", photo_approved_at=now_dt, next_allowed_photo_change=now_dt + timedelta(days=90))
            try:
                cit.user = None
                CitizenSupportingDocument.objects.create(citizen=cit, document_title="2x2 Official ID Photo Approved (600x600px — Locked 90 Days)", source_channel="STAFF_REPOSITORY", uploaded_by=request.user.username)
            except Exception:
                pass
        elif dec == "REJECT":
            rsn = request.POST.get("rejection_reason", "").strip() or "Informal selfie, plain background required, or face obscured."
            CitizenProfile.objects.filter(id=cit.id).update(pending_photo_data_uri="", photo_review_status="REJECTED", photo_rejection_reason=rsn)
    return redirect(request.POST.get("next") or f"/citizen-inspect/{cit.id}/")


@login_required(login_url="/login/")
def approve_citizen(request, citizen_id):
    citizen = get_object_or_404(CitizenProfile, id=citizen_id)
    citizen.status = "ACTIVE_RESIDENT"
    citizen.save()
    return redirect("/?tier=BARANGAY&module=CITIZENS")


def append_to_citizen_master_pdf(cit, doc_title, uploaded_file, uploader="", source_channel="SELF_PORTAL"):
    from django.utils import timezone
    from PIL import ImageDraw
    from pypdf import PdfReader, PdfWriter
    cid = cit.citizen_qr_id.strip().upper()
    std_name = f"{cid}_supporting_doc.pdf"
    writer = PdfWriter()
    existing_bytes = None
    if cit.supporting_doc_data_uri and "," in cit.supporting_doc_data_uri:
        try: existing_bytes = base64.b64decode(cit.supporting_doc_data_uri.split(",", 1).__getitem__(1))
        except Exception: existing_bytes = None
    if not existing_bytes and cit.supporting_document:
        try:
            with cit.supporting_document.open("rb") as f: existing_bytes = f.read()
        except Exception: existing_bytes = None
    if existing_bytes:
        try:
            for pg in PdfReader(BytesIO(existing_bytes)).pages: writer.add_page(pg)
        except Exception: pass
    start_pg = len(writer.pages) + 1
    ts_str = timezone.localtime(timezone.now()).strftime("%Y-%m-%d %I:%M %p")
    raw = uploaded_file.read()
    fn_low = (uploaded_file.name or "").lower()
    if fn_low.endswith(".pdf"):
        from PIL import ImageFont
        try:
            f_lg = ImageFont.load_default(size=14)
            f_sm = ImageFont.load_default(size=11)
        except TypeError:
            f_lg = f_sm = ImageFont.load_default()
        for idx_p, pg in enumerate(PdfReader(BytesIO(raw)).pages, start=start_pg):
            pw, ph = int(float(pg.mediabox.width)), int(float(pg.mediabox.height))
            banner_im = Image.new("RGB", (max(pw, 400), 46), "#1e3a8a")
            drw = ImageDraw.Draw(banner_im)
            drw.text((14, 7), f"PAGE {idx_p}  |  {doc_title}", fill="#ffffff", font=f_lg)
            drw.text((14, 26), f"Uploaded: {ts_str}  |  By: {uploader or cit.full_name}  |  ID: {cid}", fill="#fde68a", font=f_sm)
            b_buf = BytesIO(); banner_im.save(b_buf, format="PDF", resolution=72.0)
            b_pg = PdfReader(BytesIO(b_buf.getvalue())).pages.__getitem__(0)
            writer.add_page(pg)
            ap = writer.pages.__getitem__(-1)
            ap.mediabox.upper_right = (pw, ph + 46)
            ap.cropbox.upper_right = (pw, ph + 46)
            ap.merge_transformed_page(b_pg, (1, 0, 0, 1, 0, ph))
    else:
        c_raw, _ = _compress_under_300kb(raw)
        im = Image.open(BytesIO(c_raw)).convert("RGB")
        w, h = im.size
        canvas = Image.new("RGB", (w, h + 74), "#ffffff")
        canvas.paste(im, (0, 74))
        from PIL import ImageFont
        try:
            fs_lg = ImageFont.load_default(size=max(20, w // 36))
            fs_sm = ImageFont.load_default(size=max(15, w // 48))
            bh = max(78, fs_lg.size + fs_sm.size + 28)
        except TypeError:
            fs_lg = fs_sm = ImageFont.load_default()
            bh = 76
        canvas = Image.new("RGB", (w, h + bh), "#ffffff")
        canvas.paste(im, (0, bh))
        drw = ImageDraw.Draw(canvas)
        drw.rectangle([0, 0, w, bh - 4], fill="#1e3a8a")
        drw.text((18, 10), f"PAGE {start_pg}  |  {doc_title}", fill="#ffffff", font=fs_lg)
        drw.text((18, fs_lg.size + 18), f"Uploaded: {ts_str}  |  By: {uploader or cit.full_name}  |  ID: {cid}", fill="#fde68a", font=fs_sm)
        nb = BytesIO(); canvas.save(nb, format="PDF", resolution=96.0)
        for pg in PdfReader(BytesIO(nb.getvalue())).pages: writer.add_page(pg)
    out = BytesIO(); writer.write(out); merged_bytes = out.getvalue()
    merged_uri = "data:application/pdf;base64," + base64.b64encode(merged_bytes).decode("ascii")
    try:
        cit.supporting_document.save(std_name, ContentFile(merged_bytes), save=False)
    except Exception:
        pass
    cit.supporting_doc_data_uri = merged_uri
    cit.save(update_fields=["supporting_document", "supporting_doc_data_uri"])
    CitizenSupportingDocument.objects.filter(citizen=cit).update(file_data_uri="")
    CitizenSupportingDocument.objects.create(citizen=cit, document_title=f"Page {start_pg}: {doc_title} ({ts_str})", file_data_uri="", source_channel=source_channel, uploaded_by=uploader or cit.full_name)
    return start_pg, len(writer.pages)


@login_required(login_url="/login/")
def update_report_status(request, report_id, new_status):
    report = get_object_or_404(CitizenCommunityReport, id=report_id)
    if new_status in ("SUBMITTED_OPEN", "DISPATCHED_TANOD_WO", "RESOLVED_CLOSED"):
        report.status = new_status
        report.save(update_fields=["status"])
    return redirect("/?tier=BARANGAY&module=CITIZENS")
@never_cache
def citizen_docs_repository(request, qr_id):
    from django.http import HttpResponseForbidden
    from .models import CitizenSupportingDocument

    citizen = get_object_or_404(CitizenProfile, citizen_qr_id=qr_id.strip().upper())
    is_official = bool(request.user.is_authenticated)
    is_owner = (request.session.get("citizen_auth_id") == citizen.id)
    if not is_official and not is_owner:
        return HttpResponseForbidden("403 Forbidden: Unauthorized access to another resident's 201 documents.")
    if (citizen.supporting_doc_data_uri or citizen.supporting_document) and not CitizenSupportingDocument.objects.filter(citizen=citizen).exists():
        CitizenSupportingDocument.objects.create(citizen=citizen, document_title=f"Page 1: Initial 201 Supporting Document ({citizen.full_name})", source_channel="SELF_PORTAL", file_data_uri=citizen.supporting_doc_data_uri or "", uploaded_by=citizen.full_name)

    notice, error = "", ""
    if request.method == "POST":
        if request.POST.get("repo_action") == "DELETE_REPO_DOC":
            doc_obj = CitizenSupportingDocument.objects.filter(id=request.POST.get("doc_id"), citizen=citizen).first()
            if doc_obj:
                d_lbl = doc_obj.document_title
                import re as _re
                m_pg = _re.match(r"^Page\s+(\d+):", d_lbl or "")
                if m_pg and int(m_pg.group(1)) > 1 and citizen.supporting_doc_data_uri and "," in citizen.supporting_doc_data_uri:
                    try:
                        from pypdf import PdfReader, PdfWriter
                        raw_b = base64.b64decode(citizen.supporting_doc_data_uri.split(",", 1).__getitem__(1))
                        rdr = PdfReader(BytesIO(raw_b))
                        rm_idx = int(m_pg.group(1)) - 1
                        if 0 < rm_idx < len(rdr.pages):
                            wr = PdfWriter()
                            for pi, pg in enumerate(rdr.pages):
                                if pi != rm_idx: wr.add_page(pg)
                            ob = BytesIO(); wr.write(ob); nb = ob.getvalue()
                            n_uri = "data:application/pdf;base64," + base64.b64encode(nb).decode("ascii")
                            citizen.supporting_doc_data_uri = n_uri
                            citizen.save(update_fields=["supporting_doc_data_uri"])
                            CitizenSupportingDocument.objects.filter(citizen=citizen).update(file_data_uri=n_uri)
                    except Exception: pass
                doc_obj.delete()
                notice = f"Removed '{d_lbl}' from {citizen.full_name}'s repository. You can now attach a replacement file."
        else:
            error = "Read-Only Citizen Document Vault: Barangay officials cannot upload or alter resident supporting documents here."

    repo_docs = list(citizen.repository_docs.all())
    cert_docs = [c for c in citizen.certificates.all() if getattr(c, "supporting_document", None)]
    p_col = citizen.barangay.default_primary_color if citizen.barangay else "#1E3A8A"
    s_col = citizen.barangay.default_secondary_color if citizen.barangay else "#F59E0B"

    tpl = """<!DOCTYPE html><html><head><meta charset="UTF-8"><title>Supporting Docs Repository — {{ citizen.full_name }}</title>
<style>
*{box-sizing:border-box;font-family:system-ui,sans-serif}body{margin:0;background:#f1f5f9;color:#0f172a}
.top{background:{{ p_col }};color:#fff;padding:14px 24px;display:flex;justify-content:space-between;align-items:center;border-bottom:4px solid {{ s_col }}}
.wrap{max-width:980px;margin:22px auto;padding:0 16px}
.card{background:#fff;border-radius:10px;padding:18px;box-shadow:0 1px 4px rgba(0,0,0,.08);margin-bottom:16px}
.badge{background:#dbeafe;color:#1e40af;padding:3px 9px;border-radius:999px;font-size:.74rem;font-weight:700}
table{width:100%;border-collapse:collapse}th,td{padding:10px 12px;border-bottom:1px solid #e2e8f0;text-align:left;font-size:.85rem}
th{background:#f8fafc;color:#475569;font-size:.74rem;text-transform:uppercase}
input{width:100%;padding:8px;border:1px solid #cbd5e1;border-radius:6px}
button{background:{{ p_col }};color:#fff;border:0;padding:9px 16px;border-radius:6px;font-weight:700;cursor:pointer}
.x-del-btn{display:inline-flex;align-items:center;justify-content:center;width:24px;height:24px;border-radius:999px;background:#fee2e2;color:#b91c1c;border:1px solid #fca5a5;font-size:.76rem;font-weight:900;cursor:pointer;transition:all .16s ease;margin-left:6px;padding:0;vertical-align:middle}.x-del-btn:hover{background:#dc2626;color:#fff;transform:scale(1.14);box-shadow:0 3px 8px rgba(220,38,38,.32)}
@media screen and (max-width:900px){html,body{max-width:100%;overflow-x:hidden}.top{padding:12px 14px;flex-wrap:wrap;gap:8px}.wrap{margin:12px auto;padding:0 10px 96px}.card{padding:14px 12px}table,thead,tbody,th,td,tr{display:block;width:100%}thead{display:none}tr{background:#f8fafc;border:1px solid #cbd5e1;border-radius:10px;padding:10px 12px;margin-bottom:10px}td{border:0;padding:3px 0;font-size:.82rem;word-break:break-word}td:first-child{font-size:.9rem;font-weight:800;color:#0f172a;margin-bottom:4px}td:last-child{margin-top:8px;padding-top:6px;border-top:1px dashed #cbd5e1}}
</style></head><body>
<div class="top">
  <div><strong>201 Supporting Documents Repository</strong> &mdash; {{ citizen.barangay.name }}</div>
  <button type="button" onclick="window.close()" style="background:rgba(255,255,255,.18);">Close Tab &#10005;</button>
</div>
<div class="wrap">
  {% if notice %}<div class="card" style="background:#dcfce7;color:#166534;font-weight:700;">{{ notice }}</div>{% endif %}
  {% if error %}<div class="card" style="background:#fee2e2;color:#991b1b;font-weight:700;">{{ error }}</div>{% endif %}

  <div class="card" style="display:flex;gap:16px;align-items:center;flex-wrap:wrap;border-top:4px solid {{ p_col }};">
    {% if citizen.photo_data_uri or citizen.photo %}
      <img id="repo2x2Img" onclick="document.getElementById('repoZoomModal').style.display='flex'" title="Click to enlarge 2x2 photo" src="{% if citizen.photo_data_uri %}{{ citizen.photo_data_uri }}{% else %}{{ citizen.photo.url }}{% endif %}" alt="2x2 Photo" style="width:76px;height:76px;object-fit:cover;border-radius:8px;border:2px solid {{ s_col }};cursor:zoom-in;">
    {% else %}
      <div style="width:76px;height:76px;background:#e2e8f0;border-radius:8px;display:flex;align-items:center;justify-content:center;font-size:.72rem;font-weight:700;color:#475569;text-align:center;">No 2x2 Photo</div>
    {% endif %}
    <div style="flex:1;min-width:220px;">
      <div style="font-size:1.15rem;font-weight:800;">{{ citizen.full_name }} <span class="badge">{{ citizen.citizen_qr_id }}</span></div>
      <div style="font-size:.84rem;color:#475569;margin-top:3px;">{{ citizen.purok }} &bull; {{ citizen.address_line|default:"No street address" }} &bull; Age {{ citizen.age }} ({{ citizen.get_sex_display }})</div>
      <div style="font-size:.8rem;color:#166534;font-weight:700;margin-top:3px;">Status: {{ citizen.get_status_display }} {% if citizen.photo_data_uri or citizen.photo %}&bull; <a href="javascript:void(0)" onclick="document.getElementById('repoZoomModal').style.display='flex'" style="color:#1e3a8a;">Open Full 2x2 Photo &nearr;</a>{% endif %}</div>
    </div>
  </div>



  <div class="card">
    <h3 style="margin-top:0;">Attached Supporting Documents ({{ repo_docs|length }} Files)</h3>
    <table><thead><tr><th>Document Title</th><th>Submission Source</th><th>Uploaded By</th><th>Date &amp; Time</th><th>Action</th></tr></thead><tbody>
      {% for d in repo_docs %}
      <tr>
        <td><strong>{{ d.document_title }}</strong></td>
        <td><span class="badge">{{ d.get_source_channel_display }}</span></td>
        <td>{{ d.uploaded_by|default:"System" }}</td>
        <td style="white-space:nowrap;">{{ d.uploaded_at|date:"Y-m-d H:i" }}</td>
        <td><a href="javascript:void(0)" onclick="openRepoDoc('{% if d.file_data_uri %}{{ d.file_data_uri }}{% else %}/citizen-proof/{{ citizen.id }}/{% endif %}','{{ d.document_title|escapejs }}')" style="display:inline-block;white-space:nowrap;background:#1e3a8a;color:#fff;padding:5px 11px;border-radius:5px;text-decoration:none;font-size:.76rem;font-weight:700;">View / Download &nearr;</a></td>
      </tr>
      {% empty %}
      <tr><td colspan="5" style="color:#64748b;">No supporting documents uploaded for this citizen yet.</td></tr>
      {% endfor %}
      {% for cd in cert_docs %}
      <tr>
        <td><strong>Certificate Attachment ({{ cd.control_number }})</strong></td>
        <td><span class="badge">Certificate Request</span></td>
        <td>{{ citizen.full_name }}</td>
        <td style="white-space:nowrap;">{{ cd.requested_at|date:"Y-m-d H:i" }}</td>
        <td><a href="{{ cd.supporting_document.url }}" target="_blank" style="background:#1e3a8a;color:#fff;padding:5px 11px;border-radius:5px;text-decoration:none;font-size:.76rem;font-weight:700;">View / Download &nearr;</a></td>
      </tr>
      {% endfor %}
    </tbody></table>
  </div>
</div><div id="repoZoomModal" onclick="if(event.target===this)this.style.display='none'" style="display:none;position:fixed;inset:0;background:rgba(15,23,42,.75);z-index:9999;align-items:center;justify-content:center;padding:16px;"><div style="background:#fff;border-radius:14px;padding:16px;max-width:380px;width:100%;text-align:center;"><img src="{% if citizen.photo_data_uri %}{{ citizen.photo_data_uri }}{% elif citizen.photo %}{{ citizen.photo.url }}{% endif %}" style="width:100%;max-height:340px;object-fit:contain;border-radius:10px;"><button type="button" onclick="document.getElementById('repoZoomModal').style.display='none'" style="margin-top:12px;width:100%;background:#1e3a8a;color:#fff;border:0;padding:9px;border-radius:8px;font-weight:800;cursor:pointer;">Close Preview</button></div></div><div id="repoDocModal" onclick="if(event.target===this)this.style.display='none'" style="display:none;position:fixed;inset:0;background:rgba(15,23,42,.75);z-index:9999;align-items:center;justify-content:center;padding:16px;"><div style="background:#fff;border-radius:14px;padding:16px;max-width:860px;width:100%;max-height:90vh;display:flex;flex-direction:column;"><div style="display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:10px;"><strong id="repoDocTitle" style="font-size:.95rem;color:#0f172a;">Document Preview</strong><div style="display:flex;gap:8px;"><a id="repoDocDlBtn" href="#" download="document.pdf" style="background:#16a34a;color:#fff;text-decoration:none;padding:6px 12px;border-radius:7px;font-size:.78rem;font-weight:800;">&darr; Download</a><button type="button" onclick="document.getElementById('repoDocModal').style.display='none'" style="background:#e2e8f0;color:#0f172a;border:0;padding:6px 12px;border-radius:7px;font-weight:800;cursor:pointer;">Close</button></div></div><iframe id="repoDocFrame" style="width:100%;height:72vh;border:1px solid #cbd5e1;border-radius:9px;"></iframe></div></div><div id="repoDelConfirmModal" onclick="if(event.target===this)this.style.display='none'" style="display:none;position:fixed;inset:0;background:rgba(15,23,42,.65);z-index:10000;align-items:center;justify-content:center;padding:16px;"><div style="background:#fff;border-radius:14px;padding:22px;max-width:420px;width:100%;border-top:5px solid #dc2626;text-align:center;"><h3 style="margin:0 0 8px;color:#991b1b;">Clear Selected File?</h3><p id="repoDelMsg" style="margin:0 0 16px;font-size:.85rem;color:#475569;line-height:1.5;"></p><form method="post" style="display:flex;gap:8px;justify-content:center;">{% csrf_token %}<input type="hidden" name="repo_action" value="DELETE_REPO_DOC"><input type="hidden" id="repoDelIdInp" name="doc_id" value=""><button type="button" onclick="document.getElementById('repoDelConfirmModal').style.display='none'" style="background:#e2e8f0;color:#0f172a;">Cancel</button><button type="submit" style="background:#dc2626;color:#fff;">Yes, Clear File</button></form></div></div>{% if notice %}<div id="repoAckModal" style="position:fixed;inset:0;background:rgba(15,23,42,.55);z-index:10001;display:flex;align-items:center;justify-content:center;padding:16px;"><div style="background:#fff;border-radius:14px;padding:22px;max-width:420px;width:100%;border-top:5px solid #16a34a;text-align:center;"><h3 style="margin:0 0 8px;color:#166534;">Action Acknowledged</h3><p style="margin:0 0 16px;font-size:.85rem;color:#475569;line-height:1.5;">{{ notice }}</p><button type="button" onclick="document.getElementById('repoAckModal').remove()" style="width:100%;">Continue</button></div></div>{% endif %}<script>function askClearRepoFile(){var inp=document.getElementById('repoFileInp');if(!inp||!inp.value){alert('No file is currently selected.');return;}document.getElementById('repoDelMsg').textContent='Clear selected file "'+inp.files.name+'" so you can attach a new one?';var f=document.querySelector('#repoDelConfirmModal form');f.onsubmit=function(e){e.preventDefault();inp.value='';document.getElementById('repoDelConfirmModal').style.display='none';var ack=document.createElement('div');ack.style.cssText='position:fixed;inset:0;background:rgba(15,23,42,.55);z-index:10002;display:flex;align-items:center;justify-content:center;padding:16px;';ack.innerHTML='<div style="background:#fff;border-radius:14px;padding:22px;max-width:400px;width:100%;border-top:5px solid #16a34a;text-align:center;"><h3 style="margin:0 0 8px;color:#166534;">Action Acknowledged</h3><p style="margin:0 0 16px;font-size:.85rem;color:#475569;">Selected file cleared. You may now attach a new file.</p><button type="button" onclick="this.parentNode.parentNode.remove()" style="width:100%;">Continue</button></div>';document.body.appendChild(ack);};document.getElementById('repoDelConfirmModal').style.display='flex';}function askDelRepoDoc(id,t){document.getElementById('repoDelIdInp').value=id;document.getElementById('repoDelMsg').textContent='Are you sure you want to remove "'+t+'"? You can attach a replacement file immediately after.';document.getElementById('repoDelConfirmModal').style.display='flex';}function openRepoDoc(u,t){var viewUrl=u;if(u&&u.startsWith('data:application/pdf;base64,')){var b64=u.split(',')[1],bin=atob(b64),arr=new Uint8Array(bin.length);for(var i=0;i<bin.length;i++)arr[i]=bin.charCodeAt(i);viewUrl=URL.createObjectURL(new Blob([arr],{type:'application/pdf'}));}document.getElementById('repoDocTitle').textContent=t;document.getElementById('repoDocFrame').src=viewUrl;var dl=document.getElementById('repoDocDlBtn');dl.href=viewUrl;dl.download=(t||'document').replace(/[^a-z0-9._-]+/gi,'_')+'.pdf';document.getElementById('repoDocModal').style.display='flex';}</script></body></html>"""
    return HttpResponse(engines["django"].from_string(tpl).render({
        "citizen": citizen, "repo_docs": repo_docs, "cert_docs": cert_docs,
        "p_col": p_col, "s_col": s_col, "notice": notice, "error": error,
    }, request))
@xframe_options_sameorigin
@never_cache
def citizen_201_inspect(request, citizen_id):
    from django.shortcuts import redirect
    from django.utils import timezone
    c = get_object_or_404(CitizenProfile, id=citizen_id)
    qr_param = request.GET.get("qr", "").strip().upper()
    is_official = request.user.is_authenticated
    is_owner_citizen = (c.status == "ACTIVE_RESIDENT") and ((int(request.session.get("citizen_auth_id") or 0) == c.id) or (bool(qr_param) and qr_param == (c.citizen_qr_id or "").upper()))
    if not is_official and not is_owner_citizen:
        return redirect("/login/")

    action_banner = request.session.pop("bioas_inspect_banner", "")
    if request.method == "POST" and is_official:
        from audit_analytics.models import SystemAuditLog, DILGComplianceReport, COAAuditCompliance
        staff_p = getattr(request.user, "staff_profile", None)
        act_nm = staff_p.full_name if staff_p else (request.user.get_full_name() or request.user.username)
        act_rl = staff_p.get_role_display() if staff_p else "System Administrator"
        act_cmd = request.POST.get("inspect_action", "")
        if act_cmd == "APPROVE_DIRECT" and c.status == "PENDING_APPROVAL":
            c.status = "ACTIVE_RESIDENT"
            c.save(update_fields=["status"])
            SystemAuditLog.objects.create(
                barangay=c.barangay,
                action_type="PORTAL_SYNC_APPROVED",
                actor_name=act_nm,
                actor_role=act_rl,
                reference_code=c.citizen_qr_id,
                details=f"Approved citizen portal sign-up for {c.full_name} ({c.citizen_qr_id}) directly from 201 Profile Inspect.",
            )
            if c.email_address:
                try:
                    from django.core.mail import send_mail
                    from django.conf import settings as dj_settings
                    login_link = request.build_absolute_uri("/citizen-home/")
                    uname_disp = c.portal_username or c.citizen_qr_id.lower()
                    send_mail(
                        subject=f"[{c.barangay.name}] Official 201 Account Approved & Activated - {c.citizen_qr_id}",
                        message=(
                            f"Good day {c.full_name},\n\n"
                            f"Congratulations! Your Barangay 201 Citizen Registration has been verified and officially APPROVED by {c.barangay.name}.\n\n"
                            f"========================================\n"
                            f"OFFICIAL CITIZEN ACCOUNT DETAILS\n"
                            f"Reference Citizen ID : {c.citizen_qr_id}\n"
                            f"Portal Username      : {uname_disp}\n"
                            f"Account Status       : ACTIVE VERIFIED RESIDENT\n"
                            f"Resident Portal Link : {login_link}\n"
                            f"========================================\n\n"
                            f"NEXT STEP - COMPLETE YOUR 201 PROFILE:\n"
                            f"Please sign in at {login_link} using your Portal Username ({uname_disp}) and password to complete your remaining 201 profile details and access Barangay certificates.\n\n"
                            f"Respectfully,\n"
                            f"Office of the Barangay Secretary\n"
                            f"{c.barangay.name}"
                        ),
                        from_email=getattr(dj_settings, "DEFAULT_FROM_EMAIL", None),
                        recipient_list=[c.email_address],
                        fail_silently=False,
                    )
                except Exception as mail_err:
                    print("BIOAS_APPROVAL_EMAIL_ERROR:", repr(mail_err))
            action_banner = f"Approved {c.full_name} ({c.citizen_qr_id}) into Official 201 Master & 02E Gallery! Sent 'Complete your profile' notification."
        elif act_cmd == "REJECT_DIRECT" and c.status == "PENDING_APPROVAL":
            reason = request.POST.get("reject_reason", "").strip() or "Incomplete or unverified supporting documents"
            qr_ref, full_nm = c.citizen_qr_id, c.full_name
            SystemAuditLog.objects.create(
                barangay=c.barangay,
                action_type="PORTAL_SYNC_APPROVED",
                actor_name=act_nm,
                actor_role=act_rl,
                reference_code=qr_ref,
                details=f"Rejected & returned 201 application for {full_nm} ({qr_ref}). Reason: {reason}",
            )
            c.status = "REJECTED_RETURNED"
            c.rejection_reason = reason
            c.save(update_fields=["status", "rejection_reason"])
            if c.email_address:
                try:
                    from django.core.mail import send_mail
                    from django.conf import settings as dj_settings
                    send_mail(
                        subject=f"[{c.barangay.name}] 201 Registration Returned for Revision",
                        message=(
                            f"Good day {c.full_name},\n\n"
                            f"Your Barangay 201 registration ({c.citizen_qr_id}) was returned for revision.\n"
                            f"Reason: {reason}\n\n"
                            f"Please log in at /citizen-home/ using your Portal Username ({c.portal_username or c.citizen_qr_id}) to update your details or re-upload your supporting documents and resubmit.\n\n"
                            f"-- {c.barangay.name} Office of the Barangay Secretary"
                        ),
                        from_email=getattr(dj_settings, "DEFAULT_FROM_EMAIL", None),
                        recipient_list=[c.email_address],
                        fail_silently=True,
                    )
                except Exception:
                    pass
            action_banner = f"Returned {full_nm} ({qr_ref}) for revision. Reason saved & citizen notified to log in and resubmit."
        elif act_cmd == "WALKIN_RESET_CREDS":
            import base64, re
            from django.contrib.auth.hashers import make_password
            from governance.models import WalkInRecoveryRequest
            letter_file = request.FILES.get("signed_request_letter")
            new_p = request.POST.get("walkin_temp_pass", "").strip()
            target_u = (c.portal_username or c.citizen_qr_id.lower()).strip()
            if not letter_file:
                action_banner = "Error: Signed Request Letter upload is required before submitting Walk-In Account Recovery."
            elif not re.match(r"^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[^A-Za-z0-9]).{8,}$", new_p):
                action_banner = "Error: Temporary password must be at least 8 characters with Uppercase, Lowercase, Number, and Special Character."
            else:
                raw_bytes = letter_file.read()
                mime = getattr(letter_file, "content_type", "") or "application/pdf"
                data_uri = f"data:{mime};base64,{base64.b64encode(raw_bytes).decode('ascii')}"
                WalkInRecoveryRequest.objects.create(
                    barangay=c.barangay,
                    citizen=c,
                    requested_username=target_u,
                    pending_password_hash=make_password(new_p),
                    signed_request_letter_uri=data_uri,
                    signed_request_letter_name=letter_file.name[:150],
                    submitted_by_name=act_nm,
                    status="PENDING_CAPTAIN",
                )
                SystemAuditLog.objects.create(
                    barangay=c.barangay,
                    action_type="PORTAL_SYNC_APPROVED",
                    actor_name=act_nm,
                    actor_role=act_rl,
                    reference_code=c.citizen_qr_id,
                    details=f"Submitted Walk-In Account Recovery Request for {c.full_name} ({c.citizen_qr_id}) with Signed Letter '{letter_file.name}' -> Pending Punong Barangay Approval.",
                )
                action_banner = f"Submitted Walk-In Recovery Request for {c.full_name} ({c.citizen_qr_id}) ? Subject for Punong Barangay (Captain) Approval!"
        if action_banner:
            request.session["bioas_inspect_banner"] = action_banner
        return redirect(request.get_full_path())

    view_mode = (request.GET.get("view") or "desktop").strip().lower()
    device_label = "Mobile / Handset Preview (430px)" if view_mode == "mobile" else "Official Desktop / Workstation View"
    p_col = c.barangay.default_primary_color if c.barangay else "#1E3A8A"
    s_col = c.barangay.default_secondary_color if c.barangay else "#F59E0B"
    repo_docs = list(c.repository_docs.all())
    derogatory_cases = []
    try:
        from blotter.models import BlotterCase
        derogatory_cases = list(BlotterCase.objects.filter(
            barangay=c.barangay,
            respondent_name__icontains=c.last_name,
            blocks_clearance=True,
        ))
    except Exception:
        derogatory_cases = []
    html_path = Path(__file__).resolve().parent.parent / "bioas_core" / "templates" / "governance" / "citizen_201_inspect.html"
    tpl = engines["django"].from_string(html_path.read_text(encoding="utf-8"))
    return HttpResponse(tpl.render({
        "c": c, "p_col": p_col, "s_col": s_col, "repo_docs": repo_docs,
        "derogatory_cases": derogatory_cases,
        "view_mode": view_mode, "device_label": device_label,
        "qr_param": qr_param, "now_ts": timezone.now(), "is_official": is_official, "action_banner": action_banner,
    }, request))


@never_cache
@xframe_options_sameorigin
def citizen_proof_pdf(request, citizen_id):
    c = get_object_or_404(CitizenProfile, id=citizen_id)
    data_uri = c.supporting_doc_data_uri
    if not data_uri:
        repo_item = c.repository_docs.exclude(file_data_uri="").first()
        if repo_item:
            data_uri = repo_item.file_data_uri
    if data_uri and "," in data_uri:
        hdr, b64_part = data_uri.split(",", 1)
        mime = hdr.split(";")[0].replace("data:", "").strip() or "application/pdf"
        ext = "pdf" if "pdf" in mime else ("png" if "png" in mime else "jpg")
        raw_bytes = base64.b64decode(b64_part)
        resp = HttpResponse(raw_bytes, content_type=mime)
        resp["Content-Disposition"] = f'inline; filename="{c.citizen_qr_id}_supporting_doc.{ext}"'
        return resp
    if not c.supporting_document or not os.path.exists(getattr(c.supporting_document, "path", "")):
        raw_pdf = build_standardized_citizen_pdf(c)
        c.supporting_doc_data_uri = "data:application/pdf;base64," + base64.b64encode(raw_pdf).decode("ascii")
        c.save(update_fields=["supporting_doc_data_uri"])
        resp = HttpResponse(raw_pdf, content_type="application/pdf")
        resp["Content-Disposition"] = f'inline; filename="{c.citizen_qr_id}_supporting_doc.pdf"'
        return resp
    if c.supporting_document:
        try:
            if os.path.exists(c.supporting_document.path):
                from django.shortcuts import redirect
                return redirect(c.supporting_document.url)
        except Exception:
            pass
        return HttpResponse(
            f"<div style='font-family:system-ui;max-width:520px;margin:60px auto;padding:24px;border:1px solid #cbd5e1;border-radius:10px;'>"
            f"<h3 style='color:#991b1b;margin-top:0;'>File Reset by Server Redeploy</h3>"
            f"<p>The file <strong>{c.citizen_qr_id}_supporting_doc.pdf</strong> was uploaded before permanent database storage was active. Please re-upload it once in <strong>02B Batch QR Uploader</strong> to store it permanently in PostgreSQL.</p>"
            f"</div>",
            status=404,
        )
    return HttpResponse("No supporting document attached for this citizen record.", status=404)


@never_cache
def citizen_live_sync_api(request):
    from django.http import JsonResponse
    cid = request.session.get("citizen_auth_id")
    if not cid:
        return JsonResponse({"ok": False}, status=401)
    c = CitizenProfile.objects.filter(id=cid).first()
    if not c:
        return JsonResponse({"ok": False}, status=404)
    certs = list(c.certificates.select_related("assigned_councilor").order_by("-issued_date", "-id")[:25])
    reps = list(c.community_reports.order_by("-submitted_at")[:15]) if hasattr(c, "community_reports") else []
    resv = list(c.facility_reservations.order_by("-created_at")[:15]) if hasattr(c, "facility_reservations") else []
    tkts = list(c.service_tickets.order_by("-created_at")[:15]) if hasattr(c, "service_tickets") else []
    notif = []
    from blotter.models import BlotterCase as _BC
    from django.db.models import Q as _Q
    import re as _re_api
    for _rb in _BC.objects.filter(_Q(respondent_citizen=c) | _Q(narrative_summary__icontains=c.citizen_qr_id), barangay=c.barangay).exclude(complainant_citizen=c).distinct().order_by("-updated_at")[:10]:
        _is_blt_ack = bool(_re_api.search(r"\[Respondent Acknowledged Receipt[^\]]*\(" + _re_api.escape(c.citizen_qr_id) + r"\)", _rb.narrative_summary or "", flags=_re_api.I))
        _my_sms = list(_rb.summons.filter(_Q(recipient_citizen=c)|_Q(recipient_citizen__barangay=c.barangay,recipient_citizen__first_name__iexact=c.first_name,recipient_citizen__last_name__iexact=c.last_name)))
        _has_sm = bool(_my_sms)
        _has_unacked_sm = any(s.status not in ("ACKNOWLEDGED","ATTENDED") for s in _my_sms)
        if (_has_sm and not _has_unacked_sm) or (not _has_sm and _is_blt_ack):
            continue
        notif.append({
            "tab": "tabSummons" if _has_sm else "tabBlotterNotices",
            "color": "#dc2626",
            "title": f"⚖️ {'KP e-Summon (Patawag)' if _has_sm else 'Official Blotter Notice Against You'} ({_rb.case_number})",
            "status": _rb.get_stage_display(),
            "sub": f"Complainant: {_rb.complainant_name} — Tap to view notice, acknowledge receipt, or request amicable settlement.",
        })
    for _iv in _BC.objects.filter(complainant_citizen=c, reopen_reason__startswith="[Interview Requested]").order_by("-updated_at")[:10]:
        _q_clean = (_iv.reopen_reason or "").replace("[Interview Requested]","").strip()
        notif.append({"tab": "tabBlotter", "color": "#dc2626", "title": f"🗣️ Blotter Interview Requested ({_iv.case_number})", "status": "Action Required", "sub": _q_clean[:110], "bid": _iv.id, "cno": _iv.case_number, "parties": f"{_iv.complainant_name} vs. {_iv.respondent_name}", "q": _q_clean})
    for r in certs:
        notif.append({"tab": "tabCerts", "color": "#1d4ed8", "title": f"📜 {r.get_cert_type_display()} ({r.control_number})", "status": r.get_status_display(), "sub": f"Purpose: {r.purpose}"})
    for rp in reps:
        notif.append({"tab": "tabReports", "color": "#dc2626", "title": f"⚠ Report {rp.tracking_code}", "status": rp.get_status_display(), "sub": rp.location_landmark or ""})
    for rv in resv:
        notif.append({"tab": "tabReserve", "color": "#0f766e", "title": f"🏛 Reservation {rv.reservation_code}", "status": rv.get_status_display(), "sub": ""})
    for tk in tkts:
        notif.append({"tab": "tabServiceDesk", "color": "#d97706", "title": f"📨 Service Ticket {tk.ticket_code}", "status": tk.get_status_display(), "sub": ""})
    cert_rows = [{"id": r.id, "control_number": r.control_number, "status": r.status, "status_display": r.get_status_display(), "or_number": (r.official_receipt_number if r.official_receipt_number and r.official_receipt_number != "N/A" else ""), "councilor": (r.assigned_councilor.full_name if r.assigned_councilor else ""), "hold_reason": r.hold_or_delay_reason or "", "dispute_display": (r.get_dispute_status_display() if r.dispute_status != "NONE" else ""), "dispute_reply": r.office_dispute_reply or "", "can_print": r.status in ("READY_TO_PRINT", "ISSUED_PRINTED", "RELEASED")} for r in certs]
    resp = JsonResponse({"ok": True, "bell_count": len(notif), "notifications": notif, "certs": cert_rows})
    resp["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    resp["Pragma"] = "no-cache"
    return resp


@never_cache
def citizen_account_recovery(request):
    import random, time, re, hashlib, secrets
    from django.shortcuts import render
    from django.contrib.auth.hashers import make_password
    from django.db.models import Q
    from django.core.cache import cache
    from governance.models import TrustedLoginDevice
    from audit_analytics.models import SystemAuditLog
    if request.GET.get('reset') == '1':
        for k in ('citizen_otp_code','citizen_otp_cids','citizen_otp_choices','citizen_otp_expires','citizen_otp_attempts','citizen_otp_pending','sqa_verified_cid'): request.session.pop(k, None)
        return redirect('/recover-account/')
    _rn = request.session.pop('rec_flash_notice', '')
    otp_stage, notice, error = ('VERIFY' if (request.method == 'GET' and (request.session.get('citizen_otp_code') or request.session.get('citizen_otp_pending')) and time.time() < request.session.get('citizen_otp_expires', 0)) else ('SECRET_QA_RESET' if (request.method == 'GET' and request.session.get('sqa_verified_cid')) else '')), _rn, ''
    rec_email = (request.POST.get('rec_email') or '').strip()
    top_act = request.POST.get('action') if request.method == 'POST' else ''
    if top_act == 'SEND_RECOVERY_OTP':
        q_em = Q(email_address__iexact=rec_email) | Q(recovery_email__iexact=rec_email)
        cands = list(CitizenProfile.objects.filter(q_em).order_by('-id')[:5]) if rec_email else []
        otp_stage = 'VERIFY'
        if cands:
            code = str(random.randint(100000, 999999))
            request.session['citizen_otp_code'] = code
            request.session['citizen_otp_cids'] = [c.id for c in cands]
            request.session['citizen_otp_choices'] = [{'qr': c.citizen_qr_id, 'user': c.portal_username or '', 'name': ' '.join((w[:2]+'*'*max(1,len(w)-3)+w[-1] if len(w)>3 else (w[0]+'*'*(len(w)-1) if len(w)>1 else w)) for w in c.full_name.split()), 'masked_qr': (c.citizen_qr_id[:8]+'***'+c.citizen_qr_id[-4:]) if len(c.citizen_qr_id)>12 else c.citizen_qr_id} for c in cands]
            request.session['citizen_otp_expires'] = int(time.time()) + 300
            request.session['citizen_otp_attempts'] = 0
            acct_txt = chr(10).join(f'- {c.full_name} | Ref: {c.citizen_qr_id} | User: {c.portal_username}' for c in cands)
            try:
                from django.core.mail import send_mail
                from django.conf import settings as djs
                send_mail(f'[{cands[0].barangay.name}] Account Recovery OTP: {code}', f'Accounts:{chr(10)}{acct_txt}{chr(10)}OTP (5 mins): {code}', getattr(djs, 'DEFAULT_FROM_EMAIL', None), [rec_email], fail_silently=False)
            except Exception as me:
                print('OTP_MAIL_ERR:', repr(me))
        request.session['citizen_otp_pending'] = True
        request.session['citizen_otp_expires'] = int(time.time()) + 300
        request.session['rec_flash_notice'] = '6-digit OTP and account credentials sent to your email! Enter the OTP and your new password below.'
        return redirect('/recover-account/')
    elif top_act == 'RESET_PASSWORD_OTP':
        exp_t = request.session.get('citizen_otp_expires', 0)
        att_n = request.session.get('citizen_otp_attempts', 0)
        cids = request.session.get('citizen_otp_cids') or []
        t_ref = re.sub(r'[\u2010-\u2015\s]+', '-', request.POST.get('target_ref_or_user', '').strip()).strip('-').upper()
        new_pw = request.POST.get('new_password', '').strip()
        cfm_pw = request.POST.get('confirm_password', '').strip()
        if new_pw != cfm_pw:
            error, otp_stage = 'New password and confirmation password do not match.', 'VERIFY'
        elif not request.session.get('citizen_otp_code') or time.time() > exp_t:
            error, otp_stage = 'Your 6-digit OTP expired (5-minute limit). Please request a new OTP.', 'VERIFY'
        elif att_n >= 5:
            error, otp_stage = 'Maximum 5 OTP attempts exceeded. Please request a new OTP.', 'VERIFY'
        elif request.POST.get('otp_code', '').strip() != request.session.get('citizen_otp_code'):
            request.session['citizen_otp_attempts'] = att_n + 1
            error, otp_stage = f'Invalid 6-digit OTP ({4 - att_n} attempt(s) left).', 'VERIFY'
        elif not re.match(r'^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[^A-Za-z0-9]).{8,}$', new_pw):
            error, otp_stage = 'Password needs 8+ chars, Uppercase, Lowercase, Number & Symbol.', 'VERIFY'
        else:
            qs_c = CitizenProfile.objects.filter(id__in=cids)
            cand = (qs_c.filter(citizen_qr_id__iexact=t_ref).first() or qs_c.filter(portal_username__iexact=t_ref).first()) if t_ref else (qs_c.first() if qs_c.count() == 1 else None)
            if not cand:
                error, otp_stage = 'Please select or enter which Citizen Account you are resetting.', 'VERIFY'
            else:
                cand.portal_password_hash = make_password(new_pw)
                cand.save(update_fields=['portal_password_hash'])
                for k in ('citizen_otp_code','citizen_otp_cids','citizen_otp_choices','citizen_otp_expires','citizen_otp_attempts','citizen_otp_pending'): request.session.pop(k, None)
                request.session['bioas_flash_notice'] = f'Account recovered and password updated! Welcome back, {cand.full_name}.'
                dtok = request.COOKIES.get('bioas_dev_tok') or secrets.token_urlsafe(32)
                uas = request.META.get('HTTP_USER_AGENT', '')[:160]
                dh = hashlib.sha256(f'{dtok}|{uas[:80]}'.encode('utf-8')).hexdigest()
                SystemAuditLog.objects.create(barangay=cand.barangay, action_type='CITIZEN_ACCOUNT_RECOVERED', actor_name=cand.full_name, actor_role='Citizen Recovery (Email OTP)', reference_code=cand.citizen_qr_id, details='Recovered account via Email OTP.')
                resp = redirect('/login/?role=CITIZEN&recovered=1')
                resp.set_cookie('bioas_dev_tok', dtok, max_age=7776000, httponly=True, samesite='Lax')
                return resp
    elif top_act == 'RECOVER_VIA_SECRET_QA':
        r_qr = re.sub(r'[\u2010-\u2015\s]+', '-', request.POST.get('rec_qr_id', '').strip()).strip('-').upper()
        r_un = request.POST.get('rec_username', '').strip()
        r_sq = request.POST.get('security_question', '').strip()
        r_sa = request.POST.get('security_answer', '').strip()
        bf_k = f'bioas_sqa_bf:{r_qr}:{r_un.lower()}'
        if cache.get(bf_k, 0) >= 5:
            error = 'Too many failed Secret Question attempts. Wait 15 minutes or use Email OTP.'
        else:
            cand = CitizenProfile.objects.filter(citizen_qr_id__iexact=r_qr, portal_username__iexact=r_un).first() if (r_qr and r_un) else None
            saved_a = (cand.get_security_answer() if cand else '').strip()
            if not cand or not cand.security_question or not saved_a or cand.security_question != r_sq or saved_a.lower() != r_sa.lower():
                cache.set(bf_k, cache.get(bf_k, 0) + 1, 900)
                error = 'Reference Number, Username, Secret Question, or Secret Answer did not match.'
            else:
                cache.delete(bf_k)
                request.session['sqa_verified_cid'] = cand.id
                otp_stage = 'SECRET_QA_RESET'
                request.session['rec_flash_notice'] = f'Identity verified for {cand.full_name}! Set your new strong password below.'
                return redirect('/recover-account/')
    elif top_act == 'RESET_PASSWORD_SECRET_QA':
        cid_v = request.session.get('sqa_verified_cid')
        new_pw = request.POST.get('new_password', '').strip()
        cfm_pw = request.POST.get('confirm_password', '').strip()
        new_em = request.POST.get('new_email', '').strip().lower()
        cand = CitizenProfile.objects.filter(id=cid_v).first() if cid_v else None
        if not cand:
            error = 'Recovery session expired. Please verify your Secret Question again.'
        elif new_pw != cfm_pw:
            error, otp_stage = 'Passwords do not match.', 'SECRET_QA_RESET'
        elif not re.match(r'^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[^A-Za-z0-9]).{8,}$', new_pw):
            error, otp_stage = 'Password needs 8+ chars, Uppercase, Lowercase, Number & Symbol.', 'SECRET_QA_RESET'
        elif new_em and CitizenProfile.objects.filter(Q(email_address__iexact=new_em)|Q(recovery_email__iexact=new_em)).exclude(id=cand.id).count() >= 5:
            error, otp_stage = f'Email {new_em} already reached the 5-account limit.', 'SECRET_QA_RESET'
        else:
            cand.portal_password_hash = make_password(new_pw)
            up_f = ['portal_password_hash']
            if new_em:
                cand.email_address = new_em
                up_f.append('email_address')
            cand.save(update_fields=up_f)
            request.session.pop('sqa_verified_cid', None)
            request.session['bioas_flash_notice'] = f'Password reset via Secret Question! Welcome back, {cand.full_name}.'
            dtok = request.COOKIES.get('bioas_dev_tok') or secrets.token_urlsafe(32)
            uas = request.META.get('HTTP_USER_AGENT', '')[:160]
            dh = hashlib.sha256(f'{dtok}|{uas[:80]}'.encode('utf-8')).hexdigest()
            SystemAuditLog.objects.create(barangay=cand.barangay, action_type='CITIZEN_ACCOUNT_RECOVERED', actor_name=cand.full_name, actor_role='Citizen Recovery (Secret Q&A)', reference_code=cand.citizen_qr_id, details='Recovered account via Secret Question.')
            resp = redirect('/login/?role=CITIZEN&recovered=1')
            resp.set_cookie('bioas_dev_tok', dtok, max_age=7776000, httponly=True, samesite='Lax')
            return resp
    return render(request, 'governance/account_recovery.html', {'otp_stage': otp_stage, 'notice': notice, 'error': error, 'rec_email': rec_email, 'citizen_otp_choices': request.session.get('citizen_otp_choices', []), 'security_question_choices': CitizenProfile.SECURITY_QUESTION_CHOICES})


@never_cache
def citizen_reveal_secret_answer_api(request):
    from django.http import JsonResponse
    from django.contrib.auth.hashers import check_password
    cid = request.session.get('citizen_auth_id')
    if request.method != 'POST' or not cid:
        return JsonResponse({'ok': False, 'error': 'Unauthorized.'}, status=403)
    cit = CitizenProfile.objects.filter(id=cid).first()
    if not cit:
        return JsonResponse({'ok': False, 'error': 'Session expired.'}, status=403)
    return JsonResponse({'ok': True, 'answer': cit.get_security_answer() or ''})

@never_cache
def citizen_verify_current_pw_api(request):
    from django.http import JsonResponse
    from django.contrib.auth.hashers import check_password
    cid = request.session.get('citizen_auth_id')
    if request.method != 'POST' or not cid:
        return JsonResponse({'ok': False}, status=403)
    cit = CitizenProfile.objects.filter(id=cid).first()
    pw = request.POST.get('current_password') or ''
    ok = bool(cit and pw and (check_password(pw, cit.portal_password_hash or '') or check_password(pw.strip(), cit.portal_password_hash or '')))
    return JsonResponse({'ok': True, 'matched': ok})
import os
from django.http import FileResponse, Http404, JsonResponse
from django.views.decorators.http import require_POST
from .models import CitizenProfile, CitizenPersonalVaultItem


def _get_authed_citizen(request):
    cid = request.session.get("citizen_auth_id")
    if not cid:
        return None
    return CitizenProfile.objects.filter(id=cid).first()


@require_POST

def citizen_vault_scan_id(request):
    import io, re, base64
    from PIL import Image, ImageChops, ImageOps
    citizen = _get_authed_citizen(request)
    if not citizen:
        return JsonResponse({"ok": False, "error": "Unauthorized"}, status=403)
    f = request.FILES.get("front_file")
    expected_type = (request.POST.get("id_type") or "NONE").strip()
    id_side = (request.POST.get("id_side") or "front").strip().lower()
    if not f:
        return JsonResponse({"ok": False, "error": "No image provided"}, status=400)
    try:
        img = ImageOps.exif_transpose(Image.open(f)).convert("RGB")
        # Auto-trim uniform outer borders (table/desk background)
        bg = Image.new("RGB", img.size, img.getpixel((0, 0)))
        diff = ImageChops.difference(img, bg).convert("L")
        diff = diff.point(lambda p: 255 if p > 28 else 0)
        bbox = diff.getbbox()
        if bbox:
            bw, bh = bbox[2] - bbox[0], bbox[3] - bbox[1]
            if bw > img.width * 0.35 and bh > img.height * 0.35:
                img = img.crop(bbox)
        # Crop to exact standard ID aspect ratio (1.42 for Passport, 1.586 ISO ID-1 for PH IDs)
        aspect = 1.42 if expected_type == "PASSPORT" else 1.586
        w, h = img.size
        cur = w / float(h or 1)
        if cur > aspect:
            nw = int(h * aspect)
            left = (w - nw) // 2
            img = img.crop((left, 0, left + nw, h))
        else:
            nh = int(w / aspect)
            top = (h - nh) // 2
            img = img.crop((0, top, w, top + nh))
        # Resize to crisp standard card resolution (1012 x 638 px for ISO ID-1)
        target_w = 1012
        target_h = int(round(target_w / aspect))
        img = img.resize((target_w, target_h), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=90)
        trimmed_b64 = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

        # Run fast server OCR if pytesseract is available
        txt = ""
        try:
            import pytesseract
            txt = (pytesseract.image_to_string(img) or "").upper()
        except Exception:
            txt = ""

        rules = {
            "PHILSYS": ("PhilSys National ID", r"PHILIPPINE IDENTIFICATION|PAMBANSANG PAGKAKAKILANLAN|PHILSYS|EPHILID", r"\b\d{4}[-\s]\d{4}[-\s]\d{4}[-\s]\d{4}\b"),
            "PASSPORT": ("Philippine Passport", r"PASAPORTE|PASSPORT", r"\b[A-Z]\d{7}[A-Z]\b"),
            "DRIVERS_LICENSE": ("LTO Driver License", r"DRIVER.?S LICENSE|LAND TRANSPORTATION OFFICE", r"\b[A-Z]\d{2}-\d{2}-\d{6}\b"),
            "UMID_SSS": ("UMID / SSS ID", r"UNIFIED MULTI-PURPOSE|SOCIAL SECURITY SYSTEM|\bUMID\b|\bCRN\b", r"\b\d{4}-\d{7}-\d\b|\b\d{2}-\d{7}-\d\b"),
            "PRC": ("PRC Professional ID", r"PROFESSIONAL REGULATION COMMISSION|\bPRC\b", r"\b\d{7}\b"),
            "POSTAL": ("Philippine Postal ID", r"POSTAL IDENTITY|PHLPOST", r"\b[A-Z]{3}\d{12}[A-Z]\b"),
            "VOTERS": ("COMELEC Voter ID", r"COMMISSION ON ELECTIONS|COMELEC|VOTER", r"\b\d{4}-\d{4}[A-Z]-\d{6}[A-Z]{3}\b"),
            "PHILHEALTH": ("PhilHealth ID", r"PHILHEALTH|PHILIPPINE HEALTH INSURANCE", r"\b\d{2}-\d{9}-\d\b"),
            "TIN": ("BIR TIN ID", r"BUREAU OF INTERNAL REVENUE|TAXPAYER IDENTIFICATION|\bTIN\b", r"\b\d{3}-\d{3}-\d{3}(?:-\d{3,5})?\b"),
            "SENIOR_CITIZEN": ("OSCA Senior Citizen ID", r"SENIOR CITIZEN|OSCA", r"\b[A-Z0-9-]{5,16}\b"),
            "PWD": ("NCDA / LGU PWD ID", r"PERSON WITH DISABILITY|\bPWD\b|NCDA", r"\b[A-Z0-9-]{5,18}\b"),
        }
        detected = None
        if txt:
            for k, (label, kw, rx) in rules.items():
                if re.search(kw, txt):
                    detected = k
                    break
            if not detected:
                for k, (label, kw, rx) in rules.items():
                    if k not in (expected_type, "SENIOR_CITIZEN", "PWD", "PRC") and re.search(rx, txt):
                        detected = k
                        break
        if id_side == "front" and detected and expected_type not in ("NONE", "OTHER_GOV_ID") and detected != expected_type:
            det_name = rules[detected][0]
            exp_name = rules[expected_type][0] if expected_type in rules else expected_type
            return JsonResponse({
                "ok": False,
                "mismatch": True,
                "error": f"ID Mismatch Blocked: Scanned card is a {det_name}, not {exp_name}. Please upload it under its matching ID slot."
            })

        id_num = ""
        exp_date = ""
        if txt:
            rx_list = ([rules[expected_type][2]] if expected_type in rules else []) + [
                r"\b\d{4}[-\s]\d{4}[-\s]\d{4}[-\s]\d{4}\b",
                r"\b[A-Z]\d{2}-\d{2}-\d{6}\b",
                r"\b[A-Z0-9]{2,4}-\d{6,12}\b",
                r"\b\d{9,14}\b",
            ]
            for rx in rx_list:
                m = re.search(rx, txt)
                if m:
                    id_num = re.sub(r"\s+", "-", m.group(0).strip())
                    break
            m_ex = (
                re.search(r"(?:EXP|VALID|UNTIL|EXPIRY)[^0-9]{0,18}(\d{4}[\/\-]\d{2}[\/\-]\d{2}|\d{2}[\/\-]\d{2}[\/\-]\d{4})", txt)
                or re.search(r"\b(20[2-4]\d[\/\-]\d{2}[\/\-]\d{2})\b", txt)
                or re.search(r"\b(\d{2}[\/\-]\d{2}[\/\-]20[2-4]\d)\b", txt)
            )
            if m_ex:
                raw = m_ex.group(1).replace("/", "-")
                parts = raw.split("-")
                exp_date = raw if len(parts[0]) == 4 else f"{parts[2]}-{parts[0]}-{parts[1]}"

        return JsonResponse({
            "ok": True,
            "trimmed_data_uri": trimmed_b64,
            "id_number": id_num,
            "expiry_date": exp_date,
            "server_ocr": bool(txt),
        })
    except Exception as exc:
        return JsonResponse({"ok": False, "error": f"Image scan error: {exc}"}, status=400)


def _clean_signature_pil(im):
    from PIL import Image, ImageOps
    im = ImageOps.exif_transpose(im)
    if im.mode in ("RGBA", "LA"):
        rgba_in = im.convert("RGBA")
        a_ext = rgba_in.getchannel("A").getextrema()
        if a_ext and a_ext[0] < 245 and a_ext[1] > 10:
            bbox = rgba_in.getbbox()
            if bbox:
                pad = 8
                w, h = rgba_in.size
                rgba_in = rgba_in.crop((max(0, bbox[0] - pad), max(0, bbox[1] - pad), min(w, bbox[2] + pad), min(h, bbox[3] + pad)))
            return rgba_in

    from collections import deque
    from PIL import Image, ImageOps, ImageFilter, ImageChops
    rgb = ImageOps.exif_transpose(im).convert("RGB")
    if rgb.width > 900:
        nh = int(rgb.height * (900 / float(rgb.width)))
        rgb = rgb.resize((900, nh), Image.Resampling.LANCZOS)
    gray = ImageOps.grayscale(rgb)
    w, h = gray.size
    if w < 10 or h < 10:
        return rgb.convert("RGBA")

    # Wide local paper surface (size=45) bridges thick pen strokes & eliminates smooth phone shadows
    bg = gray.filter(ImageFilter.MaxFilter(size=45)).filter(ImageFilter.GaussianBlur(radius=16))
    ink_img = ImageChops.subtract(bg, gray)
    raw = bytearray(ink_img.tobytes())

    # Automatic Otsu threshold on ink_img so dim/shadowed photos still isolate pen strokes cleanly
    hist = ink_img.histogram()
    total = w * h
    sum_all = sum(i * hist[i] for i in range(256))
    sum_b = 0
    w_b = 0
    max_var = -1.0
    otsu_t = 22
    for t in range(256):
        w_b += hist[t]
        if w_b == 0:
            continue
        w_f = total - w_b
        if w_f == 0:
            break
        sum_b += t * hist[t]
        m_b = sum_b / float(w_b)
        m_f = (sum_all - sum_b) / float(w_f)
        var_between = w_b * w_f * (m_b - m_f) * (m_b - m_f)
        if var_between > max_var:
            max_var = var_between
            otsu_t = t
    thresh = max(14, min(65, int(otsu_t * 0.72)))

    bx, by = max(2, int(w * 0.02)), max(2, int(h * 0.02))
    # Zero out outer 2% border artifacts
    for y in range(h):
        row_off = y * w
        if y < by or y >= h - by:
            for x in range(w):
                raw[row_off + x] = 0
        else:
            for x in range(bx):
                raw[row_off + x] = 0
                raw[row_off + w - 1 - x] = 0

    # Eliminate long straight horizontal ruled lines (> 45% row coverage)
    for y in range(by, h - by):
        row_off = y * w
        cnt = 0
        for x in range(bx, w - bx):
            if raw[row_off + x] > thresh:
                cnt += 1
        if cnt > int((w - 2 * bx) * 0.45):
            for yy in range(max(0, y - 2), min(h, y + 3)):
                ro = yy * w
                for x in range(w):
                    raw[ro + x] = 0

    # Connected-component BFS to keep signature strokes and drop tiny speckles/headers
    vis = bytearray(w * h)
    comps = []
    for y in range(by, h - by):
        row_off = y * w
        for x in range(bx, w - bx):
            idx = row_off + x
            if raw[idx] > thresh and not vis[idx]:
                vis[idx] = 1
                q = deque([(x, y)])
                pts = []
                min_x = max_x = x
                min_y = max_y = y
                while q:
                    cx, cy = q.popleft()
                    pts.append((cx, cy))
                    if cx < min_x: min_x = cx
                    if cx > max_x: max_x = cx
                    if cy < min_y: min_y = cy
                    if cy > max_y: max_y = cy
                    for nx in (cx - 1, cx, cx + 1):
                        if nx < bx or nx >= w - bx:
                            continue
                        for ny in (cy - 1, cy, cy + 1):
                            if ny < by or ny >= h - by:
                                continue
                            nidx = ny * w + nx
                            if raw[nidx] > thresh and not vis[nidx]:
                                vis[nidx] = 1
                                q.append((nx, ny))
                bw = max_x - min_x + 1
                bh = max_y - min_y + 1
                if len(pts) >= 12 and not (bw > 12 * max(1, bh) and bh <= 5):
                    comps.append((len(pts), min_x, min_y, max_x, max_y, pts))

    keep = bytearray(w * h)
    if comps:
        comps.sort(key=lambda c: c[0], reverse=True)
        max_area, _, main_y0, _, main_y1, _ = comps[0]
        sig_h = max(24, main_y1 - main_y0 + 1)
        min_keep_area = max(12, int(max_area * 0.03))
        for area, x0, y0, x1, y1, pts in comps:
            if area < min_keep_area:
                continue
            if y1 < main_y0 - int(sig_h * 0.6) or y0 > main_y1 + int(sig_h * 0.6):
                continue
            for px_x, px_y in pts:
                keep[px_y * w + px_x] = 1

    has_keep = any(keep)
    alpha_bytes = bytearray(w * h)
    span = max(18.0, float(max(thresh + 10, int(otsu_t * 1.4)) - thresh))
    for i in range(w * h):
        v_ink = raw[i]
        if v_ink > thresh and (not has_keep or keep[i]):
            a = int(((v_ink - thresh) / span) * 255.0)
            alpha_bytes[i] = 255 if a > 255 else (40 if a < 40 else a)

    alpha_img = Image.frombytes("L", (w, h), bytes(alpha_bytes))
    black_img = Image.new("L", (w, h), 0)
    out = Image.merge("RGBA", (black_img, black_img, black_img, alpha_img))
    bbox = out.getbbox()
    if bbox:
        pad = 10
        out = out.crop((max(0, bbox[0] - pad), max(0, bbox[1] - pad), min(w, bbox[2] + pad), min(h, bbox[3] + pad)))
    return out

def _encode_vault_img(f_obj, is_sig=False):
    import io, base64
    from PIL import Image, ImageOps
    if not f_obj:
        return ""
    f_obj.seek(0)
    fname = (getattr(f_obj, "name", "") or "").lower()
    ctype = (getattr(f_obj, "content_type", "") or "").lower()
    if fname.endswith(".pdf") or "pdf" in ctype:
        raw = f_obj.read()
        f_obj.seek(0)
        if len(raw) <= 6 * 1024 * 1024:
            return "data:application/pdf;base64," + base64.b64encode(raw).decode("ascii")
        return ""
    try:
        im = ImageOps.exif_transpose(Image.open(f_obj))
    except Exception:
        f_obj.seek(0)
        return "" 
    if is_sig:
        out = _clean_signature_pil(im)
        buf = io.BytesIO()
        out.save(buf, format="PNG")
        f_obj.seek(0)
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    im = im.convert("RGB")
    if im.width > 1100:
        nh = int(im.height * (1100 / float(im.width)))
        im = im.resize((1100, nh), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=88)
    f_obj.seek(0)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

def citizen_vault_upload(request):
    citizen = _get_authed_citizen(request)
    if not citizen:
        return JsonResponse({"ok": False, "error": "Unauthorized"}, status=403)
    category = (request.POST.get("category") or "").strip()
    id_type = (request.POST.get("id_type") or "NONE").strip()
    title = (request.POST.get("title") or "").strip() or category
    id_number = (request.POST.get("id_number") or "").strip()
    expiry_date = (request.POST.get("expiry_date") or "").strip() or None
    front_file = request.FILES.get("front_file")
    back_file = request.FILES.get("back_file")
    if (not front_file and not back_file) or category not in dict(CitizenPersonalVaultItem.CATEGORY_CHOICES):
        return JsonResponse({"ok": False, "error": "Invalid file or category"}, status=400)
    is_sig = (category == "E_SIGNATURE")
    f_uri = _encode_vault_img(front_file, is_sig=is_sig) if front_file else ""
    b_uri = _encode_vault_img(back_file, is_sig=False) if back_file else ""
    if category in ("PHOTO_2X2", "PHOTO_1X1", "PHOTO_PASSPORT", "PHOTO_WHOLE_BODY", "E_SIGNATURE"):
        for old in CitizenPersonalVaultItem.objects.filter(citizen=citizen, category=category):
            if old.front_file and os.path.exists(old.front_file.path):
                os.remove(old.front_file.path)
            old.delete()
    if category == "VALID_ID" and id_type != "NONE":
        ex = CitizenPersonalVaultItem.objects.filter(citizen=citizen, category="VALID_ID", id_type=id_type).first()
        if ex:
            if front_file:
                ex.front_file = front_file
                if f_uri: ex.front_data_uri = f_uri
            if back_file:
                ex.back_file = back_file
                if b_uri: ex.back_data_uri = b_uri
            if id_number: ex.id_number = id_number
            if expiry_date: ex.expiry_date = expiry_date
            ex.save()
            return JsonResponse({"ok": True, "id": ex.id})
    if not front_file:
        return JsonResponse({"ok": False, "error": "Please attach the Front image first."}, status=400)
    item = CitizenPersonalVaultItem.objects.create(
        citizen=citizen,
        category=category,
        id_type=id_type,
        title=title,
        id_number=id_number,
        expiry_date=expiry_date,
        front_file=front_file,
        back_file=back_file,
        front_data_uri=f_uri,
        back_data_uri=b_uri,
    )
    return JsonResponse({"ok": True, "id": item.id})


def citizen_vault_serve(request, item_id, side="front"):
    import base64
    from django.http import HttpResponse
    citizen = _get_authed_citizen(request)
    if not citizen:
        raise Http404()
    item = CitizenPersonalVaultItem.objects.filter(id=item_id, citizen=citizen).first()
    if not item:
        raise Http404()
    uri = item.back_data_uri if (side == "back" and item.back_data_uri) else item.front_data_uri
    if uri and "," in uri:
        hdr, b64 = uri.split(",", 1)
        raw_bytes = base64.b64decode(b64)
        if item.category == "E_SIGNATURE":
            import io
            from PIL import Image
            cleaned = _clean_signature_pil(Image.open(io.BytesIO(raw_bytes)))
            obuf = io.BytesIO()
            cleaned.save(obuf, format="PNG")
            return HttpResponse(obuf.getvalue(), content_type="image/png")
        mime = hdr.split(":")[1].split(";")[0] if ":" in hdr else "image/jpeg"
        return HttpResponse(raw_bytes, content_type=mime)
    target = item.back_file if (side == "back" and item.back_file) else item.front_file
    if target and os.path.exists(target.path):
        return FileResponse(open(target.path, "rb"))
    raise Http404()


def citizen_vault_export_pdf(request):
    import io, base64
    from django.http import HttpResponse
    from PIL import Image, ImageDraw
    citizen = _get_authed_citizen(request)
    if not citizen:
        return JsonResponse({"ok": False, "error": "Unauthorized"}, status=403)
    raw_ids = [x.strip() for x in (request.GET.get("ids") or "").split(",") if x.strip().isdigit()]
    mode = (request.GET.get("mode") or "plain").strip().lower()
    qs = CitizenPersonalVaultItem.objects.filter(citizen=citizen, category="VALID_ID")
    if raw_ids:
        picked = list(qs.filter(id__in=[int(i) for i in raw_ids]))
    else:
        picked = list(qs[:2])
    picked = picked[:2]
    if not picked:
        return HttpResponse("No Valid IDs selected for export.", status=400)

    # 300 DPI US Letter (8.5 x 11 in = 2550 x 3300 px); 1 mm = 11.811 px
    DPI = 300.0
    MM = DPI / 25.4
    pw, ph = int(round(8.5 * DPI)), int(round(11.0 * DPI))
    sheet = Image.new("RGB", (pw, ph), (255, 255, 255))
    draw = ImageDraw.Draw(sheet)

    # Exact ISO ID-1 credit-card dimensions: 85.60 mm x 53.98 mm
    card_w = int(round(85.60 * MM))
    card_h = int(round(53.98 * MM))
    gap_x = int(round(12.0 * MM))
    start_x = (pw - (card_w * 2 + gap_x)) // 2
    y_slots = [int(round(28.0 * MM)), int(round(114.0 * MM))]

    sig_img = None
    if mode == "signed":
        sig_item = CitizenPersonalVaultItem.objects.filter(citizen=citizen, category="E_SIGNATURE").order_by("-id").first()
        raw_sig_pil = None
        if sig_item:
            if sig_item.front_data_uri and "," in sig_item.front_data_uri:
                _, sb64 = sig_item.front_data_uri.split(",", 1)
                raw_sig_pil = Image.open(io.BytesIO(base64.b64decode(sb64)))
            elif sig_item.front_file and os.path.exists(sig_item.front_file.path):
                raw_sig_pil = Image.open(sig_item.front_file.path)
        if raw_sig_pil is not None:
            sig_img = _clean_signature_pil(raw_sig_pil)
            if sig_img and sig_img.mode == "RGBA":
                a_ch = sig_img.getchannel("A")
                blk = Image.new("L", sig_img.size, 0)
                sig_img = Image.merge("RGBA", (blk, blk, blk, a_ch))

    def _load_pil(item, side):
        uri = item.back_data_uri if side == "back" else item.front_data_uri
        if uri and "," in uri:
            _, b64 = uri.split(",", 1)
            return Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB")
        tf = item.back_file if side == "back" else item.front_file
        if tf and os.path.exists(tf.path):
            return Image.open(tf.path).convert("RGB")
        return None

    for idx, item in enumerate(picked):
        y = y_slots[idx]
        f_img = _load_pil(item, "front")
        b_img = _load_pil(item, "back")
        for s_idx, im in enumerate([f_img, b_img]):
            x = start_x + s_idx * (card_w + gap_x)
            if im:
                resized = im.resize((card_w, card_h), Image.Resampling.LANCZOS)
                sheet.paste(resized, (x, y))
                draw.rectangle([x, y, x + card_w, y + card_h], outline=(209, 217, 227), width=2)
            else:
                draw.rectangle([x, y, x + card_w, y + card_h], fill=(247, 249, 252), outline=(209, 217, 227), width=2)
                draw.text((x + card_w // 2 - 140, y + card_h // 2 - 10), "BACK SIDE NOT UPLOADED", fill=(140, 153, 173))
        if sig_img:
            sig_y = y + card_h + int(round(4.0 * MM))
            sw_max, sh_max = int(round(38.0 * MM)), int(round(13.0 * MM))
            ratio = min(sw_max / max(1, sig_img.width), sh_max / max(1, sig_img.height))
            sw, sh = max(1, int(sig_img.width * ratio)), max(1, int(sig_img.height * ratio))
            s_res = sig_img.resize((sw, sh), Image.Resampling.LANCZOS)
            for k in range(3):
                sx = start_x + int(round((14.0 + k * 62.0) * MM))
                sheet.paste(s_res, (sx + (sw_max - sw) // 2, sig_y + (sh_max - sh) // 2), s_res)
                draw.line([sx - int(2 * MM), sig_y + sh_max + int(1 * MM), sx + int(40 * MM), sig_y + sh_max + int(1 * MM)], fill=(166, 178, 199), width=2)

    draw.text((pw // 2 - 420, ph - int(round(16.0 * MM))), f"BIOAS Digital Vault Scan Sheet (1:1 ISO ID-1 Scale | {len(picked)} Valid ID(s) | RA 10173 Protected)", fill=(115, 128, 148))
    if (request.GET.get("preview") or "").strip() == "1":
        prev = sheet.resize((1020, 1320), Image.Resampling.LANCZOS)
        pbuf = io.BytesIO()
        prev.save(pbuf, format="PNG", optimize=True)
        return HttpResponse(pbuf.getvalue(), content_type="image/png")
    buf = io.BytesIO()
    sheet.save(buf, format="PDF", resolution=DPI)
    resp = HttpResponse(buf.getvalue(), content_type="application/pdf")
    resp["Content-Disposition"] = f'attachment; filename="BIOAS_Valid_ID_Scan_{mode}.pdf"'
    return resp


@require_POST
def citizen_vault_delete(request, item_id):
    citizen = _get_authed_citizen(request)
    if not citizen:
        return JsonResponse({"ok": False, "error": "Unauthorized"}, status=403)
    item = CitizenPersonalVaultItem.objects.filter(id=item_id, citizen=citizen).first()
    if item:
        if item.front_file and os.path.exists(item.front_file.path):
            os.remove(item.front_file.path)
        if item.back_file and os.path.exists(item.back_file.path):
            os.remove(item.back_file.path)
        item.delete()
    return JsonResponse({"ok": True})


def protected_citizen_media_serve(request, path):
    import os, mimetypes
    from django.conf import settings
    from django.http import FileResponse, Http404, HttpResponseForbidden
    from django.utils._os import safe_join
    from audit_analytics.models import SystemAuditLog
    norm = (path or '').lstrip('/').replace('\\', '/')
    prefixes = ('citizen_201/', 'citizens/repository_docs/', 'citizen_docs/', 'citizen_vault/')
    if not any(norm.startswith(p) for p in prefixes):
        raise Http404('Invalid protected media path.')
    cit_auth_id = request.session.get('citizen_auth_id')
    is_staff = bool(getattr(request, 'user', None) and request.user.is_authenticated)
    if not cit_auth_id and not is_staff:
        return HttpResponseForbidden('RA 10173 Protected Media: Authentication required.')
    full_path = safe_join(settings.MEDIA_ROOT, norm)
    if not os.path.isfile(full_path):
        raise Http404('Protected media file not found.')
    parts = norm.split('/')
    owner_id = int(parts[1]) if (len(parts) > 2 and parts[0] == 'citizen_vault' and parts[1].isdigit()) else None
    if not is_staff:
        if owner_id is not None and int(cit_auth_id) != owner_id:
            return HttpResponseForbidden('RA 10173 Access Denied: You may only access your own vault files.')
        if owner_id is None:
            c_obj = CitizenProfile.objects.filter(id=cit_auth_id).first()
            if not c_obj:
                return HttpResponseForbidden('RA 10173 Access Denied.')
            rel_matches = [str(f or '') for f in (getattr(c_obj, 'photo_2x2', ''), getattr(c_obj, 'supporting_document', '')) if f]
            repo_matches = [str(d.file or '') for d in c_obj.repository_docs.all() if getattr(d, 'file', None)]
            if norm not in rel_matches and norm not in repo_matches:
                return HttpResponseForbidden('RA 10173 Access Denied: File ownership not verified.')
    else:
        if norm.startswith('citizen_vault/'):
            return HttpResponseForbidden('RA 10173 Privacy Lock: Personal Citizen Vault files belong exclusively to the Citizen owner and cannot be viewed by Barangay staff.')
        brgy = getattr(request, 'active_barangay', None)
        if not brgy:
            c_ref = CitizenProfile.objects.filter(id=owner_id).first() if owner_id else None
            brgy = c_ref.barangay if c_ref else None
        if brgy:
            SystemAuditLog.objects.create(barangay=brgy, action_type='RA10173_PROTECTED_MEDIA_VIEW', actor_name=(request.user.get_full_name() or request.user.username), actor_role='Barangay Official / Staff', reference_code=f'CIT-{owner_id}' if owner_id else '201-MEDIA', details=f'Accessed protected media file: {norm[:180]}')
    ctype, _ = mimetypes.guess_type(full_path)
    resp = FileResponse(open(full_path, 'rb'), content_type=ctype or 'application/octet-stream')
    resp['Cache-Control'] = 'private, no-store, max-age=0'
    return resp
