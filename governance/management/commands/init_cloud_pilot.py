import os
from datetime import date, timedelta
from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from governance.models import Province, CityMunicipality, BarangayTenant, OfficialTurnoverRecord
from citizens.models import CitizenProfile, Household, CitizenCommunityReport
from documents.models import CertificateRequest
from treasury.models import OfficialReceipt, AbuloySheet
from health_station.models import HealthMedicineInventory
from social_welfare.models import AssociationGroup, AssociationMember


def safe_create(model, data):
    valid = {f.name: f for f in model._meta.get_fields() if getattr(f, "concrete", False)}
    clean = {k: v for k, v in data.items() if k in valid}
    for fname, field in valid.items():
        if fname not in clean and not getattr(field, "null", True) and not field.has_default() and not getattr(field, "auto_now", False) and not getattr(field, "auto_now_add", False) and fname != "id":
            itype = field.get_internal_type()
            clean[fname] = date.today() if itype == "DateField" else (0 if itype in ("DecimalField", "FloatField", "IntegerField") else (False if itype == "BooleanField" else "N/A"))
    return model.objects.create(**clean)


class Command(BaseCommand):
    help = "Initialize default cloud superuser and Barangay Lagare pilot baseline if empty"

    def handle(self, *args, **options):
        try:
            self._run_seed()
        except Exception as exc:
            print(exc)

    def _run_seed(self):
        User = get_user_model()
        if not User.objects.filter(is_superuser=True).exists():
            uname = os.environ.get("DJANGO_ADMIN_USER", "admin")
            pwd = os.environ.get("DJANGO_ADMIN_PASS", "BioasLagare2026!")
            User.objects.create_superuser(username=uname, email="Abuanwillyval24@gmail.com", password=pwd)

        brgy = BarangayTenant.objects.first()
        if not brgy:
            prov, _ = Province.objects.get_or_create(code="PROV-NE", defaults={"name": "Nueva Ecija"})
            city, _ = CityMunicipality.objects.get_or_create(code="LGU-CAB", defaults={"province": prov, "name": "Cabanatuan City"})
            brgy, _ = BarangayTenant.objects.get_or_create(tenant_code="BRGY-CAB-LAGARE", defaults=dict(city_municipality=city, name="Barangay Lagare"))

        if not CitizenProfile.objects.filter(barangay=brgy).exists():
            hh1 = safe_create(Household, {"barangay": brgy, "household_code": "HH-LAG-001", "household_head_name": "Juanito S. Reyes", "monthly_income_bracket": "PHP 15,000 - 25,000"})
            c1 = safe_create(CitizenProfile, {"barangay": brgy, "household": hh1, "citizen_qr_id": "CIT-LAG-001", "last_name": "Reyes", "first_name": "Juanito", "middle_name": "Santos", "sex": "MALE", "gender_identity": "MALE", "birth_date": date(1962, 5, 14), "civil_status": "MARRIED", "mobile_number": "0917-555-0101", "is_registered_voter": True, "is_senior_citizen": True, "status": "ACTIVE_RESIDENT"})
            c2 = safe_create(CitizenProfile, {"barangay": brgy, "citizen_qr_id": "CIT-LAG-002", "last_name": "Villanueva", "first_name": "Lourdes", "middle_name": "Mendoza", "sex": "FEMALE", "gender_identity": "FEMALE", "birth_date": date(1984, 9, 22), "civil_status": "WIDOWED", "mobile_number": "0918-555-0102", "is_registered_voter": True, "is_solo_parent": True, "is_4ps_beneficiary": True, "status": "ACTIVE_RESIDENT"})
            safe_create(CitizenProfile, {"barangay": brgy, "citizen_qr_id": "CIT-LAG-004", "last_name": "Magbanua", "first_name": "Danilo", "middle_name": "Cruz", "sex": "MALE", "gender_identity": "MALE", "birth_date": date(1995, 2, 18), "civil_status": "SINGLE", "mobile_number": "0920-555-0104", "status": "PENDING_APPROVAL"})
            safe_create(CitizenCommunityReport, {"barangay": brgy, "citizen": c2, "tracking_code": "RPT-LAG-101", "category": "INFRASTRUCTURE_LIGHT", "location_landmark": "Purok II Corner Elementary School", "description": "Streetlight flickering at night"})
            safe_create(CertificateRequest, {"barangay": brgy, "citizen": c1, "control_number": "CERT-LAG-2026-001", "cert_type": "BARANGAY_CLEARANCE", "purpose": "PhilHealth & Senior ID Renewal", "is_fee_exempt": False, "fee_amount": 50.00, "official_receipt_number": "OR-2026-1001", "status": "RELEASED"})
            safe_create(CertificateRequest, {"barangay": brgy, "citizen": c2, "control_number": "CERT-LAG-2026-003", "cert_type": "INDIGENCY", "purpose": "DSWD Medical Assistance", "is_fee_exempt": True, "fee_amount": 0.00, "status": "PENDING_OR"})
            safe_create(OfficialReceipt, {"barangay": brgy, "or_number": "OR-2026-1001", "payor_name": "Juanito S. Reyes", "amount_paid": 50.00})
            safe_create(AbuloySheet, {"barangay": brgy, "serial_number": "WLF-LAG-2026-01", "deceased_name": "Late Teodoro M. Ramos", "beneficiary_family_name": "Maria L. Ramos", "total_collected": 4250.00, "status": "COLLECTING"})
            safe_create(HealthMedicineInventory, {"barangay": brgy, "item_code": "MED-LAG-01", "medicine_name": "Paracetamol 500mg Tablets", "stock_on_hand": 450, "reorder_level": 100, "expiration_date": date.today() + timedelta(days=365)})
            ag_sr = safe_create(AssociationGroup, {"barangay": brgy, "group_code": "ASSOC-SR-01", "group_name": "Lagare Senior Citizens Association (OSCA)", "association_head": c1, "description": "Senior citizens organization of Barangay Lagare"})
            safe_create(AssociationMember, {"association": ag_sr, "citizen": c1, "role_in_group": "President / Head"})
            safe_create(OfficialTurnoverRecord, {"barangay": brgy, "transition_cycle": "2026-2029 Barangay Governance Transition (BGTT)", "outgoing_punong_barangay": "Hon. Roberto M. Dela Cruz", "incoming_punong_barangay": "Hon. (Incoming / Elect) — BGTT Verification", "outgoing_treasurer": "Marco A. Bautista", "outgoing_secretary": "Elena R. Santos", "status": "DRAFT_INVENTORY"})

        self.stdout.write(self.style.SUCCESS("Cloud pilot baseline ready!"))

        # Seed configurable Certificate Templates in Module 15
        from governance.models import OfficialFormTemplate
        _cert_tpls = [
            ("INDIGENCY", "Certificate of Indigency (RA 11261 / Social Assistance)", "TO WHOM IT MAY CONCERN:\n\nThis is to certify that {{citizen_name}}, of legal age, {{sex}}, and a bona fide resident of {{purok}}, {{barangay_name}}, {{city_name}}, {{province_name}}, belongs to an indigent family in this Barangay and has no sufficient regular income to defray medical, burial, educational, or legal expenses.\n\nThis certification is issued upon the request of the above-named person for {{purpose}} on {{issued_date}}."), 
            ("BARANGAY_CLEARANCE", "Barangay Clearance (General / Employment)", "TO WHOM IT MAY CONCERN:\n\nThis is to certify that {{citizen_name}}, of legal age, {{sex}}, and a bona fide resident of {{purok}}, {{barangay_name}}, {{city_name}}, {{province_name}}, is personally known to be of good moral character and has NO PENDING COMPLAINT OR UNSETTLED DISPUTE filed before the Katarungang Pambarangay as of this date.\n\nIssued upon request for {{purpose}} on {{issued_date}}."), 
            ("RESIDENCY", "Certificate of Residency", "TO WHOM IT MAY CONCERN:\n\nThis is to certify that {{citizen_name}}, of legal age, {{sex}}, is a permanent and bona fide resident of {{purok}}, {{barangay_name}}, {{city_name}}, {{province_name}}, per the official Registry of Barangay Inhabitants (RBI / 201 Master Ledger).\n\nIssued upon request for {{purpose}} on {{issued_date}}."), 
            ("FIRST_TIME_JOBSEEKER", "First-Time Jobseeker Certification (RA 11261)", "TO WHOM IT MAY CONCERN:\n\nPursuant to Republic Act No. 11261 (First Time Jobseekers Assistance Act), this is to certify that {{citizen_name}}, a bona fide resident of {{purok}}, {{barangay_name}}, {{city_name}}, {{province_name}}, is a qualified First-Time Jobseeker and is exempt from paying Barangay clearance/certification fees.\n\nIssued upon request for {{purpose}} on {{issued_date}}."), 
            ("BUSINESS_CLEARANCE", "Barangay Business Clearance / Permit Endorsement", "TO WHOM IT MAY CONCERN:\n\nPursuant to Section 152(c) of Republic Act No. 7160 (Local Government Code of 1991), Barangay Clearance is hereby granted to {{citizen_name}} to operate a business/enterprise located at {{purok}}, {{barangay_name}}, {{city_name}}, {{province_name}}, for the purpose of {{purpose}}, subject to compliance with existing Barangay ordinances and city/municipal permits.\n\nIssued on {{issued_date}}."), 
            ("GOOD_MORAL", "Certificate of Good Moral Character", "TO WHOM IT MAY CONCERN:\n\nThis is to certify that {{citizen_name}}, of legal age, {{sex}}, and a resident of {{purok}}, {{barangay_name}}, {{city_name}}, {{province_name}}, is known to be a law-abiding citizen of good moral character and upright standing in the community.\n\nIssued upon request for {{purpose}} on {{issued_date}}."), 
            ("SOLO_PARENT", "Solo Parent / Senior / PWD Sectoral Endorsement", "TO WHOM IT MAY CONCERN:\n\nThis is to certify that {{citizen_name}}, residing at {{purok}}, {{barangay_name}}, {{city_name}}, {{province_name}}, is endorsed by this Barangay for sectoral assessment and social welfare benefits.\n\nIssued upon request for {{purpose}} on {{issued_date}}."), 
            ("BUILDING_FENCING", "Barangay Building / Fencing Clearance", "TO WHOM IT MAY CONCERN:\n\nBarangay Clearance is hereby interposed with NO OBJECTION to {{citizen_name}} for the proposed construction/fencing project at {{purok}}, {{barangay_name}}, {{city_name}}, {{province_name}} ({{purpose}}), subject to National Building Code and easement rules.\n\nIssued on {{issued_date}}."), 
            ("LUPON_CFA", "Lupon Certificate to File Action (CFA)", "TO WHOM IT MAY CONCERN:\n\nPursuant to Chapter 7, Title I, Book III of Republic Act No. 7160 (Katarungang Pambarangay Law), this certifies that conciliation/mediation proceedings were duly conducted before the Punong Barangay / Pangkat ng Tagapagkasundo and no settlement was reached; hence, complainant {{citizen_name}} may now file the corresponding action in court/proper government office ({{purpose}}).\n\nIssued on {{issued_date}}.")
        ]
        for _b in BarangayTenant.objects.all():
            for _code, _title, _body in _cert_tpls:
                OfficialFormTemplate.objects.get_or_create(barangay=_b, category="CERTIFICATE_TEMPLATE", form_code=_code, defaults={"title": _title, "description": "Configurable official print template for " + _title, "body_template": _body, "updated_by": "System Seeder"})


        from governance.models import BarangayStaffProfile
        if brgy and brgy.tenant_code != "BRGY-CAB-LAGARE":
            brgy.tenant_code = "BRGY-CAB-LAGARE"
            brgy.save(update_fields=["tenant_code"])
        for _sp in BarangayStaffProfile.objects.filter(barangay=brgy):
            if not (_sp.official_code or "").startswith("OFF-BRGY-CAB-LAGARE-"):
                _sp.official_code = ""
                _sp.save()
        if not BarangayStaffProfile.objects.filter(barangay=brgy).exists():
            for uname, fname, role, seat, mods in [
                ("capt.lagare", "Hon. Juanito S. Reyes", "CAPTAIN", "PB-01", ""),
                ("sec.lagare", "Lourdes M. Villanueva", "SECRETARY", "SEC-01", "CITIZENS,CITIZENS_INTAKE,LEDGER_201,HOUSEHOLDS,SHARED_GALLERY,DOCS_REPO,CITIZEN_REPORTS,CERTIFICATES,BLOTTER,LEGISLATION,TURNOVER,POLICY,TEMPLATES"),
                ("treas.lagare", "Marco A. Bautista", "TREASURER", "TRS-01", "TREASURY,WELFARE,FLEET,AUDIT,POLICY,TEMPLATES"),
            ]:
                u, _ = User.objects.get_or_create(username=uname, defaults={"email": uname+"@lagare.gov.ph"})
                u.set_password("BioasLagare2026!")
                u.save()
                BarangayStaffProfile.objects.create(user=u, barangay=brgy, full_name=fname, role=role, seat_code=seat, allowed_modules=mods, is_term_active=True, approval_status="ACTIVE")


        import json, os
        jpath = os.path.join(os.path.dirname(__file__), "..", "..", "data", "psgc_3q_2026_hierarchy.json")
        if os.path.exists(jpath) and Province.objects.count() < 80:
            reg_m, prov_m = {}, {}
            for item in json.load(open(jpath, encoding="utf-8")):
                cd, nm, lv = item["code"], item["name"], item["lvl"]
                r2, p5, c7 = cd[:2], cd[:5], cd[:7]
                if lv == "Reg": reg_m[r2] = nm
                elif lv == "Prov":
                    rn = reg_m.get(r2, f"Region {r2}")
                    pr, _ = Province.objects.get_or_create(name=nm, defaults={"code": p5, "region": rn})
                    if pr.region != rn: pr.region = rn; pr.save(update_fields=["region"])
                    prov_m[p5] = pr
                elif lv in ("City", "Mun"):
                    pr = prov_m.get(p5)
                    if not pr:
                        rn = reg_m.get(r2, f"Region {r2}")
                        pr, _ = Province.objects.get_or_create(name=f"{rn} (Independent / HUC)", defaults={"code": f"{r2}HUC", "region": rn})
                        prov_m[p5] = pr
                    lt = "CITY" if lv == "City" else "MUNICIPALITY"
                    if not CityMunicipality.objects.filter(province=pr, name__iexact=nm).exists() and not CityMunicipality.objects.filter(code=c7).exists():
                        CityMunicipality.objects.create(province=pr, code=c7, name=nm, lgu_type=lt)
        import json, os
        jpath = os.path.join(os.path.dirname(__file__), "..", "..", "data", "psgc_3q_2026_hierarchy.json")
        if os.path.exists(jpath) and Province.objects.count() < 80:
            reg_m, prov_m = {}, {}
            for item in json.load(open(jpath, encoding="utf-8")):
                cd, nm, lv = item["code"], item["name"], item["lvl"]
                r2, p5, c7 = cd[:2], cd[:5], cd[:7]
                if lv == "Reg": reg_m[r2] = nm
                elif lv == "Prov":
                    rn = reg_m.get(r2, f"Region {r2}")
                    pr, _ = Province.objects.get_or_create(name=nm, defaults={"code": p5, "region": rn})
                    if pr.region != rn: pr.region = rn; pr.save(update_fields=["region"])
                    prov_m[p5] = pr
                elif lv in ("City", "Mun"):
                    pr = prov_m.get(p5)
                    if not pr:
                        rn = reg_m.get(r2, f"Region {r2}")
                        pr, _ = Province.objects.get_or_create(name=f"{rn} (Independent / HUC)", defaults={"code": f"{r2}HUC", "region": rn})
                        prov_m[p5] = pr
                    lt = "CITY" if lv == "City" else "MUNICIPALITY"
                    if not CityMunicipality.objects.filter(province=pr, name__iexact=nm).exists() and not CityMunicipality.objects.filter(code=c7).exists():
                        CityMunicipality.objects.create(province=pr, code=c7, name=nm, lgu_type=lt)
        prov = Province.objects.filter(name__icontains="Nueva Ecija").first() or Province.objects.first()
        city = CityMunicipality.objects.filter(name__icontains="Cabanatuan").first() or CityMunicipality.objects.first()
        for uname, fname, role, jlvl, dscope, acity, aprov in [
            ("mayor.cab", "Hon. Myca Elizabeth R. Vergara", "MAYOR_LGU", "LGU_CITY", "NONE", city, prov),
            ("gov.ne", "Hon. Aurelio M. Umali", "GOVERNOR_PROVINCE", "PROVINCE", "NONE", None, prov),
            ("dilg.clgoo", "Dir. Jose Maria L. Santos (CLGOO Cabanatuan)", "DILG_OFFICER", "DILG", "CITY_MUNI", city, prov),
            ("dilg.prov", "Dir. Elena C. Mendoza (DILG Nueva Ecija)", "DILG_OFFICER", "DILG", "PROVINCE", None, prov),
        ]:
            u, _ = User.objects.get_or_create(username=uname, defaults={"email": uname+"@dilg-lgu.gov.ph"})
            u.set_password("BioasLagare2026!")
            u.save()
            if not BarangayStaffProfile.objects.filter(user=u).exists():
                BarangayStaffProfile.objects.create(user=u, barangay=None, jurisdiction_level=jlvl, dilg_scope=dscope, assigned_city=acity, assigned_province=aprov, full_name=fname, role=role, is_term_active=True, approval_status="ACTIVE")
