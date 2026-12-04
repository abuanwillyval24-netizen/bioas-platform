from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from governance.models import Province, CityMunicipality, BarangayTenant, BarangayStaffProfile
from citizens.models import CitizenProfile

class Command(BaseCommand):
    help = 'Seed Tier 1-4 Barangay Lagare test accounts'
    def handle(self, *args, **options):
        U = get_user_model()
        prov, _ = Province.objects.get_or_create(name='Nueva Ecija')
        city, _ = CityMunicipality.objects.get_or_create(name='Cabanatuan City', defaults={'province': prov})
        brgy, _ = BarangayTenant.objects.get_or_create(tenant_code='BRGY-CAB-LAGARE', defaults={'name': 'BRGY-CAB-LAGARE', 'city_municipality': city})
        roster = [
            ('pb.lagare','Juanito Reyes','CAPTAIN','BARANGAY','NONE','SEAT-CAPTAIN','OFF-LAG-PB-01','CIT-LAG-001',['OVERVIEW','CITIZENS','LEDGER_201','DOCS_REPO','CERTIFICATES','BLOTTER','TREASURY','HEALTH','WELFARE','FLEET','DRRM','SK','LEGISLATION','AUDIT','TURNOVER','POLICY','TEMPLATES']),
            ('kag1.lagare','Danilo Magbanua','COUNCILOR','BARANGAY','NONE','SEAT-KAGAWAD-1','OFF-LAG-KAG-01','CIT-LAG-004',['OVERVIEW','CITIZENS','LEDGER_201','WELFARE','FLEET','DRRM','LEGISLATION','AUDIT','TURNOVER','POLICY','TEMPLATES']),
            ('sec.lagare','Lourdes Villanueva','SECRETARY','BARANGAY','NONE','SEAT-SECRETARY','OFF-LAG-SEC-01','CIT-LAG-002',['OVERVIEW','CITIZENS','LEDGER_201','DOCS_REPO','CERTIFICATES','BLOTTER','LEGISLATION','AUDIT','REGISTRY_SERVICE','INBOUND_DOCS','TURNOVER','POLICY','TEMPLATES']),
            ('treas.lagare','Camille Reyes','TREASURER','BARANGAY','NONE','SEAT-TREASURER','OFF-LAG-TRS-01','CIT-LAG-003',['OVERVIEW','CERTIFICATES','TREASURY','FLEET','AUDIT','TURNOVER','POLICY','TEMPLATES']),
            ('sk.lagare','Rico Mendoza','SK_CHAIRMAN','BARANGAY','NONE','SEAT-SK-CHAIR','OFF-LAG-SK-01',None,['OVERVIEW','LEDGER_201','SK','LEGISLATION','TURNOVER','POLICY','TEMPLATES']),
            ('lupon.lagare','Arturo Soriano','LUPON','BARANGAY','NONE','SEAT-LUPON-01','OFF-LAG-LUP-01',None,['OVERVIEW','BLOTTER','INBOUND_LUPON','POLICY']),
            ('bhw.lagare','Marites Aquino','BHW','BARANGAY','NONE','SEAT-BHW-01','OFF-LAG-BHW-01',None,['OVERVIEW','HEALTH','NUTRITION','POLICY']),
            ('lgu.cabanatuan','Hon. Maria Clara Santos','MAYOR_LGU','LGU_CITY','NONE','TIER2-CAB-LGU','SUP-CAB-LGU-01',None,['OVERVIEW','CITIZENS','TREASURY','LEGISLATION','AUDIT','POLICY']),
            ('prov.nuevaecija','Hon. Provincial Oversight','GOVERNOR_PROVINCE','PROVINCE','NONE','TIER3-NE-PROV','SUP-NE-PROV-01',None,['OVERVIEW','AUDIT','DRRM','LEGISLATION','POLICY']),
            ('dilg.cabanatuan','CLGOO Roberto Fernandez','DILG_OFFICER','DILG','CITY_MUNI','TIER4-DILG-CAB','SUP-DILG-CAB-01',None,['OVERVIEW','CITIZENS','BLOTTER','AUDIT','TURNOVER','POLICY']),
        ]
        for un, fn, rl, jl, ds, sc, oc, cq, mods in roster:
            u, _ = U.objects.get_or_create(username=un, defaults={'email': f'{un}@lagare.gov.ph'})
            u.set_password('BioasTest@2026')
            u.save()
            cit = CitizenProfile.objects.filter(citizen_qr_id=cq).first() if cq else None
            BarangayStaffProfile.objects.update_or_create(user=u, defaults={'full_name': fn, 'role': rl, 'jurisdiction_level': jl, 'dilg_scope': ds, 'barangay': brgy if jl == 'BARANGAY' else None, 'assigned_city': city, 'assigned_province': prov, 'seat_code': sc, 'official_code': oc, 'citizen': cit, 'allowed_modules': mods, 'approval_status': 'ACTIVE', 'is_term_active': True})
        self.stdout.write(self.style.SUCCESS(f'Seeded staff count: {BarangayStaffProfile.objects.count()}'))
