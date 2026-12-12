from django.views.decorators.clickjacking import xframe_options_sameorigin
import secrets
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import HttpResponseForbidden, Http404
from django.shortcuts import render, redirect
from django.utils import timezone
from django.views.decorators.cache import never_cache
from .models import BarangayStaffProfile
from citizens.models import CitizenProfile
from blotter.models import BlotterCase, BlotterInternalAnnex, LuponSummonNotice
from audit_analytics.models import SystemAuditLog


@login_required(login_url="/login/")
@never_cache
def _close_linked_blotter_icn(brgy, bc, note):
    import re
    from django.utils import timezone
    from governance.models import WalkInIncidentTicket
    codes = set()
    if len(bc.case_number or "") == 17 and bc.case_number.isdigit():
        codes.add(bc.case_number)
    for m in re.findall(r"\[ICN Assigned:\s*(\d{17})", bc.narrative_summary or ""):
        codes.add(m)
    if codes:
        WalkInIncidentTicket.objects.filter(barangay=brgy, icn_code__in=list(codes), status="OPEN").update(
            status="CLOSED_ARCHIVED", resolution_note=note[:240], closed_at=timezone.now()
        )

def _is_past_schedule(d_str, t_str, now_local):
    from datetime import datetime
    if not d_str or not t_str:
        return False
    try:
        dt_val = timezone.make_aware(datetime.strptime(f"{d_str.strip()} {t_str.strip()[:5]}", "%Y-%m-%d %H:%M"), timezone.get_current_timezone())
        return dt_val < now_local.replace(second=0, microsecond=0)
    except Exception:
        return False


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

    brgy = bc.barangay or (sp.barangay if (sp and getattr(sp, "barangay_id", None)) else None) or BarangayTenant.objects.first()
    if bc.barangay_id is None and brgy is not None:
        bc.barangay = brgy
        bc.save(update_fields=["barangay"])
    sec_sp = sp or BarangayStaffProfile.objects.filter(barangay=brgy, role="SECRETARY", approval_status="ACTIVE").first()
    actor_name = sec_sp.full_name if sec_sp else (request.user.get_full_name() or request.user.username)
    actor_role = sec_sp.get_role_display() if sec_sp else "Barangay Secretary"
    actor_code = (sec_sp.role if sec_sp else ("CAPTAIN" if request.user.is_superuser else "SECRETARY")).upper()
    is_decision_official = bool(request.user.is_superuser or actor_code in ("CAPTAIN", "COUNCILOR", "LUPON"))
    is_front_desk = not is_decision_official
    is_endorsed_next_tier = (
        bc.stage not in ("ASSESSING", "FILED_INTAKE")
        or ("[Endorsed to Next Tier" in (bc.reopen_reason or "") and "[Returned to Front-Desk" not in (bc.reopen_reason or "").split("[Endorsed to Next Tier")[-1])
    )
    notice = request.session.pop("bioas_blotter_assess_notice", "")
    err_msg = request.session.pop("bioas_blotter_assess_err", "")

    if bc.case_number.startswith("REF-"):
        from blotter.models import generate_yearly_icn
        _ref_tok = bc.case_number
        _new_icn = generate_yearly_icn(brgy)
        bc.case_number = _new_icn
        bc.narrative_summary = f"[ICN Assigned: {_new_icn} | Citizen Ref: {_ref_tok}]\n" + (bc.narrative_summary or "")
        bc.save(update_fields=["case_number", "narrative_summary"])
        SystemAuditLog.objects.create(barangay=brgy, action_type="ICN_ASSIGNED_PRE_ASSESS", actor_name=actor_name, actor_role=actor_role, reference_code=_new_icn, details=f"Assigned 17-digit ICN {_new_icn} from Citizen Portal Reference {_ref_tok} upon Pre-Assessment intake.")
        from governance.models import WalkInIncidentTicket
        WalkInIncidentTicket.objects.get_or_create(barangay=brgy, icn_code=_new_icn, defaults={"category": "BLOTTER_PRE_ASSESS", "description": f"Blotter Pre-Assessment #{bc.id}: {bc.complainant_name} vs. {bc.respondent_name} ({bc.get_category_display()}) [Ref: {_ref_tok}]", "created_by_name": actor_name, "created_by_role": actor_role, "linked_citizen_qr": getattr(bc.complainant_citizen, "citizen_qr_id", "") or ""})
        if not notice:
            notice = f"Pre-Assessment Intake: Generated Barangay Incident Control Number (ICN) {_new_icn} from Citizen Reference {_ref_tok} and synced to Citizen Portal."

    import json as _json
    import re as _re
    residents = list(CitizenProfile.objects.filter(barangay=brgy, is_archived=False).order_by("last_name", "first_name")[:5000])
    _res_by_name = {r.full_name.strip().lower(): r for r in residents}
    _res_by_qr = {r.citizen_qr_id.strip().upper(): r for r in residents}
    if not bc.respondent_citizen and bc.respondent_name:
        _m1 = _res_by_name.get(bc.respondent_name.strip().lower())
        if _m1:
            bc.respondent_citizen = _m1
    _tag_m = _re.search(r"\[Tagged 201 Respondents:\s*([^\]]+)\]", bc.narrative_summary or "", flags=_re.I)
    _tagged_qr_list = list(dict.fromkeys([q.strip().upper() for q in _tag_m.group(1).split(",") if q.strip()])) if _tag_m else []
    _c0 = (bc.complainant_name or str()).split(chr(40)+chr(43))[0].strip()
    complainant_rows = [dict(idx=1, role=chr(80)+chr(114)+chr(105)+chr(109)+chr(97)+chr(114)+chr(121)+chr(32)+chr(67)+chr(111)+chr(109)+chr(112)+chr(108)+chr(97)+chr(105)+chr(110)+chr(97)+chr(110)+chr(116), raw_name=_c0, matched=bc.complainant_citizen)]
    _seen_cn = {_c0.split(chr(91))[0].strip().lower()}
    if chr(40)+chr(43)+chr(32)+chr(67)+chr(79)+chr(45)+chr(67)+chr(79)+chr(77)+chr(80)+chr(76)+chr(65)+chr(73)+chr(78)+chr(65)+chr(78)+chr(84)+chr(83)+chr(58) in (bc.complainant_name or str()).upper():
        for _cn in [x.strip() for x in (bc.complainant_name or str()).split(chr(58), 1)[1].rstrip(chr(41)+chr(32)).split(chr(44)) if x.strip()]:
            if _cn.lower() not in _seen_cn:
                _seen_cn.add(_cn.lower())
                complainant_rows.append(dict(idx=len(complainant_rows)+1, role=chr(67)+chr(111)+chr(45)+chr(67)+chr(111)+chr(109)+chr(112)+chr(108)+chr(97)+chr(105)+chr(110)+chr(97)+chr(110)+chr(116), raw_name=_cn+chr(32)+chr(91)+chr(78)+chr(111)+chr(110)+chr(45)+chr(82)+chr(101)+chr(115)+chr(105)+chr(100)+chr(101)+chr(110)+chr(116)+chr(32)+chr(47)+chr(32)+chr(84)+chr(114)+chr(97)+chr(110)+chr(115)+chr(105)+chr(101)+chr(110)+chr(116)+chr(93), matched=None))
    _raw_rnames = [x.strip() for x in _re.split(r"[,;\n]+", (bc.respondent_name or str()).split(chr(40)+chr(43))[0].strip()) if x.strip()] or [(bc.respondent_name or str()).split(chr(40)+chr(43))[0].strip()]
    _p1_name = bc.respondent_citizen.full_name if bc.respondent_citizen else _raw_rnames[0]
    party_rows = [{"idx": 1, "role": "Primary Respondent", "raw_name": _p1_name, "matched": bc.respondent_citizen}]
    _seen_qrs = {bc.respondent_citizen.citizen_qr_id.upper()} if bc.respondent_citizen else set()
    _seen_names = {_p1_name.strip().lower()}
    if not bc.extra_parties_list:
        for _extra_rn in _raw_rnames[1:]:
            if _extra_rn.strip().lower() in _seen_names:
                continue
            _em = _res_by_name.get(_extra_rn.lower())
            if _em and _em.citizen_qr_id.upper() in _seen_qrs:
                continue
            if _em:
                _seen_qrs.add(_em.citizen_qr_id.upper())
            _seen_names.add(_extra_rn.strip().lower())
            party_rows.append({"idx": len(party_rows) + 1, "role": "Co-Respondent", "raw_name": _extra_rn, "matched": _em})
    for _i, _ep in enumerate(bc.extra_parties_list, start=2):
        _is_cocomp = "CO_COMPLAINANT" in _ep.upper()
        _role = "Co-Complainant" if _is_cocomp else "Co-Respondent"
        _clean = _re.sub(r"^(CO_RESPONDENT|CO_COMPLAINANT)\s*:\s*", "", _ep, flags=_re.I)
        _qr_m = _re.search(r"\(QR:\s*([^)]+)\)", _clean, flags=_re.I)
        _q_hit = _res_by_qr.get(_qr_m.group(1).strip().upper()) if _qr_m else None
        _nm = _re.sub(r"\s*\(QR:[^)]*\)", "", _clean, flags=_re.I).strip()
        _matched = _q_hit or _res_by_name.get(_nm.lower())
        if _matched and _matched.citizen_qr_id.upper() in _seen_qrs:
            continue
        if not _matched and _nm.lower() in _seen_names:
            continue
        if _matched:
            _seen_qrs.add(_matched.citizen_qr_id.upper())
        _seen_names.add(_nm.lower())
        if _is_cocomp:
            if _nm.split(chr(91))[0].strip().lower() not in _seen_cn:
                _seen_cn.add(_nm.split(chr(91))[0].strip().lower())
                complainant_rows.append(dict(idx=len(complainant_rows)+1, role=_role, raw_name=_nm, matched=_matched))
            continue
        party_rows.append({"idx": len(party_rows) + 1, "role": _role, "raw_name": _nm, "matched": _matched})

    for _tqr in _tagged_qr_list:
        if _tqr not in _seen_qrs and _tqr in _res_by_qr:
            _tc = _res_by_qr[_tqr]
            _seen_qrs.add(_tqr)
            party_rows.append({"idx": len(party_rows) + 1, "role": "Co-Respondent", "raw_name": _tc.full_name, "matched": _tc})
    for _r_idx, _pr in enumerate(party_rows, start=1):
        _pr["idx"] = _r_idx
    _ack_map = dict(_re.findall(r"\[Respondent Acknowledged Receipt[^()]*\(([A-Z0-9-]+)\)[^\]]*?([A-Z][a-z]{2}\s+\d{2},\s+\d{4}[^\]]+)\]", bc.narrative_summary or "", flags=_re.I))
    for _ack_qr in _ack_map:
        if _ack_qr not in _seen_qrs and _ack_qr in _res_by_qr:
            _ac = _res_by_qr[_ack_qr]
            _seen_qrs.add(_ack_qr)
            party_rows.append({"idx": len(party_rows) + 1, "role": "Co-Respondent", "raw_name": _ac.full_name, "matched": _ac})
    for _pr in party_rows:
        _mqr = (_pr["matched"].citizen_qr_id or "").strip().upper() if _pr.get("matched") else ""
        _pr["ack_ts"] = _ack_map.get(_mqr, "")
    residents_json = _json.dumps([{"id": r.id, "qr": r.citizen_qr_id, "name": r.full_name, "purok": r.purok or "Unassigned", "age": r.age, "sex": r.get_sex_display(), "photo": (getattr(r, "photo_data_uri", "") or (r.photo.url if r.photo else ""))} for r in residents])
    summons_list = list(bc.summons.select_related("recipient_citizen").order_by("-created_at"))

    if request.method == "POST":
        if is_front_desk and is_endorsed_next_tier:
            request.session["bioas_blotter_assess_err"] = "Read-Only Lock: This report has been endorsed to the Next Tier. Front-Desk / Secretary can only print records unless returned by Lupon / Councilor / Captain."
            return redirect(request.get_full_path())
        act = request.POST.get("assess_action", "").strip()
        is_locked = bc.stage in ("SETTLED_MEDIATION", "SETTLED_CONCILIATION", "CFA_ISSUED", "DISMISSED", "CLOSED_ARCHIVED")
        if act in ("UPLOAD_INTERNAL_EVIDENCE", "REMOVE_INTERNAL_EVIDENCE"):
            if is_locked:
                request.session["bioas_blotter_assess_err"] = "Record Locked: Internal attachments cannot be modified once a case is Closed, Resolved, or Dismissed."
                return redirect(request.get_full_path())
            if act == "UPLOAD_INTERNAL_EVIDENCE":
                files = request.FILES.getlist("internal_evidence_file")
                doc_lbl = (request.POST.get("annex_title") or "").strip()
                if not files:
                    request.session["bioas_blotter_assess_err"] = "Select one or more files (Minutes, Agreement, ID, PDF/JPG/PNG) to upload and merge."
                else:
                    for f_item in files:
                        _raw_b = f_item.read()
                        f_item.seek(0)
                        BlotterInternalAnnex.objects.create(blotter_case=bc, title=(f"{doc_lbl} — {f_item.name}" if (doc_lbl and len(files) > 1) else (doc_lbl or f_item.name)), file=f_item, file_data=_raw_b, content_type=getattr(f_item, "content_type", "application/octet-stream") or "application/octet-stream", uploaded_by=f"{actor_name} ({actor_role})")
                    SystemAuditLog.objects.create(barangay=brgy, action_type="BLOTTER_ANNEX_MERGED", actor_name=actor_name, actor_role=actor_role, reference_code=bc.case_number, details=f"Merged {len(files)} internal file(s) into {bc.case_number}.")
                    request.session["bioas_blotter_assess_notice"] = f"Uploaded & merged {len(files)} internal document(s) into {bc.case_number}!"
            elif act == "REMOVE_INTERNAL_EVIDENCE":
                ax_id = request.POST.get("annex_id", "").strip()
                if ax_id:
                    ax = bc.internal_annexes.filter(id=ax_id).first()
                    if ax:
                        nm = ax.title
                        if ax.file:
                            ax.file.delete(save=False)
                        ax.delete()
                        if not bc.internal_annexes.exists():
                            bc.internal_evidence_file = None
                            bc.internal_evidence_note = ""
                            bc.save()
                        SystemAuditLog.objects.create(barangay=brgy, action_type="BLOTTER_ANNEX_UNMERGED", actor_name=actor_name, actor_role=actor_role, reference_code=bc.case_number, details=f"Unmerged annex ({nm}) from {bc.case_number}.")
                        request.session["bioas_blotter_assess_notice"] = f"Removed & unmerged ({nm}) from {bc.case_number}."
                else:
                    for ax in list(bc.internal_annexes.all()):
                        if ax.file:
                            ax.file.delete(save=False)
                        ax.delete()
                    if bc.internal_evidence_file:
                        bc.internal_evidence_file.delete(save=False)
                    bc.internal_evidence_file = None
                    bc.internal_evidence_note = ""
                    bc.save()
                    SystemAuditLog.objects.create(barangay=brgy, action_type="BLOTTER_ANNEX_UNMERGED", actor_name=actor_name, actor_role=actor_role, reference_code=bc.case_number, details=f"Unmerged all internal annexes from {bc.case_number}.")
                    request.session["bioas_blotter_assess_notice"] = f"Removed & unmerged all internal documents from {bc.case_number}."
            return redirect(request.get_full_path())
            if act == "UPLOAD_INTERNAL_EVIDENCE":
                up_f = request.FILES.get("internal_evidence_file")
                if not up_f:
                    request.session["bioas_blotter_assess_err"] = "Select a file (PDF, JPG, PNG, DOCX) to upload and merge."
                else:
                    ts_m = timezone.localtime().strftime("%b %d, %Y %I:%M %p")
                    bc.internal_evidence_file = up_f
                    bc.internal_evidence_note = f"{up_f.name} (Merged by {actor_name} • {ts_m})"
                    bc.save()
                    SystemAuditLog.objects.create(barangay=brgy, action_type="BLOTTER_ANNEX_MERGED", actor_name=actor_name, actor_role=actor_role, reference_code=bc.case_number, details=f"Uploaded & merged internal file {up_f.name} into {bc.case_number}.")
                    request.session["bioas_blotter_assess_notice"] = f"Uploaded & merged internal file ({up_f.name}) into {bc.case_number}!"
            elif act == "REMOVE_INTERNAL_EVIDENCE":
                old_nm = bc.internal_evidence_note or "Internal Annex"
                if bc.internal_evidence_file:
                    bc.internal_evidence_file.delete(save=False)
                bc.internal_evidence_file = None
                bc.internal_evidence_note = ""
                bc.save()
                SystemAuditLog.objects.create(barangay=brgy, action_type="BLOTTER_ANNEX_UNMERGED", actor_name=actor_name, actor_role=actor_role, reference_code=bc.case_number, details=f"Removed & unmerged internal file ({old_nm}) from {bc.case_number}.")
                request.session["bioas_blotter_assess_notice"] = f"Removed & unmerged internal attachment from {bc.case_number}."
            return redirect(request.get_full_path())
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

        elif act == "LOG_WALKIN_INTERVIEW":
            import uuid
            from datetime import datetime
            w_off = (request.POST.get("walkin_officer") or actor_name).strip()
            w_dt_raw = (request.POST.get("walkin_datetime") or "").strip()
            w_notes = (request.POST.get("walkin_notes") or "Citizen proceeded to Barangay Hall for in-person interview.").strip()
            filed_local = timezone.localtime()
            parsed_dt = None
            if w_dt_raw:
                try:
                    parsed_dt = timezone.make_aware(datetime.strptime(w_dt_raw[:16], "%Y-%m-%dT%H:%M"), timezone.get_current_timezone())
                except Exception:
                    parsed_dt = None
            if parsed_dt and parsed_dt < filed_local.replace(second=0, microsecond=0):
                request.session["bioas_blotter_assess_err"] = f"Invalid Walk-In Date/Time: Cannot be set backward earlier than current time ({filed_local.strftime('%b %d, %Y %I:%M %p')})."
                return redirect(request.get_full_path())
            w_ref = f"INT-{timezone.localtime().year}-{uuid.uuid4().hex[:6].upper()}"
            w_dt_disp = parsed_dt.strftime("%b %d, %Y %I:%M %p") if parsed_dt else timezone.localtime().strftime("%b %d, %Y %I:%M %p")
            bc.narrative_summary = (bc.narrative_summary or "") + f"\n\n[Walk-In Interview Logged | Ref#: {w_ref} | Officer: {w_off} | Date: {w_dt_disp}]:\n{w_notes}"
            bc.reopen_reason = f"[Walk-In Interview Completed | Ref# {w_ref}] {w_notes[:120]}"
            bc.presiding_officer = w_off
            bc.save()
            w_files = request.FILES.getlist("walkin_scan_file")
            for f_item in w_files:
                _raw_b = f_item.read()
                f_item.seek(0)
                BlotterInternalAnnex.objects.create(blotter_case=bc, title=f"{w_ref} ? Signed Walk-In Interview ({f_item.name})", file=f_item, file_data=_raw_b, content_type=getattr(f_item, "content_type", "application/octet-stream") or "application/octet-stream", uploaded_by=f"{actor_name} ({actor_role})")
            SystemAuditLog.objects.create(barangay=brgy, action_type="BLOTTER_WALKIN_INTERVIEW_LOGGED", actor_name=actor_name, actor_role=actor_role, reference_code=w_ref, details=f"Logged in-person walk-in interview {w_ref} for {bc.case_number} (scans attached: {len(w_files)}).")
            request.session["bioas_blotter_assess_notice"] = f"Walk-in interview logged ({w_ref}) & reflected in Section 3! Citizen Portal online prompt locked."
            return redirect(request.get_full_path())

        elif act == "TRACK_A_ESCALATE_SUMMON":
            if bc.is_vawc_confidential:
                request.session["bioas_blotter_assess_err"] = "RA 9262 Prohibition: KP mediation / e-Summon cannot be issued on VAWC or Child Protection cases."
                return redirect(request.get_full_path())
            _comp_qr = (bc.complainant_citizen.citizen_qr_id or "").strip().upper() if bc.complainant_citizen else ""
            raw_qrs = [q.strip().upper() for q in request.POST.getlist("tagged_respondent_qrs") if q.strip()]
            if _comp_qr and _comp_qr in raw_qrs:
                request.session["bioas_blotter_assess_err"] = "Invalid Respondent Tag: The Complainant cannot be tagged as a Respondent in their own blotter. A Counter-Blotter must be filed as a separate transaction."
                return redirect(request.get_full_path())
            tagged_qrs = list(dict.fromkeys(raw_qrs))
            if bc.respondent_citizen and bc.respondent_citizen.citizen_qr_id not in tagged_qrs and bc.respondent_citizen.citizen_qr_id != _comp_qr:
                tagged_qrs.insert(0, bc.respondent_citizen.citizen_qr_id)
            tagged_cits = [CitizenProfile.objects.filter(barangay=brgy, citizen_qr_id=q, is_archived=False).first() for q in tagged_qrs]
            tagged_cits = [c for c in tagged_cits if c]
            if not tagged_cits:
                request.session["bioas_blotter_assess_err"] = "Tag at least one verified Respondent 201 Profile before escalating to KP Blotter (BLT)."
                return redirect(request.get_full_path())
            bc.respondent_citizen = tagged_cits[0]
            bc.respondent_name = tagged_cits[0].full_name
            _co_comps = [ep for ep in bc.extra_parties_list if "CO_COMPLAINANT" in ep.upper()]
            _existing_co_resps = [ep for ep in bc.extra_parties_list if "CO_COMPLAINANT" not in ep.upper()]
            _co_resps = []
            for _idx_r, _c_obj in enumerate(tagged_cits[1:]):
                _co_resps.append(f"CO_RESPONDENT: {_c_obj.full_name} (QR: {_c_obj.citizen_qr_id})")
            if len(_existing_co_resps) > len(_co_resps):
                _co_resps.extend(_existing_co_resps[len(_co_resps):])
            _all_extra = _co_comps + _co_resps
            _ap_tag = ("[Additional Involved Parties: " + ", ".join(_all_extra) + "]") if _all_extra else ""
            _qr_tag = "[Tagged 201 Respondents: " + ", ".join(c.citizen_qr_id for c in tagged_cits) + "]"
            _ns_cur = _re.sub(r"\[Additional Involved Parties:[^\]]*\]\s*", "", bc.narrative_summary or "", flags=_re.I)
            _ns_cur = _re.sub(r"\[Tagged 201 Respondents:[^\]]*\]\s*", "", _ns_cur, flags=_re.I).strip()
            _hdr_tags = "\n".join([x for x in (_ap_tag, _qr_tag) if x])
            bc.narrative_summary = f"{_hdr_tags}\n{_ns_cur}".strip()
            if not bc.stage:
                bc.stage = "ASSESSING"
            bc.presiding_officer = actor_name
            bc.reopen_reason = f"[Respondent 201 Profiles Verified & Notified ({len(tagged_cits)} tagged)] {notes}".strip()
            bc.save()
            for _rc in tagged_cits:
                SystemAuditLog.objects.create(barangay=brgy, action_type="201_INTERNAL_INTAKE_VERIFIED", actor_name=actor_name, actor_role=actor_role, reference_code=_rc.citizen_qr_id, details=f"Internal Intake 201 Tag: Verified {_rc.full_name} ({_rc.citizen_qr_id}) on {bc.case_number} (No narrative or notice sent yet).")
            SystemAuditLog.objects.create(barangay=brgy, action_type="TRACK_A_201_INTERNAL_SAVED", actor_name=actor_name, actor_role=actor_role, reference_code=bc.case_number, details=f"Front-Desk saved {len(tagged_cits)} internal Respondent 201 tag(s) on {bc.case_number} (Zero external notice dispatched).")
            request.session["bioas_blotter_assess_notice"] = f"Internal 201 Verification Saved: {len(tagged_cits)} Respondent profile(s) linked internally on {bc.case_number}. No notice or narrative has been sent yet."

        elif act == "TRACK_B_INFORMAL_MOVE":
            bc.stage = "INFORMAL_TALK"
            bc.presiding_officer = actor_name
            bc.reopen_reason = f"[Moved to Informal Talk / Usapang Barangay] {notes or 'Scheduled for non-KP informal dialogue.'}"
            bc.save()
            SystemAuditLog.objects.create(barangay=brgy, action_type="TRACK_B_INFORMAL_MOVE", actor_name=actor_name, actor_role=actor_role, reference_code=bc.case_number, details=f"Moved {bc.case_number} to Informal Talk (Usapang Barangay): {notes}")
            request.session["bioas_action_notice"] = f"Track B Selected: {bc.case_number} moved to Informal Talk (Usapang Barangay) in 04D."
            return redirect("/?tier=BARANGAY&module=BLOTTER&b04_tab=D")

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

        elif act == "DELIST_RESPONDENT_201":
            del_qr = request.POST.get("delist_qr", "").strip().upper()
            del_cit = CitizenProfile.objects.filter(barangay=brgy, citizen_qr_id=del_qr).first() if del_qr else None
            del_name = del_cit.full_name if del_cit else del_qr
            if bc.respondent_citizen and (bc.respondent_citizen.citizen_qr_id or "").strip().upper() == del_qr:
                bc.respondent_citizen = None
                if bc.respondent_name and del_cit and bc.respondent_name.strip().upper() == del_cit.full_name.strip().upper():
                    bc.respondent_name = "Unverified / Pending Respondent"
            _cur_qrs = [x.strip().upper() for x in _re.findall(r"QR-[A-Z0-9-]+", bc.narrative_summary or "", flags=_re.I) if x.strip().upper() != del_qr]
            _cur_qrs = list(dict.fromkeys([x for x in _cur_qrs if x != ((bc.complainant_citizen.citizen_qr_id or "").strip().upper() if bc.complainant_citizen else "")]))
            _kept = [ep for ep in bc.extra_parties_list if not ("CO_RESPONDENT" in ep.upper() and (del_qr in ep.upper() or (del_cit and del_cit.full_name.upper() in ep.upper())))]
            _ns = _re.sub(r"\[(?:Additional Involved Parties|Tagged 201 Respondents):[^\]]*\]\s*", "", bc.narrative_summary or "", flags=_re.I).strip()
            _hdrs = ([ "[Additional Involved Parties: " + ", ".join(_kept) + "]" ] if _kept else []) + ([ "[Tagged 201 Respondents: " + ", ".join(_cur_qrs) + "]" ] if _cur_qrs else [])
            bc.narrative_summary = (nl.join(_hdrs) + nl + _ns).strip() if _hdrs else _ns
            if del_cit:
                LuponSummonNotice.objects.filter(blotter_case=bc, recipient_citizen=del_cit).delete()
                if not bc.respondent_citizen and _cur_qrs:
                    _nxt = CitizenProfile.objects.filter(barangay=brgy, citizen_qr_id=_cur_qrs[0], is_archived=False).first()
                    if _nxt: bc.respondent_citizen = _nxt; bc.respondent_name = _nxt.full_name
            bc.save()
            import secrets as _sec
            wt_cat = request.POST.get("wrong_tag_category", "").strip() or "Wrong Tagging Rectification"
            wt_notes = request.POST.get("wrong_tag_notes", "").strip()
            if not wt_notes:
                request.session["bioas_blotter_assess_notice"] = "Action Blocked: Please complete the Incident Documentation pop-up explaining the wrong tagging before delisting."
                return redirect(request.get_full_path())
            yr = timezone.now().year
            inc_no = f"INC-{yr}-{_sec.randbelow(9000)+1000}"
            while BlotterCase.objects.filter(case_number=inc_no).exists():
                inc_no = f"INC-{yr}-{_sec.randbelow(9000)+1000}-{_sec.token_hex(1).upper()}"
            BlotterCase.objects.create(barangay=brgy, case_number=inc_no, category="POLICE_BLOTTER", is_vawc_confidential=False, complainant_name=f"Barangay Desk Audit ({actor_name})", respondent_citizen=None, respondent_name=f"Wrong-Tagging Documentation ({bc.case_number})", incident_date=timezone.localdate(), incident_location=bc.incident_location or "Barangay Hall / Desk", narrative_summary=f"[AUTO-GENERATED WRONG-TAGGING INCIDENT - Source Case {bc.case_number}]\nCategory - {wt_cat}\nDelisted Party - {del_name} ({del_qr}) removed with zero blotter record or clearance hold retained on 201 profile.\nDocumentation Notes - {wt_notes}", stage="ASSESSING", blocks_clearance=False, presiding_officer=actor_name)
            SystemAuditLog.objects.create(barangay=brgy, action_type="BLOTTER_RESPONDENT_DELISTED_PRIVACY", actor_name=actor_name, actor_role=actor_role, reference_code=inc_no, details=f"Created Incident {inc_no} ({wt_cat}) and Delisted {del_name} ({del_qr}) from {bc.case_number} with zero blotter record retained. Notes - {wt_notes}")
            request.session["bioas_blotter_assess_notice"] = f"Incident {inc_no} created for Wrong-Tagging Documentation ({wt_cat}) and {del_name} ({del_qr}) delisted from {bc.case_number} with zero blotter record retained."
            return redirect(request.get_full_path())
        elif act == "UPLOAD_SIGNED_SUMMON":
            f_up = request.FILES.get("signed_summon_file")
            if not f_up:
                request.session["bioas_blotter_assess_err"] = "Choose a scanned/templated KP Form No. 9 Summon file."
                return redirect(request.get_full_path())
            rb = f_up.read(); ct = (getattr(f_up, "content_type", "") or "").lower(); nm = (getattr(f_up, "name", "Summon.pdf") or "Summon.pdf")
            BlotterInternalAnnex.objects.create(blotter_case=bc, title=f"KP Form No. 9 Signed Summon (SUM-{bc.case_number}) - {nm}", file_data=rb, is_pdf=('pdf' in ct or nm.lower().endswith('.pdf')), is_image=ct.startswith('image/'), uploaded_by=f"{actor_name} ({actor_role})")
            request.session["bioas_blotter_assess_notice"] = f"Signed Summon (SUM-{bc.case_number}) uploaded!"
            return redirect(request.get_full_path())
        elif act == "UPLOAD_SIGNED_SUMMON":
            f_up = request.FILES.get("signed_summon_file")
            if not f_up:
                request.session["bioas_blotter_assess_err"] = "Choose a scanned/templated KP Form No. 9 Summon file."
                return redirect(request.get_full_path())
            rb = f_up.read(); ct = (getattr(f_up, "content_type", "") or "").lower(); nm = (getattr(f_up, "name", "Summon.pdf") or "Summon.pdf")
            BlotterInternalAnnex.objects.create(blotter_case=bc, title=f"KP Form No. 9 Signed Summon (SUM-{bc.case_number}) - {nm}", file_data=rb, is_pdf=('pdf' in ct or nm.lower().endswith('.pdf')), is_image=ct.startswith('image/'), uploaded_by=f"{actor_name} ({actor_role})")
            request.session["bioas_blotter_assess_notice"] = f"Signed Summon (SUM-{bc.case_number}) uploaded!"
            return redirect(request.get_full_path())
        elif act == "RETURN_TO_FRONTDESK":
            if not is_decision_official:
                request.session["bioas_blotter_assess_err"] = "Only Punong Barangay, Councilor, or Lupon Member can return a case to Front-Desk."
                return redirect(request.get_full_path())
            bc.stage = "ASSESSING"
            bc.reopen_reason = f"[Returned to Front-Desk by {actor_name} ({actor_role})] {notes}".strip()
            bc.save()
            SystemAuditLog.objects.create(barangay=brgy, action_type="BLOTTER_RETURNED_FRONTDESK", actor_name=actor_name, actor_role=actor_role, reference_code=bc.case_number, details=f"Returned {bc.case_number} to Front-Desk for further intake verification. {notes}".strip())
            request.session["bioas_blotter_assess_notice"] = f"Case {bc.case_number} returned to Front-Desk Intake queue."
            return redirect(request.get_full_path())
        elif act in ("TRIGGER_KP_RESCHEDULE", "ISSUE_KP_ESUMMON", "ISSUE_KP_CFA", "ISSUE_KP_SETTLEMENT", "ISSUE_KP_EXECUTION"):
            from governance.kp_reschedule_flow import handle_kp_reschedule_and_cfa
            if handle_kp_reschedule_and_cfa(request, bc, brgy, actor_name, actor_role, is_decision_official, is_endorsed_next_tier):
                return redirect(request.get_full_path())
        elif False:
            if not is_decision_official:
                request.session["bioas_blotter_assess_err"] = "Decision Authority Required: Only Punong Barangay, Peace & Order Councilor, or Lupon Member can issue KP Form No. 9 e-Summon & Official BLT."
                return redirect(request.get_full_path())
            if not is_endorsed_next_tier:
                request.session["bioas_blotter_assess_err"] = "Action Idle: Front-Desk must first complete intake and click Submit & Endorse to Next Tier."
                return redirect(request.get_full_path())
            from blotter.models import LuponSummonNotice
            h_date = request.POST.get('hearing_date', '').strip()
            h_time = request.POST.get('hearing_time', '').strip()
            from datetime import datetime as _dt, timedelta as _td
            _now_loc = timezone.localtime()
            _grace_loc = _now_loc - _td(minutes=15)
            if _is_past_schedule(h_date, h_time, _grace_loc):
                request.session["bioas_blotter_assess_err"] = f"Invalid Schedule: Date and time cannot be set earlier than 15 minutes ago ({_now_loc.strftime('%b %d, %Y %I:%M %p')})."
                return redirect(request.get_full_path())
            venue = request.POST.get('venue', '').strip() or 'Barangay Lupon Session Hall'
            raw_targets = request.POST.getlist('summon_target')
            if not h_date or not h_time:
                request.session['bioas_blotter_assess_err'] = 'Please set both Hearing Date and Hearing Time before issuing KP Form No. 9 e-Summons.'
                return redirect(request.get_full_path())
            try:
                _hd = _dt.strptime(h_date, '%Y-%m-%d').date()
                _ht = _dt.strptime(h_time[:5], '%H:%M').time()
                _chosen_dt = timezone.make_aware(_dt.combine(_hd, _ht), _now_loc.tzinfo)
                if _chosen_dt < _grace_loc.replace(second=0, microsecond=0):
                    request.session['bioas_blotter_assess_err'] = f'Invalid Schedule - Cannot set a hearing time ({h_time}) more than 15 minutes in the past for today ({_now_loc.strftime("%b %d, %Y %I:%M %p")}).'
                    return redirect(request.get_full_path())
            except ValueError:
                pass
            created_cnt = 0
            for item in raw_targets:
                if ':' not in item:
                    continue
                role_code, cid_str = item.split(':', 1)
                if not cid_str.isdigit():
                    continue
                cit_obj = CitizenProfile.objects.filter(id=int(cid_str), barangay=brgy).first()
                if not cit_obj:
                    continue
                scode = f'SUM-{bc.case_number}-{cit_obj.id}'
                t_att = bc.next_attempt_number if bc.is_reschedule_unlocked else bc.current_attempt_number
                scode = f'SUM-{bc.case_number}-{cit_obj.id}-T{t_att}' if t_att > 1 else scode
                LuponSummonNotice.objects.update_or_create(blotter_case=bc, recipient_citizen=cit_obj, attempt_number=t_att, defaults={'barangay': brgy, 'summon_code': scode, 'party_role': role_code[:25], 'hearing_date': h_date, 'hearing_time': h_time, 'venue': venue, 'issued_by': f'{actor_name} ({actor_role})', 'status': 'ISSUED_UNREAD', 'acknowledged_at': None, 'citizen_note': '', 'reschedule_reason': ''})
                created_cnt += 1
            witness_id = request.POST.get('witness_citizen_id', '').strip()
            if witness_id.isdigit():
                w_cit = CitizenProfile.objects.filter(id=int(witness_id), barangay=brgy, is_archived=False).first()
                if w_cit:
                    scode = f'SUM-{bc.case_number}-{w_cit.id}'
                    t_att = bc.next_attempt_number if bc.is_reschedule_unlocked else bc.current_attempt_number
                    scode = f'SUM-{bc.case_number}-{w_cit.id}-T{t_att}' if t_att > 1 else scode
                    LuponSummonNotice.objects.update_or_create(blotter_case=bc, recipient_citizen=w_cit, attempt_number=t_att, defaults={'barangay': brgy, 'summon_code': scode, 'party_role': 'WITNESS', 'hearing_date': h_date, 'hearing_time': h_time, 'venue': venue, 'issued_by': f'{actor_name} ({actor_role})', 'status': 'ISSUED_UNREAD', 'acknowledged_at': None, 'citizen_note': '', 'reschedule_reason': ''})
                    created_cnt += 1
            if created_cnt == 0:
                request.session['bioas_blotter_assess_err'] = 'Select at least one party (Complainant, Respondent, or 201 Witness) to issue an e-Summon.'
                return redirect(request.get_full_path())
            official_tags = []
            tanod_standby_officers = []
            t_att_cur = bc.next_attempt_number if bc.is_reschedule_unlocked else bc.current_attempt_number
            for _tqr in _tagged_qr_list:
                _tc = CitizenProfile.objects.filter(barangay=brgy, citizen_qr_id__iexact=_tqr).first()
                if _tc and not LuponSummonNotice.objects.filter(blotter_case=bc, recipient_citizen=_tc, attempt_number=t_att_cur).exists():
                    _tcode = f'SUM-{bc.case_number}-{_tc.id}-T{t_att_cur}' if t_att_cur > 1 else f'SUM-{bc.case_number}-{_tc.id}'
                    LuponSummonNotice.objects.update_or_create(blotter_case=bc, recipient_citizen=_tc, attempt_number=t_att_cur, defaults={'barangay': brgy, 'summon_code': _tcode, 'party_role': 'RESPONDENT', 'hearing_date': h_date, 'hearing_time': h_time, 'venue': venue, 'issued_by': f'{actor_name} ({actor_role})', 'status': 'ISSUED_UNREAD', 'acknowledged_at': None, 'citizen_note': '', 'reschedule_reason': ''})
            for field_nm, role_lbl in [('official_captain_id', 'Punong Barangay'), ('official_councilor1_id', 'Councilor #1'), ('official_councilor2_id', 'Councilor #2'), ('official_lupon_id', 'Lupon Justice'), ('official_secretary_id', 'Barangay Secretary'), ('official_chief_tanod_id', 'Chief of Tanod (Peace & Order Standby)')]:
                oid = request.POST.get(field_nm, '').strip()
                if oid.isdigit():
                    st_obj = (BarangayStaffProfile.objects.filter(id=int(oid), barangay=brgy, is_term_active=True).select_related('user', 'citizen').first() or BarangayStaffProfile.objects.filter(id=int(oid), is_term_active=True, approval_status='ACTIVE').select_related('user', 'citizen').first())
                    if st_obj:
                        official_tags.append(f'{role_lbl}: {st_obj.full_name}')
                        if st_obj.role == 'HEPE':
                            tanod_standby_officers.append(st_obj)
                        off_cit = st_obj.citizen or next((c for c in CitizenProfile.objects.filter(barangay=brgy) if c.full_name.strip().lower() == (st_obj.full_name or '').strip().lower()), None)
                        if off_cit and not LuponSummonNotice.objects.filter(blotter_case=bc, recipient_citizen=off_cit, attempt_number=t_att_cur).exists():
                            _ocode = f'SUM-{bc.case_number}-{off_cit.id}-T{t_att_cur}' if t_att_cur > 1 else f'SUM-{bc.case_number}-{off_cit.id}'
                            LuponSummonNotice.objects.update_or_create(blotter_case=bc, recipient_citizen=off_cit, attempt_number=t_att_cur, defaults={'barangay': brgy, 'summon_code': _ocode, 'party_role': 'HEARING_OFFICIAL', 'hearing_date': h_date, 'hearing_time': h_time, 'venue': venue, 'issued_by': f'{actor_name} ({actor_role})', 'status': 'ISSUED_UNREAD', 'acknowledged_at': None, 'citizen_note': '', 'reschedule_reason': ''})
            old_no = bc.case_number
            if not old_no.startswith('BLT-'):
                blt_no = old_no.replace('INC-', 'BLT-', 1).replace('KP-', 'BLT-', 1) if (old_no.startswith('INC-') or old_no.startswith('KP-')) else f'BLT-{timezone.now().year}-{secrets.randbelow(9000)+1000}'
                if BlotterCase.objects.filter(case_number=blt_no).exclude(id=bc.id).exists():
                    blt_no = f'BLT-{timezone.now().year}-{secrets.randbelow(9000)+1000}-{secrets.token_hex(1).upper()}'
                bc.case_number = blt_no
                for s_obj in LuponSummonNotice.objects.filter(blotter_case=bc):
                    s_obj.summon_code = f'SUM-{blt_no}-{s_obj.recipient_citizen_id}'
                    s_obj.save(update_fields=['summon_code'])
                _hdr_keep = nl.join(_re.findall(r'\[(?:Additional Involved Parties|Tagged 201 Respondents):[^\]]*\]', bc.narrative_summary or '', flags=_re.I))
                _off_line = ('[Assigned Hearing Officials: ' + ', '.join(official_tags) + ']') if official_tags else ''
                _prefix_parts = [x for x in (_hdr_keep, _off_line) if x]
                _prefix = (nl.join(_prefix_parts) + nl) if _prefix_parts else ''
                bc.narrative_summary = f'{_prefix}[Escalated to Formal KP Blotter {blt_no} & KP Form No. 9 e-Summon Issued from {old_no}]{nl}' + (bc.clean_narrative or '')
            elif official_tags:
                _off_line = '[Assigned Hearing Officials: ' + ', '.join(official_tags) + ']'
                bc.narrative_summary = f'{_off_line}{nl}' + (bc.narrative_summary or '')
            bc.stage = 'SUMMONS_ISSUED'
            bc.presiding_officer = actor_name
            bc.save()
            try:
                from governance.kp9_summon_pdf import render_kp9_summon_pdf
                _t_cur = bc.current_attempt_number or 1
                _s_pdf0 = render_kp9_summon_pdf(bc, as_png=False, attempt_num=_t_cur)
                _s_ttl0 = f'KP Form No. 9 e-Summon (Attempt {_t_cur} of 3) - {bc.case_number}'
                BlotterInternalAnnex.objects.update_or_create(
                    blotter_case=bc, title=_s_ttl0,
                    defaults={'file_data': _s_pdf0, 'is_pdf': True, 'is_image': False, 'uploaded_by': f'{actor_name} ({actor_role})'}
                )
            except Exception:
                pass
            for s_n in LuponSummonNotice.objects.filter(blotter_case=bc, attempt_number=bc.current_attempt_number).select_related('recipient_citizen'):
                _rc = s_n.recipient_citizen
                if _rc and _rc.email_address:
                    try:
                        from django.core.mail import send_mail
                        from django.conf import settings as _djs
                        send_mail(f'[{brgy.name}] Official KP Form No. 9 e-Summon / Patawag ({bc.case_number})', f'Good day {_rc.full_name},{nl}{nl}Official KP Form No. 9 e-Summon (Patawag) has been issued by Barangay {brgy.name} under Official Blotter {bc.case_number} ({s_n.party_role}) for Hearing on {h_date} at {h_time} ({venue}). Please log in to your BIOAS Citizen Portal to view the complete case details and acknowledge your e-Summon.{nl}{nl}Barangay {brgy.name}', getattr(_djs, 'DEFAULT_FROM_EMAIL', None), [_rc.email_address], fail_silently=True)
                    except Exception:
                        pass
            for _hepe in tanod_standby_officers:
                SystemAuditLog.objects.create(barangay=brgy, action_type='TANOD_CONFIDENTIAL_STANDBY_DISPATCH', actor_name=actor_name, actor_role=actor_role, reference_code=bc.case_number, details=f'Confidential Security Standby Notice sent to Chief of Tanod {_hepe.full_name} for {bc.case_number} on {h_date} at {h_time} ({venue}) — ZERO case narrative disclosed; deploy Tanod peacekeeping backup as needed.')
                _hepe_email = getattr(getattr(_hepe, 'user', None), 'email', '')
                if _hepe_email:
                    try:
                        from django.core.mail import send_mail
                        from django.conf import settings as _djs
                        send_mail(f'[{brgy.name}] Confidential Peace & Order Standby Detail ({bc.case_number})', f'Good day Chief Tanod {_hepe.full_name},{nl}{nl}CONFIDENTIAL SECURITY STANDBY NOTICE (No Case Narrative Disclosed): You are requested to assign and deploy Barangay Tanod peacekeeping backup on {h_date} at {h_time} at {venue} for scheduled Lupon Session {bc.case_number}.{nl}{nl}Barangay {brgy.name}', getattr(_djs, 'DEFAULT_FROM_EMAIL', None), [_hepe_email], fail_silently=True)
                    except Exception:
                        pass
            SystemAuditLog.objects.create(barangay=brgy, action_type='KP_ESUMMON_ISSUED', actor_name=actor_name, actor_role=actor_role, reference_code=bc.case_number, details=f'Issued KP Form No. 9 e-Summon to {created_cnt} participant(s) for {h_date} {h_time} at {venue} ({old_no} -> {bc.case_number}).')
            request.session['bioas_action_notice'] = f'Official KP Blotter {bc.case_number} generated & KP Form No. 9 e-Summon dispatched to {created_cnt} participant(s)!'
            return redirect('/?tier=BARANGAY&module=BLOTTER&b04_tab=B')
        elif act in ("UPDATE_KP_STAGE", "PROCEED_NEXT_TIER"):
            if bc.is_vawc_confidential:
                request.session["bioas_blotter_assess_err"] = "RA 9262 Prohibition: KP mediation / BLT escalation is not permitted on VAWC or Child Protection cases."
                return redirect(request.get_full_path())
            if not is_endorsed_next_tier:
                bc.stage = "FILED_INTAKE"
                bc.reopen_reason = f"[Endorsed to Next Tier (Lupon / Councilor / Punong Barangay) by {actor_name} ({actor_role})] {notes}".strip()
                bc.save()
                SystemAuditLog.objects.create(barangay=brgy, action_type="BLOTTER_ENDORSED_NEXT_TIER", actor_name=actor_name, actor_role=actor_role, reference_code=bc.case_number, details=f"Front-Desk endorsed {bc.case_number} to Next Tier (Lupon / Councilor / Captain). {notes}".strip())
                request.session["bioas_blotter_assess_notice"] = f"Case {bc.case_number} submitted & endorsed to Next Tier (Lupon / Councilor / Punong Barangay). Your Front-Desk intake task is now complete."
        return redirect(request.get_full_path())

    _lh = brgy.letterheads.filter(is_current=True).first() or brgy.letterheads.order_by("-id").first() if hasattr(brgy, "letterheads") else None
    _cm_obj = getattr(brgy, "city_municipality", None)
    _prov_obj = getattr(brgy, "province", None) or getattr(_cm_obj, "province", None)
    city_logo_url = (_lh.city_logo.url if (_lh and _lh.city_logo) else (_cm_obj.official_seal.url if (_cm_obj and getattr(_cm_obj, "official_seal", None)) else ""))
    brgy_logo_url = (_lh.barangay_logo.url if (_lh and _lh.barangay_logo) else "")
    lgu_prov_name = (getattr(_prov_obj, "name", str(_prov_obj)) if _prov_obj else "").upper()
    lgu_city_name = (getattr(_cm_obj, "name", str(_cm_obj)) if _cm_obj else "").upper()
    _active_staff = list(BarangayStaffProfile.objects.filter(barangay=brgy, is_term_active=True, approval_status='ACTIVE').order_by('full_name'))
    staff_captains = [s for s in _active_staff if s.role == 'CAPTAIN']
    staff_councilors = [s for s in _active_staff if s.role == 'COUNCILOR']
    staff_lupon = [s for s in _active_staff if s.role == 'LUPON']
    staff_secretaries = [s for s in _active_staff if s.role in ('SECRETARY', 'ASST_SECRETARY')]
    staff_chief_tanod = [s for s in _active_staff if s.role == 'HEPE']
    _all_sm = list(bc.summons.select_related("recipient_citizen").order_by("attempt_number", "id"))
    _att_nums = sorted({s.attempt_number for s in _all_sm}) or [1]
    summon_matrix_cols = []
    for _an in _att_nums:
        _samp = next((s for s in _all_sm if s.attempt_number == _an), None)
        _lbl = (_samp.round_label if (_samp and _samp.round_label) else ("1st Summon" if _an == 1 else f"Reschedule #{_an - 1} (Attempt {_an})"))
        summon_matrix_cols.append({"num": _an, "label": _lbl, "reason": (_samp.reschedule_reason if _samp else "")})
    _party_map = {}
    for s in _all_sm:
        _pid = s.recipient_citizen_id or s.id
        if _pid not in _party_map:
            _party_map[_pid] = {"name": s.recipient_citizen.full_name if s.recipient_citizen else "Citizen", "role": s.get_party_role_display(), "by_att": {}}
        _party_map[_pid]["by_att"][s.attempt_number] = s
    summon_matrix_rows = []
    for _p in _party_map.values():
        _cells = []
        for _c in summon_matrix_cols:
            _s = _p["by_att"].get(_c["num"])
            _cells.append({"date": _s.hearing_date.strftime("%b %d, %Y") if (_s and _s.hearing_date) else "—", "time": _s.hearing_time.strftime("%I:%M %p") if (_s and _s.hearing_time) else "", "code": f"SUM-{bc.case_number}" if _s else "", "status": _s.get_status_display() if _s else "Not Issued", "reason": (_s.reschedule_reason if _s else "")})
        summon_matrix_rows.append({"name": _p["name"], "role": _p["role"], "cells": _cells})
    return render(request, "governance/blotter_assess.html", {
        "settlement_meta": __import__("governance.kp_settlement_exec_pdf", fromlist=["parse_settlement_meta"]).parse_settlement_meta(bc), "summon_matrix_cols": summon_matrix_cols, "summon_matrix_rows": summon_matrix_rows,
        "staff_captains": staff_captains, "staff_councilors": staff_councilors, "staff_lupon": staff_lupon, "staff_secretaries": staff_secretaries, "staff_chief_tanod": staff_chief_tanod,
        "city_logo_url": city_logo_url, "brgy_logo_url": brgy_logo_url, "lgu_prov_name": lgu_prov_name, "lgu_city_name": lgu_city_name,
        "bc": bc, "brgy": brgy, "actor_name": actor_name, "actor_role": actor_role, "is_decision_official": is_decision_official, "is_front_desk": is_front_desk, "is_endorsed_next_tier": is_endorsed_next_tier,
        "annexes": list(bc.internal_annexes.all()), "issued_summons": list(bc.summons.select_related("recipient_citizen").order_by("id")), "issued_summons": list(bc.summons.select_related("recipient_citizen").order_by("id")),
        "is_case_locked": bc.stage in ("SETTLED_MEDIATION", "SETTLED_CONCILIATION", "CFA_ISSUED", "DISMISSED", "CLOSED_ARCHIVED"),
        "notice": notice, "err_msg": err_msg, "residents": residents, "residents_json": residents_json, "comp_photo_src": ((getattr(bc.complainant_citizen, "photo_data_uri", "") or (bc.complainant_citizen.photo.url if bc.complainant_citizen and bc.complainant_citizen.photo else "")) if bc.complainant_citizen else ""), "summons_list": summons_list, "today_iso": timezone.localtime(timezone.now()).strftime("%Y-%m-%d"), "can_reschedule_now": (lambda _s, _p: (True if (not _s or not _s.hearing_date or not _p(_s.hearing_date, _s.hearing_time)) else timezone.localtime(timezone.now()) >= _p(_s.hearing_date, _s.hearing_time)))(bc.summons.filter(attempt_number=bc.current_attempt_number).first(), __import__("governance.kp_reschedule_flow", fromlist=["_parse_local_dt"])._parse_local_dt), "active_hearing_label": (lambda _s, _p: (_p(_s.hearing_date, _s.hearing_time).strftime("%b %d, %Y %I:%M %p") if (_s and _s.hearing_date and _p(_s.hearing_date, _s.hearing_time)) else ""))(bc.summons.filter(attempt_number=bc.current_attempt_number).first(), __import__("governance.kp_reschedule_flow", fromlist=["_parse_local_dt"])._parse_local_dt), "complainant_rows": complainant_rows, "party_rows": party_rows, "stmt_revisions_json": _json.dumps([{"rev": i+1, "header": m.group(1), "body": m.group(2).strip()} for i, m in enumerate(_re.finditer(r"\[(Complainant Interview Statement[^\]]+)\]:\s*(.*?)(?=\n\n\[|$)", bc.clean_narrative or "", flags=_re.S))]),
    })

from django.views.decorators.clickjacking import xframe_options_sameorigin

@xframe_options_sameorigin
@login_required
@xframe_options_sameorigin
def blotter_annex_serve(request, annex_id):
    import io
    from django.http import HttpResponse
    from django.shortcuts import get_object_or_404
    ax = get_object_or_404(BlotterInternalAnnex, id=annex_id)
    raw_bytes = bytes(ax.file_data) if ax.file_data else (ax.file.read() if (ax.file and ax.file.storage.exists(ax.file.name)) else None)
    if not raw_bytes:
        return HttpResponse("<div style=font-family:sans-serif;padding:24px;max-width:520px;margin:40px auto;border:1px solid #fecaca;background:#fef2f2;color:#991b1b;border-radius:12px><strong>Legacy Pre-Migration Attachment Cleared on Server Deploy</strong><p>Please close this tab, click <b>Unmerge</b> on the old entry, and re-upload the document so it is saved permanently in the BIOAS PostgreSQL database.</p></div>", status=200)
    pg_param = request.GET.get("page", "").strip()
    if pg_param.isdigit() and ax.is_pdf:
        from pypdf import PdfReader, PdfWriter
        reader = PdfReader(io.BytesIO(raw_bytes))
        pg_idx = int(pg_param) - 1
        if 0 <= pg_idx < len(reader.pages):
            writer = PdfWriter()
            writer.add_page(reader.pages[pg_idx])
            out_buf = io.BytesIO()
            writer.write(out_buf)
            resp = HttpResponse(out_buf.getvalue(), content_type="application/pdf")
            resp["Content-Disposition"] = f"inline; filename=page_{pg_param}_{ax.file.name.split(chr(47))[-1]}"
            return resp
    resp = HttpResponse(raw_bytes, content_type=ax.content_type or "application/octet-stream")
    resp["Content-Disposition"] = f"inline; filename={ax.file.name.split(chr(47))[-1]}"
    return resp


@xframe_options_sameorigin
@login_required
def blotter_print_page(request, case_id):
    import io, re
    from django.shortcuts import get_object_or_404
    bc = get_object_or_404(BlotterCase, id=case_id)
    brgy = bc.barangay
    paper = request.GET.get("paper", "A4").strip()
    if paper not in ("A4", "letter"):
        paper = "A4"
    _lh = brgy.letterheads.filter(is_current=True).first() or brgy.letterheads.order_by("-id").first() if hasattr(brgy, "letterheads") else None
    _cm = getattr(brgy, "city_municipality", None)
    _pv = getattr(brgy, "province", None) or getattr(_cm, "province", None)
    city_logo_url = (_lh.city_logo.url if (_lh and _lh.city_logo) else (_cm.official_seal.url if (_cm and getattr(_cm, "official_seal", None)) else ""))
    brgy_logo_url = (_lh.barangay_logo.url if (_lh and _lh.barangay_logo) else "")
    prov_name = (getattr(_pv, "name", str(_pv)) if _pv else "").upper()
    city_name = re.sub(r"(^CITY\s+OF\s+|\s+CITY$)", "", (getattr(_cm, "name", str(_cm)) if _cm else ""), flags=re.I).strip().upper()
    brgy_name = re.sub(r"^BARANGAY\s+", "", (brgy.name or ""), flags=re.I).strip().upper()
    raw = bc.formal_blotter_document
    b_start = raw.find("DOCKET / INCIDENT")
    body_txt = re.sub(r"^=+\s*$", "", (raw[b_start:] if b_start != -1 else raw), flags=re.M).strip()
    _h_st = body_txt.find("CHRONOLOGICAL STATEMENT")
    if _h_st != -1:
        _line_end = body_txt.find("\n", _h_st)
        _rule_end = body_txt.find("\n", _line_end + 1)
        _next_sec = body_txt.find("INTERNAL BARANGAY", _rule_end)
        if _next_sec == -1:
            _next_sec = body_txt.find("ELECTRONIC FILING", _rule_end)
        _prev_rule = body_txt.rfind("\n", 0, _next_sec - 2) if _next_sec != -1 else -1
        if _rule_end != -1 and _prev_rule > _rule_end:
            before_stmt = body_txt[:_rule_end + 1]
            stmt_text = body_txt[_rule_end + 1:_prev_rule].strip()
            after_stmt = body_txt[_prev_rule:]
        else:
            before_stmt, stmt_text, after_stmt = body_txt, "", ""
    else:
        before_stmt, stmt_text, after_stmt = body_txt, "", ""
    annex_pages = []
    for idx, ax in enumerate(bc.internal_annexes.all(), start=1):
        if ax.is_pdf:
            raw_b = bytes(ax.file_data) if ax.file_data else (ax.file.read() if (ax.file and ax.file.storage.exists(ax.file.name)) else None)
            num_p = 1
            if raw_b:
                try:
                    from pypdf import PdfReader
                    num_p = max(1, len(PdfReader(io.BytesIO(raw_b)).pages))
                except Exception:
                    num_p = 1
            for p in range(1, num_p + 1):
                annex_pages.append({"num": idx, "title": ax.title, "page": p, "total": num_p, "kind": "pdf", "url": f"/blotter-annex/{ax.id}/?page={p}"})
        elif ax.is_image:
            annex_pages.append({"num": idx, "title": ax.title, "page": 1, "total": 1, "kind": "img", "url": f"/blotter-annex/{ax.id}/"})
        else:
            annex_pages.append({"num": idx, "title": ax.title, "page": 1, "total": 1, "kind": "doc", "url": f"/blotter-annex/{ax.id}/"})
    return render(request, "governance/blotter_print.html", {
        "bc": bc, "brgy": brgy, "paper": paper,
        "city_logo_url": city_logo_url, "brgy_logo_url": brgy_logo_url,
        "prov_name": prov_name, "city_name": city_name, "brgy_name": brgy_name,
        "before_stmt": before_stmt, "stmt_text": stmt_text, "after_stmt": after_stmt,
        "annex_pages": annex_pages,
    })


@xframe_options_sameorigin
@login_required
def blotter_merged_pdf(request, case_id):
    import io, re, textwrap
    from django.http import HttpResponse
    from django.shortcuts import get_object_or_404
    from PIL import Image, ImageDraw, ImageFont, ImageOps
    from pypdf import PdfReader, PdfWriter

    bc = get_object_or_404(BlotterCase, id=case_id)
    brgy = bc.barangay
    paper = request.GET.get("paper", "A4").strip()
    W, H = (1700, 2200) if paper == "letter" else (1654, 2339)
    ML, MR, MT, MB = 115, 115, 105, 110
    CW = W - ML - MR

    def _fnt(sz, b=False, m=False):
        paths = (
            ["C:/Windows/Fonts/courbd.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"] if (m and b) else
            ["C:/Windows/Fonts/cour.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"] if m else
            ["C:/Windows/Fonts/timesbd.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"] if b else
            ["C:/Windows/Fonts/times.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"]
        )
        for p in paths:
            try:
                return ImageFont.truetype(p, sz)
            except Exception:
                pass
        return ImageFont.load_default()

    fh_b, fh, ft = _fnt(27, True), _fnt(23), _fnt(23, True)
    fm, fm_b, fb = _fnt(19, False, True), _fnt(19, True, True), _fnt(22)
    _lh = brgy.letterheads.filter(is_current=True).first() or brgy.letterheads.order_by("-id").first() if hasattr(brgy, "letterheads") else None
    _cm = getattr(brgy, "city_municipality", None)
    _pv = getattr(brgy, "province", None) or getattr(_cm, "province", None)
    prov_n = (getattr(_pv, "name", str(_pv)) if _pv else "").upper()
    city_n = re.sub(r"(^CITY\s+OF\s+|\s+CITY$)", "", (getattr(_cm, "name", str(_cm)) if _cm else ""), flags=re.I).strip().upper()
    brgy_n = re.sub(r"^BARANGAY\s+", "", (brgy.name or ""), flags=re.I).strip().upper()

    def _seal(im_dst, fld, x, y, lbl):
        try:
            with fld.open("rb") as fh_s:
                im = ImageOps.contain(Image.open(fh_s).convert("RGBA"), (132, 132))
            im_dst.paste(im, (x + (132 - im.width) // 2, y + (132 - im.height) // 2), im)
            return
        except Exception:
            pass
        d = ImageDraw.Draw(im_dst)
        d.ellipse([x, y, x + 132, y + 132], outline="#475569", width=3)
        d.text((x + 66, y + 66), lbl, fill="#334155", font=fm_b, anchor="mm")

    pages = []
    cur = Image.new("RGB", (W, H), "white")
    draw = ImageDraw.Draw(cur)
    _seal(cur, (_lh.city_logo if (_lh and _lh.city_logo) else getattr(_cm, "official_seal", None)), ML, MT, "LGU\nSEAL")
    _seal(cur, (_lh.barangay_logo if (_lh and _lh.barangay_logo) else None), W - MR - 132, MT, "BRGY\nSEAL")
    hy = MT + 6
    for t_s, f_s, st_s in [("REPUBLIC OF THE PHILIPPINES", fh_b, 32), (f"PROVINCE OF {prov_n}", fh, 28), (f"CITY OF {city_n}", fh, 28), (f"BARANGAY {brgy_n}", fh_b, 30), ("OFFICE OF THE LUPONG TAGAPAMAYAPA", ft, 30)]:
        draw.text((W // 2, hy), t_s, fill="#111111", font=f_s, anchor="ma")
        hy += st_s
    y = max(MT + 145, hy + 10)
    draw.line([(ML, y), (W - MR, y)], fill="#111111", width=4)
    y += 16
    draw.text((W // 2, y), "OFFICIAL BARANGAY BLOTTER / KATARUNGANG PAMBARANGAY RECORD (KP FORM NO. 7)", fill="#111111", font=ft, anchor="ma")
    y += 38

    def _next_pg():
        nonlocal cur, draw, y
        pages.append(cur)
        cur = Image.new("RGB", (W, H), "white")
        draw = ImageDraw.Draw(cur)
        y = MT + 30
        draw.line([(ML, MT + 20), (W - MR, MT + 20)], fill="#111111", width=2)

    def _measure_h(txt_blk, f_sz):
        w_cols = int(round(95 * (19.0 / f_sz)))
        l_step = int(round(24 * (f_sz / 19.0)))
        d_step = max(10, int(round(14 * (f_sz / 19.0))))
        tot_h = 0
        for ln in txt_blk.splitlines():
            if set(ln.strip()) == {"-"} and len(ln.strip()) >= 10:
                tot_h += d_step
            else:
                wls = textwrap.wrap(ln, width=w_cols) if ln.strip() else [""]
                tot_h += len(wls) * l_step
        return tot_h, w_cols, l_step, d_step

    def _pick_fit(txt_blk, avail_h):
        for cand in (19, 18, 17, 16, 15):
            th, wc, ls, ds = _measure_h(txt_blk, cand)
            if th <= avail_h:
                return cand, wc, ls, ds
        _, wc, ls, ds = _measure_h(txt_blk, 15)
        return 15, wc, ls, ds

    def _render_block(txt_blk, start_avail_h):
        nonlocal y
        f_sz, w_cols, l_step, d_step = _pick_fit(txt_blk, start_avail_h)
        f_reg = _fnt(f_sz, False, True)
        f_bld = _fnt(f_sz, True, True)
        for line in txt_blk.splitlines():
            if set(line.strip()) == {"-"} and len(line.strip()) >= 10:
                if y + d_step > H - MB:
                    _next_pg()
                draw.line([(ML, y + d_step // 2), (W - MR, y + d_step // 2)], fill="#64748b", width=2)
                y += d_step
                continue
            is_s = bool(re.match(r"^(I|II|III|IV|V|VI)\.\s+", line.strip())) or line.strip().startswith("PAGE 2")
            for wl in (textwrap.wrap(line, width=w_cols) if line.strip() else [""]):
                if y + l_step + 1 > H - MB:
                    _next_pg()
                draw.text((ML, y), wl, fill="#111111", font=(f_bld if is_s else f_reg))
                y += l_step

    raw = bc.formal_blotter_document
    bs = raw.find("DOCKET / INCIDENT")
    btxt = re.sub(r"^=+\s*$", "", (raw[bs:] if bs != -1 else raw), flags=re.M).strip()
    parts = [pt.strip() for pt in btxt.split("\f") if pt.strip()]
    for p_idx, part_txt in enumerate(parts):
        if p_idx > 0:
            _next_pg()
        _render_block(part_txt, (H - MB) - y)
    pages.append(cur)

    import gc
    kb = io.BytesIO()
    pages[0].save(kb, format="PDF", resolution=200.0, save_all=True, append_images=pages[1:])
    for _pg in pages:
        try:
            _pg.close()
        except Exception:
            pass
    pages.clear()
    gc.collect()
    kb.seek(0)
    writer = PdfWriter()
    for p in PdfReader(kb).pages:
        writer.add_page(p)
    kb.close()

    for idx, ax in enumerate(bc.internal_annexes.all().iterator(chunk_size=1), start=1):
        rb = bytes(ax.file_data) if ax.file_data else (ax.file.read() if (ax.file and ax.file.storage.exists(ax.file.name)) else None)
        if not rb:
            continue
        if ax.is_pdf:
            try:
                _bio_p = io.BytesIO(rb)
                for p in PdfReader(_bio_p).pages:
                    writer.add_page(p)
                _bio_p.close()
            except Exception:
                pass
        elif ax.is_image:
            try:
                _bio_i = io.BytesIO(rb)
                _raw_im = Image.open(_bio_i)
                try:
                    _raw_im.draft("RGB", (CW, H - MT - MB - 60))
                except Exception:
                    pass
                _conv_im = _raw_im.convert("RGB")
                _raw_im.close()
                im = ImageOps.contain(_conv_im, (CW, H - MT - MB - 60))
                _conv_im.close()
                pg_i = Image.new("RGB", (W, H), "white")
                di = ImageDraw.Draw(pg_i)
                di.text((ML, MT), f"ANNEX #{idx} - {ax.title}", fill="#111111", font=ft)
                di.line([(ML, MT + 32), (W - MR, MT + 32)], fill="#111111", width=3)
                pg_i.paste(im, (ML + (CW - im.width) // 2, MT + 48))
                im.close()
                ib = io.BytesIO()
                pg_i.save(ib, format="PDF", resolution=200.0)
                pg_i.close()
                ib.seek(0)
                for p in PdfReader(ib).pages:
                    writer.add_page(p)
                ib.close()
                _bio_i.close()
            except Exception:
                pass
        del rb
        gc.collect()

    fb_out = io.BytesIO()
    writer.write(fb_out)
    pdf_bytes_out = fb_out.getvalue()
    fb_out.close()
    gc.collect()
    resp = HttpResponse(pdf_bytes_out, content_type="application/pdf")
    resp["Content-Disposition"] = f"inline; filename=KP7_{bc.case_number}.pdf"
    return resp

@xframe_options_sameorigin
def blotter_summon_pdf(request, case_id):
    from django.http import HttpResponse, HttpResponseForbidden
    from django.shortcuts import get_object_or_404
    from governance.kp9_summon_pdf import render_kp9_summon_pdf
    from citizens.models import CitizenProfile
    bc = get_object_or_404(BlotterCase, id=case_id)
    sp = getattr(request.user, "staff_profile", None)
    cid = request.session.get("citizen_auth_id")
    cit = CitizenProfile.objects.filter(id=cid).first() if cid else getattr(request.user, "citizen_profile", None)
    is_staff = bool(getattr(request.user, "is_authenticated", False) and (request.user.is_superuser or (sp and sp.barangay_id == bc.barangay_id)))
    is_party = bool(cit and (bc.complainant_citizen_id == cit.id or bc.respondent_citizen_id == cit.id or bc.summons.filter(recipient_citizen=cit).exists() or bc.summons.filter(recipient_citizen__barangay=cit.barangay, recipient_citizen__first_name__iexact=cit.first_name, recipient_citizen__last_name__iexact=cit.last_name).exists()))
    if not (is_staff or is_party):
        return HttpResponseForbidden("Access Restricted")
    raw_mode = (request.GET.get("raw") or "").strip().lower()
    _att_q = int(request.GET.get('attempt')) if (request.GET.get('attempt') or '').isdigit() else None
    if raw_mode == "img":
        png_bytes = render_kp9_summon_pdf(bc, as_png=True, attempt_num=_att_q)
        resp = HttpResponse(png_bytes, content_type="image/png")
        resp["Content-Disposition"] = f'inline; filename="SUM-{bc.case_number}.png"'
        return resp
    pdf_bytes = render_kp9_summon_pdf(bc, as_png=False, attempt_num=_att_q)
    resp = HttpResponse(pdf_bytes, content_type="application/pdf")
    disp = "attachment" if raw_mode == "1" else "inline"
    resp["Content-Disposition"] = f'{disp}; filename="SUM-{bc.case_number}.pdf"'
    return resp
@xframe_options_sameorigin
def blotter_cfa_pdf(request, case_id):
    from django.http import HttpResponse, HttpResponseForbidden
    from django.shortcuts import get_object_or_404
    from governance.kp_cfa_pdf import render_kp_cfa_pdf
    from citizens.models import CitizenProfile
    bc = get_object_or_404(BlotterCase, id=case_id)
    sp = getattr(request.user, "staff_profile", None)
    cid = request.session.get("citizen_auth_id")
    cit = CitizenProfile.objects.filter(id=cid).first() if cid else getattr(request.user, "citizen_profile", None)
    is_staff = bool(getattr(request.user, "is_authenticated", False) and (request.user.is_superuser or (sp and sp.barangay_id == bc.barangay_id)))
    is_party = bool(cit and (bc.complainant_citizen_id == cit.id or bc.respondent_citizen_id == cit.id or bc.summons.filter(recipient_citizen=cit).exists()))
    if not (is_staff or is_party):
        return HttpResponseForbidden("Access Restricted")
    resp = HttpResponse(render_kp_cfa_pdf(bc), content_type="application/pdf")
    disp = "attachment" if (request.GET.get("raw") or "").strip() == "1" else "inline"
    resp["Content-Disposition"] = f'{disp}; filename="CFA-{bc.case_number}.pdf"'
    return resp
@xframe_options_sameorigin
def blotter_settlement_pdf(request, case_id):
    from django.http import HttpResponse, HttpResponseForbidden
    from django.shortcuts import get_object_or_404
    from governance.kp_settlement_exec_pdf import render_kp_settlement_exec_pdf
    from citizens.models import CitizenProfile
    bc = get_object_or_404(BlotterCase, id=case_id)
    sp = getattr(request.user, "staff_profile", None)
    cid = request.session.get("citizen_auth_id")
    cit = CitizenProfile.objects.filter(id=cid).first() if cid else getattr(request.user, "citizen_profile", None)
    is_staff = bool(getattr(request.user, "is_authenticated", False) and (request.user.is_superuser or (sp and sp.barangay_id == bc.barangay_id)))
    is_party = bool(cit and (bc.complainant_citizen_id == cit.id or bc.respondent_citizen_id == cit.id or bc.summons.filter(recipient_citizen=cit).exists()))
    if not (is_staff or is_party):
        return HttpResponseForbidden("Access Restricted")
    doc_type = (request.GET.get("form") or "KP15").strip().upper()
    if doc_type not in ("KP15", "KP19", "KP23", "KP24"):
        doc_type = "KP15"
    resp = HttpResponse(render_kp_settlement_exec_pdf(bc, doc_type=doc_type), content_type="application/pdf")
    disp = "attachment" if (request.GET.get("raw") or "").strip() == "1" else "inline"
    resp["Content-Disposition"] = f'{disp}; filename="{doc_type}-{bc.case_number}.pdf"'
    return resp


@xframe_options_sameorigin
def blotter_resolution_pdf(request, case_id):
    from django.http import HttpResponse, HttpResponseForbidden
    from django.shortcuts import get_object_or_404
    from django.utils import timezone
    from citizens.models import CitizenProfile
    bc = get_object_or_404(BlotterCase, id=case_id)
    sp = getattr(request.user, "staff_profile", None)
    cid = request.session.get("citizen_auth_id")
    cit = CitizenProfile.objects.filter(id=cid).first() if cid else getattr(request.user, "citizen_profile", None)
    is_staff = bool(getattr(request.user, "is_authenticated", False) and (request.user.is_superuser or (sp and sp.barangay_id == bc.barangay_id)))
    is_party = bool(cit and (bc.complainant_citizen_id == cit.id or bc.respondent_citizen_id == cit.id or bc.summons.filter(recipient_citizen=cit).exists()))
    if not (is_staff or is_party):
        return HttpResponseForbidden("Access Restricted")
    brgy = bc.barangay
    res_note = (bc.reopen_reason or "Amicably Resolved & Cleared by the Office of the Punong Barangay / Lupon Tagapamayapa.").strip()
    clr_state = "ACTIVE HOLD" if bc.blocks_clearance else "CLEARED / DEROGATORY HOLD WIPED"
    html = f"""<!doctype html><html><head><meta charset="utf-8"><title>Barangay Resolution - {bc.case_number}</title>
    <style>
      body{{font-family:'Times New Roman',serif;color:#0f172a;margin:36px 48px;line-height:1.5;}}
      .hdr{{text-align:center;border-bottom:3px double #1e3a8a;padding-bottom:12px;margin-bottom:20px;}}
      .hdr h2{{margin:4px 0;font-size:18px;letter-spacing:.5px;text-transform:uppercase;color:#1e3a8a;}}
      .meta{{display:flex;justify-content:space-between;font-size:13px;margin-bottom:16px;background:#f8fafc;padding:10px 14px;border:1px solid #cbd5e1;}}
      .box{{border:1px solid #94a3b8;padding:16px;background:#fff;margin:14px 0;}}
      .wipe{{border:2px solid #166534;background:#f0fdf4;color:#14532d;padding:12px 16px;font-weight:bold;margin:18px 0;}}
      .sig{{margin-top:46px;display:flex;justify-content:space-between;}}
      .sig div{{width:45%;text-align:center;}}
      .line{{border-top:1px solid #0f172a;padding-top:4px;font-weight:bold;}}
      @media print{{.no-print{{display:none;}}}}
    </style></head><body>
    <div class="no-print" style="text-align:right;margin-bottom:12px;"><button onclick="window.print()" style="background:#1e3a8a;color:#fff;border:0;padding:8px 16px;border-radius:6px;font-weight:bold;cursor:pointer;">Print Official Resolution</button></div>
    <div class="hdr">
      <div>Republic of the Philippines &bull; {brgy.province} &bull; {brgy.city_municipality}</div>
      <h2>Barangay {brgy.name}</h2>
      <div><strong>OFFICE OF THE PUNONG BARANGAY / LUPONG TAGAPAMAYAPA</strong></div>
      <div style="margin-top:6px;font-size:15px;font-weight:bold;text-decoration:underline;">BARANGAY / LUPON RESOLUTION &amp; CERTIFICATE OF CLEARANCE RESTORATION</div>
    </div>
    <div class="meta">
      <div><strong>Docket / Case No.:</strong> {bc.case_number}<br><strong>Category:</strong> {bc.get_category_display()}<br><strong>Date Filed:</strong> {bc.incident_date}</div>
      <div><strong>Disposition Stage:</strong> {bc.get_stage_display()}<br><strong>Clearance Status:</strong> {clr_state}<br><strong>Date Issued:</strong> {timezone.localdate()}</div>
    </div>
    <p><strong>PARTIES INVOLVED:</strong><br>
    Complainant(s): <strong>{bc.complainant_name}</strong><br>
    Respondent(s): <strong>{bc.respondent_name}</strong></p>
    <div class="box">
      <div style="font-weight:bold;margin-bottom:6px;text-transform:uppercase;color:#1e3a8a;">Findings, Disposition &amp; Official Resolution Order</div>
      <div>{res_note}</div>
    </div>
    <div class="wipe">
      CLEARANCE RESTORATION DIRECTIVE: Pursuant to the Katarungang Pambarangay Law (RA 7160) and this Official Resolution, Case {bc.case_number} is hereby declared CLOSED AND ARCHIVED. Any derogatory blotter hold against the Respondent(s) in the Barangay 201 Registry &amp; Certificate Issuance System is hereby WIPED AND LIFTED.
    </div>
    <div class="sig">
      <div><div class="line">{bc.presiding_officer or 'Barangay Secretary / Lupon Scribe'}</div><div>Attested By / Lupon Secretary</div></div>
      <div><div class="line">HON. PUNONG BARANGAY</div><div>Punong Barangay / Lupon Chairman</div></div>
    </div>
    </body></html>"""
    return HttpResponse(html)
