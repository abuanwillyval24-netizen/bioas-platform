from datetime import timedelta
from django.db import models
from django.core.exceptions import ValidationError
from django.utils import timezone


class Province(models.Model):
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=120, unique=True)
    region = models.CharField(max_length=100, default="Region III (Central Luzon)")
    is_active = models.BooleanField(default=True)
    psgc_status = models.CharField(max_length=20, default="ACTIVE")
    governor_office_name = models.CharField(max_length=150, default="Office of the Provincial Governor")
    official_seal = models.ImageField(upload_to="seals/province/", blank=True, null=True)
    primary_color = models.CharField(max_length=7, default="#1E3A8A")
    secondary_color = models.CharField(max_length=7, default="#F59E0B")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"Province of {self.name}"


class CityMunicipality(models.Model):
    LGU_TYPES = [("CITY", "City"), ("MUNICIPALITY", "Municipality")]
    province = models.ForeignKey(Province, on_delete=models.PROTECT, related_name="cities")
    code = models.CharField(max_length=25, unique=True)
    name = models.CharField(max_length=120)
    lgu_type = models.CharField(max_length=20, choices=LGU_TYPES, default="CITY")
    is_active = models.BooleanField(default=True)
    psgc_status = models.CharField(max_length=20, default="ACTIVE")
    mayor_office_name = models.CharField(max_length=150, default="Office of the City Mayor")
    official_seal = models.ImageField(upload_to="seals/city/", blank=True, null=True)
    primary_color = models.CharField(max_length=7, default="#0F4C81")
    secondary_color = models.CharField(max_length=7, default="#D97706")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = "Cities and Municipalities"
        unique_together = ("province", "name")
        ordering = ["name"]

    def __str__(self):
        return f"{self.name}, {self.province.name}"


class BarangayTenant(models.Model):
    def get_active_signatory(self):
        cap = self.staff_members.filter(role="CAPTAIN", approval_status="ACTIVE").first() if hasattr(self, "staff_members") else None
        if cap:
            return f"Hon. {cap.full_name}"
        return getattr(self, "punong_barangay_name", "") or "Hon. Punong Barangay"

    is_active = models.BooleanField(default=True)
    psgc_status = models.CharField(max_length=20, default="ACTIVE")
    PROVISION_STATUS = [
        ("PENDING_APPROVAL", "Pending City/DILG Provisioning"),
        ("TRIAL_ACTIVE", "Active Trial Pilot"),
        ("FULL_ACTIVE", "Fully Operational"),
        ("SUSPENDED", "Suspended"),
    ]
    BARANGAY_CLASSIFICATIONS = [
        ("RURAL", "Rural Barangay"),
        ("URBAN", "Urban Barangay"),
    ]
    city_municipality = models.ForeignKey(CityMunicipality, on_delete=models.PROTECT, related_name="barangays")
    tenant_code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=120)
    barangay_classification = models.CharField(max_length=15, choices=BARANGAY_CLASSIFICATIONS, default="RURAL")
    classification_supporting_doc = models.FileField(upload_to="classification_docs/", blank=True, null=True)
    sync_api_key = models.CharField(max_length=64, blank=True, default="")
    sync_hmac_secret = models.CharField(max_length=128, blank=True, default="")

    def save(self, *args, **kwargs):
        import secrets
        if not self.sync_api_key:
            self.sync_api_key = secrets.token_hex(24)
        if not self.sync_hmac_secret:
            self.sync_hmac_secret = secrets.token_hex(32)
        super().save(*args, **kwargs)
    classification_updated_at = models.DateTimeField(blank=True, null=True)
    classification_updated_by = models.CharField(max_length=150, blank=True)
    zip_code = models.CharField(max_length=10, default="3100")
    hall_address = models.CharField(max_length=255, blank=True)
    official_email = models.EmailField(blank=True)
    contact_number = models.CharField(max_length=30, blank=True)
    status = models.CharField(max_length=25, choices=PROVISION_STATUS, default="PENDING_APPROVAL")
    provisioning_authority_ref = models.CharField(max_length=120, blank=True)
    provisioning_document = models.FileField(upload_to="provisioning_docs/", blank=True, null=True)
    provisioned_by_name = models.CharField(max_length=120, blank=True)
    provisioned_at = models.DateTimeField(blank=True, null=True)
    term_years = models.PositiveSmallIntegerField(default=3)
    fee_collection_enabled = models.BooleanField(default=False)
    default_primary_color = models.CharField(max_length=7, default="#1E3A8A")
    default_secondary_color = models.CharField(max_length=7, default="#F59E0B")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("city_municipality", "name")
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.city_municipality.name})"

    def get_active_theme(self):
        today = timezone.localdate()
        active_occasion = self.occasion_themes.filter(is_active=True, start_date__lte=today, end_date__gte=today).first()
        if active_occasion:
            return {
                "title": active_occasion.occasion_name,
                "banner_text": active_occasion.banner_message,
                "primary_color": active_occasion.primary_color,
                "secondary_color": active_occasion.secondary_color,
                "is_occasion": True,
            }
        return {
            "title": self.name,
            "banner_text": f"Official Digital Operations Portal — {self.name}",
            "primary_color": self.default_primary_color,
            "secondary_color": self.default_secondary_color,
            "is_occasion": False,
        }


class LetterheadVersion(models.Model):
    barangay = models.ForeignKey(BarangayTenant, on_delete=models.CASCADE, related_name="letterheads")
    version_label = models.CharField(max_length=50)
    barangay_logo = models.ImageField(upload_to="letterheads/logos/")
    city_logo = models.ImageField(upload_to="letterheads/city_logos/", blank=True, null=True)
    header_line_1 = models.CharField(max_length=150, default="Republic of the Philippines")
    header_line_2 = models.CharField(max_length=150, default="Province of Nueva Ecija")
    header_line_3 = models.CharField(max_length=150, default="City of Cabanatuan")
    effective_from = models.DateField(default=timezone.localdate)
    effective_until = models.DateField(blank=True, null=True)
    is_current = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-effective_from", "-created_at"]

    def __str__(self):
        return f"{self.barangay.name} — {self.version_label}"


class OccasionTheme(models.Model):
    barangay = models.ForeignKey(BarangayTenant, on_delete=models.CASCADE, related_name="occasion_themes")
    occasion_name = models.CharField(max_length=100)
    banner_message = models.CharField(max_length=200, blank=True)
    primary_color = models.CharField(max_length=7, default="#B91C1C")
    secondary_color = models.CharField(max_length=7, default="#FBBF24")
    start_date = models.DateField()
    end_date = models.DateField()
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["-start_date"]

    def clean(self):
        if self.end_date and self.start_date and self.end_date < self.start_date:
            raise ValidationError("End date cannot be earlier than start date.")

    def __str__(self):
        return f"{self.barangay.name}: {self.occasion_name} ({self.start_date} to {self.end_date})"


class AreaSubdivision(models.Model):
    AREA_TYPES = [("PUROK", "Purok"), ("SUBDIVISION", "Subdivision"), ("ZONE", "Zone"), ("SITIO", "Sitio"), ("DISTRICT", "District")]
    barangay = models.ForeignKey(BarangayTenant, on_delete=models.CASCADE, related_name="subdivisions")
    area_type = models.CharField(max_length=20, choices=AREA_TYPES, default="PUROK")
    name = models.CharField(max_length=100)
    description = models.CharField(max_length=200, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        unique_together = ("barangay", "area_type", "name")
        ordering = ["area_type", "name"]

    def __str__(self):
        return f"{self.get_area_type_display()} — {self.name} ({self.barangay.name})"


class PhysicalStructure(models.Model):
    OCCUPANCY_TYPES = [
        ("OWNER_OCCUPIED", "Owner-Occupied"),
        ("RENTED_TENANT", "Rented / Tenant-Occupied"),
        ("CARETAKER", "Caretaker / Rent-Free"),
        ("VACANT", "Vacant Structure"),
    ]
    barangay = models.ForeignKey(BarangayTenant, on_delete=models.CASCADE, related_name="structures")
    subdivision = models.ForeignKey(AreaSubdivision, on_delete=models.PROTECT, related_name="structures")
    house_code = models.CharField(max_length=40)
    parent_structure = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="extensions")
    street_name = models.CharField(max_length=120, blank=True)
    block_lot_or_number = models.CharField(max_length=80, blank=True)
    landmark = models.CharField(max_length=150, blank=True)
    occupancy_type = models.CharField(max_length=25, choices=OCCUPANCY_TYPES, default="OWNER_OCCUPIED")
    property_owner_name = models.CharField(max_length=150, blank=True)
    owner_contact = models.CharField(max_length=50, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("barangay", "house_code")
        ordering = ["house_code"]

    def clean(self):
        if self.subdivision and self.subdivision.area_type == "SUBDIVISION" and not self.street_name.strip():
            raise ValidationError({"street_name": "Street Name is required when the citizen resides inside a Subdivision."})

    def __str__(self):
        street = f", {self.street_name}" if self.street_name else ""
        return f"{self.house_code} ({self.subdivision.name}{street})"


class OfficialSeat(models.Model):
    SEAT_CATEGORIES = [
        ("PUNONG_BARANGAY", "Punong Barangay"),
        ("KAGAWAD", "Sangguniang Barangay Member (Kagawad)"),
        ("SECRETARY", "Barangay Secretary"),
        ("TREASURER", "Barangay Treasurer"),
        ("SK_CHAIRPERSON", "SK Chairperson"),
        ("LUPON", "Lupong Tagapamayapa Member"),
        ("TANOD_CHIEF", "Chief Barangay Tanod"),
        ("BHW_FOCAL", "BHW / Health Focal"),
    ]
    barangay = models.ForeignKey(BarangayTenant, on_delete=models.CASCADE, related_name="seats")
    seat_code = models.CharField(max_length=30)
    category = models.CharField(max_length=25, choices=SEAT_CATEGORIES)
    seat_title = models.CharField(max_length=120)
    committee_assignment = models.CharField(max_length=150, blank=True)
    can_approve_clearances = models.BooleanField(default=False)
    can_collect_fees = models.BooleanField(default=False)
    can_manage_blotter = models.BooleanField(default=False)
    sort_order = models.PositiveSmallIntegerField(default=10)

    class Meta:
        unique_together = ("barangay", "seat_code")
        ordering = ["sort_order", "seat_title"]

    def __str__(self):
        return f"{self.seat_title} ({self.barangay.name})"
class TermAssignment(models.Model):
    ASSIGNMENT_STATUS = [
        ("SCHEDULED_INCOMING", "Scheduled Incoming (3-Textbox Transition)"),
        ("ACTIVE", "Active Incumbent"),
        ("COMPLETED_TERM", "Completed Term (Historical Archive)"),
        ("RESIGNED_OR_REMOVED", "Resigned / Vacated Early"),
    ]
    seat = models.ForeignKey(OfficialSeat, on_delete=models.PROTECT, related_name="assignments")
    official_full_name = models.CharField(max_length=150)
    contact_number = models.CharField(max_length=40, blank=True, default="")
    contact_email_or_mobile = models.CharField(max_length=120, blank=True)
    term_label = models.CharField(max_length=60, default="2026–2029 Term")
    term_start = models.DateField(default=timezone.localdate)
    term_end = models.DateField()
    status = models.CharField(max_length=25, choices=ASSIGNMENT_STATUS, default="ACTIVE")
    oath_or_appointment_ref = models.CharField(max_length=120, blank=True)
    facilitated_by = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-term_start", "seat__sort_order"]

    def clean(self):
        if self.term_end and self.term_start and self.term_end < self.term_start:
            raise ValidationError("Term end date cannot be earlier than term start date.")

    def __str__(self):
        return f"{self.official_full_name} — {self.seat.seat_title} ({self.term_label})"


class ActingDesignation(models.Model):
    seat = models.ForeignKey(OfficialSeat, on_delete=models.CASCADE, related_name="acting_designations")
    principal_assignment = models.ForeignKey(TermAssignment, on_delete=models.SET_NULL, null=True, blank=True, related_name="acting_periods")
    acting_official_name = models.CharField(max_length=150)
    designation_order_ref = models.CharField(max_length=120)
    reason = models.CharField(max_length=200, blank=True)
    valid_from = models.DateField()
    valid_until = models.DateField()
    allow_clearance_signing = models.BooleanField(default=True)
    allow_blotter_mediation = models.BooleanField(default=False)
    allow_disbursement_approval = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-valid_from"]

    def clean(self):
        if self.valid_until and self.valid_from and self.valid_until < self.valid_from:
            raise ValidationError("Acting valid_until date cannot be earlier than valid_from date.")

    def __str__(self):
        return f"Acting {self.seat.seat_title}: {self.acting_official_name} ({self.valid_from} to {self.valid_until})"
class OfficialTurnoverRecord(models.Model):
    STATUS_CHOICES = [
        ("DRAFT_INVENTORY", "Preparing BGTT Inventory"),
        ("PENDING_INCOMING_SIGN", "Pending Incoming Official Verification"),
        ("COMPLETED_SIGNED", "Formally Turned Over & Signed"),
    ]
    barangay = models.ForeignKey(BarangayTenant, on_delete=models.CASCADE, related_name="turnovers")
    transition_cycle = models.CharField(max_length=80)
    outgoing_punong_barangay = models.CharField(max_length=150)
    incoming_punong_barangay = models.CharField(max_length=150)
    outgoing_treasurer = models.CharField(max_length=150, blank=True)
    incoming_treasurer = models.CharField(max_length=150, blank=True)
    outgoing_secretary = models.CharField(max_length=150, blank=True)
    incoming_secretary = models.CharField(max_length=150, blank=True)
    turnover_date = models.DateField(default=timezone.localdate)
    status = models.CharField(max_length=25, choices=STATUS_CHOICES, default="DRAFT_INVENTORY")
    handover_notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-turnover_date"]

    def __str__(self):
        return f"{self.transition_cycle}: {self.outgoing_punong_barangay} → {self.incoming_punong_barangay}"
from django.conf import settings


class BarangayStaffProfile(models.Model):
    ROLE_CHOICES = [
        ("CAPTAIN", "Punong Barangay (Captain)"),
        ("COUNCILOR", "Sangguniang Barangay Member (Councilor)"),
        ("SK_CHAIRMAN", "SK Chairperson (Youth Chairman)"),
        ("SK_COUNCILOR", "SK Kagawad (SK Youth Councilor)"),
        ("SECRETARY", "Barangay Secretary"),
        ("ASST_SECRETARY", "Assistant Barangay Secretary"),
        ("TREASURER", "Barangay Treasurer"),
        ("ASST_TREASURER", "Assistant Barangay Treasurer"),
        ("HEPE", "Chief Tanod (Hepe)"),
        ("WAREHOUSE_KEEPER", "Warehouse Keeper"),
        ("CUSTODIAN", "Property Custodian"),
        ("SOCIAL_WORKER", "Barangay Social Worker (DSWD / MSWD)"),
        ("BARANGAY_CLERK", "Barangay Clerk (Under Secretary)"),
        ("TREASURY_CLERK", "Treasury Clerk (Under Treasurer)"),
        ("LUPON", "Lupong Tagapamayapa Member"),
        ("BARANGAY_TANOD", "Barangay Tanod (Under Hepe)"),
        ("BHW", "Barangay Health Worker (BHW)"),
        ("BNS", "Barangay Nutrition Scholar (BNS)"),
        ("DAYCARE_WORKER", "Day Care / Child Development Worker"),
        ("BARC", "BARC Chairman (Agrarian Reform)"),
        ("VAW_OFFICER", "VAW Officer (RA 9262 Desk)"),
        ("BADAC_FOCAL", "BADAC Focal (Anti-Drug Council)"),
        ("BCPC_FOCAL", "BCPC Focal (Child Protection Council)"),
        ("MAYOR_LGU", "City / Municipal Mayor & LGU Oversight"),
        ("GOVERNOR_PROVINCE", "Provincial Governor & Provincial Oversight"),
        ("DILG_OFFICER", "DILG Supervisory Officer (Tier 4)"),
    ]
    JURISDICTION_CHOICES = [("BARANGAY", "Tier 1: Barangay Level"), ("LGU_CITY", "Tier 2: City / Municipal LGU"), ("PROVINCE", "Tier 3: Provincial Government"), ("DILG", "Tier 4: DILG Supervisory Tier")]
    DILG_SCOPE_CHOICES = [("NONE", "Not Applicable"), ("CITY_MUNI", "DILG City / Municipal Field Office (CLGOO/MLGOO)"), ("PROVINCE", "DILG Provincial Office"), ("REGION", "DILG Regional Office"), ("NATIONAL", "DILG National Central Office")]
    STATUS_CHOICES = [
        ("PENDING_CAPTAIN", "Pending Captain Approval"),
        ("ACTIVE", "Approved & Active"),
        ("SUSPENDED", "Suspended"),
    ]
    ALL_MODULE_CHOICES = [
        ("OVERVIEW", "Command Overview"),
        ("CITIZENS", "02. Citizens & Reports"),
        ("LEDGER_201", "02B. Master 201 Excel Ledger"),
        ("DOCS_REPO", "02C. Supporting Docs Repository"),
        ("CERTIFICATES", "03. Certificates & Clearances"),
        ("BLOTTER", "04. KP Blotter & Mediation Vault"),
        ("TREASURY", "05. Treasury & Collections"),
        ("HEALTH", "06. Health Station"),
        ("WELFARE", "07. Welfare & Associations"),
        ("FLEET", "08. Fleet & Equipment"),
        ("DRRM", "09. BDRRMC & Evac"),
        ("SK", "10. SK & Youth (KK)"),
        ("LEGISLATION", "11. Ordinances & BDP"),
        ("AUDIT", "12. COA & DILG Audit"),
        ("ID_CARD_ISSUANCE", "05A. Official Barangay ID Card Issuance"),
        ("REGISTRY_SERVICE", "05B. Move-Out, Transfer & Account"),
        ("INBOUND_DOCS", "03B. Inbound CTC, Missing Docs & Business"),
        ("INBOUND_LUPON", "04B. Inbound Informal Conciliation & Case Review"),
        ("INBOUND_SAFETY", "02I. Confidential Safety, Personnel & Census"),
        ("INBOUND_PROJECTS", "08B. Inbound Infrastructure & Defect Reports"),
        ("INBOUND_WELFARE", "07B. Inbound Rep Claims & Disaster Reports"),
        ("INBOUND_FACILITY", "09B. Inbound Facility & Service Feedback"),
        ("TURNOVER", "13. Governance Turnover"),
        ("POLICY", "14. Policy & Glossary"),
        ("TEMPLATES", "15. Official Forms & Templates"),
        ("VAWC", "16. VAWC Confidential Desk (RA 9262)"),
        ("BADAC", "17. BADAC Anti-Drug Council"),
        ("BCPC", "18. BCPC Child Protection"),
        ("BARC", "19. BARC Agrarian Reform"),
        ("NUTRITION", "20. BNS Nutrition & Timbang"),
        ("DAYCARE", "21. Day Care / Child Dev"),
    ]
    ROLE_DEFAULT_MODULES = {
        "CAPTAIN": ["OVERVIEW", "CITIZENS", "LEDGER_201", "CERTIFICATES", "BLOTTER", "TREASURY", "HEALTH", "WELFARE", "FLEET", "DRRM", "SK", "LEGISLATION", "AUDIT", "TURNOVER", "POLICY", "TEMPLATES"],
        "COUNCILOR": ["OVERVIEW", "CITIZENS", "LEDGER_201", "WELFARE", "FLEET", "DRRM", "LEGISLATION", "TURNOVER", "POLICY", "TEMPLATES"],
        "SK_CHAIRMAN": ["OVERVIEW", "LEDGER_201", "SK", "LEGISLATION", "TURNOVER", "POLICY", "TEMPLATES"],
        "SK_COUNCILOR": ["OVERVIEW", "SK", "POLICY"],
        "SECRETARY": ["OVERVIEW", "CITIZENS", "LEDGER_201", "CERTIFICATES", "BLOTTER", "LEGISLATION", "AUDIT", "TURNOVER", "POLICY", "TEMPLATES"],
        "ASST_SECRETARY": ["OVERVIEW", "CITIZENS", "LEDGER_201", "CERTIFICATES", "POLICY"],
        "TREASURER": ["OVERVIEW", "CERTIFICATES", "TREASURY", "FLEET", "AUDIT", "TURNOVER", "POLICY", "TEMPLATES"],
        "ASST_TREASURER": ["OVERVIEW", "CERTIFICATES", "TREASURY", "POLICY"],
        "HEPE": ["OVERVIEW", "CITIZENS", "BLOTTER", "FLEET", "DRRM", "POLICY"],
        "WAREHOUSE_KEEPER": ["OVERVIEW", "FLEET", "DRRM", "TURNOVER", "POLICY", "TEMPLATES"],
        "CUSTODIAN": ["OVERVIEW", "FLEET", "AUDIT", "TURNOVER", "POLICY", "TEMPLATES"],
        "SOCIAL_WORKER": ["OVERVIEW", "CITIZENS", "LEDGER_201", "HEALTH", "WELFARE", "DRRM", "POLICY"],
    }

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="staff_profile")
    barangay = models.ForeignKey(BarangayTenant, on_delete=models.CASCADE, null=True, blank=True, related_name="staff_profiles")
    jurisdiction_level = models.CharField(max_length=20, choices=JURISDICTION_CHOICES, default="BARANGAY")
    dilg_scope = models.CharField(max_length=20, choices=DILG_SCOPE_CHOICES, default="NONE")
    assigned_city = models.ForeignKey(CityMunicipality, on_delete=models.SET_NULL, null=True, blank=True, related_name="supervisory_staff")
    assigned_province = models.ForeignKey(Province, on_delete=models.SET_NULL, null=True, blank=True, related_name="supervisory_staff")
    assigned_region = models.CharField(max_length=100, blank=True, default="")
    citizen = models.OneToOneField("citizens.CitizenProfile", on_delete=models.SET_NULL, null=True, blank=True, related_name="staff_account", help_text="Optional link to verified 201 Master Resident record")
    seat_code = models.CharField(max_length=40, blank=True, help_text="Persistent official seat ID (e.g., SEAT-CAPTAIN, SEAT-KAGAWAD-1, SEAT-SK-CHAIR)")
    official_code = models.CharField(max_length=40, unique=True, null=True, blank=True, help_text="Unique Official Code assigned upon appointment/election; deactivated upon term turnover")
    is_term_active = models.BooleanField(default=True, help_text="False once term ends and post-election turnover completes")
    full_name = models.CharField(max_length=150)
    contact_number = models.CharField(max_length=40, blank=True, default="")
    role = models.CharField(max_length=25, choices=ROLE_CHOICES)
    committee_or_unit = models.CharField(max_length=150, blank=True)
    term_start_date = models.DateField(null=True, blank=True)
    allowed_modules = models.JSONField(default=list, blank=True, help_text="Configurable list of module codes visible in this officer's sidebar")
    approval_status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="PENDING_CAPTAIN")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="created_staff_profiles")
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="approved_staff_profiles")
    created_at = models.DateTimeField(auto_now_add=True)

    def get_visible_modules(self):
        mods = list(self.allowed_modules) if self.allowed_modules else list(self.ROLE_DEFAULT_MODULES.get(self.role, ["OVERVIEW", "POLICY"]))
        if self.role == "LUPON" and "VAWC" in mods:
            mods.remove("VAWC")
        return mods

    avatar = models.ImageField(upload_to='staff_avatars/', blank=True, null=True)

    @property
    def avatar_url(self):
        if self.avatar:
            return self.avatar.url
        if getattr(self, 'citizen', None) and getattr(self.citizen, 'photo', None):
            return self.citizen.photo.url
        return ''

    def save(self, *args, **kwargs):
        role_j_map = {"MAYOR_LGU": "LGU_CITY", "GOVERNOR_PROVINCE": "PROVINCE", "DILG_OFFICER": "DILG"}
        if self.role in role_j_map and self.jurisdiction_level == "BARANGAY":
            self.jurisdiction_level = role_j_map[self.role]
        if not self.allowed_modules:
            self.allowed_modules = list(self.ROLE_DEFAULT_MODULES.get(self.role, ["OVERVIEW", "POLICY"]))
        super().save(*args, **kwargs)
        if not self.official_code:
            import secrets
            prefix = 'SUP' if self.jurisdiction_level in ('LGU_CITY', 'PROVINCE', 'DILG') else 'OFF'
            scope_tag = self.dilg_scope if (self.jurisdiction_level == 'DILG' and self.dilg_scope != 'NONE') else (getattr(self.barangay, 'tenant_code', None) or getattr(self.assigned_city, 'psgc_code', None) or getattr(self.assigned_province, 'psgc_code', None) or self.jurisdiction_level)
            role_tag = self.role[:6].upper()
            while True:
                cand = f'{prefix}-{scope_tag}-{role_tag}-{secrets.token_hex(3).upper()}'
                if not type(self).objects.filter(official_code=cand).exists():
                    self.official_code = cand
                    break
            type(self).objects.filter(pk=self.pk).update(official_code=self.official_code)

    def __str__(self):
        return f"{self.full_name} — {self.get_role_display()} ({self.get_approval_status_display()})"


class TrustedLoginDevice(models.Model):
    is_approved_workstation = models.BooleanField(default=False)
    account_key = models.CharField(max_length=80, db_index=True)
    device_token_hash = models.CharField(max_length=128, db_index=True)
    device_label = models.CharField(max_length=160, blank=True)
    ip_prefix = models.CharField(max_length=45, blank=True)
    verified_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("account_key", "device_token_hash")

    def __str__(self):
        return f"{self.account_key} ({self.ip_prefix})"


class WalkInRecoveryRequest(models.Model):
    STATUS_CHOICES = [
        ("PENDING_CAPTAIN", "Pending Punong Barangay Approval"),
        ("APPROVED", "Approved & Activated"),
        ("REJECTED", "Rejected"),
    ]
    barangay = models.ForeignKey(BarangayTenant, on_delete=models.CASCADE, related_name="walkin_recovery_requests")
    citizen = models.ForeignKey("citizens.CitizenProfile", on_delete=models.CASCADE, related_name="recovery_requests")
    requested_username = models.CharField(max_length=60)
    pending_password_hash = models.CharField(max_length=128)
    signed_request_letter_uri = models.TextField(blank=True)
    signed_request_letter_name = models.CharField(max_length=160, blank=True)
    submitted_by_name = models.CharField(max_length=150)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="PENDING_CAPTAIN")
    reviewed_by_name = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class OfficialFormTemplate(models.Model):
    CATEGORY_CHOICES = [
        ("COMPLETION_REPORT", "Completion Report"),
        ("ACCEPTANCE_REPORT", "Acceptance Report"),
        ("INSPECTION_REPORT", "Inspection Report"),
        ("ASSET_PROFILE", "Asset Profile"),
        ("WORK_ORDER", "Work Order"),
        ("WALKIN_RECOVERY_LETTER", "Walk-In Account Recovery Request Letter"),
        ("DATA_PRIVACY_POLICY", "Data Privacy Policy & Terms of Use"),
        ("CERTIFICATE_TEMPLATE", "Barangay Certificate / Clearance Template"),
        ("OTHER", "Other Official Form"),
    ]
    barangay = models.ForeignKey(BarangayTenant, on_delete=models.CASCADE, related_name="form_templates")
    category = models.CharField(max_length=35, choices=CATEGORY_CHOICES, default="COMPLETION_REPORT")
    title = models.CharField(max_length=160)
    form_code = models.CharField(max_length=40, blank=True)
    description = models.TextField(blank=True)
    body_template = models.TextField(blank=True)
    file_data_uri = models.TextField(blank=True)
    file_name = models.CharField(max_length=160, blank=True)
    has_pending_approval = models.BooleanField(default=False)
    pending_title = models.CharField(max_length=160, blank=True)
    pending_body_template = models.TextField(blank=True)
    pending_submitted_by = models.CharField(max_length=150, blank=True)
    updated_by = models.CharField(max_length=150, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["category", "title"]


class TermArchiveSnapshot(models.Model):
    barangay = models.ForeignKey(BarangayTenant, on_delete=models.CASCADE, related_name="term_archives")
    term_label = models.CharField(max_length=120)
    scoped_start_date = models.DateField()
    scoped_end_date = models.DateField()
    outgoing_captain_name = models.CharField(max_length=150)
    incoming_captain_name = models.CharField(max_length=150)
    oath_taking_doc_ref = models.CharField(max_length=150, help_text="COMELEC Proclamation / Oath-Taking Reference No.")
    oath_document = models.FileField(upload_to="turnover_oaths/", null=True, blank=True)
    archived_counts_json = models.JSONField(default=dict)
    roster_snapshot_json = models.JSONField(default=list)
    executed_by = models.CharField(max_length=150)
    executed_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.barangay.name} — {self.term_label} ({self.scoped_start_date} to {self.scoped_end_date})"
class BarangayPortalShowcase(models.Model):
    barangay = models.OneToOneField(BarangayTenant, on_delete=models.CASCADE, related_name="portal_showcase")
    hero_tagline = models.CharField(max_length=200, default="Transparent, Fast & Citizen-Centered Digital Barangay Governance")
    background_image_url = models.URLField(blank=True, help_text="Optional custom background photo URL for the Login & Portal header")
    featured_photo_url = models.URLField(blank=True, help_text="Optional Barangay Hall / Accomplishment photo URL")
    accomplishment_1 = models.CharField(max_length=200, default="100% Digital Citizen 201 & QR ID Synchronization")
    accomplishment_2 = models.CharField(max_length=200, default="Zero-Backlog Barangay & Business Clearance Issuance")
    accomplishment_3 = models.CharField(max_length=200, default="COA & DILG Full Disclosure Policy Compliant")
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Portal Showcase — {self.barangay.name}"


class BarangayBlastAdvisory(models.Model):
    CATEGORY_CHOICES = [
        ("MEMORANDUM", "Official Barangay Memorandum"),
        ("AYUDA_PAYOUT", "Social Assistance & Welfare Programs Schedule"),
        ("WEATHER_DRRM", "BDRRMC Weather & Safety Alert"),
        ("HEALTH_MISSION", "Health Center & Medical Mission"),
        ("GENERAL_ADVISORY", "General Community Advisory"),
    ]
    barangay = models.ForeignKey(BarangayTenant, on_delete=models.CASCADE, related_name="blast_advisories")
    category = models.CharField(max_length=25, choices=CATEGORY_CHOICES, default="GENERAL_ADVISORY")
    title = models.CharField(max_length=180)
    message = models.TextField()
    target_purok = models.CharField(max_length=60, default="ALL")
    is_urgent = models.BooleanField(default=False)
    posted_by_name = models.CharField(max_length=150, blank=True)
    posted_by_role = models.CharField(max_length=80, blank=True)
    photo_data_uri = models.TextField(blank=True)
    liked_citizen_ids = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def like_ids_list(self):
        return [x for x in (self.liked_citizen_ids or "").split(",") if x.strip()]

    @property
    def likes_count(self):
        return len(self.like_ids_list)

    class Meta:
        ordering = ["-is_urgent", "-created_at"]


class BarangayAdvisoryComment(models.Model):
    advisory = models.ForeignKey(BarangayBlastAdvisory, on_delete=models.CASCADE, related_name="comments")
    citizen = models.ForeignKey("citizens.CitizenProfile", on_delete=models.CASCADE)
    comment_text = models.TextField()
    official_reply = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]


class AnonymousCommunityReport(models.Model):
    REPORT_TYPES = [
        ("NOISE_DISTURBANCE", "Late-Night Videoke / Noise Disturbance"),
        ("PUBLIC_HAZARD", "Public Safety / Hazard / Streetlight"),
        ("ILLEGAL_ACTIVITY", "Suspected Illegal Activity / Tip"),
        ("OFFICIAL_COMPLAINT", "Confidential Heads-Up / Complaint Against Staff"),
    ]
    STATUS_CHOICES = [("RECEIVED", "Received by Watch Desk"), ("DISPATCHED", "Dispatched / Under Action"), ("RESOLVED", "Action Completed")]
    barangay = models.ForeignKey(BarangayTenant, on_delete=models.CASCADE, related_name="anonymous_reports")
    tracking_code = models.CharField(max_length=32, unique=True, db_index=True)
    report_type = models.CharField(max_length=25, choices=REPORT_TYPES)
    location_landmark = models.CharField(max_length=160)
    details = models.TextField()
    against_official_name = models.CharField(max_length=120, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="RECEIVED")
    official_response = models.CharField(max_length=240, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class ServiceEventQRFeedback(models.Model):
    RATINGS = [("GOOD", "Good"), ("FAIR", "Fair"), ("BAD", "Bad")]
    barangay = models.ForeignKey(BarangayTenant, on_delete=models.CASCADE, related_name="qr_feedbacks")
    event_or_service = models.CharField(max_length=140, default="Barangay Front-Desk / Community Event")
    rating = models.CharField(max_length=10, choices=RATINGS)
    comment = models.CharField(max_length=240, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class CommitteeModuleEntry(models.Model):
    MODULE_CHOICES = [
        ("BADAC", "17. BADAC Anti-Drug Abuse Council"),
        ("BCPC", "18. BCPC Child Protection (CICL / CAR)"),
        ("BARC", "19. BARC Agrarian Reform & Tenancy"),
        ("NUTRITION", "20. BNS Nutrition & Operation Timbang"),
        ("DAYCARE", "21. Day Care / Child Development Center"),
    ]
    barangay = models.ForeignKey(BarangayTenant, on_delete=models.CASCADE, related_name="committee_entries")
    module_code = models.CharField(max_length=20, choices=MODULE_CHOICES, db_index=True)
    reference_code = models.CharField(max_length=40, unique=True)
    subject_or_beneficiary = models.CharField(max_length=160)
    category_or_metric = models.CharField(max_length=120, blank=True)
    details = models.TextField()
    status = models.CharField(max_length=60, default="ACTIVE_MONITORED")
    recorded_by = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class WalkInIncidentTicket(models.Model):
    STATUS_CHOICES = [("OPEN", "Open (In Bucket)"), ("CLOSED_ARCHIVED", "Closed & Archived")]
    barangay = models.ForeignKey(BarangayTenant, on_delete=models.CASCADE, related_name="walkin_incidents")
    icn_code = models.CharField(max_length=36, unique=True, db_index=True)
    category = models.CharField(max_length=60, default="WALKIN_201_SIGNUP")
    description = models.TextField()
    created_by_name = models.CharField(max_length=120)
    created_by_role = models.CharField(max_length=60, blank=True)
    linked_citizen_qr = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="OPEN")
    resolution_note = models.CharField(max_length=240, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    @property
    def is_stale_for_captain(self):
        """Flags OPEN tickets with zero movement for >= 1 hour (60 minutes)."""
        if self.status != "OPEN" or not self.created_at:
            return False
        return (timezone.now() - self.created_at) >= timedelta(hours=1)

    class Meta:
        ordering = ["-created_at"]


class CitizenServiceTicket(models.Model):
    GROUP_CHOICES = [
        ('REGISTRY_ACCOUNT', '1. 201 Registry, Barangay ID & Account Security'),
        ('DOCS_CERTIFICATES', '2. Certificates, CTC & Business Services'),
        ('LUPON_ENGAGEMENT', '3. Lupon, Informal Conciliation & Case Engagement'),
        ('SAFETY_CONFIDENTIAL', '4. Confidential Safety, Personnel & Census Reports'),
        ('PROJECTS_INFRA', '5. Projects, Infrastructure & Defect Reports'),
        ('WELFARE_DISASTER', '6. Social Assistance, Representative Claim & Disaster'),
        ('FACILITY_FEEDBACK', '7. Facilities, Business & Service Feedback'),
    ]
    STATUS_CHOICES = [
        ('SUBMITTED', 'Submitted — Awaiting Office Review'),
        ('IN_PROGRESS', 'Under Verification / Action'),
        ('NEEDS_INFO', 'Returned — Lacking Requirements'),
        ('RESOLVED', 'Approved / Resolved / Issued'),
        ('CLOSED', 'Closed / Archived'),
    ]
    barangay = models.ForeignKey(BarangayTenant, on_delete=models.CASCADE, related_name='citizen_service_tickets')
    citizen = models.ForeignKey('citizens.CitizenProfile', on_delete=models.SET_NULL, null=True, blank=True, related_name='service_tickets')
    ticket_code = models.CharField(max_length=36, unique=True, db_index=True)
    service_group = models.CharField(max_length=32, choices=GROUP_CHOICES)
    ticket_type = models.CharField(max_length=64)
    subject = models.CharField(max_length=160)
    details = models.TextField()
    location_or_ref = models.CharField(max_length=160, blank=True)
    supporting_file = models.FileField(upload_to='citizen_service_tickets/%Y/%m/', null=True, blank=True)
    is_anonymous = models.BooleanField(default=False)
    allow_recognition = models.BooleanField(default=False)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='SUBMITTED')
    office_reply = models.TextField(blank=True)
    handled_by = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.ticket_code} — {self.subject}'


class HierarchicalAnnouncement(models.Model):
    SENDER_TIERS = [("DILG", "Tier 4: DILG"), ("PROVINCE", "Tier 3: Provincial Government"), ("LGU_CITY", "Tier 2: City / Municipal LGU"), ("BARANGAY", "Tier 1: Barangay")]
    TARGET_SCOPES = [("ALL", "All Jurisdictions in Scope"), ("SPECIFIC", "Specific Selected Area")]
    sender_tier = models.CharField(max_length=20, choices=SENDER_TIERS)
    dilg_origin_scope = models.CharField(max_length=20, blank=True, default="")
    target_scope = models.CharField(max_length=20, choices=TARGET_SCOPES, default="ALL")
    target_region = models.CharField(max_length=100, blank=True, default="")
    target_province = models.ForeignKey(Province, on_delete=models.CASCADE, null=True, blank=True, related_name="announcements")
    target_city = models.ForeignKey(CityMunicipality, on_delete=models.CASCADE, null=True, blank=True, related_name="announcements")
    target_barangay = models.ForeignKey(BarangayTenant, on_delete=models.CASCADE, null=True, blank=True, related_name="hierarchical_announcements")
    target_purok = models.CharField(max_length=60, default="ALL")
    title = models.CharField(max_length=200)
    body = models.TextField()
    cascade_to_citizens = models.BooleanField(default=False)
    posted_by_name = models.CharField(max_length=150)
    posted_by_role = models.CharField(max_length=120)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"[{self.sender_tier}] {self.title}"


class OfficialInviteToken(models.Model):
    token = models.CharField(max_length=64, unique=True)
    full_name = models.CharField(max_length=150)
    contact_number = models.CharField(max_length=40, blank=True, default="")
    email = models.EmailField()
    role = models.CharField(max_length=25, choices=BarangayStaffProfile.ROLE_CHOICES)
    jurisdiction_level = models.CharField(max_length=20, choices=BarangayStaffProfile.JURISDICTION_CHOICES, default="BARANGAY")
    dilg_scope = models.CharField(max_length=20, choices=BarangayStaffProfile.DILG_SCOPE_CHOICES, default="NONE")
    barangay = models.ForeignKey(BarangayTenant, on_delete=models.CASCADE, null=True, blank=True)
    assigned_city = models.ForeignKey(CityMunicipality, on_delete=models.SET_NULL, null=True, blank=True)
    assigned_province = models.ForeignKey(Province, on_delete=models.SET_NULL, null=True, blank=True)
    assigned_region = models.CharField(max_length=100, blank=True, default="")
    invited_by = models.CharField(max_length=150)
    is_used = models.BooleanField(default=False)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.full_name} ({self.role})"


class InterTierDataRequest(models.Model):
    STATUS_CHOICES = [
        ("PENDING_BRGY_REVIEW", "Pending Barangay Review & RA 10173 Assessment"),
        ("PROCESSING", "Accepted & Processing (DILG Monitored)"),
        ("FULFILLED", "Fulfilled & Verified Attachment Uploaded"),
        ("REJECTED", "Rejected With Legal / Privacy Explanation"),
    ]
    DELIVERY_CHOICES = [
        ("PORTAL_ATTACHMENT", "Upload Verified File to BIOAS Vault"),
        ("ENCRYPTED_EMAIL_NOTICE", "Encrypted File + Email Release Notice"),
        ("CERTIFIED_HARDCOPY", "Certified Hard Copy Transmittal"),
    ]
    request_code = models.CharField(max_length=32, unique=True, blank=True)
    requesting_tier = models.CharField(max_length=20, choices=BarangayStaffProfile.JURISDICTION_CHOICES)
    requesting_office = models.CharField(max_length=150)
    requested_by_name = models.CharField(max_length=150)
    target_barangay = models.ForeignKey(BarangayTenant, on_delete=models.CASCADE, related_name="inter_tier_requests")
    report_title = models.CharField(max_length=200)
    requested_fields_scope = models.TextField(help_text="RA 10173 Data Minimization: specify exact fields/list required")
    legal_basis_memo = models.CharField(max_length=200, help_text="DILG Memo Circular / Executive Order / Statutory Mandate")
    delivery_instruction = models.CharField(max_length=30, choices=DELIVERY_CHOICES, default="PORTAL_ATTACHMENT")
    status = models.CharField(max_length=25, choices=STATUS_CHOICES, default="PENDING_BRGY_REVIEW")
    brgy_decision_notes = models.TextField(blank=True, default="")
    reviewed_by = models.CharField(max_length=150, blank=True, default="")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    response_attachment = models.FileField(upload_to="inter_tier_vault/", null=True, blank=True)
    fulfilled_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if not self.request_code:
            self.request_code = f"DREQ-{timezone.now().year}-{self.id:04d}"
            type(self).objects.filter(pk=self.pk).update(request_code=self.request_code)

    def __str__(self):
        return f"{self.request_code} -> {self.target_barangay.name}"


class SupervisorySeatApplication(models.Model):
    TIER_CHOICES = [
        ("DILG_NATIONAL", "Tier 4: DILG National Central Office"),
        ("DILG_FIELD", "Tier 4: DILG Field (Region / Province / C-MLGOO)"),
        ("PROVINCE", "Tier 3: Provincial Governor / Province"),
        ("CITY", "Tier 2: City / Municipal Mayor / LGU"),
        ("BARANGAY", "Tier 1: Barangay / SK Elected Seat"),
    ]
    TENURE_CHOICES = [
        ("ELECTED_TERM", "Elected (Fixed Term)"),
        ("COTERMINOUS", "Coterminous / Political Appointee"),
        ("PERMANENT_CAREER", "Permanent Career Civil Service / CESO"),
    ]
    STATUS_CHOICES = [
        ("OTP_PENDING", "Awaiting blgs@dilg.gov.ph OTP Verification"),
        ("PENDING_REVIEW", "Pending DILG Verification"),
        ("APPROVED_INVITE_SENT", "Approved & Invite Dispatched (Seat Locked)"),
        ("RESENT_INVITE", "Invite Re-Issued (Seat Locked)"),
        ("ACTIVATED", "Activated (Incumbent Verified)"),
        ("REJECTED_IMPOSTOR", "Rejected / Flagged Claim"),
        ("REVOKED", "Revoked & Seat Reopened"),
    ]

    application_ref = models.CharField(max_length=40, unique=True, blank=True)
    target_tier = models.CharField(max_length=25, choices=TIER_CHOICES, default="CITY")
    psgc_code = models.CharField(max_length=30, db_index=True)
    jurisdiction_label = models.CharField(max_length=200)
    seat_role_code = models.CharField(max_length=50)
    seat_role_title = models.CharField(max_length=150)
    tenure_type = models.CharField(max_length=25, choices=TENURE_CHOICES, default="ELECTED_TERM")

    applicant_full_name = models.CharField(max_length=180)
    applicant_email = models.EmailField()
    applicant_mobile = models.CharField(max_length=40, blank=True, default="")
    proof_document_type = models.CharField(max_length=120, default="COMELEC Proclamation / DILG Special Order")
    proof_file = models.FileField(upload_to="supervisory_app_proofs/", null=True, blank=True)
    proof_pdf_blob = models.BinaryField(null=True, blank=True)

    otp_hash = models.CharField(max_length=128, blank=True, default="")
    otp_verified_at = models.DateTimeField(null=True, blank=True)

    client_ip = models.GenericIPAddressField(null=True, blank=True)
    device_fingerprint = models.CharField(max_length=255, blank=True, default="")
    geolocation_hint = models.CharField(max_length=180, blank=True, default="")

    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default="PENDING_REVIEQ")
    approvedBy = models.CharField(max_length=150, blank=True, default="")
    review_notes = models.TextField(blank=True, default="")
    invite_token = models.ForeignKey("OfficialInviteToken", on_delete=models.SET_NULL, null=True, blank=True)
    invite_resent_count = models.PositiveIntegerField(default=0)
    last_invite_sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if not self.application_ref:
            import secrets; alph="ABCDEFGHJKLMNPQRSTUVWXYZ23456789"; self.application_ref = f"APP-SUP-{timezone.now().year}-{''.join(secrets.choice(alph) for _ in range(8))}"
            type(self).objects.filter(pk=self.pk).update(application_ref=self.application_ref)

    def __str__(self):
        return f"{self.application_ref} - {self.seat_role_title} ({self.jurisdiction_label})"


class GeographicChangeRequest(models.Model):
    CHANGE_TYPES = [("ADD_REGION","Add New Region"),("ADD_PROVINCE","Create New Province"),("ADD_CITY_MUNI","Create City / Municipality"),("ADD_BARANGAY","Create New Barangay"),("SPLIT_MERGE_LGU","Split / Merge LGU or Province"),("TRANSFER_REGION","Transfer Regional Jurisdiction")]
    STATES = [("DRAFT","Draft"),("INTAKE_SCREENED","Intake Screened (PACS / Field)"),("BLGS_VALIDATED","BLGS Validated & Staged"),("USLG_ENDORSED","USLG Endorsed & Boundary Cleared"),("OSEC_APPROVED","OSEC Approved & Activated Live"),("REJECTED","Rejected")]
    request_ref = models.CharField(max_length=40, unique=True, blank=True)
    change_type = models.CharField(max_length=25, choices=CHANGE_TYPES)
    status = models.CharField(max_length=25, choices=STATES, default="DRAFT")
    proposed_psgc_code = models.CharField(max_length=25)
    proposed_name = models.CharField(max_length=150)
    target_region = models.CharField(max_length=120, blank=True)
    parent_province = models.ForeignKey(Province, on_delete=models.SET_NULL, null=True, blank=True)
    parent_city = models.ForeignKey(CityMunicipality, on_delete=models.SET_NULL, null=True, blank=True)
    legal_basis = models.CharField(max_length=255)
    plebiscite_certificate = models.FileField(upload_to="dilg/plebiscite_certs/", blank=True, null=True)
    boundary_description = models.TextField()
    lgc_audit_notes = models.TextField(blank=True)
    uslg_endorsement_notes = models.TextField(blank=True)
    osec_signature_meta = models.CharField(max_length=255, blank=True)
    staged_object_ref = models.CharField(max_length=80, blank=True)
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ["-created_at"]
    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if not self.request_ref:
            self.request_ref = f"GEO-DILG-{timezone.now().year}-{self.id:04d}"
            type(self).objects.filter(pk=self.pk).update(request_ref=self.request_ref)

from governance.geo_engine import GeographicUnit, GeoLineage, GeoAlias
