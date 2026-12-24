from django.test import TestCase, Client
from django.contrib.auth.models import User
from governance.models import Province, CityMunicipality, BarangayStaffProfile, SupervisorySeatApplication
from governance.supervisory_auth import _check_psgc_occupancy, _filter_seat_apps

class SupervisorySeatSecurityTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.p1 = Province.objects.create(code="0349000000", name="Nueva Ecija", region="Region III")
        self.p2 = Province.objects.create(code="0722000000", name="Cebu", region="Region VII")
        self.c1 = CityMunicipality.objects.create(code="034903000", name="Cabanatuan City", province=self.p1)

    def test_mobile_blocked(self):
        r = self.client.post("/apply-seat/", {"seat_role_code":"MAYOR","psgc_code":"034903000","applicant_full_name":"M1","applicant_email":"m@cab.gov.ph","client_hw_mode":"mobile"})
        self.assertEqual(SupervisorySeatApplication.objects.count(), 0)
        self.assertContains(r, "Desktop Workstation")

    def test_lock_and_revoke(self):
        self.client.post("/apply-seat/", {"seat_role_code":"MAYOR","psgc_code":"034903000","jurisdiction_label":"Cabanatuan","applicant_full_name":"Mayor 1","applicant_email":"m1@cab.gov.ph","client_hw_mode":"desktop"}, HTTP_USER_AGENT="Mozilla/5.0 (Windows NT 10.0; Win64; x64)")
        app = SupervisorySeatApplication.objects.first()
        self.assertIsNotNone(app)
        self.assertFalse(_check_psgc_occupancy("034903000","MAYOR")[0])
        app.status = "APPROVED_INVITE_SENT"; app.save()
        self.assertTrue(_check_psgc_occupancy("034903000","MAYOR")[0])
        app.status = "REVOKED"; app.save()
        self.assertFalse(_check_psgc_occupancy("034903000","MAYOR")[0])

    def test_psgc_scoping(self):
        a1 = SupervisorySeatApplication.objects.create(target_tier="CITY", psgc_code="034903000", jurisdiction_label="Cab", seat_role_code="MAYOR", seat_role_title="Mayor", applicant_full_name="A1", applicant_email="a1@cab.gov.ph")
        a2 = SupervisorySeatApplication.objects.create(target_tier="PROVINCE", psgc_code="0722000000", jurisdiction_label="Cebu", seat_role_code="GOVERNOR", seat_role_title="Gov", applicant_full_name="A2", applicant_email="a2@cebu.gov.ph")
        u = User.objects.create_user(username="rd3", password="Pass123!")
        BarangayStaffProfile.objects.create(user=u, jurisdiction_level="DILG", dilg_scope="REGIONAL", assigned_region="Region III", full_name="RD3", role="DILG_ROLE", approval_status="ACTIVE", is_term_active=True)
        vis = _filter_seat_apps(type("R",(),{"user":u})())
        self.assertIn(a1, vis); self.assertNotIn(a2, vis)

    def test_dilg_domain_and_pacc_manual_review(self):
        r_bad = self.client.post("/apply-seat/", {"seat_role_code":"OSEC","psgc_code":"0000000000","applicant_full_name":"Fake","applicant_email":"x@https://evil.com","client_hw_mode":"desktop"}, HTTP_USER_AGENT="Mozilla/5.0 (Windows NT 10.0; Win64; x64)")
        self.assertEqual(SupervisorySeatApplication.objects.count(), 0)
        self.client.post("/apply-seat/", {"seat_role_code":"PACS","psgc_code":"0000000000","applicant_full_name":"PACC","applicant_email":"paccrecords@gmail.com","client_hw_mode":"desktop"}, HTTP_USER_AGENT="Mozilla/5.0 (Windows NT 10.0; Win64; x64)")
        a = SupervisorySeatApplication.objects.first()
        self.assertEqual(a.status, "PENDING_REVIEW"); self.assertEqual(a.review_notes, "MANUAL_ADMIN_REVIEW")

    def test_tier4_rbac_oic_and_geo_state_machine(self):
        from governance.models import GeographicChangeRequest
        from governance.supervisory_auth import dilg_can
        u_uslg = User.objects.create_user(username="uslg1", email="uslg@dilg.gov.ph", password="Pass123!")
        BarangayStaffProfile.objects.create(user=u_uslg, jurisdiction_level="DILG", dilg_scope="NATIONAL", full_name="USLG", role="DILG_ROLE", approval_status="ACTIVE", is_term_active=True)
        SupervisorySeatApplication.objects.create(target_tier="DILG_NATIONAL", psgc_code="0000000000", jurisdiction_label="Central", seat_role_code="USLG", seat_role_title="USLG", applicant_full_name="USLG", applicant_email="uslg@dilg.gov.ph", status="ACTIVATED")
        req_u = type("R",(),{"user":u_uslg})()
        self.assertTrue(dilg_can(req_u, "FINAL_APPROVE_GEO"))
        u_osec = User.objects.create_user(username="osec1", email="osec@dilg.gov.ph", password="Pass123!")
        BarangayStaffProfile.objects.create(user=u_osec, jurisdiction_level="DILG", dilg_scope="NATIONAL", full_name="OSEC", role="DILG_ROLE", approval_status="ACTIVE", is_term_active=True)
        SupervisorySeatApplication.objects.create(target_tier="DILG_NATIONAL", psgc_code="0000000000", jurisdiction_label="Central", seat_role_code="OSEC", seat_role_title="OSEC", applicant_full_name="OSEC", applicant_email="osec@dilg.gov.ph", status="ACTIVATED")
        self.assertFalse(dilg_can(req_u, "FINAL_APPROVE_GEO"))
        self.assertTrue(dilg_can(type("R",(),{"user":u_osec})(), "FINAL_APPROVE_GEO"))
