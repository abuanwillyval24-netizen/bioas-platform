from datetime import datetime
from blotter.models import BlotterCase, LuponSummonNotice, LuponHearingAttemptLog

VALID_ATT = {'ATTENDED':'Attended (In Person)','NOT_ATTENDED_BUSY':'Busy / Unexcused','NOT_ATTENDED_EXCUSED':'Valid Excuse','REPRESENTATIVE_SENT':'Representative Sent (Sec. 415 Invalid)','NOT_ATTENDED':'No-Show'}
def handle_kp3(request, active_barangay, actor_name, actor_role):
    act = request.POST.get('action','')
    if act == 'DASH_RELEASE_HIGHER_COURT':
        from django.shortcuts import redirect
        from django.contrib import messages
        from django.utils import timezone
        from blotter.models import BlotterInternalAnnex
        bid=request.POST.get('blotter_id','').strip()
        reason=request.POST.get('release_reason','').strip()
        bc=BlotterCase.objects.filter(id=bid,barangay=active_barangay).first() if bid.isdigit() else None
        if not bc or not reason:
            messages.error(request,'Case or release reason missing.')
            return redirect(request.get_full_path())
        cur=bc.current_attempt_number
        ls=bc.summons.filter(attempt_number=cur).order_by('-id').first()
        LuponHearingAttemptLog.objects.create(barangay=active_barangay,blotter_case=bc,attempt_number=cur,hearing_date=ls.hearing_date if ls else None,hearing_time=ls.hearing_time if ls else None,venue=ls.venue if ls else 'Barangay Lupon Session Hall',roll_call_summary=f'Released to Higher Court (CFA Issued) at Attempt #{cur} by {actor_name}: {reason}',outcome='CFA_ISSUED',remarks=reason[:255],logged_by=actor_name)
        uf=request.FILES.get('release_proof_file')
        if uf:
            rb=uf.read(); uf.seek(0)
            BlotterInternalAnnex.objects.create(blotter_case=bc,title=f'CFA Release Endorsement - {uf.name}'[:160],file=uf,file_data=rb,content_type=getattr(uf,'content_type','') or 'application/octet-stream',uploaded_by=actor_name)
        ts=timezone.localtime().strftime('%Y-%m-%d %I:%M %p')
        bc.stage='CFA_ISSUED'
        if hasattr(bc,'is_clearance_hold'): bc.is_clearance_hold=False
        bc.narrative_summary=(bc.narrative_summary or '')+f'\n\n[Released to Higher Court / CFA Issued - {ts} by {actor_name}]: {reason}'
        bc.save()
        messages.success(request,f'{bc.case_number} released to Higher Court (CFA Issued) and locked in 04F. CFA & Higher Court Release desk.')
        return redirect(f'{request.path}?tier=BARANGAY&module=BLOTTER&kp_tab=F')
    if act == "DASH_WITHDRAW_BLOTTER_CASE":
        from django.shortcuts import redirect
        from django.contrib import messages
        from django.utils import timezone
        from blotter.models import BlotterInternalAnnex
        bid = request.POST.get("blotter_id", "").strip()
        w_reason = request.POST.get("withdrawal_reason", "").strip()
        vol_ok = request.POST.get("anti_coercion_ok") == "1"
        bc = BlotterCase.objects.filter(id=bid, barangay=active_barangay).first() if bid.isdigit() else None
        if not bc:
            messages.error(request, "Blotter case not found for withdrawal.")
            return redirect(f"{request.path}?tier=BARANGAY&module=BLOTTER&kp_tab=B")
        if not w_reason or not vol_ok:
            messages.error(request, "Withdrawal reason and anti-coercion verification are required.")
            return redirect(f"{request.path}?tier=BARANGAY&module=BLOTTER&kp_tab=B")
        cur = bc.current_attempt_number
        ls = bc.summons.filter(attempt_number=cur).order_by("-id").first()
        LuponHearingAttemptLog.objects.create(
            barangay=active_barangay,
            blotter_case=bc,
            attempt_number=cur,
            hearing_date=ls.hearing_date if ls else None,
            hearing_time=ls.hearing_time if ls else None,
            venue=ls.venue if ls else "Barangay Lupon Session Hall",
            roll_call_summary=f"Withdrawn / Desisted by Complainant (Verified by {actor_name}): {w_reason}",
            outcome="SETTLED",
            remarks=f"[WITHDRAWN] {w_reason}"[:255],
            logged_by=actor_name,
        )
        uf = request.FILES.get("desistance_proof_file")
        if uf:
            rb = uf.read(); uf.seek(0)
            BlotterInternalAnnex.objects.create(
                blotter_case=bc,
                title=f"Affidavit of Desistance / Withdrawal - {uf.name}"[:160],
                file=uf,
                file_data=rb,
                content_type=getattr(uf, "content_type", "") or "application/octet-stream",
                uploaded_by=actor_name,
            )
        ts = timezone.localtime().strftime("%Y-%m-%d %I:%M %p")
        bc.stage = "CLOSED_ARCHIVED"
        if hasattr(bc, "blocks_clearance"):
            bc.blocks_clearance = False
        if hasattr(bc, "is_clearance_hold"):
            bc.is_clearance_hold = False
        from django.utils import timezone
        from governance.models import WalkInIncidentTicket
        bid = request.POST.get("blotter_id", "").strip()
        icn_ref = request.POST.get("last_chance_icn", "").strip()
        consent_ok = request.POST.get("complainant_consent") == "1"
        justification = request.POST.get("last_chance_reason", "").strip()
        bc = BlotterCase.objects.filter(id=bid, barangay=active_barangay).first() if bid.isdigit() else None
        if not bc:
            messages.error(request, "Blotter case not found for Last-Chance Conciliation.")
            return redirect(f"{request.path}?tier=BARANGAY&module=BLOTTER&kp_tab=F")
        if not consent_ok:
            messages.error(request, "Complainant consent confirmation is required before granting a Last-Chance Conciliation.")
            return redirect(f"{request.path}?tier=BARANGAY&module=BLOTTER&kp_tab=F")
        if not icn_ref or not justification:
            messages.error(request, "Valid Incident Control Number (ICN) and justification are required.")
            return redirect(f"{request.path}?tier=BARANGAY&module=BLOTTER&kp_tab=F")
        valid_icn = (
            WalkInIncidentTicket.objects.filter(barangay=active_barangay, icn_code__iexact=icn_ref).exists()
            or BlotterCase.objects.filter(barangay=active_barangay, case_number__iexact=icn_ref).exists()
            or BlotterCase.objects.filter(barangay=active_barangay, narrative_summary__icontains=icn_ref).exists()
        )
        if not valid_icn:
            messages.error(request, f"Reference ICN {icn_ref} was not found in {active_barangay.name} Incident Desk / Blotter records. Log the walk-in request in Incident Desk first.")
            return redirect(f"{request.path}?tier=BARANGAY&module=BLOTTER&kp_tab=F")
            messages.warning(request, f"{bc.case_number} already used its one-time ICN-regulated Last-Chance Conciliation.")
            return redirect(f"{request.path}?tier=BARANGAY&module=BLOTTER&kp_tab=R")
        cur = bc.current_attempt_number
        ls = bc.summons.filter(attempt_number=cur).order_by("-id").first()
        LuponHearingAttemptLog.objects.create(
            barangay=active_barangay,
            blotter_case=bc,
            attempt_number=cur,
            hearing_date=ls.hearing_date if ls else None,
            hearing_time=ls.hearing_time if ls else None,
            venue=ls.venue if ls else "Barangay Lupon Session Hall",
            roll_call_summary=f"Last-Chance Conciliation Granted (ICN Ref: {icn_ref}) with Complainant Consent by {actor_name}: {justification}",
            outcome="RESUMMON_NEXT",
            remarks=f"[ICN: {icn_ref}] {justification}"[:255],
            logged_by=actor_name,
        )
        ts = timezone.localtime().strftime("%Y-%m-%d %I:%M %p")
        bc.stage = "SUMMONS_ISSUED"
        if hasattr(bc, "blocks_clearance"):
            bc.blocks_clearance = True
        if hasattr(bc, "is_clearance_hold"):
            bc.is_clearance_hold = True

        bc.reopen_reason = ((bc.reopen_reason or "") + f"\n[LAST_CHANCE_ICN:{icn_ref}] Granted {ts} by {actor_name} (Complainant Consented): {justification}").strip()
        bc.narrative_summary = (bc.narrative_summary or "") + f"\n\n[Special Last-Chance Conciliation Granted - {ts} | Ref ICN: {icn_ref} | Authorized by: {actor_name}]: Complainant consented to one final Barangay settlement conference. Reason: {justification}"
        bc.save()
        messages.success(request, f"{bc.case_number} unlocked under ICN {icn_ref} for Final Last-Chance Conciliation (Moved to 04B-2 & Card 2B unlocked).")
        return redirect(f"{request.path}?tier=BARANGAY&module=BLOTTER&kp_tab=R")
    if act == 'DASH_RESCHEDULE_PATAWAG':
        from django.shortcuts import redirect
        from django.contrib import messages
        from django.utils import timezone
        from blotter.models import BlotterInternalAnnex
        bid = request.POST.get('blotter_id', '').strip()
        reason = request.POST.get('reschedule_reason', '').strip()
        from django.db import transaction
        with transaction.atomic():
            bc = BlotterCase.objects.select_for_update().filter(id=bid, barangay=active_barangay).first() if bid.isdigit() else None
            if bc and LuponHearingAttemptLog.objects.filter(blotter_case=bc, attempt_number=bc.current_attempt_number, outcome='RESUMMON_NEXT').exists():
                messages.warning(request, f'{bc.case_number} Attempt #{bc.current_attempt_number} was already returned/rescheduled by another facilitator.')
                return redirect(f'{request.path}?tier=BARANGAY&module=BLOTTER&kp_tab=R')
        if not bc:
            messages.error(request, 'Blotter case not found for rescheduling.')
            return redirect(request.get_full_path())
        if not reason:
            messages.error(request, 'Please provide a reason for rescheduling the Patawag.')
            return redirect(request.get_full_path())
        cur = bc.current_attempt_number
        if cur >= 3:
            messages.warning(request, f'{bc.case_number} reached Attempt 3 of 3. Issue CFA in workspace.')
            return redirect(request.get_full_path())
        cur_sm = list(bc.summons.select_related('recipient_citizen').filter(attempt_number=cur).order_by('id'))
        latest_s = cur_sm[-1] if cur_sm else None
        r_lines = [f'* {x.recipient_citizen.full_name} ({x.get_party_role_display()}): {x.get_status_display()}' + (f' - Note: {x.citizen_note}' if x.citizen_note else '') for x in cur_sm]
        r_txt = ('\n'.join(r_lines) + '\n') if r_lines else ''
        LuponHearingAttemptLog.objects.create(barangay=active_barangay, blotter_case=bc, attempt_number=cur, hearing_date=latest_s.hearing_date if latest_s else None, hearing_time=latest_s.hearing_time if latest_s else None, venue=latest_s.venue if latest_s else 'Barangay Lupon Session Hall', roll_call_summary=f'{r_txt}Rescheduled from Dashboard by {actor_name}: {reason}', outcome='RESUMMON_NEXT', remarks=reason[:255], logged_by=actor_name)
        bc.summons.filter(attempt_number=cur).update(reschedule_reason=reason[:255])
        up_file = request.FILES.get('reschedule_proof_file')
        merged_note = ''
        if up_file:
            raw_bytes = up_file.read()
            up_file.seek(0)
            BlotterInternalAnnex.objects.create(blotter_case=bc, title=f'KP Form No. 9 Reschedule Proof (Attempt #{cur}) - {up_file.name}'[:160], file=up_file, file_data=raw_bytes, content_type=getattr(up_file, 'content_type', '') or 'application/octet-stream', uploaded_by=actor_name)
            merged_note = f' | Attachment {up_file.name} merged into Card 3 Official Formal Blotter Document'
        ts = timezone.localtime().strftime('%Y-%m-%d %I:%M %p')
        bc.save(update_fields=['narrative_summary', 'updated_at'])
        pass
        messages.success(request, f'{bc.case_number} moved to 04B-2. Rescheduled & Card 2B unlocked{merged_note}.')
        from urllib.parse import urlencode; qs=urlencode({'tier':'BARANGAY','module':'BLOTTER','kp_tab':'R','kp_ack':'1','ack_case':bc.case_number,'ack_att':cur,'ack_file':up_file.name if up_file else ''}); return redirect(f'{request.path}?{qs}')
    if act in ('MARK_SUMMON_ATTENDED','MARK_SUMMON_NOT_ATTENDED','BULK_SUMMON_ATTENDANCE'):
        from django.utils import timezone
        stag = request.POST.get("single_summon_tag", "").strip()
        if ":" in stag and stag.split(":",1)[0].isdigit():
            sid_s, st_s = stag.split(":", 1)
            sm_one = LuponSummonNotice.objects.select_related('blotter_case', 'recipient_citizen').filter(id=int(sid_s), barangay=active_barangay).first()
            if sm_one and not sm_one.is_attendance_locked:
                ind_r = request.POST.get(f'remark_{sm_one.id}', '').strip()[:180]
                sm_one.status = st_s
                if ind_r: sm_one.citizen_note = ind_r if ind_r.startswith('[Try #') else f'[Try #{sm_one.attempt_number}] {ind_r}'[:200]
                sm_one.save()
                bc_obj, att_no = sm_one.blotter_case, sm_one.attempt_number
                all_sm = list(bc_obj.summons.select_related('recipient_citizen').filter(attempt_number=att_no))
                for x in all_sm:
                    xr = request.POST.get(f'remark_{x.id}', '').strip()[:180]
                    if xr and xr != (x.citizen_note or ''): x.citizen_note = xr if xr.startswith('[Try #') else f'[Try #{att_no}] {xr}'[:200]; x.save(update_fields=['citizen_note'])
                roll = '; '.join(f'{x.recipient_citizen.full_name} ({x.get_party_role_display()}): {x.get_status_display()}' + (f' [{x.citizen_note}]' if x.citizen_note else '') for x in all_sm)
                ts_now = timezone.localtime().strftime('%Y-%m-%d %I:%M %p')
                bc_obj.narrative_summary = (bc_obj.narrative_summary or '') + f'\n\n[KP Patawag Attempt #{att_no} Attendance Roll Call - {ts_now} by {actor_name}]: {roll}'
                bc_obj.save(update_fields=['narrative_summary', 'updated_at'])
            return redirect(request.get_full_path())
        st = 'NOT_ATTENDED' if act=='MARK_SUMMON_NOT_ATTENDED' else ('ATTENDED' if act=='MARK_SUMMON_ATTENDED' else request.POST.get('attendance_status','ATTENDED'))
        st = st if st in VALID_ATT else 'ATTENDED'
        note = request.POST.get('attendance_note','').strip()[:180]
        ids = request.POST.getlist('summon_ids') or ([request.POST.get('summon_id')] if request.POST.get('summon_id') else [])
        ls = list(LuponSummonNotice.objects.select_related('blotter_case','recipient_citizen').filter(barangay=active_barangay, id__in=ids))
        if not ls: return 'Select at least one participant first.'
        cases_seen = {}
        for s in ls:
            if s.is_attendance_locked: continue
            s.status = st
            ind_r = request.POST.get(f'remark_{s.id}', '').strip()[:180]
            chosen_r = ind_r or note
            if chosen_r: s.citizen_note = chosen_r if chosen_r.startswith('[Try #') else f'[Try #{s.attempt_number}] {chosen_r}'[:200]
            s.save()
            cases_seen[s.blotter_case_id] = (s.blotter_case, s.attempt_number)
        ts_now = timezone.localtime().strftime('%Y-%m-%d %I:%M %p')
        for bc_obj, att_no in cases_seen.values():
            all_sm = list(bc_obj.summons.select_related('recipient_citizen').filter(attempt_number=att_no))
            for x in all_sm:
                xr = request.POST.get(f'remark_{x.id}', '').strip()[:180]
                if xr and xr != (x.citizen_note or ''): x.citizen_note = xr if xr.startswith('[Try #') else f'[Try #{att_no}] {xr}'[:200]; x.save(update_fields=['citizen_note'])
            roll = '; '.join(f'{x.recipient_citizen.full_name} ({x.get_party_role_display()}): {x.get_status_display()}' + (f' [{x.citizen_note}]' if x.citizen_note else '') for x in all_sm)
            remark_txt = f' | General Remarks: {note}' if note else ''
            bc_obj.narrative_summary = (bc_obj.narrative_summary or '') + f'\n\n[KP Patawag Attempt #{att_no} Attendance Roll Call - {ts_now} by {actor_name}]: {roll}{remark_txt}'
            bc_obj.save(update_fields=['narrative_summary', 'updated_at'])
        return f'Recorded {VALID_ATT[st]} for {len(ls)} participant(s).'
    if act == 'ADVANCE_SUMMON_ATTEMPT':
        bc = BlotterCase.objects.filter(barangay=active_barangay, id=request.POST.get('case_id')).first()
        if not bc or bc.current_attempt_number >= 3: return 'Already on Attempt #3 (Final Try).'
        sm = list(bc.summons.select_related('recipient_citizen').all())
        cur = bc.current_attempt_number; s0 = sm[0] if sm else None
        lines = [f'- {x.recipient_citizen.full_name} ({x.get_party_role_display()}): {x.get_status_display()}' + (f' [{x.citizen_note}]' if x.citizen_note else '') for x in sm]
        LuponHearingAttemptLog.objects.create(barangay=active_barangay, blotter_case=bc, attempt_number=cur, hearing_date=s0.hearing_date if s0 else None, hearing_time=s0.hearing_time if s0 else None, venue=s0.venue if s0 else 'Barangay Lupon Session Hall', roll_call_summary=chr(10).join(lines), outcome='RESUMMON_NEXT', remarks=request.POST.get('attempt_remarks','').strip()[:240] or f'Archived Attempt #{cur}', logged_by=actor_name)
        nd, nt = request.POST.get('next_hearing_date','').strip(), request.POST.get('next_hearing_time','').strip()
        for x in sm:
            x.attempt_number = cur + 1
            if nd: x.hearing_date = datetime.strptime(nd, '%Y-%m-%d').date()
            if nt: x.hearing_time = datetime.strptime(nt, '%H:%M').time()
            x.status = 'ISSUED_UNREAD'; x.acknowledged_at = None; x.save()
        return f'Saved Attempt #{cur} to Hearing Log and issued Summon #{cur+1} of 3.'
    if act == 'CONCLUDE_3RD_ATTEMPT':
        bc = BlotterCase.objects.filter(barangay=active_barangay, id=request.POST.get('case_id')).first()
        disp = request.POST.get('final_disposition',''); rem = request.POST.get('final_remarks','').strip()[:240]
        fav = request.POST.get('favored_party', 'MUTUAL_COMPROMISE').strip()
        fav_lbl = {'COMPLAINANT_FAVORED': 'Complainant Prevailed / Restitution Agreed', 'RESPONDENT_VINDICATED': 'Respondent Vindicated / Complaint Unfounded (Cleared)', 'MUTUAL_COMPROMISE': 'Mutual Compromise / Amicable Agreement'}.get(fav, 'Mutual Compromise / Amicable Agreement')
        if bc and disp in ('SETTLED_AMICABLE','CFA_ISSUED','DISMISSED_NO_SHOW'):
            sm = list(bc.summons.select_related('recipient_citizen').all()); s0 = sm[0] if sm else None
            lines = [f'- {x.recipient_citizen.full_name} ({x.get_party_role_display()}): {x.get_status_display()}' + (f' [{x.citizen_note}]' if x.citizen_note else '') for x in sm]
            tag_rem = f"[{fav_lbl}] {rem}".strip()[:255] if disp != 'CFA_ISSUED' else rem
            LuponHearingAttemptLog.objects.create(barangay=active_barangay, blotter_case=bc, attempt_number=bc.current_attempt_number, hearing_date=s0.hearing_date if s0 else None, hearing_time=s0.hearing_time if s0 else None, venue=s0.venue if s0 else 'Barangay Lupon Session Hall', roll_call_summary=chr(10).join(lines) or 'Final Disposition', outcome=disp, remarks=tag_rem, logged_by=actor_name)
            bc.stage = 'SETTLED_AMICABLE' if disp=='SETTLED_AMICABLE' else ('CFA_ISSUED' if disp=='CFA_ISSUED' else 'CLOSED_ARCHIVED')
            if disp != 'CFA_ISSUED': bc.reopen_reason = f"[{disp} | {fav_lbl}] {rem or 'Concluded after Lupon Hearing.'}"
            bc.save(); return f'Closed {bc.case_number} ({disp} - {fav_lbl}).'
    if act == 'ISSUE_BARANGAY_RESOLUTION':
        import secrets
        from audit_analytics.models import SystemAuditLog
        from governance.blotter_assess_view import _close_linked_blotter_icn
        bid = request.POST.get('blotter_id', '').strip()
        bc = BlotterCase.objects.filter(barangay=active_barangay, id=bid).first() if bid.isdigit() else None
        finding = request.POST.get('resolution_finding', 'MUTUAL_COMPROMISE').strip()
        res_order = request.POST.get('resolution_order', '').strip()
        if not bc: return 'Blotter case not found.'
        if not res_order: return 'Blocked: Official Barangay / Lupon Resolution Order & Findings text is required to wipe clearance holds.'
        find_lbl = {'COMPLAINANT_FAVORED': 'Complainant Prevailed - Respondent Ordered to Comply / Restitute', 'RESPONDENT_VINDICATED': 'Respondent Vindicated - Complaint Dismissed for Lack of Merit (201 Record Cleared)', 'MUTUAL_COMPROMISE': 'Mutual Amicable Resolution - Both Parties Reconciled & Cleared', 'DISMISSED_JURISDICTION': 'Case Dismissed - Lack of Jurisdiction / Complainant Desistance (Cleared)'}.get(finding, 'Mutual Amicable Resolution - Cleared')
        res_no = f"RES-{timezone.localdate().year}-{secrets.randbelow(9000)+1000}"
        cur = getattr(bc, 'current_attempt_number', 1) or 1
        ls = bc.summons.filter(attempt_number=cur).order_by('-id').first()
        LuponHearingAttemptLog.objects.create(barangay=active_barangay, blotter_case=bc, attempt_number=cur, hearing_date=ls.hearing_date if ls else timezone.localdate(), hearing_time=ls.hearing_time if ls else None, venue=ls.venue if ls else 'Office of the Punong Barangay / Lupon Tagapamayapa', roll_call_summary=f"BARANGAY RESOLUTION {res_no} | {find_lbl}\nOrder: {res_order}", outcome='SETTLED', remarks=f"[{res_no} | {find_lbl}] {res_order}"[:255], logged_by=actor_name)
        bc.stage, bc.blocks_clearance, bc.presiding_officer = 'CLOSED_ARCHIVED', False, actor_name
        bc.reopen_reason = f"[BARANGAY RESOLUTION {res_no} | {find_lbl}] {res_order}"
        bc.save()
        _close_linked_blotter_icn(active_barangay, bc, f"Cleared via Barangay Resolution {res_no}: {find_lbl}")
        SystemAuditLog.objects.create(barangay=active_barangay, action_type='BARANGAY_RESOLUTION_CLEARANCE_WIPE', actor_name=actor_name, actor_role=actor_role, reference_code=res_no, details=f"Issued {res_no} closing {bc.case_number} ({find_lbl}) and wiping all clearance holds.")
        return f"Barangay Resolution {res_no} issued for {bc.case_number} ({find_lbl}). All clearance holds wiped & archived in 04E."
    if act == 'DASH_RESCHEDULE_PATAWAG':
        from django.shortcuts import redirect
        from django.contrib import messages
        from django.utils import timezone
        from blotter.models import BlotterInternalAnnex
        bid = request.POST.get('blotter_id', '').strip()
        reason = request.POST.get('reschedule_reason', '').strip()
        from django.db import transaction
        with transaction.atomic():
            bc = BlotterCase.objects.select_for_update().filter(id=bid, barangay=active_barangay).first() if bid.isdigit() else None
            if bc and LuponHearingAttemptLog.objects.filter(blotter_case=bc, attempt_number=bc.current_attempt_number, outcome='RESUMMON_NEXT').exists():
                messages.warning(request, f'{bc.case_number} Attempt #{bc.current_attempt_number} was already returned/rescheduled by another facilitator.')
                return redirect(f'{request.path}?tier=BARANGAY&module=BLOTTER&kp_tab=R')
        if not bc:
            messages.error(request, 'Blotter case not found for rescheduling.')
            return redirect(request.get_full_path())
        if not reason:
            messages.error(request, 'Please provide a reason for rescheduling the Patawag.')
            return redirect(request.get_full_path())
        cur = bc.current_attempt_number
        if cur >= 3:
            messages.warning(request, f'{bc.case_number} reached Attempt 3 of 3. Issue CFA in workspace.')
            return redirect(request.get_full_path())
        cur_sm = list(bc.summons.select_related('recipient_citizen').filter(attempt_number=cur).order_by('id'))
        latest_s = cur_sm[-1] if cur_sm else None
        r_lines = [f'* {x.recipient_citizen.full_name} ({x.get_party_role_display()}): {x.get_status_display()}' + (f' - Note: {x.citizen_note}' if x.citizen_note else '') for x in cur_sm]
        r_txt = ('\n'.join(r_lines) + '\n') if r_lines else ''
        LuponHearingAttemptLog.objects.create(barangay=active_barangay, blotter_case=bc, attempt_number=cur, hearing_date=latest_s.hearing_date if latest_s else None, hearing_time=latest_s.hearing_time if latest_s else None, venue=latest_s.venue if latest_s else 'Barangay Lupon Session Hall', roll_call_summary=f'{r_txt}Rescheduled from Dashboard by {actor_name}: {reason}', outcome='RESUMMON_NEXT', remarks=reason[:255], logged_by=actor_name)
        bc.summons.filter(attempt_number=cur).update(reschedule_reason=reason[:255])
        up_file = request.FILES.get('reschedule_proof_file')
        merged_note = ''
        if up_file:
            raw_bytes = up_file.read()
            up_file.seek(0)
            BlotterInternalAnnex.objects.create(blotter_case=bc, title=f'KP Form No. 9 Reschedule Proof (Attempt #{cur}) - {up_file.name}'[:160], file=up_file, file_data=raw_bytes, content_type=getattr(up_file, 'content_type', '') or 'application/octet-stream', uploaded_by=actor_name)
            merged_note = f' | Attachment {up_file.name} merged into Card 3 Official Formal Blotter Document'
        ts = timezone.localtime().strftime('%Y-%m-%d %I:%M %p')
        bc.save(update_fields=['narrative_summary', 'updated_at'])
        pass
        messages.success(request, f'{bc.case_number} moved to 04B-2. Rescheduled & Card 2B unlocked{merged_note}.')
        from urllib.parse import urlencode; qs=urlencode({'tier':'BARANGAY','module':'BLOTTER','kp_tab':'R','kp_ack':'1','ack_case':bc.case_number,'ack_att':cur,'ack_file':up_file.name if up_file else ''}); return redirect(f'{request.path}?{qs}')
    if act in ('MARK_SUMMON_ATTENDED','MARK_SUMMON_NOT_ATTENDED','BULK_SUMMON_ATTENDANCE'):
        from django.utils import timezone
        stag = request.POST.get("single_summon_tag", "").strip()
        if ":" in stag and stag.split(":",1)[0].isdigit():
            sid_s, st_s = stag.split(":", 1)
            sm_one = LuponSummonNotice.objects.select_related('blotter_case', 'recipient_citizen').filter(id=int(sid_s), barangay=active_barangay).first()
            if sm_one and not sm_one.is_attendance_locked:
                ind_r = request.POST.get(f'remark_{sm_one.id}', '').strip()[:180]
                sm_one.status = st_s
                if ind_r: sm_one.citizen_note = ind_r if ind_r.startswith('[Try #') else f'[Try #{sm_one.attempt_number}] {ind_r}'[:200]
                sm_one.save()
                bc_obj, att_no = sm_one.blotter_case, sm_one.attempt_number
                all_sm = list(bc_obj.summons.select_related('recipient_citizen').filter(attempt_number=att_no))
                for x in all_sm:
                    xr = request.POST.get(f'remark_{x.id}', '').strip()[:180]
                    if xr and xr != (x.citizen_note or ''): x.citizen_note = xr if xr.startswith('[Try #') else f'[Try #{att_no}] {xr}'[:200]; x.save(update_fields=['citizen_note'])
                roll = '; '.join(f'{x.recipient_citizen.full_name} ({x.get_party_role_display()}): {x.get_status_display()}' + (f' [{x.citizen_note}]' if x.citizen_note else '') for x in all_sm)
                ts_now = timezone.localtime().strftime('%Y-%m-%d %I:%M %p')
                bc_obj.narrative_summary = (bc_obj.narrative_summary or '') + f'\n\n[KP Patawag Attempt #{att_no} Attendance Roll Call - {ts_now} by {actor_name}]: {roll}'
                bc_obj.save(update_fields=['narrative_summary', 'updated_at'])
            return redirect(request.get_full_path())
        st = 'NOT_ATTENDED' if act=='MARK_SUMMON_NOT_ATTENDED' else ('ATTENDED' if act=='MARK_SUMMON_ATTENDED' else request.POST.get('attendance_status','ATTENDED'))
        st = st if st in VALID_ATT else 'ATTENDED'
        note = request.POST.get('attendance_note','').strip()[:180]
        ids = request.POST.getlist('summon_ids') or ([request.POST.get('summon_id')] if request.POST.get('summon_id') else [])
        ls = list(LuponSummonNotice.objects.select_related('blotter_case','recipient_citizen').filter(barangay=active_barangay, id__in=ids))
        if not ls: return 'Select at least one participant first.'
        cases_seen = {}
        for s in ls:
            if s.is_attendance_locked: continue
            s.status = st
            ind_r = request.POST.get(f'remark_{s.id}', '').strip()[:180]
            chosen_r = ind_r or note
            if chosen_r: s.citizen_note = chosen_r if chosen_r.startswith('[Try #') else f'[Try #{s.attempt_number}] {chosen_r}'[:200]
            s.save()
            cases_seen[s.blotter_case_id] = (s.blotter_case, s.attempt_number)
        ts_now = timezone.localtime().strftime('%Y-%m-%d %I:%M %p')
        for bc_obj, att_no in cases_seen.values():
            all_sm = list(bc_obj.summons.select_related('recipient_citizen').filter(attempt_number=att_no))
            for x in all_sm:
                xr = request.POST.get(f'remark_{x.id}', '').strip()[:180]
                if xr and xr != (x.citizen_note or ''): x.citizen_note = xr if xr.startswith('[Try #') else f'[Try #{att_no}] {xr}'[:200]; x.save(update_fields=['citizen_note'])
            roll = '; '.join(f'{x.recipient_citizen.full_name} ({x.get_party_role_display()}): {x.get_status_display()}' + (f' [{x.citizen_note}]' if x.citizen_note else '') for x in all_sm)
            remark_txt = f' | General Remarks: {note}' if note else ''
            bc_obj.narrative_summary = (bc_obj.narrative_summary or '') + f'\n\n[KP Patawag Attempt #{att_no} Attendance Roll Call - {ts_now} by {actor_name}]: {roll}{remark_txt}'
            bc_obj.save(update_fields=['narrative_summary', 'updated_at'])
        return f'Recorded {VALID_ATT[st]} for {len(ls)} participant(s).'
    if act == 'ADVANCE_SUMMON_ATTEMPT':
        bc = BlotterCase.objects.filter(barangay=active_barangay, id=request.POST.get('case_id')).first()
        if not bc or bc.current_attempt_number >= 3: return 'Already on Attempt #3 (Final Try).'
        sm = list(bc.summons.select_related('recipient_citizen').all())
        cur = bc.current_attempt_number; s0 = sm[0] if sm else None
        lines = [f'- {x.recipient_citizen.full_name} ({x.get_party_role_display()}): {x.get_status_display()}' + (f' [{x.citizen_note}]' if x.citizen_note else '') for x in sm]
        LuponHearingAttemptLog.objects.create(barangay=active_barangay, blotter_case=bc, attempt_number=cur, hearing_date=s0.hearing_date if s0 else None, hearing_time=s0.hearing_time if s0 else None, venue=s0.venue if s0 else 'Barangay Lupon Session Hall', roll_call_summary=chr(10).join(lines), outcome='RESUMMON_NEXT', remarks=request.POST.get('attempt_remarks','').strip()[:240] or f'Archived Attempt #{cur}', logged_by=actor_name)
        nd, nt = request.POST.get('next_hearing_date','').strip(), request.POST.get('next_hearing_time','').strip()
        for x in sm:
            x.attempt_number = cur + 1
            if nd: x.hearing_date = datetime.strptime(nd, '%Y-%m-%d').date()
            if nt: x.hearing_time = datetime.strptime(nt, '%H:%M').time()
            x.status = 'ISSUED_UNREAD'; x.acknowledged_at = None; x.save()
        return f'Saved Attempt #{cur} to Hearing Log and issued Summon #{cur+1} of 3.'
    if act == 'CONCLUDE_3RD_ATTEMPT':
        bc = BlotterCase.objects.filter(barangay=active_barangay, id=request.POST.get('case_id')).first()
        disp = request.POST.get('final_disposition',''); rem = request.POST.get('final_remarks','').strip()[:240]
        if bc and disp in ('SETTLED_AMICABLE','CFA_ISSUED','DISMISSED_NO_SHOW'):
            sm = list(bc.summons.select_related('recipient_citizen').all()); s0 = sm[0] if sm else None
            lines = [f'- {x.recipient_citizen.full_name} ({x.get_party_role_display()}): {x.get_status_display()}' + (f' [{x.citizen_note}]' if x.citizen_note else '') for x in sm]
            LuponHearingAttemptLog.objects.create(barangay=active_barangay, blotter_case=bc, attempt_number=bc.current_attempt_number, hearing_date=s0.hearing_date if s0 else None, hearing_time=s0.hearing_time if s0 else None, venue=s0.venue if s0 else 'Barangay Lupon Session Hall', roll_call_summary=chr(10).join(lines) or 'Final Disposition', outcome=disp, remarks=rem, logged_by=actor_name)
            bc.stage = 'SETTLED_AMICABLE' if disp=='SETTLED_AMICABLE' else ('CFA_ISSUED' if disp=='CFA_ISSUED' else 'CLOSED_ARCHIVED')
            bc.save(); return f'Closed {bc.case_number} ({disp}).'
    if act == 'ARCHIVE_CFA_HANDOFF':
        bid = request.POST.get('blotter_id', '').strip()
        bc = BlotterCase.objects.filter(barangay=active_barangay, id=bid).first() if bid.isdigit() else None
        if not bc:
            return 'Blotter case not found.'
        if bc.stage != 'CFA_ISSUED':
            return f'{bc.case_number} is not in CFA Issued status.'
        cur = getattr(bc, 'current_attempt_number', 1) or 1
        ls = bc.summons.filter(attempt_number=cur).order_by('-id').first()
        LuponHearingAttemptLog.objects.create(
            barangay=active_barangay,
            blotter_case=bc,
            attempt_number=cur,
            hearing_date=ls.hearing_date if ls else None,
            hearing_time=ls.hearing_time if ls else None,
            venue=ls.venue if ls else 'Barangay Lupon Session Hall',
            roll_call_summary=f'Physical CFA & Merged Dossier handed off to Complainant; moved to 04E Protected Archive Vault by {actor_name}.',
            outcome='CFA_ISSUED',
            remarks='Archived after CFA Handoff (04F -> 04E)',
            logged_by=actor_name,
        )
        bc.stage = 'CLOSED_ARCHIVED'
        if hasattr(bc, 'blocks_clearance'):
            bc.blocks_clearance = False
        if hasattr(bc, 'is_clearance_hold'):
            bc.is_clearance_hold = False
        bc.save()
        return f'{bc.case_number} CFA handoff confirmed and sealed in 04E Protected Archive Vault.'
    return None
