import uuid
from django.db import models, transaction
from django.db.models import Q

class GeographicUnit(models.Model):
    LEVEL_CHOICES = [
        ("REGION", "Region"),
        ("PROVINCE", "Province"),
        ("HUC", "Highly Urbanized City (HUC)"),
        ("ICC", "Independent Component City (ICC)"),
        ("COMPONENT_CITY", "Component City"),
        ("MUNICIPALITY", "Municipality"),
        ("SUB_MUNICIPALITY", "Sub-Municipality"),
        ("BARANGAY", "Barangay"),
    ]
    STATUS_CHOICES = [
        ("ACTIVE", "Active"),
        ("ARCHIVED_SPLIT", "Archived (Split)"),
        ("ARCHIVED_MERGED", "Archived (Merged)"),
        ("ARCHIVED_MOVED", "Archived (Moved)"),
        ("DISSOLVED", "Dissolved"),
    ]
    CLASS_CHOICES = [
        ("URBAN", "Urban"),
        ("RURAL", "Rural"),
        ("UNCLASSIFIED", "Unclassified"),
    ]

    geo_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.RESTRICT, related_name="children")
    geo_level = models.CharField(max_length=25, choices=LEVEL_CHOICES)
    psgc_code = models.CharField(max_length=10, db_index=True)
    correspondence_code = models.CharField(max_length=15, blank=True, default="")
    name = models.CharField(max_length=160)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="ACTIVE")
    urban_rural_class = models.CharField(max_length=15, choices=CLASS_CHOICES, default="UNCLASSIFIED")
    income_class = models.CharField(max_length=30, blank=True, default="")
    population_2024 = models.PositiveIntegerField(null=True, blank=True)
    is_capital = models.BooleanField(default=False)
    is_special_geo_unit = models.BooleanField(default=False)
    legacy_tenant_code = models.CharField(max_length=50, blank=True, default="", db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "geographic_units"
        constraints = [
            models.UniqueConstraint(fields=["psgc_code"], condition=Q(status="ACTIVE"), name="uq_active_psgc_code"),
        ]

    def __str__(self):
        return f"{self.name} ({self.psgc_code})"

class GeoLineage(models.Model):
    lineage_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    action_type = models.CharField(max_length=30)
    source_geo_ids = models.JSONField(default=list)
    target_geo_ids = models.JSONField(default=list)
    old_psgc = models.CharField(max_length=10, blank=True, default="")
    new_psgc = models.CharField(max_length=10, blank=True, default="")
    old_parent_id = models.UUIDField(null=True, blank=True)
    new_parent_id = models.UUIDField(null=True, blank=True)
    actor_user_id = models.IntegerField(null=True, blank=True)
    legal_reference = models.CharField(max_length=180, blank=True, default="")
    notes = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "geo_lineage"

class GeoAlias(models.Model):
    alias_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    geo = models.ForeignKey(GeographicUnit, on_delete=models.CASCADE, related_name="aliases")
    previous_name = models.CharField(max_length=160)
    previous_psgc = models.CharField(max_length=10, blank=True, default="")
    retired_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "geo_aliases"

def generate_next_psgc(parent, target_level: str) -> str:
    all_codes = set(GeographicUnit.objects.values_list("psgc_code", flat=True))
    all_codes.update(GeoLineage.objects.exclude(old_psgc="").values_list("old_psgc", flat=True))
    all_codes.update(GeoLineage.objects.exclude(new_psgc="").values_list("new_psgc", flat=True))
    if target_level == "REGION":
        for rr in range(1, 100):
            cand = f"{rr:02d}00000000"
            if cand not in all_codes:
                return cand
        raise ValueError("Exhausted Region PSGC space.")
    if not parent:
        raise ValueError(f"Parent required for {target_level}.")
    rr, ppp, mm = parent.psgc_code[:2], parent.psgc_code[2:5], parent.psgc_code[5:7]
    if target_level == "PROVINCE":
        for seq in range(1, 300):
            cand = f"{rr}{seq:03d}00000"
            if cand not in all_codes:
                return cand
    elif target_level in ("HUC", "ICC"):
        start, end = (801, 900) if rr == "13" else (301, 800)
        for seq in range(start, end):
            cand = f"{rr}{seq:03d}00000"
            if cand not in all_codes:
                return cand
    elif target_level in ("COMPONENT_CITY", "MUNICIPALITY", "SUB_MUNICIPALITY"):
        for seq in range(1, 100):
            cand = f"{rr}{ppp}{seq:02d}000"
            if cand not in all_codes:
                return cand
    elif target_level == "BARANGAY":
        for seq in range(1, 1000):
            cand = f"{rr}{ppp}{mm}{seq:03d}"
            if cand not in all_codes:
                return cand
    raise ValueError(f"Unable to allocate unique 10-digit PSGC for {target_level}")

def _cascade_descendant_psgc(unit: GeographicUnit, old_prefix: str, new_prefix: str):
    plen = len(old_prefix)
    for child in GeographicUnit.objects.filter(parent=unit, status="ACTIVE"):
        if child.psgc_code.startswith(old_prefix):
            child.psgc_code = new_prefix + child.psgc_code[plen:]
            child.save(update_fields=["psgc_code", "updated_at"])
        _cascade_descendant_psgc(child, old_prefix, new_prefix)

@transaction.atomic
def split_unit(source_geo_id, new_names: list, retain_mother: bool = True, actor_user_id=None, legal_ref=""):
    mother = GeographicUnit.objects.select_for_update().get(geo_id=source_geo_id, status="ACTIVE")
    created, target_ids = [], []
    if retain_mother:
        target_ids.append(str(mother.geo_id))
    else:
        mother.status = "ARCHIVED_SPLIT"
        mother.save(update_fields=["status", "updated_at"])
    for raw in new_names:
        nm = raw.strip()
        if not nm:
            continue
        ch = GeographicUnit.objects.create(
            parent=mother.parent, geo_level=mother.geo_level,
            psgc_code=generate_next_psgc(mother.parent, mother.geo_level),
            name=nm, status="ACTIVE", urban_rural_class=mother.urban_rural_class,
        )
        created.append(ch)
        target_ids.append(str(ch.geo_id))
    GeoLineage.objects.create(
        action_type="SPLIT", source_geo_ids=[str(mother.geo_id)], target_geo_ids=target_ids,
        old_psgc=mother.psgc_code, new_psgc=created[0].psgc_code if created else mother.psgc_code,
        old_parent_id=mother.parent_id, new_parent_id=mother.parent_id,
        actor_user_id=actor_user_id, legal_reference=legal_ref,
        notes=f"Split {mother.name} into {', '.join(u.name for u in created)}",
    )
    return created

@transaction.atomic
def merge_units(source_geo_ids: list, target_name: str, surviving_geo_id=None, actor_user_id=None, legal_ref=""):
    sources = list(GeographicUnit.objects.select_for_update().filter(geo_id__in=source_geo_ids, status="ACTIVE"))
    if len(sources) < 2:
        raise ValueError("Merging requires at least 2 active units.")
    base = sources[0]
    if surviving_geo_id:
        surv = next(u for u in sources if str(u.geo_id) == str(surviving_geo_id))
        if surv.name != target_name.strip():
            GeoAlias.objects.create(geo=surv, previous_name=surv.name, previous_psgc=surv.psgc_code)
            surv.name = target_name.strip()
            surv.save(update_fields=["name", "updated_at"])
    else:
        surv = GeographicUnit.objects.create(
            parent=base.parent, geo_level=base.geo_level,
            psgc_code=generate_next_psgc(base.parent, base.geo_level),
            name=target_name.strip(), status="ACTIVE", urban_rural_class=base.urban_rural_class,
        )
    for u in sources:
        if u.geo_id == surv.geo_id:
            continue
        for ch in GeographicUnit.objects.filter(parent=u, status="ACTIVE"):
            ch.parent = surv
            ch.psgc_code = surv.psgc_code[:7] + ch.psgc_code[7:]
            ch.save(update_fields=["parent", "psgc_code", "updated_at"])
        u.status = "ARCHIVED_MERGED"
        u.save(update_fields=["status", "updated_at"])
        GeoAlias.objects.create(geo=surv, previous_name=u.name, previous_psgc=u.psgc_code)
    GeoLineage.objects.create(
        action_type="MERGE", source_geo_ids=[str(u.geo_id) for u in sources], target_geo_ids=[str(surv.geo_id)],
        old_psgc=",".join(u.psgc_code for u in sources), new_psgc=surv.psgc_code,
        old_parent_id=base.parent_id, new_parent_id=surv.parent_id,
        actor_user_id=actor_user_id, legal_reference=legal_ref,
        notes=f"Merged {len(sources)} units into {surv.name}",
    )
    return surv

@transaction.atomic
def move_unit(geo_id, new_parent_id, actor_user_id=None, legal_ref=""):
    unit = GeographicUnit.objects.select_for_update().get(geo_id=geo_id, status="ACTIVE")
    new_parent = GeographicUnit.objects.select_for_update().get(geo_id=new_parent_id, status="ACTIVE")
    old_parent_id, old_psgc = unit.parent_id, unit.psgc_code
    new_psgc = generate_next_psgc(new_parent, unit.geo_level)
    unit.parent, unit.psgc_code = new_parent, new_psgc
    unit.save(update_fields=["parent", "psgc_code", "updated_at"])
    plen = 2 if unit.geo_level in ("PROVINCE", "HUC", "ICC") else (5 if unit.geo_level in ("COMPONENT_CITY", "MUNICIPALITY") else 7)
    _cascade_descendant_psgc(unit, old_psgc[:plen], new_psgc[:plen])
    GeoLineage.objects.create(
        action_type="MOVE", source_geo_ids=[str(unit.geo_id)], target_geo_ids=[str(unit.geo_id)],
        old_psgc=old_psgc, new_psgc=new_psgc, old_parent_id=old_parent_id, new_parent_id=new_parent.geo_id,
        actor_user_id=actor_user_id, legal_reference=legal_ref,
        notes=f"Moved {unit.name} to {new_parent.name} ({old_psgc} -> {new_psgc})",
    )
    return unit

@transaction.atomic
def change_unit_level(geo_id, new_level: str, target_province_id=None, actor_user_id=None, legal_ref=""):
    unit = GeographicUnit.objects.select_for_update().get(geo_id=geo_id, status="ACTIVE")
    old_level, old_psgc, old_parent_id = unit.geo_level, unit.psgc_code, unit.parent_id
    if old_level == "PROVINCE" or new_level == "PROVINCE":
        raise ValueError("Provinces cannot be converted via LGU level change.")
    if new_level in ("HUC", "ICC"):
        region = unit.parent if unit.parent.geo_level == "REGION" else unit.parent.parent
        new_psgc = generate_next_psgc(region, new_level)
        unit.parent, unit.geo_level, unit.psgc_code = region, new_level, new_psgc
        unit.save(update_fields=["parent", "geo_level", "psgc_code", "updated_at"])
        _cascade_descendant_psgc(unit, old_psgc[:7], new_psgc[:7])
    elif old_level in ("HUC", "ICC") and new_level in ("COMPONENT_CITY", "MUNICIPALITY"):
        prov = GeographicUnit.objects.select_for_update().get(geo_id=target_province_id, geo_level="PROVINCE", status="ACTIVE")
        new_psgc = generate_next_psgc(prov, new_level)
        unit.parent, unit.geo_level, unit.psgc_code = prov, new_level, new_psgc
        unit.save(update_fields=["parent", "geo_level", "psgc_code", "updated_at"])
        _cascade_descendant_psgc(unit, old_psgc[:7], new_psgc[:7])
    else:
        unit.geo_level = new_level
        unit.save(update_fields=["geo_level", "updated_at"])
        new_psgc = old_psgc
    GeoLineage.objects.create(
        action_type="UPGRADE" if new_level in ("HUC", "ICC", "COMPONENT_CITY") else "DOWNGRADE",
        source_geo_ids=[str(unit.geo_id)], target_geo_ids=[str(unit.geo_id)],
        old_psgc=old_psgc, new_psgc=new_psgc, old_parent_id=old_parent_id, new_parent_id=unit.parent_id,
        actor_user_id=actor_user_id, legal_reference=legal_ref,
        notes=f"Changed {unit.name}: {old_level} -> {new_level} ({old_psgc} -> {new_psgc})",
    )
    return unit

def import_psgc_excel(xlsx_path: str) -> dict:
    import openpyxl
    from governance.models import BarangayTenant
    wb = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)
    ws = wb["PSGC"]
    rows_raw = []
    lmap = {"Reg": "REGION", "Prov": "PROVINCE", "Mun": "MUNICIPALITY", "SubMun": "SUB_MUNICIPALITY", "Bgy": "BARANGAY"}
    for idx, r in enumerate(ws.iter_rows(values_only=True)):
        if idx == 0 or not r or len(r) < 5:
            continue
        code, name, g_raw = str(r[1] or "").strip(), str(r[2] or "").strip(), str(r[4] or "").strip()
        if len(code) != 10 or not code.isdigit() or not name:
            continue
        c_cls = str(r[6] or "").strip().upper()
        lvl = ("HUC" if c_cls == "HUC" else ("ICC" if c_cls == "ICC" else "COMPONENT_CITY")) if g_raw == "City" else lmap.get(g_raw)
        if not lvl:
            continue
        ur_raw = str(r[8] or "").strip().upper()
        ur_cls = "URBAN" if ur_raw == "U" else ("RURAL" if ur_raw == "R" else "UNCLASSIFIED")
        pop = int(r[9]) if isinstance(r[9], (int, float)) else None
        is_cap = (str(r[11] or "").strip().lower() == "capital") if len(r) > 11 else False
        rows_raw.append((code, name, str(r[3] or "").strip(), lvl, str(r[5] or "").strip(), str(r[7] or "").strip(), ur_cls, pop, is_cap))
    wb.close()

    existing = set(GeographicUnit.objects.values_list("psgc_code", flat=True))
    c2u = {u.psgc_code: u for u in GeographicUnit.objects.filter(status="ACTIVE")}
    live_t = {b.name.replace("Barangay ", "").strip().lower(): b.tenant_code for b in BarangayTenant.objects.all()}
    aliases = []

    for pass_lvls, par_fn, bsz in [
        (("REGION",), lambda c: None, 500),
        (("PROVINCE", "HUC", "ICC"), lambda c: c2u.get(c[:2] + "00000000"), 500),
        (("COMPONENT_CITY", "MUNICIPALITY"), lambda c: c2u.get(c[:5] + "00000") or c2u.get(c[:2] + "00000000"), 500),
        (("SUB_MUNICIPALITY",), lambda c: c2u.get(c[:5] + "00000") or c2u.get(c[:2] + "00000000"), 500),
        (("BARANGAY",), lambda c: c2u.get(c[:7] + "000") or c2u.get(c[:5] + "00000"), 1000),
    ]:
        batch = []
        for code, name, corr, lvl, old_nm, inc_cls, ur_cls, pop, is_cap in rows_raw:
            if lvl not in pass_lvls or code in existing:
                continue
            par = par_fn(code)
            if lvl != "REGION" and not par:
                continue
            leg = live_t.get(name.lower(), "") if (lvl == "BARANGAY" and par and "cabanatuan" in par.name.lower()) else ""
            u = GeographicUnit(geo_id=uuid.uuid4(), parent=par, geo_level=lvl, psgc_code=code, correspondence_code=corr, name=name, urban_rural_class=ur_cls, income_class=inc_cls, population_2024=pop, is_capital=is_cap, is_special_geo_unit=(lvl == "SUB_MUNICIPALITY" or code[:5] == "19999"), legacy_tenant_code=leg)
            batch.append(u)
            c2u[code] = u
            if old_nm:
                aliases.append(GeoAlias(geo=u, previous_name=old_nm[:160], previous_psgc=code))
        GeographicUnit.objects.bulk_create(batch, batch_size=bsz)

    if aliases:
        GeoAlias.objects.bulk_create(aliases, batch_size=1000)
    return {"total_units": GeographicUnit.objects.count(), "aliases": GeoAlias.objects.count()}

def ensure_psgc_seeded():
    import os, gzip, json, gc
    if GeographicUnit.objects.exists():
        return
    gz_path = os.path.join(os.path.dirname(__file__), "data", "psgc_q3_2026.json.gz")
    if not os.path.exists(gz_path):
        return
    with gzip.open(gz_path, "rt", encoding="utf-8") as f:
        payload = json.load(f)
    units = payload.get("units", [])
    aliases = payload.get("aliases", [])
    by_id = {}
    objs = []
    for u in units:
        obj = GeographicUnit(
            geo_id=uuid.UUID(u["geo_id"]),
            parent_id=uuid.UUID(u["parent_id"]) if u.get("parent_id") else None,
            geo_level=u["geo_level"],
            psgc_code=u["psgc_code"],
            correspondence_code=u.get("correspondence_code", ""),
            name=u["name"],
            urban_rural_class=u.get("urban_rural_class", "UNCLASSIFIED"),
            income_class=u.get("income_class", ""),
            population_2024=u.get("population_2024"),
            is_capital=bool(u.get("is_capital")),
            is_special_geo_unit=bool(u.get("is_special_geo_unit")),
            legacy_tenant_code=u.get("legacy_tenant_code", ""),
        )
        objs.append(obj)
        by_id[u["geo_id"]] = obj
    lvl_order = {"REGION": 0, "PROVINCE": 1, "HUC": 1, "ICC": 1, "COMPONENT_CITY": 2, "MUNICIPALITY": 2, "SUB_MUNICIPALITY": 3, "BARANGAY": 4}
    objs.sort(key=lambda o: lvl_order.get(o.geo_level, 9))
    GeographicUnit.objects.bulk_create(objs, batch_size=1000, ignore_conflicts=True)
    if aliases:
        GeoAlias.objects.bulk_create([GeoAlias(geo_id=uuid.UUID(a["geo_id"]), previous_name=a["previous_name"], previous_psgc=a.get("previous_psgc", "")) for a in aliases if a["geo_id"] in by_id], batch_size=1000, ignore_conflicts=True)
    del payload, units, aliases, objs, by_id
    gc.collect()

def api_geo_children(request):
    from django.http import JsonResponse
    from django.db.models import Count, Q
    from governance.models import BarangayTenant
    from citizens.models import CitizenProfile
    from documents.models import CertificateRequest
    from blotter.models import BlotterCase
    ensure_psgc_seeded()
    parent_id = (request.GET.get("parent_id") or "").strip()
    q = (request.GET.get("q") or "").strip()
    qs = GeographicUnit.objects.filter(status="ACTIVE").annotate(child_count=Count("children", filter=Q(children__status="ACTIVE")))
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(psgc_code__startswith=q) | Q(aliases__previous_name__icontains=q)).distinct()[:60]
    elif parent_id:
        qs = qs.filter(parent_id=parent_id).order_by("psgc_code", "name")
    else:
        qs = qs.filter(parent__isnull=True, geo_level="REGION").order_by("psgc_code")

    active_t_codes = set(BarangayTenant.objects.filter(Q(staff_profiles__is_term_active=True) | Q(citizens__status="ACTIVE_RESIDENT")).distinct().values_list("tenant_code", flat=True))
    live_psgcs = list(GeographicUnit.objects.filter(status="ACTIVE", legacy_tenant_code__in=active_t_codes).values_list("psgc_code", flat=True))
    items = []
    for u in qs:
        old_names = list(u.aliases.values_list("previous_name", flat=True)[:3])
        is_live = bool(u.legacy_tenant_code and u.legacy_tenant_code in active_t_codes)
        if not is_live and u.geo_level != "BARANGAY":
            plen = 2 if u.geo_level == "REGION" else (5 if u.geo_level in ("PROVINCE", "HUC", "ICC") else 7)
            is_live = any(code.startswith(u.psgc_code[:plen]) for code in live_psgcs)
        item = {
            "geo_id": str(u.geo_id),
            "parent_id": str(u.parent_id) if u.parent_id else None,
            "geo_level": u.geo_level,
            "level_label": u.get_geo_level_display(),
            "psgc_code": u.psgc_code,
            "name": u.name,
            "urban_rural": u.urban_rural_class,
            "income_class": u.income_class,
            "pop_2024": u.population_2024,
            "is_capital": u.is_capital,
            "is_special": u.is_special_geo_unit,
            "child_count": u.child_count,
            "old_names": old_names,
            "is_live": is_live,
            "tenant_code": u.legacy_tenant_code,
        }
        if u.geo_level == "BARANGAY" and is_live:
            bt = BarangayTenant.objects.filter(tenant_code=u.legacy_tenant_code).first()
            if bt:
                c_qs = CitizenProfile.objects.filter(barangay=bt, status="ACTIVE_RESIDENT")
                item["live_stats"] = {
                    "residents": c_qs.count(),
                    "households": c_qs.exclude(household_id__isnull=True).values("household_id").distinct().count(),
                    "male": c_qs.filter(sex="MALE").count(),
                    "female": c_qs.filter(sex="FEMALE").count(),
                    "voters": c_qs.filter(is_registered_voter=True).count(),
                    "seniors": c_qs.filter(is_senior_citizen=True).count(),
                    "pwds": c_qs.filter(is_pwd=True).count(),
                    "certs": CertificateRequest.objects.filter(barangay=bt).count(),
                    "blotters": BlotterCase.objects.filter(barangay=bt).count(),
                    "puroks": list(c_qs.values("purok").annotate(cnt=Count("id"), vtr=Count("id", filter=Q(is_registered_voter=True)), snr=Count("id", filter=Q(is_senior_citizen=True))).order_by("purok")),
                }
        items.append(item)
    return JsonResponse({"ok": True, "items": items})

def geo_restructure_action(request):
    from django.shortcuts import redirect
    from django.core.cache import cache
    if request.method != "POST" or not request.user.is_authenticated:
        return redirect("/")
    tier = (request.POST.get("tier") or "DILG").strip()
    op = (request.POST.get("op") or "").strip().upper()
    legal_ref = (request.POST.get("legal_ref") or "").strip()
    try:
        if op == "SPLIT":
            src = request.POST.get("source_geo_id")
            names = [n.strip() for n in (request.POST.get("new_names") or "").split(",") if n.strip()]
            retain = request.POST.get("retain_mother") == "1"
            created = split_unit(src, names, retain_mother=retain, actor_user_id=request.user.id, legal_ref=legal_ref)
            request.session["dilg_action_notice"] = f"PSGC Split completed: {len(created)} new unit(s) created with sequential 10-digit PSGC codes."
        elif op == "MERGE":
            src_ids = [x.strip() for x in (request.POST.get("source_geo_ids") or "").split(",") if x.strip()]
            t_name = (request.POST.get("target_name") or "").strip()
            surv_id = (request.POST.get("surviving_geo_id") or "").strip() or None
            surv = merge_units(src_ids, t_name, surviving_geo_id=surv_id, actor_user_id=request.user.id, legal_ref=legal_ref)
            request.session["dilg_action_notice"] = f"PSGC Merge completed into {surv.name} ({surv.psgc_code}); absorbed units archived."
        elif op == "MOVE":
            src = request.POST.get("source_geo_id")
            new_par = request.POST.get("new_parent_id")
            u = move_unit(src, new_par, actor_user_id=request.user.id, legal_ref=legal_ref)
            request.session["dilg_action_notice"] = f"Boundary Transfer completed: {u.name} moved to {u.parent.name} ({u.psgc_code}) with recursive descendant cascade."
        elif op == "LEVEL_CHANGE":
            src = request.POST.get("source_geo_id")
            nlvl = request.POST.get("new_level")
            tprov = (request.POST.get("target_province_id") or "").strip() or None
            u = change_unit_level(src, nlvl, target_province_id=tprov, actor_user_id=request.user.id, legal_ref=legal_ref)
            request.session["dilg_action_notice"] = f"Classification updated: {u.name} is now {u.get_geo_level_display()} ({u.psgc_code})."
        elif op == "RENAME":
            src = request.POST.get("source_geo_id")
            n_name = (request.POST.get("new_name") or "").strip()
            u = GeographicUnit.objects.get(geo_id=src, status="ACTIVE")
            old_n = u.name
            GeoAlias.objects.create(geo=u, previous_name=old_n, previous_psgc=u.psgc_code)
            u.name = n_name
            u.save(update_fields=["name", "updated_at"])
            GeoLineage.objects.create(action_type="RENAME", source_geo_ids=[str(u.geo_id)], target_geo_ids=[str(u.geo_id)], old_psgc=u.psgc_code, new_psgc=u.psgc_code, old_parent_id=u.parent_id, new_parent_id=u.parent_id, actor_user_id=request.user.id, legal_reference=legal_ref, notes=f"Renamed {old_n} -> {n_name}")
            request.session["dilg_action_notice"] = f"Renamed '{old_n}' to '{n_name}' and archived previous name in GeoAlias."
        elif op == "URBAN_RURAL":
            src = request.POST.get("source_geo_id")
            ur = request.POST.get("urban_rural_class")
            u = GeographicUnit.objects.get(geo_id=src, status="ACTIVE")
            u.urban_rural_class = ur
            u.save(update_fields=["urban_rural_class", "updated_at"])
            request.session["dilg_action_notice"] = f"Updated {u.name} ({u.psgc_code}) classification to {ur}."
        elif op == "CREATE":
            par_id = (request.POST.get("parent_id") or "").strip() or None
            lvl = request.POST.get("geo_level")
            nm = (request.POST.get("name") or "").strip()
            par = GeographicUnit.objects.get(geo_id=par_id) if par_id else None
            code = generate_next_psgc(par, lvl)
            u = GeographicUnit.objects.create(parent=par, geo_level=lvl, psgc_code=code, name=nm, status="ACTIVE")
            GeoLineage.objects.create(action_type="CREATE", source_geo_ids=[], target_geo_ids=[str(u.geo_id)], new_psgc=code, new_parent_id=par_id, actor_user_id=request.user.id, legal_reference=legal_ref, notes=f"Created {nm} ({code})")
            request.session["dilg_action_notice"] = f"Created {nm} ({code}) with collision-free 10-digit PSGC."
        cache.clear()
    except Exception as exc:
        request.session["dilg_action_error"] = f"PSGC Engine Error: {exc}"
    return redirect(f"/?tier={tier}")
