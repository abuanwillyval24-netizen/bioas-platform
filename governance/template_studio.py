import json, datetime
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import render, redirect
from django.utils import timezone
from django.views.decorators.cache import never_cache
from .models import BarangayTenant, OfficialFormTemplate
from audit_analytics.models import SystemAuditLog

LAYOUT_META_MARKER = "<!--BIOAS_LAYOUT:"

def parse_template_layout(raw_body):
    meta = {"align": "justify", "font_pt": "11.5", "line_height": "1.75", "sig_align": "dual", "header_sub": "OFFICE OF THE PUNONG BARANGAY", "show_qr_footer": "1", "show_applicant_box": "1", "validity_months": "6", "brgy_logo_uri": "", "city_logo_uri": ""}
    text = raw_body or ""
    if text.startswith(LAYOUT_META_MARKER) and "-->" in text:
        end = text.find("-->")
        try: meta.update(json.loads(text[len(LAYOUT_META_MARKER):end]))
        except Exception: pass
        text = text[end + 3:].lstrip("\r\n")
    return meta, text

def pack_template_layout(meta, clean_body):
    return f"{LAYOUT_META_MARKER}{json.dumps(meta)}-->\n{clean_body.strip()}"

def default_seals_svg(brgy_name, city_name, prov_name):
    b_svg = f"<svg width=84 height=84 viewBox=\"0 0 120 120\" xmlns=\"http://w3.org\"><circle cx=60 cy=60 r=56 fill=\"#fff\" stroke=\"#0f3460\" stroke-width=6/><circle cx=60 cy=60 r=47 fill=\"none\" stroke=\"#d4a017\" stroke-width=3/><circle cx=60 cy=60 r=33 fill=\"#0f3460\" stroke=\"#d4a017\" stroke-width=2.5/><text x=60 y=19 text-anchor=middle font-size=7.5 font-weight=bold fill=\"#0f3460\">{brgy_name.upper()[:18]}</text><text x=60 y=57 text-anchor=middle font-size=9 font-weight=bold fill=\"#fff\">OFFICIAL</text><text x=60 y=69 text-anchor=middle font-size=9 font-weight=bold fill=\"#fff\">SEAL</text><text x=60 y=106 text-anchor=middle font-size=7.2 font-weight=bold fill=\"#0f3460\">{city_name.upper()[:18]}</text></svg>"
    c_svg = f"<svg width=84 height=84 viewBox=\"0 0 120 120\" xmlns=\"http://w3.org\"><circle cx=60 cy=60 r=56 fill=\"#fff\" stroke=\"#7f1d1d\" stroke-width=6/><circle cx=60 cy=60 r=47 fill=\"none\" stroke=\"#d4a017\" stroke-width=3/><circle cx=60 cy=60 r=33 fill=\"#7f1d1d\" stroke=\"#d4a017\" stroke-width=2.5/><text x=60 y=19 text-anchor=middle font-size=7.2 font-weight=bold fill=\"#7f1d1d\">CITY / MUNICIPALITY</text><text x=60 y=57 text-anchor=middle font-size=9 font-weight=bold fill=\"#fff\">OFFICIAL</text><text x=60 y=69 text-anchor=middle font-size=9 font-weight=bold fill=\"#fff\">SEAL</text><text x=60 y=106 text-anchor=middle font-size=7.5 font-weight=bold fill=\"#7f1d1d\">{prov_name.upper()[:18]}</text></svg>"
    return b_svg, c_svg

@login_required(login_url="/login/")
@never_cache
def template_studio_page(request, tpl_id):
    sp = getattr(request.user, "staff_profile", None)
    qs = OfficialFormTemplate.objects.select_related("barangay__city_municipality__province")
    if sp and sp.barangay_id and not request.user.is_superuser: qs = qs.filter(barangay_id=sp.barangay_id)
    tpl = qs.filter(id=tpl_id).first()
    if not tpl: raise Http404("Template not found.")
    brgy = tpl.barangay
    actor_name = sp.full_name if sp else (request.user.get_full_name() or request.user.username)
    actor_role = sp.get_role_display() if sp else "System Administrator"
    notice = request.session.pop("bioas_tpl_studio_notice", "")
    old_meta, _ = parse_template_layout(tpl.body_template)
    if request.method == "POST":
        tpl.title = request.POST.get("title", tpl.title).strip() or tpl.title
        tpl.form_code = request.POST.get("form_code", tpl.form_code).strip().upper()
        tpl.category = request.POST.get("category", tpl.category).strip() or tpl.category
        tpl.description = request.POST.get("description", tpl.description).strip()
        b_uri = request.POST.get("brgy_logo_uri", "").strip() or old_meta.get("brgy_logo_uri", "")
        c_uri = request.POST.get("city_logo_uri", "").strip() or old_meta.get("city_logo_uri", "")
        if request.POST.get("clear_brgy_logo") == "1": b_uri = ""
        if request.POST.get("clear_city_logo") == "1": c_uri = ""
        meta = {"align": request.POST.get("align", "justify"), "font_pt": request.POST.get("font_pt", "11.5"), "line_height": request.POST.get("line_height", "1.75"), "sig_align": request.POST.get("sig_align", "dual"), "header_sub": request.POST.get("header_sub", "OFFICE OF THE PUNONG BARANGAY").strip() or "OFFICE OF THE PUNONG BARANGAY", "show_qr_footer": "1" if request.POST.get("show_qr_footer") else "0", "show_applicant_box": "1" if request.POST.get("show_applicant_box") else "0", "validity_months": request.POST.get("validity_months", "6"), "brgy_logo_uri": b_uri, "city_logo_uri": c_uri}
        tpl.body_template = pack_template_layout(meta, request.POST.get("clean_body", ""))
        tpl.updated_by = actor_name
        tpl.save()
        SystemAuditLog.objects.create(barangay=brgy, action_type="FORM_TEMPLATE_UPDATED", actor_name=actor_name, actor_role=actor_role, reference_code=tpl.form_code or str(tpl.id), details=f"Configured official dual-seal Studio template for {tpl.title}")
        request.session["bioas_tpl_studio_notice"] = f"Saved official layout & seals for {tpl.title}! Citizen Portal & Walk-In requests for {tpl.form_code} will now auto-populate this layout when printed."
        return redirect(request.get_full_path())
    meta, clean_body = parse_template_layout(tpl.body_template)
    sec = brgy.staff_members.filter(role="SECRETARY", approval_status="ACTIVE").first() if hasattr(brgy, "staff_members") else None
    sec_name = sec.full_name.upper() if sec else "BARANGAY SECRETARY"
    b_svg, c_svg = default_seals_svg(brgy.name, brgy.city_municipality.name, brgy.city_municipality.province.name)
    tags = ["{{citizen_name}}", "{{age}}", "{{civil_status}}", "{{sex}}", "{{purok}}", "{{address}}", "{{qr_id}}", "{{purpose}}", "{{control_number}}", "{{or_number}}", "{{amount_paid}}", "{{issued_date}}", "{{issued_day_ordinal}}", "{{issued_month_year}}", "{{valid_until}}", "{{secretary_name}}", "{{signatory_name}}", "{{barangay_name}}", "{{city_name}}", "{{province_name}}"]
    today = timezone.localdate()
    valid_dt = today + datetime.timedelta(days=30 * int(meta.get("validity_months", "6") or 6))
    return render(request, "governance/template_studio.html", {"tpl": tpl, "brgy": brgy, "meta": meta, "clean_body": clean_body, "tags": tags, "notice": notice, "signatory_name": str(brgy.get_active_signatory()).upper(), "secretary_name": sec_name, "today_str": f"{today:%B %d, %Y}", "valid_until_str": f"{valid_dt:%B %d, %Y}", "b_svg": b_svg, "c_svg": c_svg})
