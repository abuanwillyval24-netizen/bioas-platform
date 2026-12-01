import secrets
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import HttpResponseForbidden, Http404
from django.shortcuts import render, redirect
from django.utils import timezone
from django.views.decorators.cache import never_cache
from .models import BarangayStaffProfile
from citizens.models import CitizenProfile
from blotter.models import BlotterCase, LuponSummonNotice
from audit_analytics.models import SystemAuditLog


@login_required(login_url="/login/")
@never_cache
def blotter_assess_page(request, blotter_id):
    sp = getattr(request.user, "staff_profile", None)
    j_level = getattr(sp, "jurisdiction_level", "BARANGAY") if sp else ("DILG" if request.user.is_superuser else "BARANGAY")
    if j_level != "BARANGAY" and not request.user.is_superuser:
        return HttpResponseForbidden("Access Restricted: Barangay Secretary / Lupon Official account required.")
    qs = BlotterCase.objects.select_related("barangay", "complainant_citizen", "respondent_citizen").prefetch_related("summons")
    if sp and sp.barangay_id and not request.user.is_superuser:
        qs = qs.filter(barangay_id=sp.barangay_id)
    bc = qs.filter(id=blotter_id).first()
    if not bc:
        raise Http404("Blotter / Incident record not found in your Barangay.")
    if bc.is_vawc_confidential and sp and sp.role not in ("CAPTAIN", "SECRETARY", "VAWC_OFFICER") and not request.user.is_superuser:
        return HttpResponseForbidden("RA 9262 / BCPC Restricted: Confidential VAWC access required.")

    brgy = bc.barangay
    sec_sp = sp or BarangayStaffProfile.objects.filter(barangay=brgy, role="SECRETARY", approval_status="ACTIVE").first()
    actor_name = sec_sp.full_name if sec_sp else (request.user.get_full_name() or request.user.username)
    actor_role = sec_sp.get_role_display() if sec_sp else "Barangay Secretary"
    notice = request.session.pop("bioas_blotter_assess_notice", "")
    err_msg = request.session.pop("bioas_blotter_assess_err", "")

    import json as _json
    residents = list(CitizenProfile.objects.filter(barangay=brgy, is_archived=False).order_by("last_name", "first_name")[:400])
    residents_json = _json.dumps([{"id": r.id, "qr": r.citizen_qr_id, "name": r.full_name, "purok": r.purok or "Unassigned", "age": r.age, "sex": r.get_sex_display(), "photo": (getattr(r, "photo_data_uri", "") or (r.photo.url if r.photo else ""))} for r in residents])
    summons_list = list(bc.summons.select_related("recipient_citizen").order_by("-created_at"))

    if request.method == "POST":
        act = request.POST.get("assess_action", "").strip()
        r_qr = request.POST.get("bind_respondent_qr", "").strip().upper()
        notes = request.POST.get("assess_notes", "").strip()
        if r_qr:
            rc_b = CitizenProfile.objects.filter(barangay=brgy, citizen_qr_id=r_qr, is_archived=False).first()
            if rc_b:
                bc.respondent_citizen = rc_b
                bc.respondent_name = rc_b.full_name

        if act == "REQUEST_COMPLAINANT_INTERVIEW":
            q_txt = request.POST.get("interview_questions", "").strip()
            if not q_txt:
                request.session["bioas_blotter_assess_err"] = "Please enter your intake interview questions for the Complainant."
            else:
                ts = timezone.localtime().strftime("%b %d, %Y %I:%M %p")
                bc.narrative_summary = (bc.narrative_summary or "") + f"\n\n[Barangay Intake Interview — {actor_name} ({actor_role}) • {ts}]:\n{q_txt}"
                bc.reopen_reason = f"[Interview Requested] {q_txt}"
                bc.presiding_officer = actor_name
                bc.save()
                SystemAuditLog.objects.create(barangay=brgy, action_type="BLOTTER_INTERVIEW_REQUESTED", actor_name=actor_name, actor_role=actor_role, reference_code=bc.case_number, details=f"Sent intake interview prompt on {bc.case_number}: {q_txt[:140]}")
                request.session["bioas_blotter_assess_notice"] = f"Interview prompt sent to {bc.complainant_name} on Citizen Portal ({bc.case_number})!"
            return redirect(request.get_full_path())

        elif act == "TRACK_A_ESCALATE_SUMMON":
            if bc.is_vawc_confidential:
                request.session["bioas_blotter_assess_err"] = "RA 9262 Prohibition: KP mediation / e-Summon cannot be issued on VAWC or Child Protection cases."
                return redirect(request.get_full_path())
            h_date = request.POST.get("hearing_date", "").strip()
            h_time = request.POST.get("hearing_time", "").strip()
            venue = request.POST.get("venue", "Barangay Lupon Session Hall").strip() or "Barangay Lupon Session Hall"
            if not bc.respondent_citizen:
                request.session["bioas_blotter_assess_err"] = "Bind a valid Respondent 201 Profile (QR ID) before issuing Track A KP Blotter and e-Summon."
                return redirect(request.get_full_path())
            if not (h_date and h_time):
                request.session["bioas_blotter_assess_err"] = "Hearing Date and Time are required to issue the KP Form No. 9 e-Summon (Patawag)."
                return redirect(request.get_full_path())
            old_no = bc.case_number
            if not old_no.startswith("BLT-"):
                blt_no = old_no.replace("INC-", "BLT-", 1).replace("KP-", "BLT-", 1) if (old_no.startswith("INC-") or old_no.startswith("KP-")) else f"BLT-{timezone.now().year}-{secrets.randbelow(9000)+1000}"
                if BlotterCase.objects.filter(case_number=blt_no).exclude(id=bc.id).exists():
                    blt_no = f"BLT-{timezone.now().year}-{secrets.randbelow(9000)+1000}-{secrets.token_hex(1).upper()}"
                bc.case_number = blt_no
                bc.narrative_summary = f"[Escalated to Formal KP Blotter from {old_no}]\n" + (bc.clean_narrative or "")
            bc.stage = "SUMMONS_ISSUED"
            bc.presiding_officer = actor_name
            if notes:
                bc.reopen_reason = f"[Scheduled for Patawag ({bc.case_number})] {notes}"
            bc.save()
            scode = f"SUM-{timezone.now().year}-{secrets.randbelow(90000)+10000}-{secrets.token_hex(2).upper()}"
            LuponSummonNotice.objects.create(
                barangay=brgy, blotter_case=bc, recipient_citizen=bc.respondent_citizen,
                summon_code=scode, party_role="RESPONDENT", hearing_date=h_date, hearing_time=h_time,
                venue=venue, issued_by=actor_name
            )
            SystemAuditLog.objects.create(barangay=brgy, action_type="TRACK_A_BLT_ESUMMON", actor_name=actor_name, actor_role=actor_role, reference_code=bc.case_number, details=f"Escalated {old_no} -> {bc.case_number} & issued e-Summon {scode} ({h_date} {h_time}).")
            request.session["bioas_blotter_assess_notice"] = f"Track A Executed: {bc.case_number} activated (Clearance Hold ON) & KP Form No. 9 e-Summon {scode} sent to Respondent and mirrored to Complainant!"

        elif act == "TRACK_B_INFORMAL_MOVE":
            bc.stage = "INFORMAL_TALK"
            bc.presiding_officer = actor_name
            bc.reopen_reason = f"[Moved to Informal Talk / Usapang Barangay] {notes or 'Scheduled for non-KP informal dialogue.'}"
            bc.save()
            SystemAuditLog.objects.create(barangay=brgy, action_type="TRACK_B_INFORMAL_MOVE", actor_name=actor_name, actor_role=actor_role, reference_code=bc.case_number, details=f"Moved {bc.case_number} to Informal Talk (Usapang Barangay): {notes}")
            request.session["bioas_blotter_assess_notice"] = f"Track B Selected: {bc.case_number} moved to Informal Talk (Usapang Barangay) & mirrored to Citizen Portal."

        elif act in ("TRACK_B_RESOLVED", "TRACK_B_DISMISSED"):
            if act == "TRACK_B_DISMISSED" and not notes:
                request.session["bioas_blotter_assess_err"] = "Mandatory written explanation notes are required to Dismiss / Close an Informal Talk case."
                return redirect(request.get_full_path())
            bc.stage = "RESOLVED_INFORMAL" if act == "TRACK_B_RESOLVED" else "DISMISSED_INFORMAL"
            bc.presiding_officer = actor_name
            lbl = "Resolved via Informal Talk (Settled)" if act == "TRACK_B_RESOLVED" else "Dismissed / Closed"
            bc.reopen_reason = f"[{lbl}] {notes or 'Settled amicably during Usapang Barangay.'}"
            bc.save()
            SystemAuditLog.objects.create(barangay=brgy, action_type="TRACK_B_CONCLUDED", actor_name=actor_name, actor_role=actor_role, reference_code=bc.case_number, details=f"{bc.case_number} -> {lbl}: {notes}")
            request.session["bioas_blotter_assess_notice"] = f"{bc.case_number} concluded as {lbl} & mirrored live to Citizen Portal."

        elif act == "UPDATE_KP_STAGE":
            nstg = request.POST.get("new_stage", "").strip()
            if nstg in {k for k, _ in BlotterCase.STAGE_CHOICES if k != "REOPENED_REVIEW"}:
                bc.stage = nstg
                bc.presiding_officer = actor_name
                if notes:
                    bc.reopen_reason = f"[{bc.get_stage_display()}] {notes}"
                bc.save()
                SystemAuditLog.objects.create(barangay=brgy, action_type="BLOTTER_STAGE_UPDATED", actor_name=actor_name, actor_role=actor_role, reference_code=bc.case_number, details=f"Updated {bc.case_number} to {bc.get_stage_display()}.")
                request.session["bioas_blotter_assess_notice"] = f"Stage updated to {bc.get_stage_display()} & mirrored to Citizen Portal."

        return redirect(request.get_full_path())

    return render(request, "governance/blotter_assess.html", {
        "bc": bc, "brgy": brgy, "actor_name": actor_name, "actor_role": actor_role,
        "notice": notice, "err_msg": err_msg, "residents": residents, "residents_json": residents_json, "comp_photo_src": ((getattr(bc.complainant_citizen, "photo_data_uri", "") or (bc.complainant_citizen.photo.url if bc.complainant_citizen and bc.complainant_citizen.photo else "")) if bc.complainant_citizen else ""), "summons_list": summons_list,
    })
