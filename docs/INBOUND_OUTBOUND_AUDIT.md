# BIOAS End-to-End Inbound & Outbound Transaction Audit

Generated from live codebase (`citizens/`, `governance/`, `documents/`, `blotter/`, `treasury/`, `bioas_core/`).

## Module: `citizens/`

### `citizens\admin.py`
- **Inbound triggers:** 10 | **Outbound/State triggers:** 0
#### Inbound
  - L5: `@admin.register(Household)`
  - L12: `@admin.register(CitizenProfile)`
  - L16: `"status", "is_registered_voter", "is_senior_citizen", "is_pwd", "is_first_time_jobseeker",`
  - L18: `list_filter = ("barangay", "status", "sex", "is_registered_voter", "is_senior_citizen", "is_pwd", "is_first_time_jobseeker")`
  - L22: `@admin.register(CitizenPortalUpdateRequest)`
  - L24: `list_display = ("citizen", "requested_mobile_number", "requested_civil_status", "status", "submitted_at")`
  - L25: `list_filter = ("barangay", "status", "submitted_at")`
  - L29: `@admin.register(CitizenCommunityReport)`
  - L31: `list_display = ("tracking_code", "citizen", "category", "location_landmark", "status", "submitted_at")`
  - L32: `list_filter = ("barangay", "category", "status", "submitted_at")`

### `citizens\models.py`
- **Inbound triggers:** 8 | **Outbound/State triggers:** 3
#### Inbound
  - L144: `is_registered_voter = models.BooleanField(default=False)`
  - L168: `birth_registered_date = models.DateField(null=True, blank=True)`
  - L342: `submitted_at = models.DateTimeField(auto_now_add=True)`
  - L357: `("SUBMITTED_OPEN", "Submitted / Open for Action"),`
  - L367: `status = models.CharField(max_length=25, choices=STATUS_CHOICES, default="SUBMITTED_OPEN")`
  - L369: `submitted_at = models.DateTimeField(auto_now_add=True)`
  - L372: `ordering = ["-submitted_at"]`
  - L408: `CitizenSupportingDocument.objects.create(`
#### Outbound & State Transitions
  - L271: `photo_review_status = models.CharField(max_length=20, choices=[("NONE","None"),("PENDING","Pending Review"),("APPROVED","Approved"),("REJECT`
  - L273: `photo_approved_at = models.DateTimeField(null=True, blank=True)`
  - L333: `("APPROVED_MERGED", "Approved & Synced to 201 Master"),`

### `citizens\views.py`
- **Inbound triggers:** 296 | **Outbound/State triggers:** 48
#### Inbound
  - L128: `CitizenSupportingDocument.objects.create(`
  - L158: `"currently_attending_school", "is_registered_voter", "is_senior_citizen", "is_pwd",`
  - L181: `hh_obj, _ = Household.objects.get_or_create(barangay=citizen.barangay, household_code=hc, defaults={"household_head_name": citizen.household`
  - L227: `submitted_citizen = None`
  - L228: `submitted_email = ""`
  - L234: `w_act = request.POST.get("wizard_action", "STEP1_SEND_OTP")`
  - L238: `b_id = request.POST.get("barangay_id") or str(active_barangay.id)`
  - L240: `uname = request.POST.get("portal_username", "").strip().lower()`
  - L241: `pw1 = request.POST.get("portal_password", "")`
  - L242: `pw2 = request.POST.get("confirm_password", "")`
  - L243: `em = request.POST.get("email_address", "").strip()`
  - L244: `mob_raw = request.POST.get("mobile_number", "").strip()`
  - L250: `is_walkin = bool(request.session.get("bioas_walkin_icn") or request.POST.get("icn_code"))`
  - L259: `return render(request, "governance/citizen_portal.html", {"barangays": barangays, "active_barangay": target_brgy, "error": error, "wizard_st`
  - L262: `"last_name": request.POST.get("last_name", "").strip(),`
  - L263: `"first_name": request.POST.get("first_name", "").strip(),`
  - L264: `"middle_name": request.POST.get("middle_name", "").strip(),`
  - L265: `"suffix": request.POST.get("suffix", "").strip(),`
  - L266: `"alias_nickname": request.POST.get("alias_nickname", "").strip(),`
  - L267: `"sex": request.POST.get("sex", "").strip(),`
#### Outbound & State Transitions
  - L209: `from django.http import JsonResponse`
  - L211: `from django.core.mail import send_mail`
  - L217: `return JsonResponse({"available": False, "message": "Must start with a letter (4-30 chars: letters, numbers, . or _ only)."})`
  - L219: `return JsonResponse({"available": not taken, "message": "Username is already taken." if taken else "Username is available!"})`
  - L294: `send_mail(`
  - L311: `send_mail(`
  - L379: `send_mail(`
  - L406: `SystemAuditLog.objects.create(barangay=target_brgy, action_type="PORTAL_SYNC_APPROVED", actor_name=tkt.created_by_name, actor_role=tkt.creat`
  - L466: `from django.core.mail import send_mail`
  - L468: `send_mail(f"[{cands[0].barangay.name}] Account Recovery OTP: {code}", f"Accounts:{chr(10)}{acct_txt}{chr(10)}OTP (10 mins): {code}", getattr`
  - L600: `elif bc_w.stage in ("SETTLED_AMICABLE", "RESOLVED_INFORMAL", "DISMISSED_INFORMAL", "CFA_ISSUED", "CLOSED_ARCHIVED"):`
  - L630: `from django.core.mail import send_mail`
  - L659: `send_mail(subject=f"[{citizen.barangay.name}] Revised 201 Application Resubmitted ? Ref: {citizen.citizen_qr_id}", message=f"Mabuhay {citize`
  - L845: `from django.core.mail import send_mail`
  - L847: `send_mail(subject=f"[{citizen.barangay.name}] Password Reset OTP: {code}", message=f"Your 6-digit OTP is: {code}", from_email=getattr(djs,"D`
  - L945: `holds = BlotterCase.objects.filter(barangay=citizen.barangay, respondent_citizen=citizen, blocks_clearance=True).count()`
  - L1203: `"recent_certs": recent_certs, "recent_reports": recent_reports, "my_blotter_cases": my_blotter_cases, "respondent_blotters": respondent_blot`
  - L1246: `cit.photo_review_status = "APPROVED"`
  - L1249: `cit.photo_approved_at = now_dt`
  - L1251: `CitizenProfile.objects.filter(id=cit.id).update(photo_data_uri=cit.photo_data_uri, pending_photo_data_uri="", photo_review_status="APPROVED"`

## Module: `governance/`

### `governance\admin.py`
- **Inbound triggers:** 13 | **Outbound/State triggers:** 1
#### Inbound
  - L16: `@admin.register(Province)`
  - L22: `@admin.register(CityMunicipality)`
  - L29: `@admin.register(BarangayTenant)`
  - L43: `@admin.register(LetterheadVersion)`
  - L49: `@admin.register(OccasionTheme)`
  - L55: `@admin.register(AreaSubdivision)`
  - L62: `@admin.register(PhysicalStructure)`
  - L76: `@admin.register(OfficialSeat)`
  - L91: `@admin.register(TermAssignment)`
  - L105: `@admin.register(ActingDesignation)`
  - L120: `@admin.register(OfficialTurnoverRecord)`
  - L128: `@admin.register(BarangayStaffProfile)`
  - L135: `@admin.register(TermArchiveSnapshot)`
#### Outbound & State Transitions
  - L130: `list_display = ("seat_code", "full_name", "role", "barangay", "approval_status", "term_start_date", "approved_by")`

### `governance\apps.py`
- **Inbound triggers:** 2 | **Outbound/State triggers:** 0
#### Inbound
  - L8: `from django.core.checks import Warning, register`
  - L10: `@register()`

### `governance\blotter_assess_view.py`
- **Inbound triggers:** 58 | **Outbound/State triggers:** 13
#### Inbound
  - L20: `from governance.models import WalkInIncidentTicket`
  - L27: `WalkInIncidentTicket.objects.filter(barangay=brgy, icn_code__in=list(codes), status="OPEN").update(`
  - L67: `bc.stage not in ("ASSESSING", "FILED_INTAKE")`
  - L80: `SystemAuditLog.objects.create(barangay=brgy, action_type="ICN_ASSIGNED_PRE_ASSESS", actor_name=actor_name, actor_role=actor_role, reference_`
  - L81: `from governance.models import WalkInIncidentTicket`
  - L82: `WalkInIncidentTicket.objects.get_or_create(barangay=brgy, icn_code=_new_icn, defaults={"category": "BLOTTER_PRE_ASSESS", "description": f"Bl`
  - L84: `notice = f"Pre-Assessment Intake: Generated Barangay Incident Control Number (ICN) {_new_icn} from Citizen Reference {_ref_tok} and synced t`
  - L153: `act = request.POST.get("assess_action", "").strip()`
  - L161: `doc_lbl = (request.POST.get("annex_title") or "").strip()`
  - L168: `BlotterInternalAnnex.objects.create(blotter_case=bc, title=(f"{doc_lbl} — {f_item.name}" if (doc_lbl and len(files) > 1) else (doc_lbl or f_`
  - L169: `SystemAuditLog.objects.create(barangay=brgy, action_type="BLOTTER_ANNEX_MERGED", actor_name=actor_name, actor_role=actor_role, reference_cod`
  - L172: `ax_id = request.POST.get("annex_id", "").strip()`
  - L184: `SystemAuditLog.objects.create(barangay=brgy, action_type="BLOTTER_ANNEX_UNMERGED", actor_name=actor_name, actor_role=actor_role, reference_c`
  - L196: `SystemAuditLog.objects.create(barangay=brgy, action_type="BLOTTER_ANNEX_UNMERGED", actor_name=actor_name, actor_role=actor_role, reference_c`
  - L208: `SystemAuditLog.objects.create(barangay=brgy, action_type="BLOTTER_ANNEX_MERGED", actor_name=actor_name, actor_role=actor_role, reference_cod`
  - L217: `SystemAuditLog.objects.create(barangay=brgy, action_type="BLOTTER_ANNEX_UNMERGED", actor_name=actor_name, actor_role=actor_role, reference_c`
  - L220: `r_qr = request.POST.get("bind_respondent_qr", "").strip().upper()`
  - L221: `notes = request.POST.get("assess_notes", "").strip()`
  - L229: `q_txt = request.POST.get("interview_questions", "").strip()`
  - L231: `request.session["bioas_blotter_assess_err"] = "Please enter your intake interview questions for the Complainant."`
#### Outbound & State Transitions
  - L28: `status="CLOSED_ARCHIVED", resolution_note=note[:240], closed_at=timezone.now()`
  - L154: `is_locked = bc.stage in ("SETTLED_MEDIATION", "SETTLED_CONCILIATION", "CFA_ISSUED", "DISMISSED", "CLOSED_ARCHIVED")`
  - L367: `BlotterCase.objects.create(barangay=brgy, case_number=inc_no, category="POLICE_BLOTTER", is_vawc_confidential=False, complainant_name=f"Bara`
  - L515: `from django.core.mail import send_mail`
  - L517: `send_mail(f'[{brgy.name}] Official KP Form No. 9 e-Summon / Patawag ({bc.case_number})', f'Good day {_rc.full_name},{nl}{nl}Official KP Form`
  - L525: `from django.core.mail import send_mail`
  - L527: `send_mail(f'[{brgy.name}] Confidential Peace & Order Standby Detail ({bc.case_number})', f'Good day Chief Tanod {_hepe.full_name},{nl}{nl}CO`
  - L584: `"is_case_locked": bc.stage in ("SETTLED_MEDIATION", "SETTLED_CONCILIATION", "CFA_ISSUED", "DISMISSED", "CLOSED_ARCHIVED"),`
  - L611: `resp = HttpResponse(out_buf.getvalue(), content_type="application/pdf")`
  - L870: `resp = HttpResponse(pdf_bytes_out, content_type="application/pdf")`
  - L896: `resp = HttpResponse(pdf_bytes, content_type="application/pdf")`
  - L914: `resp = HttpResponse(render_kp_cfa_pdf(bc), content_type="application/pdf")`
  - L935: `resp = HttpResponse(render_kp_settlement_exec_pdf(bc, doc_type=doc_type), content_type="application/pdf")`

### `governance\cert_assess_view.py`
- **Inbound triggers:** 12 | **Outbound/State triggers:** 1
#### Inbound
  - L45: `dec = request.POST.get("assess_decision", "VERIFY_FORWARD")`
  - L47: `request.POST.getlist("check_tags"),`
  - L48: `request.POST.get("custom_tags", "")`
  - L50: `cert.assessment_remarks = request.POST.get("assessment_remarks", "").strip()`
  - L54: `cert.hold_or_delay_reason = cert.assessment_remarks or "Missing or incomplete supporting documents ? please review and resubmit in Citizen P`
  - L56: `SystemAuditLog.objects.create(barangay=brgy, action_type="CERT_RETURNED_CITIZEN_MIRROR", actor_name=actor_name, actor_role=actor_role, refer`
  - L62: `SystemAuditLog.objects.create(barangay=brgy, action_type="CERT_DEROGATORY_HOLD", actor_name=actor_name, actor_role=actor_role, reference_cod`
  - L65: `ov_icn = request.POST.get("override_icn", "").strip().upper()`
  - L71: `SystemAuditLog.objects.create(barangay=brgy, action_type="CERT_BLOTTER_ICN_OVERRIDE", actor_name=actor_name, actor_role=actor_role, referenc`
  - L72: `cid = request.POST.get("assigned_councilor_id", "").strip()`
  - L75: `f_val = float(request.POST.get("assessed_fee", cert.fee_amount) or 0)`
  - L85: `SystemAuditLog.objects.create(barangay=brgy, action_type="CERT_360_ASSESSED", actor_name=actor_name, actor_role=actor_role, reference_code=c`
#### Outbound & State Transitions
  - L37: `blocking_blotters = [b for b in blotters if getattr(b, "blocks_clearance", False) or getattr(b, "status", "") in ("ACTIVE", "PENDING", "MEDI`

### `governance\kp20_cfa_pdf.py`
- **Inbound triggers:** 0 | **Outbound/State triggers:** 1
#### Outbound & State Transitions
  - L39: `rel_m = re.search(r"\[Released to Higher Court / CFA Issued[^\]]*\]:\s*(.+)", bc.narrative_summary or "")`

### `governance\kp3_actions.py`
- **Inbound triggers:** 37 | **Outbound/State triggers:** 23
#### Inbound
  - L6: `act = request.POST.get('action','')`
  - L12: `bid=request.POST.get('blotter_id','').strip()`
  - L13: `reason=request.POST.get('release_reason','').strip()`
  - L20: `LuponHearingAttemptLog.objects.create(barangay=active_barangay,blotter_case=bc,attempt_number=cur,hearing_date=ls.hearing_date if ls else No`
  - L24: `BlotterInternalAnnex.objects.create(blotter_case=bc,title=f'CFA Release Endorsement - {uf.name}'[:160],file=uf,file_data=rb,content_type=get`
  - L37: `bid = request.POST.get("blotter_id", "").strip()`
  - L38: `w_reason = request.POST.get("withdrawal_reason", "").strip()`
  - L39: `vol_ok = request.POST.get("anti_coercion_ok") == "1"`
  - L49: `LuponHearingAttemptLog.objects.create(`
  - L64: `BlotterInternalAnnex.objects.create(`
  - L79: `from governance.models import WalkInIncidentTicket`
  - L80: `bid = request.POST.get("blotter_id", "").strip()`
  - L81: `icn_ref = request.POST.get("last_chance_icn", "").strip()`
  - L82: `consent_ok = request.POST.get("complainant_consent") == "1"`
  - L83: `justification = request.POST.get("last_chance_reason", "").strip()`
  - L95: `WalkInIncidentTicket.objects.filter(barangay=active_barangay, icn_code__iexact=icn_ref).exists()`
  - L106: `LuponHearingAttemptLog.objects.create(`
  - L135: `bid = request.POST.get('blotter_id', '').strip()`
  - L136: `reason = request.POST.get('reschedule_reason', '').strip()`
  - L157: `LuponHearingAttemptLog.objects.create(barangay=active_barangay, blotter_case=bc, attempt_number=cur, hearing_date=latest_s.hearing_date if l`
#### Outbound & State Transitions
  - L20: `LuponHearingAttemptLog.objects.create(barangay=active_barangay,blotter_case=bc,attempt_number=cur,hearing_date=ls.hearing_date if ls else No`
  - L26: `bc.stage='CFA_ISSUED'`
  - L27: `if hasattr(bc,'is_clearance_hold'): bc.is_clearance_hold=False`
  - L28: `bc.narrative_summary=(bc.narrative_summary or '')+f'\n\n[Released to Higher Court / CFA Issued - {ts} by {actor_name}]: {reason}'`
  - L30: `messages.success(request,f'{bc.case_number} released to Higher Court (CFA Issued) and locked in 04F. CFA & Higher Court Release desk.')`
  - L73: `bc.stage = "CLOSED_ARCHIVED"`
  - L74: `if hasattr(bc, "blocks_clearance"):`
  - L75: `bc.blocks_clearance = False`
  - L76: `if hasattr(bc, "is_clearance_hold"):`
  - L77: `bc.is_clearance_hold = False`
  - L120: `if hasattr(bc, "blocks_clearance"):`
  - L121: `bc.blocks_clearance = True`
  - L122: `if hasattr(bc, "is_clearance_hold"):`
  - L123: `bc.is_clearance_hold = True`
  - L235: `if bc and disp in ('SETTLED_AMICABLE','CFA_ISSUED','DISMISSED_NO_SHOW'):`
  - L239: `bc.stage = 'SETTLED_AMICABLE' if disp=='SETTLED_AMICABLE' else ('CFA_ISSUED' if disp=='CFA_ISSUED' else 'CLOSED_ARCHIVED')`
  - L246: `if bc.stage != 'CFA_ISSUED':`
  - L258: `outcome='CFA_ISSUED',`
  - L262: `bc.stage = 'CLOSED_ARCHIVED'`
  - L263: `if hasattr(bc, 'blocks_clearance'):`

### `governance\kp_reschedule_flow.py`
- **Inbound triggers:** 11 | **Outbound/State triggers:** 0
#### Inbound
  - L38: `act = request.POST.get('assess_action','')`
  - L50: `reason = request.POST.get('reschedule_reason','').strip(); f_up = request.FILES.get('reschedule_proof_file')`
  - L53: `ax = BlotterInternalAnnex.objects.create(blotter_case=bc, title=f'Reschedule #{cur} Proof (Attempt #{cur} -> #{nxt}) - {nm}'[:180], file_dat`
  - L56: `LuponHearingAttemptLog.objects.update_or_create(barangay=brgy, blotter_case=bc, attempt_number=cur, defaults={'hearing_date':s0.hearing_date`
  - L67: `hd, ht, vn = request.POST.get('hearing_date','').strip(), request.POST.get('hearing_time','').strip(), request.POST.get('venue','').strip() `
  - L78: `offs = [f'{lbl}: {st.full_name}' for fn,lbl in [('official_captain_id','Punong Barangay'),('official_councilor1_id','Councilor #1'),('offici`
  - L80: `for it in request.POST.getlist('summon_target'):`
  - L83: `if co: items.append(LuponSummonNotice.objects.create(barangay=brgy,blotter_case=bc,recipient_citizen=co,summon_code=f'SUM-{blt_no}-R{t_att}-`
  - L84: `wid = request.POST.get('witness_citizen_id','').strip()`
  - L87: `if wc: items.append(LuponSummonNotice.objects.create(barangay=brgy,blotter_case=bc,recipient_citizen=wc,summon_code=f'SUM-{blt_no}-R{t_att}-`
  - L100: `BlotterInternalAnnex.objects.update_or_create(`

### `governance\management\commands\init_cloud_pilot.py`
- **Inbound triggers:** 19 | **Outbound/State triggers:** 2
#### Inbound
  - L13: `def safe_create(model, data):`
  - L20: `return model.objects.create(**clean)`
  - L35: `prov, _ = Province.objects.get_or_create(code="PROV-NE", defaults={"name": "Nueva Ecija"})`
  - L36: `city, _ = CityMunicipality.objects.get_or_create(code="LGU-CAB", defaults={"province": prov, "name": "Cabanatuan City"})`
  - L37: `brgy = BarangayTenant.objects.create(tenant_code="BRGY-LAGARE", city_municipality=city, name="Barangay Lagare")`
  - L40: `hh1 = safe_create(Household, {"barangay": brgy, "household_code": "HH-LAG-001", "household_head_name": "Juanito S. Reyes", "monthly_income_b`
  - L41: `c1 = safe_create(CitizenProfile, {"barangay": brgy, "household": hh1, "citizen_qr_id": "CIT-LAG-001", "last_name": "Reyes", "first_name": "J`
  - L42: `c2 = safe_create(CitizenProfile, {"barangay": brgy, "citizen_qr_id": "CIT-LAG-002", "last_name": "Villanueva", "first_name": "Lourdes", "mid`
  - L43: `safe_create(CitizenProfile, {"barangay": brgy, "citizen_qr_id": "CIT-LAG-004", "last_name": "Magbanua", "first_name": "Danilo", "middle_name`
  - L44: `safe_create(CitizenCommunityReport, {"barangay": brgy, "citizen": c2, "tracking_code": "RPT-LAG-101", "category": "INFRASTRUCTURE_LIGHT", "l`
  - L45: `safe_create(CertificateRequest, {"barangay": brgy, "citizen": c1, "control_number": "CERT-LAG-2026-001", "cert_type": "BARANGAY_CLEARANCE", `
  - L46: `safe_create(CertificateRequest, {"barangay": brgy, "citizen": c2, "control_number": "CERT-LAG-2026-003", "cert_type": "INDIGENCY", "purpose"`
  - L47: `safe_create(OfficialReceipt, {"barangay": brgy, "or_number": "OR-2026-1001", "payor_name": "Juanito S. Reyes", "amount_paid": 50.00})`
  - L48: `safe_create(AbuloySheet, {"barangay": brgy, "serial_number": "WLF-LAG-2026-01", "deceased_name": "Late Teodoro M. Ramos", "beneficiary_famil`
  - L49: `safe_create(HealthMedicineInventory, {"barangay": brgy, "item_code": "MED-LAG-01", "medicine_name": "Paracetamol 500mg Tablets", "stock_on_h`
  - L50: `ag_sr = safe_create(AssociationGroup, {"barangay": brgy, "group_code": "ASSOC-SR-01", "group_name": "Lagare Senior Citizens Association (OSC`
  - L51: `safe_create(AssociationMember, {"association": ag_sr, "citizen": c1, "role_in_group": "President / Head"})`
  - L52: `safe_create(OfficialTurnoverRecord, {"barangay": brgy, "transition_cycle": "2026-2029 Barangay Governance Transition (BGTT)", "outgoing_puno`
  - L71: `OfficialFormTemplate.objects.get_or_create(barangay=_b, category="CERTIFICATE_TEMPLATE", form_code=_code, defaults={"title": _title, "descri`
#### Outbound & State Transitions
  - L45: `safe_create(CertificateRequest, {"barangay": brgy, "citizen": c1, "control_number": "CERT-LAG-2026-001", "cert_type": "BARANGAY_CLEARANCE", `
  - L47: `safe_create(OfficialReceipt, {"barangay": brgy, "or_number": "OR-2026-1001", "payor_name": "Juanito S. Reyes", "amount_paid": 50.00})`

### `governance\management\commands\seed_lagare_roster.py`
- **Inbound triggers:** 5 | **Outbound/State triggers:** 0
#### Inbound
  - L13: `prov, _ = Province.objects.get_or_create(name='Nueva Ecija')`
  - L14: `city, _ = CityMunicipality.objects.get_or_create(name='Cabanatuan City', defaults={'province': prov})`
  - L15: `brgy, _ = BarangayTenant.objects.get_or_create(`
  - L59: `u, _ = U.objects.get_or_create(username=un, defaults={'email': f'{un}@lagare.gov.ph'})`
  - L63: `prof, _ = BarangayStaffProfile.objects.update_or_create(`

### `governance\management\commands\seed_pilot.py`
- **Inbound triggers:** 38 | **Outbound/State triggers:** 5
#### Inbound
  - L22: `prov, _ = Province.objects.get_or_create(`
  - L26: `city, _ = CityMunicipality.objects.get_or_create(`
  - L31: `brgy, _ = BarangayTenant.objects.get_or_create(`
  - L46: `purok1, _ = AreaSubdivision.objects.get_or_create(barangay=brgy, code="PRK-01", defaults={"name": "Purok I — Centro", "area_type": "PUROK"})`
  - L47: `purok2, _ = AreaSubdivision.objects.get_or_create(barangay=brgy, code="PRK-02", defaults={"name": "Purok II — Riverside", "area_type": "PURO`
  - L48: `house1, _ = PhysicalStructure.objects.get_or_create(barangay=brgy, structure_code="HSE-001", defaults={"subdivision": purok1, "street_or_blo`
  - L49: `house2, _ = PhysicalStructure.objects.get_or_create(barangay=brgy, structure_code="HSE-002", defaults={"subdivision": purok2, "street_or_blo`
  - L51: `hh1, _ = Household.objects.get_or_create(barangay=brgy, household_code="HH-LAG-001", defaults={"structure": house1, "household_head_name": "`
  - L52: `hh2, _ = Household.objects.get_or_create(barangay=brgy, household_code="HH-LAG-002", defaults={"structure": house2, "household_head_name": "`
  - L54: `c1, _ = CitizenProfile.objects.get_or_create(`
  - L59: `"status": "ACTIVE_RESIDENT", "is_registered_voter": True, "is_senior_citizen": True, "mobile_number": "0917-555-0101",`
  - L62: `c2, _ = CitizenProfile.objects.get_or_create(`
  - L67: `"status": "ACTIVE_RESIDENT", "is_registered_voter": True, "is_first_time_jobseeker": True, "mobile_number": "0918-555-0202",`
  - L70: `c3, _ = CitizenProfile.objects.get_or_create(`
  - L75: `"status": "ACTIVE_RESIDENT", "is_registered_voter": True, "mobile_number": "0919-555-0303",`
  - L79: `cert1, _ = CertificateRequest.objects.get_or_create(`
  - L87: `cert2, _ = CertificateRequest.objects.get_or_create(`
  - L96: `OfficialReceipt.objects.get_or_create(`
  - L104: `AbuloySheet.objects.get_or_create(`
  - L113: `BlotterCase.objects.get_or_create(`
#### Outbound & State Transitions
  - L101: `"amount_paid": 50.00, "collected_by": "Ricardo P. Mendoza",`
  - L145: `defaults={"amount_or_pack_value": 3000.00, "status": "RELEASED_CLAIMED", "released_by": "Ricardo P. Mendoza"},`
  - L154: `defaults={"barangay": brgy, "vehicle": veh, "driver_name": "Kagawad Danilo Cruz", "purpose": "EMERGENCY_MEDICAL", "destination": "Paulino J.`
  - L158: `defaults={"quantity": 40, "purpose_or_event": "Community Assembly", "expected_return_date": date.today() + timedelta(days=3), "released_by":`
  - L181: `defaults={"barangay": brgy, "measure_type": "ORDINANCE", "title": "Strict Segregation at Source and No-Littering Ordinance of Brgy. Lagare",`

### `governance\middleware.py`
- **Inbound triggers:** 0 | **Outbound/State triggers:** 2
#### Outbound & State Transitions
  - L1: `﻿from django.http import JsonResponse`
  - L45: `return JsonResponse({'ok': True, 'timeout_sec': timeout_sec})`

### `governance\models.py`
- **Inbound triggers:** 6 | **Outbound/State triggers:** 6
#### Inbound
  - L484: `submitted_by_name = models.CharField(max_length=150)`
  - L516: `pending_submitted_by = models.CharField(max_length=150, blank=True)`
  - L650: `class WalkInIncidentTicket(models.Model):`
  - L668: `class CitizenServiceTicket(models.Model):`
  - L679: `('SUBMITTED', 'Submitted — Awaiting Office Review'),`
  - L696: `status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='SUBMITTED')`
#### Outbound & State Transitions
  - L347: `("ACTIVE", "Approved & Active"),`
  - L415: `approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="approved_staff_pro`
  - L458: `is_approved_workstation = models.BooleanField(default=False)`
  - L475: `("APPROVED", "Approved & Activated"),`
  - L651: `STATUS_CHOICES = [("OPEN", "Open (In Bucket)"), ("CLOSED_ARCHIVED", "Closed & Archived")]`
  - L682: `('RESOLVED', 'Approved / Resolved / Issued'),`

### `governance\portal_info.py`
- **Inbound triggers:** 2 | **Outbound/State triggers:** 1
#### Inbound
  - L17: `<div class="card" id="guide"><h2>User Guide / How to Register</h2><p>Click <strong>Citizen Sign-Up</strong> on the main portal, complete you`
  - L18: `<div class="card" id="faqs"><h2>Frequently Asked Questions (FAQs)</h2><p><strong>How do I check my registration?</strong> Once approved by t`
#### Outbound & State Transitions
  - L18: `<div class="card" id="faqs"><h2>Frequently Asked Questions (FAQs)</h2><p><strong>How do I check my registration?</strong> Once approved by t`

### `governance\staff_turnover.py`
- **Inbound triggers:** 30 | **Outbound/State triggers:** 3
#### Inbound
  - L74: `u, _ = User.objects.get_or_create(username=uname, defaults={"is_staff": False})`
  - L78: `BarangayStaffProfile.objects.create(`
  - L85: `action = request.POST.get("action")`
  - L87: `role = request.POST.get("role", "")`
  - L89: `uname = request.POST["username"].strip().lower()`
  - L93: `u = User.objects.create_user(username=uname, password=request.POST["password"])`
  - L94: `auto_active = can_approve and bool(request.POST.get("auto_approve"))`
  - L95: `prof = BarangayStaffProfile.objects.create(`
  - L97: `seat_code=request.POST.get("seat_code", "").strip().upper() or f"STAFF-{uname.upper()}",`
  - L98: `full_name=request.POST["full_name"].strip(),`
  - L100: `committee_or_unit=request.POST.get("committee_or_unit", "").strip(),`
  - L101: `term_start_date=request.POST.get("term_start_date") or date.today(),`
  - L106: `SystemAuditLog.objects.create(`
  - L113: `prof = get_object_or_404(BarangayStaffProfile, id=request.POST["profile_id"], barangay=brgy)`
  - L115: `prof.full_name = request.POST["full_name"].strip()`
  - L116: `prof.committee_or_unit = request.POST.get("committee_or_unit", prof.committee_or_unit).strip()`
  - L117: `if request.POST.get("new_password"):`
  - L118: `prof.user.set_password(request.POST["new_password"])`
  - L124: `oath_ref = request.POST.get("oath_taking_doc_ref", "").strip()`
  - L125: `start_d = request.POST.get("scoped_start_date")`
#### Outbound & State Transitions
  - L104: `approved_by=request.user if auto_active else None,`
  - L243: `prof.approved_by = request.user`
  - L244: `prof.save(update_fields=["approval_status", "approved_by"])`

### `governance\supervisory_auth.py`
- **Inbound triggers:** 13 | **Outbound/State triggers:** 9
#### Inbound
  - L32: `ref_code = (request.POST.get("ref_code") or "").strip().upper()`
  - L33: `username_in = (request.POST.get("username") or "").strip()`
  - L37: `if request.POST.get("login_step") == "VERIFY_LOGIN_OTP":`
  - L42: `elif request.POST.get("login_otp_code", "").strip() != pend.get("code"):`
  - L53: `TrustedLoginDevice.objects.update_or_create(account_key=pend["acct_key"], device_token_hash=dev_hash, defaults={"device_label": ua_str, "ip_`
  - L65: `user = authenticate(request, username=username_in, password=request.POST.get("password", ""))`
  - L84: `TrustedLoginDevice.objects.update_or_create(account_key=acct_key, device_token_hash=dev_hash, defaults={"device_label": ua_str, "ip_prefix":`
  - L113: `raw_user = (request.POST.get("username") or "").strip().lower()`
  - L114: `pwd1 = request.POST.get("password1") or ""`
  - L115: `pwd2 = request.POST.get("password2") or ""`
  - L128: `done_prof = BarangayStaffProfile.objects.create(`
  - L135: `TrustedLoginDevice.objects.update_or_create(account_key=f"OFF:{u.id}", device_token_hash=dev_hash, defaults={"device_label": ua_str, "ip_pre`
  - L169: `SystemAuditLog.objects.create(`
#### Outbound & State Transitions
  - L6: `from django.core.mail import send_mail`
  - L53: `TrustedLoginDevice.objects.update_or_create(account_key=pend["acct_key"], device_token_hash=dev_hash, defaults={"device_label": ua_str, "ip_`
  - L80: `tr = TrustedLoginDevice.objects.filter(account_key=acct_key, device_token_hash=dev_hash, is_approved_workstation=True).first()`
  - L84: `TrustedLoginDevice.objects.update_or_create(account_key=acct_key, device_token_hash=dev_hash, defaults={"device_label": ua_str, "ip_prefix":`
  - L93: `send_mail("[BIOAS Supervisory Portal] Security OTP", f"Good day {prof.full_name}, new workstation ({client_ip}). Your 6-digit OTP is: {code}`
  - L135: `TrustedLoginDevice.objects.update_or_create(account_key=f"OFF:{u.id}", device_token_hash=dev_hash, defaults={"device_label": ua_str, "ip_pre`
  - L138: `send_mail("[BIOAS] Official Account Activated", f"Good day {done_prof.full_name},\n\nYour BIOAS Official Account is active.\nUsername: {u.us`
  - L148: `from django.http import FileResponse, Http404, HttpResponseForbidden`
  - L177: `return FileResponse(dreq.response_attachment.open("rb"), as_attachment=True, filename=pathlib.Path(dreq.response_attachment.name).name)`

### `governance\template_studio.py`
- **Inbound triggers:** 11 | **Outbound/State triggers:** 1
#### Inbound
  - L44: `tpl.title = request.POST.get("title", tpl.title).strip() or tpl.title`
  - L45: `tpl.form_code = request.POST.get("form_code", tpl.form_code).strip().upper()`
  - L46: `tpl.category = request.POST.get("category", tpl.category).strip() or tpl.category`
  - L47: `tpl.description = request.POST.get("description", tpl.description).strip()`
  - L48: `b_uri = request.POST.get("brgy_logo_uri", "").strip() or old_meta.get("brgy_logo_uri", "")`
  - L49: `c_uri = request.POST.get("city_logo_uri", "").strip() or old_meta.get("city_logo_uri", "")`
  - L50: `if request.POST.get("clear_brgy_logo") == "1": b_uri = ""`
  - L51: `if request.POST.get("clear_city_logo") == "1": c_uri = ""`
  - L52: `meta = {"align": request.POST.get("align", "justify"), "font_pt": request.POST.get("font_pt", "11.5"), "line_height": request.POST.get("line`
  - L53: `tpl.body_template = pack_template_layout(meta, request.POST.get("clean_body", ""))`
  - L56: `SystemAuditLog.objects.create(barangay=brgy, action_type="FORM_TEMPLATE_UPDATED", actor_name=actor_name, actor_role=actor_role, reference_co`
#### Outbound & State Transitions
  - L63: `tags = ["{{citizen_name}}", "{{age}}", "{{civil_status}}", "{{sex}}", "{{purok}}", "{{address}}", "{{qr_id}}", "{{purpose}}", "{{control_num`

### `governance\views.py`
- **Inbound triggers:** 363 | **Outbound/State triggers:** 118
#### Inbound
  - L50: `role_type = (request.POST.get('role_type') or request.GET.get('role') or 'OFFICIAL').strip().upper()`
  - L51: `ref_code = (request.POST.get('ref_code') or '').strip().upper()`
  - L52: `username_in = (request.POST.get('username') or '').strip()`
  - L53: `brgy_q = (request.GET.get('brgy') or request.POST.get('brgy') or '').strip()`
  - L71: `TrustedLoginDevice.objects.update_or_create(account_key=acct_key, device_token_hash=dev_hash, defaults=defs)`
  - L95: `if request.POST.get('login_step') == 'VERIFY_LOGIN_OTP':`
  - L100: `elif request.POST.get('login_otp_code', '').strip() != pend.get('code'):`
  - L117: `raw_pw = request.POST.get('password', '')`
  - L144: `elif request.META.get('HTTP_SEC_CH_UA_MOBILE') == '?1' or request.POST.get('desktop_hw_verified') != 'DESKTOP_VERIFIED' or any(m in ua_str.l`
  - L148: `user = authenticate(request, username=username_in, password=request.POST.get('password', ''))`
  - L176: `TrustedLoginDevice.objects.update_or_create(account_key=acct_key, device_token_hash=dev_hash, defaults={'device_label': ua_str, 'ip_prefix':`
  - L211: `w.writerow(["citizen_qr_id", "household_code", "household_head_name", "relationship_to_head", "last_name", "first_name", "middle_name", "suf`
  - L256: `for extra_sub in ("CITIZENS_INTAKE", "HOUSEHOLDS", "SHARED_GALLERY", "DOCS_REPO", "CITIZEN_REPORTS", "PHOTO_REVIEW"):`
  - L272: `if request.method == "POST" and is_supervisory_readonly and request.POST.get("action") not in ("SEND_OFFICIAL_INVITE", "CREATE_INTER_TIER_RE`
  - L276: `act = request.POST.get("action")`
  - L278: `cid = request.POST.get("citizen_id")`
  - L283: `SystemAuditLog.objects.create(`
  - L311: `f"2. Enter your Portal Username ({uname_disp}) and your registered password.\n"`
  - L327: `target = CitizenProfile.objects.filter(id=request.POST.get("citizen_id"), barangay=active_barangay).first()`
  - L328: `reason = request.POST.get("reject_reason", "").strip() or "Incomplete or unverified supporting documents"`
#### Outbound & State Transitions
  - L70: `if approve_ws: defs['is_approved_workstation'] = True`
  - L88: `from django.core.mail import send_mail`
  - L90: `send_mail(f'[{brgy.name if brgy else chr(66)+chr(73)+chr(79)+chr(65)+chr(83)}] Security OTP ({r_type})', f'Good day {disp_name}, new device `
  - L135: `_can_send_mail = bool(getattr(_st, 'EMAIL_HOST_USER', '').strip() or (getattr(_st, 'ANYMAIL', {}) or {}).get('BREVO_API_KEY'))`
  - L136: `if cand.email_address and _can_send_mail:`
  - L145: `error = 'Security Policy: Mobile phone/tablet detected (including Chrome Desktop Site mode). Barangay Official sign-in is strictly restricte`
  - L170: `has_any_ws = TrustedLoginDevice.objects.filter(account_key=acct_key, is_approved_workstation=True).exists()`
  - L173: `if tr and tr.is_approved_workstation:`
  - L176: `TrustedLoginDevice.objects.update_or_create(account_key=acct_key, device_token_hash=dev_hash, defaults={'device_label': ua_str, 'ip_prefix':`
  - L285: `action_type="PORTAL_SYNC_APPROVED",`
  - L289: `details=f"Approved citizen portal sign-up for {target.full_name} ({target.citizen_qr_id}).",`
  - L293: `from django.core.mail import send_mail`
  - L297: `send_mail(`
  - L298: `subject=f"[{active_barangay.name}] Official 201 Account Approved & Activated - {target.citizen_qr_id}",`
  - L301: `f"Congratulations! Your Barangay 201 Citizen Registration has been verified and officially APPROVED by {active_barangay.name}.\n\n"`
  - L325: `action_notice = f"Approved {target.full_name} ({target.citizen_qr_id}) into 201 Master & 02E Gallery! Sent 'Complete your profile' notificat`
  - L337: `from django.core.mail import send_mail`
  - L339: `send_mail(`
  - L356: `action_type="PORTAL_SYNC_APPROVED",`
  - L378: `action_type="PORTAL_SYNC_APPROVED",`

## Module: `documents/`

### `documents\admin.py`
- **Inbound triggers:** 1 | **Outbound/State triggers:** 0
#### Inbound
  - L6: `@admin.register(CertificateRequest)`

### `documents\models.py`
- **Inbound triggers:** 6 | **Outbound/State triggers:** 3
#### Inbound
  - L22: `("PENDING_REVIEW", "Submitted — Pending"),`
  - L60: `intake_desk = models.CharField(max_length=30, default="SECRETARY_ADMIN")`
  - L109: `def get_intake_desk_label(self):`
  - L110: `m = {"SECRETARY_ADMIN": "Admin / Business / Secretary Intake", "SOCIAL_WELFARE": "Social Welfare / BHW Desk", "LUPON_VAWC": "Lupon / VAWC De`
  - L111: `return m.get(self.intake_desk, "Admin / Business / Secretary Intake")`
  - L115: `return f"At {self.get_intake_desk_label()}"`
#### Outbound & State Transitions
  - L26: `("READY_TO_PRINT", "Captain Approved — Ready to Print & Dry Seal"),`
  - L27: `("ISSUED_PRINTED", "Issued & Dry-Sealed (Ready for Pickup)"), ("RELEASED", "Released to Citizen"),`
  - L46: `captain_approved_by = models.CharField(max_length=150, blank=True)`

### `documents\views.py`
- **Inbound triggers:** 6 | **Outbound/State triggers:** 2
#### Inbound
  - L19: `citizen = CitizenProfile.objects.get(id=request.POST["citizen_id"])`
  - L20: `cert_type = request.POST["cert_type"]`
  - L21: `purpose = request.POST["purpose"].strip()`
  - L22: `is_exempt = cert_type in ("INDIGENCY", "FIRST_TIME_JOBSEEKER") or bool(request.POST.get("is_fee_exempt"))`
  - L24: `or_num = request.POST.get("official_receipt_number", "").strip()`
  - L33: `cert = CertificateRequest.objects.create(`
#### Outbound & State Transitions
  - L28: `elif citizen.respondent_cases.filter(blocks_clearance=True).exists():`
  - L61: `return HttpResponse("<h2>Authentication Required: Only authorized Barangay staff may print &amp; dry-seal an approved certificate. <a href='`

## Module: `blotter/`

### `blotter\admin.py`
- **Inbound triggers:** 1 | **Outbound/State triggers:** 2
#### Inbound
  - L5: `@admin.register(BlotterCase)`
#### Outbound & State Transitions
  - L12: `"blocks_clearance",`
  - L16: `list_filter = ("barangay", "category", "stage", "is_vawc_confidential", "blocks_clearance")`

### `blotter\models.py`
- **Inbound triggers:** 9 | **Outbound/State triggers:** 6
#### Inbound
  - L17: `("ASSESSING", "1. Assessing — Front-Desk Intake (INC)"),`
  - L21: `("FILED_INTAKE", "1. Filed — Pending Intake Assessment"),`
  - L93: `s = re.sub(r"\[Barangay Intake Interview[^\]]*\]:?\s*[\s\S]*?(?=\n\n\[|$)", "", s)`
  - L121: `return ("[Interview Requested]" in rr) or ("[Interview Statement Submitted" in rr) or bool(re.search(r"\[Complainant Interview (?:Answer|Sta`
  - L262: `comp_lines.extend(["", f"   {c_idx}. {nm.upper()} (Co-Complainant)", f"      201 QR ID : {hit.citizen_qr_id if hit else 'UNREGISTERED / MANU`
  - L292: `hold_tag = "201 MATCHED — CLEARANCE HOLD" if self.blocks_clearance else "201 MATCHED — PENDING INTAKE"`
  - L299: `qr_line = f"{r_cit.citizen_qr_id} [{hold_tag}]" if r_cit else "UNREGISTERED / MANUAL SUMMONS REQUIRED"`
  - L525: `from governance.models import WalkInIncidentTicket`
  - L526: `wqs = WalkInIncidentTicket.objects.filter(icn_code__startswith=yr)`
#### Outbound & State Transitions
  - L27: `("CFA_ISSUED", "Certificate to File Action (CFA) Issued"),`
  - L28: `("CLOSED_ARCHIVED", "Closed / Archived"),`
  - L47: `blocks_clearance = models.BooleanField(default=True)`
  - L71: `self.blocks_clearance = self.stage not in ("ASSESSING", "INFORMAL_TALK", "RESOLVED_INFORMAL", "DISMISSED_INFORMAL", "SETTLED_AMICABLE", "CLO`
  - L292: `hold_tag = "201 MATCHED — CLEARANCE HOLD" if self.blocks_clearance else "201 MATCHED — PENDING INTAKE"`
  - L469: `("CFA_ISSUED", "Certificate to File Action (CFA) Issued - Respondent No-Show / Unresolved"),`

## Module: `treasury/`

### `treasury\admin.py`
- **Inbound triggers:** 2 | **Outbound/State triggers:** 1
#### Inbound
  - L5: `@admin.register(OfficialReceipt)`
  - L20: `@admin.register(AbuloySheet)`
#### Outbound & State Transitions
  - L11: `"amount_paid",`

### `treasury\models.py`
- **Inbound triggers:** 0 | **Outbound/State triggers:** 4
#### Outbound & State Transitions
  - L23: `amount_paid = models.DecimalField(max_digits=10, decimal_places=2)`
  - L48: `return f"OR #{self.or_number} — {self.payor_name} (₱{self.amount_paid})"`
  - L55: `("RELEASED_BENEFICIARY", "Released to Beneficiary Family"),`
  - L66: `released_at = models.DateTimeField(blank=True, null=True)`

### `treasury\views.py`
- **Inbound triggers:** 2 | **Outbound/State triggers:** 2
#### Inbound
  - L31: `OfficialReceipt.objects.create(`
  - L42: `SystemAuditLog.objects.create(`
#### Outbound & State Transitions
  - L19: `writer.writerow(["OFFICIAL RECEIPT", r.or_number, r.payor_name, r.get_collection_type_display(), f"{r.amount_paid:.2f}", r.issued_by, r.issu`
  - L36: `amount_paid=cert.fee_amount,`

## Module: `bioas_core/`

### `bioas_core\hybrid_sync.py`
- **Inbound triggers:** 1 | **Outbound/State triggers:** 7
#### Inbound
  - L34: `reports = [{"tracking_code": _clean(rp.tracking_code), "category": _clean(rp.category), "landmark": _clean(rp.location_landmark), "descripti`
#### Outbound & State Transitions
  - L3: `from django.http import JsonResponse`
  - L18: `return JsonResponse({"error": "Missing sync API key"}, status=401)`
  - L21: `return JsonResponse({"error": "Invalid or inactive tenant sync key"}, status=401)`
  - L23: `return JsonResponse({"error": "Tenant code mismatch"}, status=403)`
  - L25: `return JsonResponse({"error": "Expired or invalid timestamp"}, status=401)`
  - L28: `return JsonResponse({"error": "Invalid HMAC signature"}, status=401)`
  - L35: `return JsonResponse({"ok": True, "tenant": tenant.tenant_code, "sanitized_text_only": True, "pending_citizens": citizens, "pending_certifica`

### `bioas_core\middleware.py`
- **Inbound triggers:** 1 | **Outbound/State triggers:** 1
#### Inbound
  - L44: `is_recovery = (request.GET.get('recover') == '1') or (request.POST.get('action') in ('REQUEST_RECOVERY_OTP', 'SEND_RECOVERY_OTP', 'RESET_PAS`
#### Outbound & State Transitions
  - L28: `if not TrustedLoginDevice.objects.filter(account_key=f'OFF:{request.user.id}', device_token_hash=dev_hash, is_approved_workstation=True).exi`

### `bioas_core\pwa_views.py`
- **Inbound triggers:** 0 | **Outbound/State triggers:** 1
#### Outbound & State Transitions
  - L2: `from django.http import HttpResponse, JsonResponse`
