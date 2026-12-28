PH_REGIONS_PROVINCES = [
    ("NCR (National Capital Region)", [("1339", "City of Manila"), ("1374", "Metro Manila - Eastern (Mandaluyong/Marikina/Pasig/QC/San Juan)"), ("1375", "Metro Manila - Northern (Caloocan/Malabon/Navotas/Valenzuela)"), ("1376", "Metro Manila - Southern (Las Pinas/Makati/Muntinlupa/Paranaque/Pasay/Pateros/Taguig)")]),
    ("CAR (Cordillera Administrative Region)", [("1401", "Abra"), ("1481", "Apayao"), ("1411", "Benguet"), ("1427", "Ifugao"), ("1432", "Kalinga"), ("1444", "Mountain Province")]),
    ("Region I (Ilocos Region)", [("0128", "Ilocos Norte"), ("0129", "Ilocos Sur"), ("0133", "La Union"), ("0155", "Pangasinan")]),
    ("Region II (Cagayan Valley)", [("0209", "Batanes"), ("0215", "Cagayan"), ("0231", "Isabela"), ("0250", "Nueva Vizcaya"), ("0257", "Quirino")]),
    ("Region III (Central Luzon)", [("0377", "Aurora"), ("0308", "Bataan"), ("0314", "Bulacan"), ("0349", "Nueva Ecija"), ("0354", "Pampanga"), ("0369", "Tarlac"), ("0371", "Zambales")]),
    ("Region IV-A (CALABARZON)", [("0410", "Batangas"), ("0421", "Cavite"), ("0434", "Laguna"), ("0456", "Quezon"), ("0458", "Rizal")]),
    ("MIMAROPA Region", [("1740", "Marinduque"), ("1751", "Occidental Mindoro"), ("1752", "Oriental Mindoro"), ("1753", "Palawan"), ("1759", "Romblon")]),
    ("Region V (Bicol Region)", [("0505", "Albay"), ("0516", "Camarines Norte"), ("0517", "Camarines Sur"), ("0520", "Catanduanes"), ("0541", "Masbate"), ("0562", "Sorsogon")]),
    ("Region VI (Western Visayas)", [("0604", "Aklan"), ("0606", "Antique"), ("0619", "Capiz"), ("0679", "Guimaras"), ("0630", "Iloilo")]),
    ("NIR (Negros Island Region)", [("1845", "Negros Occidental"), ("1846", "Negros Oriental"), ("1861", "Siquijor")]),
    ("Region VII (Central Visayas)", [("0712", "Bohol"), ("0722", "Cebu")]),
    ("Region VIII (Eastern Visayas)", [("0878", "Biliran"), ("0826", "Eastern Samar"), ("0837", "Leyte"), ("0848", "Northern Samar"), ("0860", "Samar (Western Samar)"), ("0864", "Southern Leyte")]),
    ("Region IX (Zamboanga Peninsula)", [("0972", "Zamboanga del Norte"), ("0973", "Zamboanga del Sur"), ("0983", "Zamboanga Sibugay")]),
    ("Region X (Northern Mindanao)", [("1013", "Bukidnon"), ("1018", "Camiguin"), ("1035", "Lanao del Norte"), ("1042", "Misamis Occidental"), ("1043", "Misamis Oriental")]),
    ("Region XI (Davao Region)", [("1123", "Davao del Norte"), ("1124", "Davao del Sur"), ("1186", "Davao Occidental"), ("1125", "Davao Oriental"), ("1182", "Davao de Oro")]),
    ("Region XII (SOCCSKSARGEN)", [("1247", "Cotabato (North Cotabato)"), ("1280", "Sarangani"), ("1263", "South Cotabato"), ("1265", "Sultan Kudarat")]),
    ("Region XIII (Caraga)", [("1602", "Agusan del Norte"), ("1603", "Agusan del Sur"), ("1685", "Dinagat Islands"), ("1667", "Surigao del Norte"), ("1668", "Surigao del Sur")]),
    ("BARMM (Bangsamoro Autonomous Region)", [("1907", "Basilan"), ("1936", "Lanao del Sur"), ("1987", "Maguindanao del Norte"), ("1988", "Maguindanao del Sur"), ("1966", "Sulu"), ("1970", "Tawi-Tawi")]),
]

SAMPLE_CITIES = {
    "1339": [("133900", "City of Manila")],
    "1374": [("137401", "Mandaluyong City"), ("137402", "Marikina City"), ("137403", "Pasig City"), ("137404", "Quezon City"), ("137405", "San Juan City")],
    "1375": [("137501", "Caloocan City"), ("137502", "Malabon City"), ("137503", "Navotas City"), ("137504", "Valenzuela City")],
    "1376": [("137601", "Las Pinas City"), ("137602", "Makati City"), ("137603", "Muntinlupa City"), ("137604", "Paranaque City"), ("137605", "Pasay City"), ("137606", "Pateros"), ("137607", "Taguig City")],
    "0349": [("034903", "Cabanatuan City"), ("034908", "Gapan City"), ("034917", "Science City of Munoz"), ("034919", "Palayan City"), ("034926", "San Jose City"), ("034928", "Talavera"), ("034911", "Guimba")],
}

def ensure_ph_psgc_seed():
﻿    from django.db.models import Q
    from governance.models import Province, CityMunicipality
    if Province.objects.count() >= 75:
        return
    for reg_name, provs in PH_REGIONS_PROVINCES:
        for p_code, p_name in provs:
            pr = Province.objects.filter(Q(code=p_code) | Q(name__iexact=p_name)).first()
            if not pr:
                pr = Province.objects.create(code=p_code, name=p_name, region=reg_name)
            elif pr.region != reg_name:
                pr.region = reg_name
                pr.save(update_fields=["region"])
            for c_code, c_name in SAMPLE_CITIES.get(p_code, []):
                ct = CityMunicipality.objects.filter(Q(code=c_code) | Q(province=pr, name__iexact=c_name)).first()
                if not ct:
                    CityMunicipality.objects.create(code=c_code, province=pr, name=c_name)
