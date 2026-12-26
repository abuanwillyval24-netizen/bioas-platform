import os, json, gzip, openpyxl
from django.core.management.base import BaseCommand
from governance.models import Province, CityMunicipality, BarangayTenant

class Command(BaseCommand):
    help = 'Import official PSA 10-digit PSGC (18 Regions, Provinces/HUCs, Cities/Municipalities, and 42,010 Barangays)'

    def add_arguments(self, parser):
        default_gz = os.path.join(os.path.dirname(__file__), '..', '..', 'data', 'psgc_3q2026.json.gz')
        parser.add_argument('--file', default=default_gz)
        parser.add_argument('--include-barangays', action='store_true', default=True)

    def handle(self, *args, **opts):
        fpath = opts['file']
        if not os.path.exists(fpath):
            self.stderr.write(f'File not found: {fpath}')
            return
        if fpath.endswith('.gz'):
            rows = json.loads(gzip.open(fpath, 'rt', encoding='utf-8').read())
        else:
            wb = openpyxl.load_workbook(fpath, read_only=True)
            ws = wb['PSGC']
            rows = [[str(r[1]).strip().zfill(10), str(r[2]).strip(), str(r[4] or '').strip(), str(r[6] or '').strip(), str(r[8] or '').strip().upper()] for r in ws.iter_rows(min_row=2, values_only=True) if r and r[1] and r[2]]
        reg_map, prov_map, city_map = {}, {}, {}
        existing_codes = set(BarangayTenant.objects.values_list('tenant_code', flat=True))
        existing_pairs = set((cid, nm.lower()) for cid, nm in BarangayTenant.objects.values_list('city_municipality_id', 'name'))
        b_batch = []
        for code, name, lvl, cclass, ur in rows:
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
            elif lvl == 'Bgy' and opts['include_barangays']:
                city = city_map.get(c7)
                if not city:
                    continue
                tcode = f'BRGY-{code}'
                if tcode in existing_codes or (city.id, name.lower()) in existing_pairs:
                    continue
                existing_codes.add(tcode)
                existing_pairs.add((city.id, name.lower()))
                bclass = 'URBAN' if ur == 'U' else 'RURAL'
                b_batch.append(BarangayTenant(city_municipality=city, tenant_code=tcode, name=name, barangay_classification=bclass, status='PENDING_APPROVAL'))
        if b_batch:
            BarangayTenant.objects.bulk_create(b_batch, batch_size=1000, ignore_conflicts=True)
        self.stdout.write(self.style.SUCCESS(f'PSGC Import Complete: {Province.objects.count()} Provinces, {CityMunicipality.objects.count()} Cities/Municipalities, {BarangayTenant.objects.count()} Total Barangays (+{len(b_batch)} new).'))
