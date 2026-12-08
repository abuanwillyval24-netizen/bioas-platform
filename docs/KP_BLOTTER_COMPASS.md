# BIOAS KP Blotter & Inbound Walk-In Master Compass
1. **Walk-In KP Blotter Intake:** Front-desk walk-in complaint filing (201 resident + non-resident lookup, ICN linkage, INC/BLT docket creation).
2. **Move to Informal Talk (`INFORMAL_TALK`):** Route case to Usapang Barangay with session notes & outcome tracking.
3. **Dismissed (`DISMISSED_INFORMAL`):** Dismiss complaint with grounds & lift `blocks_clearance`.
4. **Amicable Settlement (`SETTLED_AMICABLE` / `RESOLVED_INFORMAL`):**
   - Complainant-favored settlement terms & KP Form 16 printout.
   - Respondent-favored outcome (complaint withdrawn / respondent vindicated / zero merit) explicitly clearing respondent's 201 status.
5. **Barangay Resolution Closing & Clearance Wipe (`CLOSED_ARCHIVED`):** Official Lupon/Barangay Resolution PDF + full clearance hold wipe (`blocks_clearance = False`) + archive to 04E.
