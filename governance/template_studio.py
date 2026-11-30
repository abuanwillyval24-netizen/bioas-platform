import json
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import render, redirect
from django.utils import timezone
from django.views.decorators.cache import never_cache
from .models import BarangayTenant, OfficialFormTemplate
from audit_analytics.models import SystemAuditLog

LAYOUT_META_MARKER = "<!--BIOAS_LAYOUT:"

def parse_template_layout(raw_body):
    meta = {"align": "justify", "font_pt": "12", "line_height": "1.8", "sig_align": "right", "header_sub": "OFFICE OF THE PUNONG BARANGAY", "show_qr_footer": "1"}
    text = raw_body or ""
    if text.startswith(LAYOUT_META_MARKER) and "-->" in text:
        end = text.find("-->")
        try:
            meta.update(json.loads(text[len(LAYOUT_META_MARKER):end]))
        except Exception:
            pass
        text = text[end + 3:].lstrip("\r\n")
    return meta, text

def pack_template_layout(meta, clean_body):
    return f"{LAYOUT_META_MARKER}{json.dumps(meta)}-->\n{clean_body.strip()}"

@login_required(login_url="/login/")
@never_cache
def template_studio_page(request, tpl_id):
    sp = getattr(request.user, "staff_profile", None)
    qs = OfficialFormTemplate.objects.select_related("barangay__city_municipality__province")
    if sp and sp.barangay_id and not request.user.is_superuser:
        qs = qs.filter(barangay_id=sp.barangay_id)
    tpl = qs.filter(id=tpl_id).first()
    if not tpl:
        raise Http404("Template not found.")
    brgy = tpl.barangay
    actor_name = sp.full_name if sp else (request.user.get_full_name() or request.user.username)
    actor_role = sp.get_role_display() if sp else "System Administrator"
    notice = request.session.pop("bioas_tpl_studio_notice", "")
    if request.method == "POST":
        tpl.title = request.POST.get("title", tpl.title).strip() or tpl.title
        tpl.form_code = request.POST.get("form_code", tpl.form_code).strip().upper()
        tpl.category = request.POST.get("category", tpl.category).strip() or tpl.category
        tpl.description = request.POST.get("description", tpl.description).strip()
        meta = {
            "align": request.POST.get("align", "justify"),
            "font_pt": request.POST.get("font_pt", "12"),
            "line_height": request.POST.get("line_height", "1.8"),
            "sig_align": request.POST.get("sig_align", "right"),
            "header_sub": request.POST.get("header_sub", "OFFICE OF THE PUNONG BARANGAY").strip() or "OFFICE OF THE PUNONG BARANGAY",
            "show_qr_footer": "1" if request.POST.get("show_qr_footer") else "0",
        }
        clean_body = request.POST.get("clean_body", "")
        tpl.body_template = pack_template_layout(meta, clean_body)
        tpl.updated_by = actor_name
        tpl.save()
        SystemAuditLog.objects.create(barangay=brgy, action_type="FORM_TEMPLATE_UPDATED", actor_name=actor_name, actor_role=actor_role, reference_code=tpl.form_code or str(tpl.id), details=f"Configured A4 Document Studio layout for {tpl.title}")
        request.session["bioas_tpl_studio_notice"] = f"Saved A4 Document Studio configuration for {tpl.title}! All Citizen Portal & Walk-In prints for {tpl.form_code} will now auto-populate using this layout."
        return redirect(request.get_full_path())
    meta, clean_body = parse_template_layout(tpl.body_template)
    tags = ["{{citizen_name}}", "{{age}}", "{{sex}}", "{{civil_status}}", "{{purok}}", "{{address}}", "{{qr_id}}", "{{purpose}}", "{{control_number}}", "{{or_number}}", "{{fee_label}}", "{{issued_date}}", "{{signatory_name}}", "{{signatory_title}}", "{{barangay_name}}", "{{city_name}}", "{{province_name}}"]
    return render(request, "governance/template_studio.html", {"tpl": tpl, "brgy": brgy, "meta": meta, "clean_body": clean_body, "tags": tags, "notice": notice, "signatory_name": str(brgy.get_active_signatory()).upper(), "today_str": f"{timezone.localdate():%B %d, %Y}"})
