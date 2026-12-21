import os, openpyxl
from django.core.management.base import BaseCommand
from governance.models import Province, CityMunicipality, BarangayTenant

class Command(BaseCommand):
    help = 'Import official PSA 10-digit PSGC Excel (18 Regions, Provinces/HUCs, Cities/Municipalities, and optional Barangays)'

    def add_arguments(self, parser):
        parser.add_argument('--file', default=os.path.expanduser('~/Downloads/PSGC-3Q-2026-Publication-Datafile.xlsx'))
        parser.add_argument('--include-barangays', action='store_true', help='Also import all 42,010 Barangays as PENDING_APPROVAL tenants')

    def handle(self, *args, **opts):
        fpath = opts['file']
        if not os.path.exists(fpath):
            self.stderr.write(f'File not found: {fpath}')
            return
        wb = openpyxl.load_workbook(fpath, read_only=True)
        ws = wb['PSGC']
        reg_map, prov_map, city_map = {}, {}, {}
        p_cnt = c_cnt = b_cnt = 0
        for row in ws.iter_rows(min_row=2, values_only=True):
            if not row or not row[1] or not row[2]:
                continue
            code = str(row[1]).strip().zfill(10)
            name = str(row[2]).strip()
            lvl = str(row[4] or '').strip()
            cclass = str(row[6] or '').strip()
            ur = str(row[8] or '').strip().upper()
            r2, p5, c7 = code[:2], code[:5], code[:7]
            if lvl == 'Reg':
                reg_map[r2] = name
            elif lvl == 'Prov':
                reg_name = reg_map.get(r2, f'Region {r2}')
                prov, _ = Province.objects.get_or_create(name=name, defaults={'code': p5, 'region': reg_name})
                if prov.region != reg_name:
                    prov.region = reg_name
                    prov.save(update_fields=['region'])
                prov_map[p5] = prov
                p_cnt += 1
            elif lvl in ('City', 'Mun'):
                prov = prov_map.get(p5)
                if not prov:
                    reg_name = reg_map.get(r2, f'Region {r2}')
                    huc_label = f'{reg_name} (Independent / HUC)'
                    prov, _ = Province.objects.get_or_create(name=huc_label, defaults={'code': f'{r2}HUC', 'region': reg_name})
                    prov_map[p5] = prov
                ltype = 'CITY' if lvl == 'City' else 'MUNICIPALITY'
                city = CityMunicipality.objects.filter(province=prov, name__iexact=name).first() or CityMunicipality.objects.filter(code=c7).first()
                if not city:
                    city = CityMunicipality.objects.create(province=prov, code=c7, name=name, lgu_type=ltype)
                city_map[c7] = city
                c_cnt += 1
            elif lvl == 'Bgy' and opts['include_barangays']:
                city = city_map.get(c7)
                if not city:
                    continue
                bclass = 'URBAN' if ur == 'U' else 'RURAL'
                tcode = f'BRGY-{code}'
                if not BarangayTenant.objects.filter(tenant_code=tcode).exists() and not BarangayTenant.objects.filter(city_municipality=city, name__iexact=name).exists():
                    BarangayTenant.objects.create(city_municipality=city, tenant_code=tcode, name=name, barangay_classification=bclass, provision_status='PENDING_APPROVAL')
                    b_cnt += 1
        self.stdout.write(self.style.SUCCESS(f'PSGC Import Complete: {len(reg_map)} Regions, {p_cnt} Provinces, {c_cnt} Cities/Municipalities, {b_cnt} New Barangays.'))
