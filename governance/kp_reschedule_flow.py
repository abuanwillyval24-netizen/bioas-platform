import re as _re, secrets
from datetime import datetime as _dt
from django.utils import timezone

def _parse_local_dt(d_val, t_val):
    if not d_val:
        return None
    d_str = str(d_val).strip()
    t_str = str(t_val or '00:00').strip()
    for fmt in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M', '%Y-%m-%d %I:%M %p'):
        try:
            naive = _dt.strptime(f'{d_str} {t_str}', fmt)
            return timezone.make_aware(naive, timezone.get_current_timezone())
        except Exception:
            pass
    try:
        naive = _dt.strptime(d_str, '%Y-%m-%d')
        return timezone.make_aware(naive, timezone.get_current_timezone())
    except Exception:
        return None

from django.core.mail import send_mail
from django.conf import settings as _djs
from citizens.models import CitizenProfile
from blotter.models import BlotterCase, LuponSummonNotice, LuponHearingAttemptLog, BlotterInternalAnnex
from governance.models import BarangayStaffProfile
ROUND_NAMES = {1:'1st Summon (Initial Patawag)',2:'2nd Summon (Rescheduled Patawag)',3:'3rd & Final Summon (Final Patawag)'}
def handle_kp_reschedule_and_cfa(request, bc, brgy, actor_name, actor_role, is_decision_official, is_endorsed_next_tier):
    act = request.POST.get('assess_action','')
    nl = chr(10)
    if act == 'TRIGGER_KP_RESCHEDULE':
        if not is_decision_official: request.session['bioas_blotter_assess_err']='Decision Authority Required.'; return True
        cur = bc.current_attempt_number
        if cur >= 3: request.session['bioas_blotter_assess_err']='All 3 mandatory summonses (3 of 3) are already exhausted.'; return True
        s_chk = bc.summons.filter(attempt_number=cur).first()
        if s_chk and s_chk.hearing_date:
            sched_dt = _parse_local_dt(s_chk.hearing_date, s_chk.hearing_time)
            if sched_dt and timezone.localtime(timezone.now()) < sched_dt:
                request.session['bioas_blotter_assess_err'] = f'Advance Reschedule Blocked: Attempt #{cur} is scheduled for {sched_dt.strftime("%b %d, %Y %I:%M %p")}. Staff can only reschedule after the scheduled hearing date and time have passed.'
                return True
        if False: request.session['bioas_blotter_assess_err']='All 3 mandatory summonses (3 of 3) are already exhausted.'; return True
        reason = request.POST.get('reschedule_reason','').strip(); f_up = request.FILES.get('reschedule_proof_file')
        if not reason or not f_up: request.session['bioas_blotter_assess_err']='Both Reason for Rescheduling and Supporting Document Upload are mandatory.'; return True
        rb = f_up.read(); ct = (getattr(f_up,'content_type','') or '').lower(); nm = (getattr(f_up,'name','Proof.pdf') or 'Proof.pdf'); nxt = cur + 1
        ax = BlotterInternalAnnex.objects.create(blotter_case=bc, title=f'Reschedule #{cur} Proof (Attempt #{cur} -> #{nxt}) - {nm}'[:180], file_data=rb, is_pdf=('pdf' in ct or nm.lower().endswith('.pdf')), is_image=ct.startswith('image/'), uploaded_by=f'{actor_name} ({actor_role})')
        sm_c = list(bc.summons.filter(attempt_number=cur).select_related('recipient_citizen')); s0 = sm_c[0] if sm_c else None
        rl = [f'- {s.recipient_citizen.full_name} ({s.get_party_role_display()}): {s.get_status_display()}' for s in sm_c]
        LuponHearingAttemptLog.objects.update_or_create(barangay=brgy, blotter_case=bc, attempt_number=cur, defaults={'hearing_date':s0.hearing_date if s0 else None,'hearing_time':s0.hearing_time if s0 else None,'venue':s0.venue if s0 else 'Barangay Lupon Session Hall','roll_call_summary':nl.join(rl) or 'Reschedule Requested','outcome':'RESUMMON_NEXT','remarks':f'{reason} [Merged Proof: {ax.title}]'[:250],'logged_by':actor_name})
        ts = timezone.localtime(timezone.now()).strftime('%b %d, %Y %I:%M %p')
        bc.narrative_summary = (bc.narrative_summary or '') + f'{nl}[CHRONOLOGY - ATTEMPT #{cur} FAILED / RESCHEDULED ({ts})]{nl}- Reason: {reason}{nl}- Supporting Proof Auto-Merged: {ax.title}{nl}- Status: 2B Unlocked for {ROUND_NAMES.get(nxt)} (By {actor_name})'
        bc.save(update_fields=['narrative_summary','updated_at'])
        request.session['bioas_blotter_assess_notice'] = f'Reschedule #{cur} logged & proof merged to Annexes. 2B is now UNLOCKED for {ROUND_NAMES.get(nxt)}!'; return True
    if act == 'ISSUE_KP_ESUMMON':
        if not is_decision_official or not is_endorsed_next_tier: request.session['bioas_blotter_assess_err']='Decision Authority & Endorsement Required.'; return True
        has_ex = bc.summons.exists()
        if has_ex and not bc.is_reschedule_unlocked: request.session['bioas_blotter_assess_err']='2B is Locked: Trigger Reschedule with Reason & Proof first.'; return True
        t_att = bc.next_attempt_number if has_ex else 1
        hd, ht, vn = request.POST.get('hearing_date','').strip(), request.POST.get('hearing_time','').strip(), request.POST.get('venue','').strip() or 'Barangay Lupon Session Hall'
        if not hd or not ht: request.session['bioas_blotter_assess_err']='Set Hearing Date & Time.'; return True
        new_sched_dt = _parse_local_dt(hd, ht)
        if not new_sched_dt or new_sched_dt <= timezone.localtime(timezone.now()):
            request.session['bioas_blotter_assess_err'] = 'Invalid Hearing Schedule: You cannot schedule a hearing in the past (yesterday or earlier today). Choose a future date and time.'
            return True
        old_no = bc.case_number
        blt_no = old_no if old_no.startswith('BLT-') else (old_no.replace('INC-','BLT-',1).replace('KP-','BLT-',1) if (old_no.startswith('INC-') or old_no.startswith('KP-')) else f'BLT-{timezone.now().year}-{secrets.randbelow(9000)+1000}')
        bc.case_number = blt_no; r_lbl = ROUND_NAMES.get(t_att, f'Attempt #{t_att}')
        llog = bc.hearing_logs.filter(attempt_number=t_att-1).first() if t_att > 1 else None
        r_rsn = (llog.remarks if llog else '')[:250]
        offs = [f'{lbl}: {st.full_name}' for fn,lbl in [('official_captain_id','Punong Barangay'),('official_councilor1_id','Councilor #1'),('official_councilor2_id','Councilor #2'),('official_lupon_id','Lupon Justice'),('official_secretary_id','Barangay Secretary'),('official_chief_tanod_id','Chief of Tanod')] if request.POST.get(fn,'').isdigit() for st in [BarangayStaffProfile.objects.filter(id=int(request.POST.get(fn)),barangay=brgy,is_term_active=True).first()] if st]
        items = []
        for it in request.POST.getlist('summon_target'):
            if ':' in it and it.split(':',1)[1].isdigit():
                rc, cid = it.split(':',1); co = CitizenProfile.objects.filter(id=int(cid),barangay=brgy).first()
                if co: items.append(LuponSummonNotice.objects.create(barangay=brgy,blotter_case=bc,recipient_citizen=co,summon_code=f'SUM-{blt_no}-R{t_att}-{co.id}',party_role=rc[:25],attempt_number=t_att,round_label=r_lbl,reschedule_reason=r_rsn,hearing_date=hd,hearing_time=ht,venue=vn,issued_by=f'{actor_name} ({actor_role})'))
        wid = request.POST.get('witness_citizen_id','').strip()
        if wid.isdigit():
            wc = CitizenProfile.objects.filter(id=int(wid),barangay=brgy,is_archived=False).first()
            if wc: items.append(LuponSummonNotice.objects.create(barangay=brgy,blotter_case=bc,recipient_citizen=wc,summon_code=f'SUM-{blt_no}-R{t_att}-{wc.id}',party_role='WITNESS',attempt_number=t_att,round_label=r_lbl,reschedule_reason=r_rsn,hearing_date=hd,hearing_time=ht,venue=vn,issued_by=f'{actor_name} ({actor_role})'))
        if not items: request.session['bioas_blotter_assess_err']='Select at least one party or witness.'; return True
        pdesc = ', '.join([f'{x.recipient_citizen.full_name} ({x.get_party_role_display()})' for x in items]); odesc = ', '.join(offs) or f'Presiding: {actor_name}'
        if t_att == 1 and not old_no.startswith('BLT-'):
            hk = nl.join(_re.findall(r'\[(?:Additional Involved Parties|Tagged 201 Respondents):[^\]]*\]', bc.narrative_summary or '', flags=_re.I))
            bc.narrative_summary = (hk+nl if hk else '') + f'[Escalated to Formal KP Blotter {blt_no} from {old_no}]{nl}[CHRONOLOGY - 1ST E-SUMMON ISSUED (Attempt 1 of 3)]{nl}- Schedule & Venue: {hd} at {ht} - {vn}{nl}- Facilitators: {odesc}{nl}- Parties & Witnesses: {pdesc}{nl}' + (bc.clean_narrative or '')
        else:
            bc.narrative_summary = (bc.narrative_summary or '') + f'{nl}[CHRONOLOGY - {r_lbl.upper()} ISSUED (Attempt {t_att} of 3)]{nl}- Updated Schedule & Venue: {hd} at {ht} - {vn}{nl}- Re-Validated Facilitators: {odesc}{nl}- Re-Validated Parties & Witnesses: {pdesc}'
        bc.stage = 'SUMMONS_ISSUED'; bc.presiding_officer = actor_name; bc.save()
        try:
            from governance.kp9_summon_pdf import render_kp9_summon_pdf
            _s_pdf = render_kp9_summon_pdf(bc, as_png=False, attempt_num=t_att)
            _s_title = f'KP Form No. 9 e-Summon (Attempt {t_att} of 3) - {blt_no}'
            BlotterInternalAnnex.objects.update_or_create(
                blotter_case=bc, title=_s_title,
                defaults={'file_data': _s_pdf, 'is_pdf': True, 'is_image': False, 'uploaded_by': f'{actor_name} ({actor_role})'}
            )
        except Exception:
            pass
        request.session['bioas_blotter_assess_notice'] = f'Issued {r_lbl} ({len(items)} notices) under {blt_no}. 2B is now locked.'; return True
    if act == 'ISSUE_KP_CFA':
        if not is_decision_official or bc.current_attempt_number < 3: request.session['bioas_blotter_assess_err']='All 3 mandatory summonses must be exhausted first.'; return True
        na = request.POST.get('cfa_non_appearing_party','RESPONDENT'); att = request.POST.get('cfa_attestation_notes','').strip()
        if not att: request.session['bioas_blotter_assess_err']='Enter final attestation notes.'; return True
        ft = 'Certificate to Bar Action (KP Form No. 21 - Complainant Non-Appearance)' if na=='COMPLAINANT' else 'Certificate to File Action (CFA - KP Form No. 20-A - Respondent Non-Appearance)'
        oc = 'DISMISSED_NO_SHOW' if na=='COMPLAINANT' else 'CFA_ISSUED'; bc.stage = 'CLOSED_ARCHIVED' if na=='COMPLAINANT' else 'CFA_ISSUED'
        sm3 = list(bc.summons.filter(attempt_number=3).select_related('recipient_citizen')); s0 = sm3[0] if sm3 else None
        rl = [f'- {s.recipient_citizen.full_name} ({s.get_party_role_display()}): {s.get_status_display()}' for s in sm3]
        LuponHearingAttemptLog.objects.update_or_create(barangay=brgy,blotter_case=bc,attempt_number=3,defaults={'hearing_date':s0.hearing_date if s0 else None,'hearing_time':s0.hearing_time if s0 else None,'venue':s0.venue if s0 else 'Barangay Lupon Session Hall','roll_call_summary':nl.join(rl) or '3rd Summons Exhausted','outcome':oc,'remarks':f'{ft}: {att}'[:250],'logged_by':actor_name})
        ts = timezone.localtime(timezone.now()).strftime('%b %d, %Y %I:%M %p')
        bc.narrative_summary = (bc.narrative_summary or '') + f'{nl}[CHRONOLOGY - 4TH STEP FINAL DISPOSITION ({ts})]{nl}- Issuance: {ft}{nl}- Docket: {bc.case_number} (3 of 3 Summonses Exhausted){nl}- Attestation: {att}{nl}- Officer: {actor_name} ({actor_role})'
        bc.save()
        try:
            from governance.kp_cfa_pdf import render_kp_cfa_pdf
            _c_pdf = render_kp_cfa_pdf(bc, as_png=False)
            _c_title = f'Official KP Form No. {ccode} ({ft.split(" - ")[0]}) - {bc.case_number}'
            BlotterInternalAnnex.objects.filter(blotter_case=bc, title__startswith='Official KP Form No. ').delete()
            BlotterInternalAnnex.objects.create(
                blotter_case=bc, title=_c_title[:180], file_data=_c_pdf, is_pdf=True, is_image=False,
                uploaded_by=f'{actor_name} ({actor_role})'
            )
        except Exception:
            pass
        request.session['bioas_blotter_assess_notice'] = f'Generated {ft}, archived to Case Repository, and merged into Formal Blotter {bc.case_number}.'; return True
    return False
