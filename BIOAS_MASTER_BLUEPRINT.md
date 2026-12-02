# BIOAS MASTER BLUEPRINT (Single Source of Truth)

## 1. Core Stack & Deployment
- **Project**: Barangay Integrated Operations & Accountability System (BIOAS)
- **Stack**: Django + PostgreSQL (deployed on Render)
- **Workflow Rules**: Run python manage.py check before every git push; use single-line PowerShell-safe Python commands; exclude electric/internet/3rd-party utilities (covered via Plantina deductions).
- **Database Alert**: Render PostgreSQL bioas-db free tier expires December 20, 2026 (upgrade or run pg_dump backup prior).

## 2. Active Django Apps & Models (12 Modules)
- **governance**: Province, CityMunicipality, BarangayTenant, LetterheadVersion, OccasionTheme, AreaSubdivision, PhysicalStructure, OfficialSeat, TermAssignment, ActingDesignation, OfficialTurnoverRecord, BarangayStaffProfile, TrustedLoginDevice, WalkInRecoveryRequest, OfficialFormTemplate, TermArchiveSnapshot, BarangayPortalShowcase, BarangayBlastAdvisory, BarangayAdvisoryComment, AnonymousCommunityReport, ServiceEventQRFeedback, CommitteeModuleEntry, WalkInIncidentTicket, CitizenServiceTicket, HierarchicalAnnouncement, OfficialInviteToken, InterTierDataRequest
- **citizens**: Household, CitizenProfile, CitizenPortalUpdateRequest, CitizenCommunityReport, CitizenSupportingDocument
- **blotter**: BlotterCase, LuponSummonNotice, BlotterInternalAnnex
- **documents**: CertificateRequest (Barangay Clearance, Certificate of Indigency, First-Time Job Seeker)
- **treasury**: OfficialReceipt, AbuloySheet (Excel export/monitoring enabled)
- **social_welfare**: SocialAidDistribution, AssociationGroup (dynamic + Association Head), AssociationMember
- **sk_youth**: KatipunanKabataanProfile, SKProjectActivity, SKOfficialSeat (8 SK members blueprint)
- **assets_fleet**: BarangayVehicle, VehicleTripTicket, CommunityEquipmentLoan, FacilityEquipmentReservation (WO, WIR, WAR, WCR general use)
- **health_station**: HealthConsultationRecord, HealthMedicineInventory
- **planning_legislation**: LegislativeMeasure, DevelopmentPlanProject
- **drrm**: HazardIncidentAlert, EvacuationCenterStatus
- **audit_analytics**: SystemAuditLog, DILGComplianceReport, COAAuditCompliance

## 3. Completed Milestones (Through Dec 2, 2026)
- **Unified Citizen 201 & Portal**: Approved sign-ups/updates auto-sync to Citizen Master 201; Move-Out & Inter-Barangay Transfer includes automatic KP blotter hold check + 1-click Secretary execution.
- **Separated Citizen Blotter & e-Summons**:
  - tabBlotterNotices (Blotter Notices Against Me) handles initial BLT- notifications with bracket-scoped per-QR acknowledgment (rb.is_acked_by_me) and 18px high-legibility typography.
  - tabSummons (Verified e-Summon Inbox) strictly displays formal LuponSummonNotice (KP Form No. 9 Patawag) records.
- **KP Blotter Assessment & KP Form No. 7**:
  - RA 7160 terminology standardized across BIOAS.
  - Multi-respondent 201 tagging (#01, #02, #03...) persists across refreshes with Card 2 Idle-Lock Mode, Edit Respondent Tags toggle, live green hover checkmarks (Acknowledged on timestamp), and synced 3-respondent PDF/preview on KP Form No. 7.

## 4. Schema Reference: Blotter & LuponSummonNotice
- **BlotterCase Stages**: ASSESSING, INFORMAL_TALK (Track B), RESOLVED_INFORMAL, DISMISSED_INFORMAL, MEDIATION_PB, SUMMONS_ISSUED, SETTLED_AMICABLE, CLOSED_ARCHIVED.
- **LuponSummonNotice Fields**: barangay, blotter_case, recipient_citizen (FK CitizenProfile), summon_code (unique max 36), party_role (COMPLAINANT, RESPONDENT, plus WITNESS / LUPON_MEMBER / PRESIDING_OFFICIAL if extended), hearing_date, hearing_time, venue (default: Barangay Lupon Session Hall), status (ISSUED_UNREAD, ACKNOWLEDGED, ATTENDED), acknowledged_at, citizen_note, issued_by.
- **RA 9262 Guard**: LuponSummonNotice.clean() blocks summons on is_vawc_confidential cases.

## 5. Active Next-Tier Build (In Progress)
1. **Track B (TRACK_B_INFORMAL_MOVE -> 04D. Informal Talk)**: Route non-major INC- cases to INFORMAL_TALK (b04PaneD on dashboard.html) with TRACK_B_RESOLVED / TRACK_B_DISMISSED (mandatory notes).
2. **Track A (BLT- Collapsible Workspace + KP Form No. 9 ISSUE_KP_ESUMMON)**: Auto-collapse completed Card 1 & Card 2 into compact expandable bars once escalated to BLT-, and reveal the KP Form No. 9 e-Summon builder (Captain, Lupon Member, Witnesses, Tagged Respondents, Hearing Date, Time, Venue) dispatching LuponSummonNotice records to each selected citizen tabSummons inbox.

- **Completed Dec 2, 2026 (Collapsible Next-Tier UI + KP Form No. 9 e-Summon Builder)**: Cards 1 & 2 auto-collapse when escalated to BLT-; Card 2B dispatches LuponSummonNotice e-Summons (ISSUE_KP_ESUMMON) to selected Complainant, Respondents, Presiding Official (Captain), Lupon Member, and Witnesses into each citizen 	abSummons inbox.
