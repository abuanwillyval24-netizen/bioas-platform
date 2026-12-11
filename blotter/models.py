from django.db import models
from django.core.exceptions import ValidationError
from django.utils import timezone
from governance.models import BarangayTenant
from citizens.models import CitizenProfile


class BlotterCase(models.Model):
    CASE_CATEGORIES = [
        ("KP_CIVIL_DISPUTE", "Katarungang Pambarangay — Civil / Neighborhood Dispute"),
        ("KP_MINOR_OFFENSE", "Katarungang Pambarangay — Minor Offense"),
        ("POLICE_BLOTTER", "General Incident / Police Blotter Entry"),
        ("VAWC_RA9262", "VAWC / Violence Against Women & Children (RA 9262 — Confidential)"),
        ("CHILD_PROTECTION", "BCPC / Child Protection Case (Confidential)"),
    ]
    STAGE_CHOICES = [
        ("ASSESSING", "1. Assessing — Front-Desk Intake (INC)"),
        ("INFORMAL_TALK", "Track B: Informal Talk (Usapang Barangay)"),
        ("RESOLVED_INFORMAL", "Track B: Resolved via Informal Talk (Settled)"),
        ("DISMISSED_INFORMAL", "Track B: Dismissed / Closed (With Explanation)"),
        ("FILED_INTAKE", "1. Filed — Pending Intake Assessment"),
        ("SUMMONS_ISSUED", "2. Track A: KP Blotter (BLT) — Scheduled for Patawag"),
        ("MEDIATION_PB", "3. Mediation (Punong Barangay — 15 Days)"),
        ("CONCILIATION_PANGKAT", "Conciliation (Pangkat ng Tagapagkasundo)"),
        ("ARBITRATION", "Arbitration Award"),
        ("SETTLED_AMICABLE", "Amicably Settled (Cleared)"),
        ("CFA_ISSUED", "Certificate to File Action (CFA) Issued"),
        ("CLOSED_ARCHIVED", "Closed / Archived"),
        ("REOPENED_REVIEW", "Reopened for Formal Review (Party Request Letter)"),
    ]

    barangay = models.ForeignKey(BarangayTenant, on_delete=models.CASCADE, related_name="blotter_cases")
    case_number = models.CharField(max_length=45, unique=True)
    category = models.CharField(max_length=30, choices=CASE_CATEGORIES, default="KP_CIVIL_DISPUTE")
    is_vawc_confidential = models.BooleanField(default=False)

    complainant_citizen = models.ForeignKey(CitizenProfile, on_delete=models.SET_NULL, null=True, blank=True, related_name="filed_cases")
    complainant_name = models.CharField(max_length=150)
    respondent_citizen = models.ForeignKey(CitizenProfile, on_delete=models.SET_NULL, null=True, blank=True, related_name="respondent_cases")
    respondent_name = models.CharField(max_length=150)

    incident_date = models.DateField(default=timezone.localdate)
    incident_location = models.CharField(max_length=200)
    narrative_summary = models.TextField()

    stage = models.CharField(max_length=25, choices=STAGE_CHOICES, default="MEDIATION_PB")
    blocks_clearance = models.BooleanField(default=True)
    presiding_officer = models.CharField(max_length=150, blank=True)

    reopen_requested_by = models.CharField(max_length=150, blank=True)
    reopen_request_letter = models.FileField(upload_to="blotter_reopen_letters/", blank=True, null=True)
    reopen_reason = models.TextField(blank=True)
    internal_evidence_file = models.FileField(upload_to="blotter_internal_evidence/%Y/%m/", blank=True, null=True)
    internal_evidence_note = models.CharField(max_length=255, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def clean(self):
        if self.stage == "REOPENED_REVIEW" and not self.reopen_request_letter and not self.reopen_requested_by.strip():
            raise ValidationError(
                {"reopen_request_letter": "A formal Request Letter and Requesting Party Name are required to reopen a closed case."}
            )

    def save(self, *args, **kwargs):
        if self.category in ("VAWC_RA9262", "CHILD_PROTECTION"):
            self.is_vawc_confidential = True
        self.blocks_clearance = self.stage not in ("ASSESSING", "INFORMAL_TALK", "RESOLVED_INFORMAL", "DISMISSED_INFORMAL", "SETTLED_AMICABLE", "CLOSED_ARCHIVED")
        super().save(*args, **kwargs)

    @property
    def extra_parties_text(self):
        import re
        ns = self.narrative_summary or ""
        m = re.search(r"\[Additional Involved Parties:\s*([^\]]+)\]", ns)
        if m:
            return m.group(1).strip()
        ap = (getattr(self, "additional_parties", "") or "").strip()
        if ap:
            return ", ".join([x.strip() for x in ap.splitlines() if x.strip()])
        return ""

    @staticmethod
    def _clean_stmt_text(txt):
        import re
        s = txt or ""
        for k, v in (("\\u000D\\u000A", "\n"), ("\\u000d\\u000a", "\n"), ("\\u000A", "\n"), ("\\u000a", "\n"), ("\\u000D", "\n"), ("\\u000d", "\n"), ("\\u0009", " "), ("\\r\\n", "\n"), ("\\n", "\n"), ("\\t", " ")):
            s = s.replace(k, v)
        s = s.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
        s = re.sub(r"\[Barangay Intake Interview[^\]]*\]:?\s*[\s\S]*?(?=\n\n\[|$)", "", s)
        s = re.sub(r"\[Additional Involved Parties:\s*[^\]]+\]\s*", "", s)
        s = re.sub(r"\[ICN Assigned:\s*[^\]]+\]\s*", "", s)
        s = re.sub(r"\[Tagged 201 Respondents:\s*[^\]]+\]\s*", "", s)
        s = re.sub(r"\[Respondent Acknowledged Receipt[^\]]*\]\s*", "", s)
        s = re.sub(r" +", " ", s)
        s = re.sub(r"\n{3,}", "\n\n", s)
        return s.strip()

    @property
    def clean_narrative(self):
        import re
        ns = self.narrative_summary or ""
        ns = re.sub(r"\n*\[(?:Initial Complaint|Interview Answer(?: #\d+)?) Revision #[^\]]+\]:\n[\s\S]*?(?=\n\n\[|$)", "", ns)
        return self._clean_stmt_text(ns)

    @property
    def initial_statement_text(self):
        import re
        cn = self.clean_narrative or ""
        base = re.split(r"\n*\[Complainant Interview (?:Answer|Statement)[^\]]*\]:", cn, maxsplit=1)[0]
        return self._clean_stmt_text(base)

    @property
    def has_interview_activity(self):
        import re
        rr = self.reopen_reason or ""
        ns = self.narrative_summary or ""
        return ("[Interview Requested]" in rr) or ("[Interview Statement Submitted" in rr) or bool(re.search(r"\[Complainant Interview (?:Answer|Statement)", ns))

    @property
    def has_interview_answer(self):
        import re
        return bool(re.search(r"\[Complainant Interview (?:Answer|Statement)[^\]]*\]:", self.clean_narrative or ""))

    @property
    def latest_interview_answer_text(self):
        import re
        cn = self.clean_narrative or ""
        ims = list(re.finditer(r"\[Complainant Interview (?:Answer|Statement)[^\]]*\]:\s*([\s\S]*?)(?=\n\n\[|$)", cn))
        return self._clean_stmt_text(ims[-1].group(1)) if ims else ""

    @property
    def latest_editable_statement(self):
        return self.latest_interview_answer_text if self.has_interview_answer else self.initial_statement_text

    @property
    def walkin_interview_meta(self):
        import re
        pat = r"\[Walk-In Interview Logged \| Ref#:\s*([^|\]]+)\s*\|\s*Officer:\s*([^|\]]+)\s*\|\s*Date:\s*([^\]]+)\]:\s*([\s\S]*?)(?=\n\n\[|$)"
        m = re.search(pat, self.narrative_summary or "")
        if not m:
            return None
        ref = m.group(1).strip()
        return {
            "ref": ref,
            "officer": m.group(2).strip(),
            "dt": m.group(3).strip(),
            "notes": m.group(4).strip(),
            "has_scan": self.internal_annexes.filter(title__icontains=ref).exists(),
        }

    @property
    def formal_section_iii_text(self):
        init_txt = self.initial_statement_text
        iv_txt = self.latest_interview_answer_text
        wim = self.walkin_interview_meta
        parts = [init_txt]
        if iv_txt:
            parts.append(
                "--------------------------------------------------------------------------------\n"
                "SUPPLEMENTAL COMPLAINANT INTERVIEW STATEMENT (LATEST VERIFIED RESPONSE)\n"
                "--------------------------------------------------------------------------------\n"
                + iv_txt
            )
        if wim:
            st = (
                "VERIFIED & MERGED (Signed Sheet Attached under " + wim["ref"] + ")"
                if wim["has_scan"]
                else "LOGGED AT BARANGAY HALL ? PENDING SCANNED SHEET UPLOAD"
            )
            parts.append(
                "--------------------------------------------------------------------------------\n"
                "IN-PERSON BARANGAY WALK-IN INTERVIEW RECORD (REF# " + wim["ref"] + ")\n"
                "--------------------------------------------------------------------------------\n"
                "Reference No.   : " + wim["ref"] + "\n"
                "Conducted By    : " + wim["officer"] + "\n"
                "Date & Time     : " + wim["dt"] + "\n"
                "Document Status : " + st + "\n"
                "Interview Notes : " + wim["notes"]
            )
        return "\n\n".join(parts)

    @property
    def has_statement_revisions(self):
        return len(self.statement_revisions_list) >= 2

    @property
    def original_statement_text(self):
        import re
        m = re.search(r"\[Initial Complaint Revision #1[^\]]*\]:\n([\s\S]*?)(?=\n\n\[|$)", self.narrative_summary or "")
        return self._clean_stmt_text(m.group(1)) if m else self.initial_statement_text

    @property
    def statement_revisions_list(self):
        import re
        ns, cn, revs = self.narrative_summary or "", self.clean_narrative or "", []
        ia = list(re.finditer(r"\[(Initial Complaint Revision #[^\]]+)\]:\n([\s\S]*?)(?=\n\n\[|$)", ns))
        base_cur = self.initial_statement_text
        if ia:
            for i, m in enumerate(ia):
                lbl = "Initial Statement ? Original Filing (v1)" if i == 0 else m.group(1).replace("?", "-").strip()
                revs.append({"label": lbl, "text": self._clean_stmt_text(m.group(2))})
            revs.append({"label": f"Initial Statement ? Current Version (v{len(ia)+1})", "text": base_cur})
        ic = list(re.finditer(r"\[Complainant Interview (?:Answer|Statement)[^\]]*\]:\s*([\s\S]*?)(?=\n\n\[|$)", cn))
        for r, cm in enumerate(ic, start=1):
            ra = list(re.finditer(rf"\[(Interview Answer #{r} Revision #[^\]]+)\]:\n([\s\S]*?)(?=\n\n\[|$)", ns))
            cur_ans = self._clean_stmt_text(cm.group(1))
            if ra:
                for i, m in enumerate(ra):
                    lbl = f"Interview Round #{r} ? Original Answer (v1)" if i == 0 else m.group(1).replace("?", "-").strip()
                    revs.append({"label": lbl, "text": self._clean_stmt_text(m.group(2))})
                revs.append({"label": f"Interview Round #{r} ? Current Answer (v{len(ra)+1})", "text": cur_ans})
        if not revs and ic:
            if base_cur:
                revs.append({"label": "Initial Statement ? Original Filing", "text": base_cur})
            for r, cm in enumerate(ic, start=1):
                txt_r = self._clean_stmt_text(cm.group(1))
                if txt_r and (not revs or revs[-1]["text"] != txt_r):
                    revs.append({"label": f"Supplemental Interview Response (Round #{r})", "text": txt_r})
        return revs
    @property
    def formal_blotter_document(self):
        import hashlib, re
        from django.utils import timezone
        from citizens.models import CitizenProfile
        _brgy = self.barangay
        _cm = getattr(_brgy, "city_municipality", None)
        _prov_obj = getattr(_brgy, "province", None) or getattr(_cm, "province", None)
        brgy_title = re.sub(r"^barangay\s+", "", getattr(_brgy, "name", "Barangay") if _brgy else "Barangay", flags=re.I).strip()
        b_name = brgy_title.upper()
        city_raw = re.sub(r"(^city\s+of\s+|\s+city$)", "", getattr(_cm, "name", str(_cm)) if _cm else "City", flags=re.I).strip()
        city = city_raw.upper()
        prov_raw = getattr(_prov_obj, "name", str(_prov_obj)) if _prov_obj else "Province"
        prov = prov_raw.upper()
        filed_dt = timezone.localtime(self.created_at) if getattr(self, "timestamp", None) else timezone.localtime()
        filed_str = filed_dt.strftime("%B %d, %Y at %I:%M %p (PST)")
        ts_exact = filed_dt.strftime("%Y-%m-%d %H:%M:%S Asia/Manila")
        _demo_map = {}
        for _dl in (self.narrative_summary or "").splitlines():
            if "[" in _dl and "]" in _dl and _dl.strip().startswith("-"):
                _lb, _br = _dl.strip()[1:].rsplit("[", 1)
                _kn = _lb.split(":", 1)[-1].split("[")[0].strip().upper()
                _pts = [x.strip() for x in _br.rstrip("]").split("|") if x.strip()]
                _demo_map[_kn] = (_pts[-1] if _pts else "", " | ".join(_pts[:-1]) if len(_pts) > 1 else "")
        def _lookup_addr(nm, cit):
            if cit:
                return f"{cit.purok}, Barangay {brgy_title}, {city_raw}" if getattr(cit, "purok", "") else f"Barangay {brgy_title}, {city_raw}", ""
            _b = nm.split("[")[0].strip().upper()
            return _demo_map[next((k for k in _demo_map if _b == k or _b in k), "")] if any(_b == k or _b in k for k in _demo_map) else ("Walk-In / Non-Resident (Address Recorded in Salaysay)", "")
        c = self.complainant_citizen
        c_qr = c.citizen_qr_id if c else "WALK-IN / UNLINKED"
        channel = "BIOAS Citizen Portal (Multi-Party Group Blotter)" if (c and self.extra_parties_list) else ("BIOAS Citizen Portal" if c else "Barangay Front-Desk Walk-In")
        _c0_clean = re.sub(r"\s*\(\+\s*CO-(?:COMPLAINANTS|RESPONDENTS):[^)]*\)", "", self.complainant_name or "", flags=re.I).strip()
        _c0_a, _c0_m = _lookup_addr(_c0_clean, c)
        comp_entries = [(_c0_clean, "Primary Complainant", c, _c0_a, _c0_m)]
        _cc_suff = re.search(r"\(\+\s*CO-COMPLAINANTS:\s*([^)]+)\)", self.complainant_name or "", flags=re.I)
        if _cc_suff:
            for _cn in [x.strip() for x in _cc_suff.group(1).split(",") if x.strip()]:
                if not any(_cn.upper() == x[0].split("[")[0].strip().upper() for x in comp_entries):
                    _ca, _cm = _lookup_addr(_cn, None)
                    comp_entries.append((f"{_cn} [NON-RESIDENT / TRANSIENT]", "Co-Complainant", None, _ca, _cm))
        _r0_clean = re.sub(r"\s*\(\+\s*CO-(?:COMPLAINANTS|RESPONDENTS):[^)]*\)", "", self.respondent_name or "", flags=re.I).strip()
        _r0_a, _r0_m = _lookup_addr(_r0_clean, self.respondent_citizen)
        resp_entries = [(_r0_clean, "Primary Respondent", self.respondent_citizen, _r0_a, _r0_m)]
        _cr_suff = re.search(r"\(\+\s*CO-RESPONDENTS:\s*([^)]+)\)", self.respondent_name or "", flags=re.I)
        if _cr_suff:
            for _rn in [x.strip() for x in _cr_suff.group(1).split(",") if x.strip()]:
                if not any(_rn.upper() == x[0].split("[")[0].strip().upper() for x in resp_entries):
                    _ra, _rm = _lookup_addr(_rn, None)
                    resp_entries.append((f"{_rn} [NON-RESIDENT / TRANSIENT]", "Co-Respondent", None, _ra, _rm))
        for ep in self.extra_parties_list:
            is_cc = "CO_COMPLAINANT" in ep.upper()
            clean_ep = re.sub(r"^(CO_RESPONDENT|CO_COMPLAINANT)\s*:\s*", "", ep, flags=re.I)
            qr_m = re.search(r"\(QR:\s*([^)]+)\)", clean_ep, flags=re.I)
            nm = re.sub(r"\(QR:[^)]*\)", "", clean_ep, flags=re.I).strip()
            hit = None
            if self.barangay_id:
                if qr_m:
                    hit = CitizenProfile.objects.filter(barangay_id=self.barangay_id, citizen_qr_id=qr_m.group(1).strip().upper()).first()
                if not hit and nm:
                    parts = nm.split("[")[0].strip().split()
                    if len(parts) >= 2:
                        hit = CitizenProfile.objects.filter(barangay_id=self.barangay_id, first_name__iexact=parts[0], last_name__iexact=parts[-1]).first()
            _ea, _em = _lookup_addr(nm, hit)
            _base = nm.split("[")[0].strip().upper()
            if is_cc:
                if not any(_base == x[0].split("[")[0].strip().upper() for x in comp_entries):
                    comp_entries.append((nm, "Co-Complainant", hit, _ea, _em))
            else:
                if not any(_base == x[0].split("[")[0].strip().upper() for x in resp_entries):
                    resp_entries.append((nm, "Co-Respondent", hit, _ea, _em))
        _full_n = self.narrative_summary or ""
        _seen_qrs = {x[2].citizen_qr_id.upper() for x in resp_entries if x[2]}
        _extra_qrs = []
        if "[Tagged 201 Respondents:" in _full_n:
            _raw_t = _full_n.split("[Tagged 201 Respondents:", 1)[1].split("]", 1)[0]
            _extra_qrs.extend([x.strip().upper() for x in _raw_t.split(",") if x.strip()])
        for _part in _full_n.split("[Respondent Acknowledged Receipt")[1:]:
            if "(" in _part and ")" in _part:
                _extra_qrs.append(_part.split("(", 1)[1].split(")", 1)[0].strip().upper())
        for _eqr in dict.fromkeys(_extra_qrs):
            if _eqr not in _seen_qrs and self.barangay_id:
                _ecit = CitizenProfile.objects.filter(barangay_id=self.barangay_id, citizen_qr_id=_eqr).first()
                if _ecit:
                    _ear, _emr = _lookup_addr(_ecit.full_name, _ecit)
                    resp_entries.append((_ecit.full_name, "Co-Respondent", _ecit, _ear, _emr))
        comp_lines = []
        for idx, (c_nm, c_role, c_cit, c_addr, c_meta) in enumerate(comp_entries, start=1):
            _rsfx = f" ({c_role})" if idx > 1 else ""
            _cqr_txt = c_cit.citizen_qr_id if c_cit else "WALK-IN / UNLINKED"
            comp_lines.extend([f"   {idx}. {c_nm.upper()}{_rsfx}", f"      201 QR ID : {_cqr_txt}", f"      Address   : {c_addr}" + (f" ({c_meta})" if c_meta else ""), ""])
        hold_tag = "201 MATCHED — CLEARANCE HOLD" if self.blocks_clearance else "201 MATCHED — PENDING INTAKE"
        resp_lines = []
        for idx, (r_nm, r_role, r_cit, r_addr, r_meta) in enumerate(resp_entries, start=1):
            if not r_cit and self.barangay_id and r_nm:
                ps = r_nm.split("[")[0].strip().split()
                if len(ps) >= 2:
                    r_cit = CitizenProfile.objects.filter(barangay_id=self.barangay_id, first_name__iexact=ps[0], last_name__iexact=ps[-1]).first()
            qr_line = f"{r_cit.citizen_qr_id} [{hold_tag}]" if r_cit else "UNREGISTERED / MANUAL SUMMONS REQUIRED"
            addr_line = (f"{r_cit.purok or 'Barangay Resident'}, Barangay {brgy_title}" if r_cit else r_addr) + (f" ({r_meta})" if r_meta and not r_cit else "")
            resp_lines.extend([f"   {idx}. {r_nm.upper()} ({r_role})", f"      201 QR ID : {qr_line}", f"      Address   : {addr_line}", ""])
        total_str = f"{len(comp_entries)} Complainant" + ("s" if len(comp_entries) != 1 else "") + f" vs. {len(resp_entries)} Respondent" + ("s" if len(resp_entries) != 1 else "")
        sec1_hdr = "I. COMPLAINANT(S) (FIRST PARTY — AUTO-FILLED FROM 201 MASTER PROFILE)" if c else "I. COMPLAINANT(S) (FIRST PARTY — WALK-IN / UNLINKED INTAKE)"
        audit_hash = hashlib.sha256(f"{self.case_number}|{self.complainant_name}|{ts_exact}".encode()).hexdigest()[:12].upper()
        officer = self.presiding_officer or "Barangay Secretary / Lupon Secretary"
        out = [
            "================================================================================",
            "                       REPUBLIC OF THE PHILIPPINES",
            f"                     PROVINCE OF {prov}",
            f"                     CITY OF {city}",
            f"                     {b_name if b_name.startswith('BARANGAY ') else 'BARANGAY ' + b_name}",
            "               OFFICE OF THE LUPONG TAGAPAMAYAPA",
            "================================================================================",
            "OFFICIAL BARANGAY BLOTTER / KATARUNGANG PAMBARANGAY RECORD (KP FORM NO. 7)",
            "--------------------------------------------------------------------------------",
            f"DOCKET / INCIDENT NO. : {self.case_number}",
            f"CASE CLASSIFICATION   : {self.get_category_display()}",
            f"DATE & TIME FILED     : {filed_str}",
            f"INCIDENT LOCATION     : {self.incident_location}, Barangay {brgy_title}",
            f"FILING CHANNEL        : {channel}",
            f"TOTAL INVOLVED        : {total_str}",
            "--------------------------------------------------------------------------------",
            "",
            "I. COMPLAINANT (FIRST PARTY — AUTO-FILLED FROM 201 MASTER PROFILE)",
        ] + comp_lines + [
            "",
            "II. RESPONDENTS (SECOND PARTIES — NUMBERED ROSTER & INDIVIDUAL 201 LINKS)",
        ] + resp_lines + [
            "--------------------------------------------------------------------------------",
            "III. CHRONOLOGICAL STATEMENT OF FACTS & RELIEF SOUGHT (VERBATIM CITIZEN ENTRY)",
            "--------------------------------------------------------------------------------",
            self.formal_section_iii_text,
            "",
            "--------------------------------------------------------------------------------",
            "IV. INTERNAL BARANGAY ATTACHMENTS & MERGED ANNEXES",
            "--------------------------------------------------------------------------------",
        ] + (([f"   [ANNEX #{i}] {a.title} - {a.file.name.split('/')[-1]} (Merged by {a.uploaded_by})" for i, a in enumerate(self.internal_annexes.all(), start=1)] + [""]) if self.internal_annexes.exists() else ([f"   [MERGED ANNEX] {self.internal_evidence_note}", ""] if self.internal_evidence_note else ["   No internal Barangay annex merged.", ""])) + [
            "--------------------------------------------------------------------------------",
            "V. ELECTRONIC FILING ATTESTATION & AUTO-STAMPED RECORD FOOTER",
            "--------------------------------------------------------------------------------",
            "Filed & Digitally Attested By:",
            "",
            f"   {self.complainant_name.upper()}",
            "   Complainant Printed Name (Auto-Stamped From 201 Masterlist)",
            f"   201 Ref ID : {c_qr}",
            f"   Timestamp  : {ts_exact}",
            f"   Audit Hash : SHA256-{audit_hash}",
            "",
            "Received & Logged For Barangay Assessment By:",
            "",
            "   __________________________________________________",
            f"   {officer}",
            f"   Barangay {brgy_title}, {city_raw}, {prov_raw}",
            "================================================================================",
        ]
        _all_sms = list(self.summons.select_related("recipient_citizen").order_by("attempt_number", "id"))
        if _all_sms:
            out.extend(["", "-"*88, "VI-A. KP FORM NO. 9 SUMMONS ISSUANCE TRAIL (ATTEMPTS 1 TO 3)", "-"*88])
            for _att_no in sorted({x.attempt_number for x in _all_sms}):
                _grp = [x for x in _all_sms if x.attempt_number == _att_no]
                _s_rep = _grp[0]
                _hd = _s_rep.hearing_date.strftime("%B %d, %Y") if _s_rep.hearing_date else "TBD"
                _ht = _s_rep.hearing_time.strftime("%I:%M %p") if _s_rep.hearing_time else "TBD"
                _rlbl = _s_rep.round_label or ("1st Summon" if _att_no == 1 else f"Reschedule #{_att_no - 1} (Attempt {_att_no})")
                out.append(f"   [KP FORM NO. 9 - {_rlbl.upper()}] Schedule: {_hd} at {_ht} | Venue: {_s_rep.venue}")
                if _s_rep.reschedule_reason:
                    out.append(f"      Reschedule Basis : {_s_rep.reschedule_reason}")
                for _item in _grp:
                    _ack = timezone.localtime(_item.acknowledged_at).strftime("%b %d, %Y %I:%M") if _item.acknowledged_at else "Pending"
                    _note = f" | Note: {_item.citizen_note}" if _item.citizen_note else ""
                    out.append(f"      - {_item.recipient_citizen.full_name} ({_item.party_role}): {_item.get_status_display()} (Ack: {_ack}){_note}")
        _hlogs = list(self.hearing_logs.all().order_by("attempt_number", "id"))
        if _hlogs:
            out.extend([
                "",
                "\f================================================================================",
                "PAGE 2 — VI. OFFICIAL LUPON HEARING, NON-AVAILABILITY & RESCHEDULE NOTATIONS",
                "================================================================================",
            ])
            for _hl in _hlogs:
                _hdt = timezone.localtime(_hl.created_at).strftime("%B %d, %Y at %I:%M %p") if getattr(_hl, "created_at", None) else "Recorded"
                _out_lbl = _hl.get_outcome_display() if hasattr(_hl, "get_outcome_display") else _hl.outcome
                out.extend([
                    f"   [NOTATION — ATTEMPT #{_hl.attempt_number}] Outcome: {_out_lbl}",
                    f"   Logged By  : {_hl.logged_by or officer} on {_hdt}",
                    f"   Summary    : {_hl.roll_call_summary or 'N/A'}",
                    f"   Official Note / Reason: {_hl.remarks or 'N/A'}",
                    "--------------------------------------------------------------------------------",
                ])
        return "\n".join(out)

    @property
    def extra_parties_list(self):
        txt = self.extra_parties_text
        return [p.strip() for p in txt.split(",") if p.strip()] if txt else []

    @property
    def masked_title(self):
        if self.is_vawc_confidential:
            return f"{self.case_number} [SEALED VAWC / BCPC RECORD — RA 9262 CONFIDENTIAL]"
        cnt = len(self.extra_parties_list)
        ex = f" (+{cnt} Co-Part" + ("y" if cnt == 1 else "ies") + ")" if cnt else ""
        return f"{self.case_number} — {self.complainant_name} vs. {self.respondent_name}{ex}"

    @property
    def has_last_chance_grant(self):
        return "[LAST_CHANCE_ICN:" in (self.reopen_reason or "")

    @property
    def current_attempt_number(self):
        mx = self.summons.aggregate(models.Max("attempt_number")).get("attempt_number__max") or 1
        cap = 4 if self.has_last_chance_grant else 3
        return min(max(int(mx), 1), cap)

    @property
    def active_summons(self):
        return self.summons.filter(attempt_number=self.current_attempt_number)

    @property
    def is_reschedule_unlocked(self):
        cur = self.current_attempt_number
        cap = 4 if self.has_last_chance_grant else 3
        if cur >= cap or not self.summons.exists():
            return False
        return self.hearing_logs.filter(attempt_number=cur, outcome="RESUMMON_NEXT").exists()

    @property
    def next_attempt_number(self):
        if not self.summons.exists():
            return 1
        cap = 4 if self.has_last_chance_grant else 3
        return min(self.current_attempt_number + 1, cap)

    def __str__(self):
        return self.masked_title


class LuponSummonNotice(models.Model):
    STATUS_CHOICES = [("ISSUED_UNREAD", "Issued (Pending Citizen Receipt)"), ("ACKNOWLEDGED", "Digitally Acknowledged by Citizen"), ("ATTENDED", "Appeared at Lupon Session"), ("NOT_ATTENDED_BUSY", "Not Attended - Busy / Unexcused"), ("NOT_ATTENDED_EXCUSED", "Not Attended - Valid Excuse"), ("REPRESENTATIVE_SENT", "Representative Sent (Barred by RA 7160 Sec. 415)"), ("NOT_ATTENDED", "Did Not Appear / Absent (No-Show)")]
    barangay = models.ForeignKey(BarangayTenant, on_delete=models.CASCADE, related_name="lupon_summons")
    blotter_case = models.ForeignKey(BlotterCase, on_delete=models.CASCADE, related_name="summons")
    recipient_citizen = models.ForeignKey(CitizenProfile, on_delete=models.CASCADE, related_name="received_summons")
    summon_code = models.CharField(max_length=36, unique=True)
    party_role = models.CharField(max_length=25, choices=[("COMPLAINANT", "Complainant"), ("RESPONDENT", "Respondent"), ("WITNESS", "Witness"), ("LUPON_MEMBER", "Lupon Member / Justice"), ("PRESIDING_OFFICIAL", "Punong Barangay / Presiding Official")], default="RESPONDENT")
    hearing_date = models.DateField()
    hearing_time = models.TimeField()
    attempt_number = models.PositiveSmallIntegerField(default=1)
    round_label = models.CharField(max_length=80, blank=True)
    reschedule_reason = models.CharField(max_length=255, blank=True)
    venue = models.CharField(max_length=150, default="Barangay Lupon Session Hall")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="ISSUED_UNREAD")
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    citizen_note = models.CharField(max_length=200, blank=True)
    issued_by = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def clean(self):
        from django.core.exceptions import ValidationError
        if self.blotter_case and self.blotter_case.is_vawc_confidential:
            raise ValidationError("RA 9262 Prohibition: Lupon mediation/Patawag summons cannot be issued on confidential VAWC or Child Protection cases.")

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

class LuponHearingAttemptLog(models.Model):
    OUTCOME_CHOICES = [
        ("RESUMMON_NEXT", "Archived and Re-Summoned for Next Attempt"),
        ("SETTLED_AMICABLE", "Amicably Settled (KP Form 16)"),
        ("CFA_ISSUED", "Certificate to File Action (CFA) Issued - Respondent No-Show / Unresolved"),
        ("DISMISSED_NO_SHOW", "Dismissed - Complainant Willful Failure to Appear (3rd Try)"),
    ]
    barangay = models.ForeignKey(BarangayTenant, on_delete=models.CASCADE, related_name="lupon_hearing_logs")
    blotter_case = models.ForeignKey(BlotterCase, on_delete=models.CASCADE, related_name="hearing_logs")
    attempt_number = models.PositiveSmallIntegerField(default=1)
    hearing_date = models.DateField(null=True, blank=True)
    hearing_time = models.TimeField(null=True, blank=True)
    venue = models.CharField(max_length=150, default="Barangay Lupon Session Hall")
    roll_call_summary = models.TextField()
    outcome = models.CharField(max_length=25, choices=OUTCOME_CHOICES, default="RESUMMON_NEXT")
    remarks = models.CharField(max_length=255, blank=True)
    logged_by = models.CharField(max_length=150, blank=True)
    logged_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ["attempt_number", "logged_at"]

class BlotterInternalAnnex(models.Model):
    blotter_case = models.ForeignKey(BlotterCase, on_delete=models.CASCADE, related_name="internal_annexes")
    title = models.CharField(max_length=160, default="Barangay Internal Document")
    file = models.FileField(upload_to="blotter_internal_evidence/%Y/%m/")
    file_data = models.BinaryField(blank=True, null=True)
    content_type = models.CharField(max_length=120, blank=True)
    uploaded_by = models.CharField(max_length=160, blank=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]

    @property
    def is_image(self):
        return (self.file.name or "").lower().endswith((".jpg", ".jpeg", ".png", ".webp"))

    @property
    def is_pdf(self):
        return (self.file.name or "").lower().endswith(".pdf")


def generate_yearly_icn(barangay=None):
    import secrets, re
    from django.utils import timezone
    from django.db import transaction
    now = timezone.localtime()
    yr = str(now.year)
    ymd = now.strftime("%Y%m%d")
    with transaction.atomic():
        qs = BlotterCase.objects.filter(case_number__startswith=yr)
        if barangay is not None:
            qs = qs.filter(barangay=barangay)
        max_seq = 0
        for cn in qs.values_list("case_number", flat=True):
            if len(cn) >= 13 and cn[:13].isdigit():
                max_seq = max(max_seq, int(cn[8:13]))
        for cn in BlotterCase.objects.filter(narrative_summary__contains=f"ICN {yr}").values_list("narrative_summary", flat=True):
            for m in re.findall(r"" + yr + r"\d{13}", cn or ""):
                max_seq = max(max_seq, int(m[8:13]))
        from governance.models import WalkInIncidentTicket
        wqs = WalkInIncidentTicket.objects.filter(icn_code__startswith=yr)
        if barangay is not None:
            wqs = wqs.filter(barangay=barangay)
        for ic in wqs.values_list("icn_code", flat=True):
            if len(ic) >= 13 and ic[:13].isdigit():
                max_seq = max(max_seq, int(ic[8:13]))
        next_seq = max_seq + 1
        rnd = f"{secrets.randbelow(10000):04d}"
        return f"{ymd}{next_seq:05d}{rnd}"
    @property
    def attendance_lock_reason(self):
        if self.status == 'ATTENDED':
            return 'Attended and Locked'
        from datetime import datetime, timedelta
        from django.utils import timezone
        if self.hearing_date:
            ht = self.hearing_time or datetime.min.time()
            sched = timezone.make_aware(datetime.combine(self.hearing_date, ht), timezone.get_current_timezone())
            if timezone.now() > sched + timedelta(hours=24):
                return '24h Grace Window Expired'
        return ''

    @property
    def is_attendance_locked(self):
        return bool(self.attendance_lock_reason)


