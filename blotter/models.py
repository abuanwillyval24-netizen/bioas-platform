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
        ns = self.narrative_summary or ""
        if ns.startswith("[Additional Involved Parties: ") and "]" in ns:
            return ns[29:ns.index("]")].strip()
        return ""

    @property
    def clean_narrative(self):
        ns = self.narrative_summary or ""
        if ns.startswith("[Additional Involved Parties: ") and "]" in ns:
            return ns[ns.index("]")+1:].lstrip("\r\n ")
        return ns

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

    def __str__(self):
        return self.masked_title


class LuponSummonNotice(models.Model):
    STATUS_CHOICES = [("ISSUED_UNREAD", "Issued (Pending Citizen Receipt)"), ("ACKNOWLEDGED", "Digitally Acknowledged by Citizen"), ("ATTENDED", "Appeared at Lupon Session")]
    barangay = models.ForeignKey(BarangayTenant, on_delete=models.CASCADE, related_name="lupon_summons")
    blotter_case = models.ForeignKey(BlotterCase, on_delete=models.CASCADE, related_name="summons")
    recipient_citizen = models.ForeignKey(CitizenProfile, on_delete=models.CASCADE, related_name="received_summons")
    summon_code = models.CharField(max_length=36, unique=True)
    party_role = models.CharField(max_length=20, choices=[("COMPLAINANT", "Complainant"), ("RESPONDENT", "Respondent")], default="RESPONDENT")
    hearing_date = models.DateField()
    hearing_time = models.TimeField()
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
