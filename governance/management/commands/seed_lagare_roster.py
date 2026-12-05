import os
import secrets
from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from governance.models import Province, CityMunicipality, BarangayTenant, BarangayStaffProfile
from citizens.models import CitizenProfile

class Command(BaseCommand):
    help = 'Seed 35-account Tier 1-4 roster with PSGC/DILG cryptographic codes and non-hardcoded credentials'

    def handle(self, *args, **options):
        U = get_user_model()
        prov, _ = Province.objects.get_or_create(name='Nueva Ecija')
        city, _ = CityMunicipality.objects.get_or_create(name='Cabanatuan City', defaults={'province': prov})
        brgy, _ = BarangayTenant.objects.get_or_create(
            tenant_code='BRGY-CAB-LAGARE',
            defaults={'name': 'BRGY-CAB-LAGARE', 'city_municipality': city}
        )
        env_pw = os.environ.get('BIOAS_SEED_PASSWORD', '').strip()
        roster = [
            ('pb.lagare','Juanito Reyes','CAPTAIN','BARANGAY','NONE','SEAT-CAPTAIN','CIT-LAG-001',['OVERVIEW','CITIZENS','LEDGER_201','DOCS_REPO','CERTIFICATES','BLOTTER','TREASURY','HEALTH','WELFARE','FLEET','DRRM','SK','LEGISLATION','AUDIT','TURNOVER','POLICY','TEMPLATES']),
            ('kag1.lagare','Danilo Magbanua','COUNCILOR','BARANGAY','NONE','SEAT-KAGAWAD-1','CIT-LAG-004',['OVERVIEW','CITIZENS','LEDGER_201','WELFARE','FLEET','DRRM','LEGISLATION','AUDIT','TURNOVER','POLICY','TEMPLATES']),
            ('kag2.lagare','Roberto Pascual','COUNCILOR','BARANGAY','NONE','SEAT-KAGAWAD-2',None,['OVERVIEW','CITIZENS','BLOTTER','DRRM','LEGISLATION','POLICY']),
            ('kag3.lagare','Erlinda Bautista','COUNCILOR','BARANGAY','NONE','SEAT-KAGAWAD-3',None,['OVERVIEW','HEALTH','NUTRITION','DAYCARE','LEGISLATION','POLICY']),
            ('kag4.lagare','Nestor Mendoza','COUNCILOR','BARANGAY','NONE','SEAT-KAGAWAD-4',None,['OVERVIEW','FLEET','DRRM','INBOUND_PROJECTS','LEGISLATION','POLICY']),
            ('kag5.lagare','Corazon Dizon','COUNCILOR','BARANGAY','NONE','SEAT-KAGAWAD-5',None,['OVERVIEW','WELFARE','VAWC','BCPC','LEGISLATION','POLICY']),
            ('kag6.lagare','Fernando Garcia','COUNCILOR','BARANGAY','NONE','SEAT-KAGAWAD-6',None,['OVERVIEW','BARC','WELFARE','LEGISLATION','POLICY']),
            ('kag7.lagare','Teresita Ramos','COUNCILOR','BARANGAY','NONE','SEAT-KAGAWAD-7',None,['OVERVIEW','CITIZENS','LEGISLATION','POLICY']),
            ('sk.lagare','Rico Mendoza','SK_CHAIRMAN','BARANGAY','NONE','SEAT-SK-CHAIR',None,['OVERVIEW','LEDGER_201','SK','LEGISLATION','TURNOVER','POLICY','TEMPLATES']),
            ('skkag1.lagare','Alyssa Cruz','SK_COUNCILOR','BARANGAY','NONE','SEAT-SK-KAG-01',None,['OVERVIEW','SK','POLICY']),
            ('sec.lagare','Lourdes Villanueva','SECRETARY','BARANGAY','NONE','SEAT-SECRETARY','CIT-LAG-002',['OVERVIEW','CITIZENS','LEDGER_201','DOCS_REPO','CERTIFICATES','BLOTTER','LEGISLATION','AUDIT','REGISTRY_SERVICE','INBOUND_DOCS','TURNOVER','POLICY','TEMPLATES']),
            ('asstsec.lagare','Mylene Torres','ASST_SECRETARY','BARANGAY','NONE','SEAT-ASST-SEC',None,['OVERVIEW','CITIZENS','LEDGER_201','CERTIFICATES','POLICY']),
            ('clerk.lagare','Jayson Navarro','BARANGAY_CLERK','BARANGAY','NONE','SEAT-BRGY-CLERK',None,['OVERVIEW','CITIZENS','CERTIFICATES','REGISTRY_SERVICE','POLICY']),
            ('treas.lagare','Camille Reyes','TREASURER','BARANGAY','NONE','SEAT-TREASURER','CIT-LAG-003',['OVERVIEW','CERTIFICATES','TREASURY','FLEET','AUDIT','TURNOVER','POLICY','TEMPLATES']),
            ('assttreas.lagare','Rowena Castro','ASST_TREASURER','BARANGAY','NONE','SEAT-ASST-TRS',None,['OVERVIEW','CERTIFICATES','TREASURY','POLICY']),
            ('trsclerk.lagare','Mark Santos','TREASURY_CLERK','BARANGAY','NONE','SEAT-TRS-CLERK',None,['OVERVIEW','TREASURY','POLICY']),
            ('custodian.lagare','Eduardo Flores','CUSTODIAN','BARANGAY','NONE','SEAT-CUSTODIAN',None,['OVERVIEW','FLEET','AUDIT','TURNOVER','POLICY','TEMPLATES']),
            ('warehouse.lagare','Reynaldo Perez','WAREHOUSE_KEEPER','BARANGAY','NONE','SEAT-WAREHOUSE',None,['OVERVIEW','FLEET','DRRM','TURNOVER','POLICY','TEMPLATES']),
            ('hepe.lagare','Ricardo Domingo','HEPE','BARANGAY','NONE','SEAT-HEPE',None,['OVERVIEW','CITIZENS','BLOTTER','FLEET','DRRM','INBOUND_SAFETY','POLICY']),
            ('tanod1.lagare','Bong Manalo','BARANGAY_TANOD','BARANGAY','NONE','SEAT-TANOD-01',None,['OVERVIEW','BLOTTER','DRRM','POLICY']),
            ('lupon.lagare','Arturo Soriano','LUPON','BARANGAY','NONE','SEAT-LUPON-01',None,['OVERVIEW','BLOTTER','INBOUND_LUPON','POLICY']),
            ('vaw.lagare','Gloria Salazar','VAW_OFFICER','BARANGAY','NONE','SEAT-VAW-01',None,['OVERVIEW','VAWC','BLOTTER','WELFARE','POLICY']),
            ('badac.lagare','Rodolfo Pangilinan','BADAC_FOCAL','BARANGAY','NONE','SEAT-BADAC-01',None,['OVERVIEW','BADAC','INBOUND_SAFETY','POLICY']),
            ('bcpc.lagare','Imelda Evangelista','BCPC_FOCAL','BARANGAY','NONE','SEAT-BCPC-01',None,['OVERVIEW','BCPC','WELFARE','DAYCARE','POLICY']),
            ('barc.lagare','Severino Mercado','BARC','BARANGAY','NONE','SEAT-BARC-01',None,['OVERVIEW','BARC','BLOTTER','POLICY']),
            ('msw.lagare','Clarissa Aquino','SOCIAL_WORKER','BARANGAY','NONE','SEAT-SOCWORK-01',None,['OVERVIEW','CITIZENS','LEDGER_201','HEALTH','WELFARE','INBOUND_WELFARE','DRRM','POLICY']),
            ('bhw.lagare','Marites Aquino','BHW','BARANGAY','NONE','SEAT-BHW-01',None,['OVERVIEW','HEALTH','NUTRITION','POLICY']),
            ('bns.lagare','Lilibeth Ocampo','BNS','BARANGAY','NONE','SEAT-BNS-01',None,['OVERVIEW','NUTRITION','HEALTH','POLICY']),
            ('daycare.lagare','Evelyn Tolentino','DAYCARE_WORKER','BARANGAY','NONE','SEAT-DAYCARE-01',None,['OVERVIEW','DAYCARE','BCPC','POLICY']),
            ('lgu.cabanatuan','Hon. Maria Clara Santos','MAYOR_LGU','LGU_CITY','NONE','TIER2-CAB-LGU',None,['OVERVIEW','CITIZENS','TREASURY','LEGISLATION','AUDIT','POLICY']),
            ('prov.nuevaecija','Hon. Provincial Oversight','GOVERNOR_PROVINCE','PROVINCE','NONE','TIER3-NE-PROV',None,['OVERVIEW','AUDIT','DRRM','LEGISLATION','POLICY']),
            ('dilg.cabanatuan','CLGOO Roberto Fernandez','DILG_OFFICER','DILG','CITY_MUNI','TIER4-DILG-CAB',None,['OVERVIEW','CITIZENS','BLOTTER','AUDIT','TURNOVER','POLICY']),
            ('dilg.nuevaecija','PD Elena Soriano (DILG Prov)','DILG_OFFICER','DILG','PROVINCE','TIER4-DILG-NE',None,['OVERVIEW','CITIZENS','AUDIT','TURNOVER','POLICY']),
            ('dilg.region3','RD Anthony Morales (DILG R3)','DILG_OFFICER','DILG','REGION','TIER4-DILG-R3',None,['OVERVIEW','AUDIT','TURNOVER','POLICY']),
            ('dilg.national','Usec. Central Oversight (DILG)','DILG_OFFICER','DILG','NATIONAL','TIER4-DILG-NAT',None,['OVERVIEW','AUDIT','TURNOVER','POLICY']),
        ]
        for un, fn, rl, jl, ds, sc, cq, mods in roster:
            pw = env_pw or f'Bioas#{secrets.token_urlsafe(8)}'
            u, _ = U.objects.get_or_create(username=un, defaults={'email': f'{un}@lagare.gov.ph'})
            u.set_password(pw)
            u.save()
            cit = CitizenProfile.objects.filter(citizen_qr_id=cq).first() if cq else None
            prof, _ = BarangayStaffProfile.objects.update_or_create(
                user=u,
                defaults={
                    'full_name': fn,
                    'role': rl,
                    'jurisdiction_level': jl,
                    'dilg_scope': ds,
                    'barangay': brgy if jl == 'BARANGAY' else None,
                    'assigned_city': city,
                    'assigned_province': prov,
                    'assigned_region': 'Region III (Central Luzon)',
                    'seat_code': sc,
                    'official_code': None,
                    'citizen': cit,
                    'allowed_modules': mods,
                    'approval_status': 'ACTIVE',
                    'is_term_active': True,
                }
            )
            self.stdout.write(f'{un:18s} | {prof.official_code:34s} | {pw}')
