from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import HttpResponseForbidden, Http404
from django.shortcuts import render, redirect
from django.views.decorators.cache import never_cache
from .models import BarangayStaffProfile
from documents.models import CertificateRequest
from blotter.models import BlotterCase
from treasury.models import OfficialReceipt
from audit_analytics.models import SystemAuditLog


@login_required(login_url="/login/")
@never_cache
def certificate_assess_page(request, cert_id):
    sp = getattr(request.user, "staff_profile", None)
    j_level = getattr(sp, "jurisdiction_level", "BARANGAY") if sp else ("DILG" if request.user.is_superuser else "BARANGAY")
    if j_level != "BARANGAY" and not request.user.is_superuser:
        return HttpResponseForbidden("Access Restricted: Barangay Secretary / Tier 1 Official account required.")
    qs = CertificateRequest.objects.select_related("citizen__household", "barangay", "assigned_councilor")
    if sp and sp.barangay_id and not request.user.is_superuser:
        qs = qs.filter(barangay_id=sp.barangay_id)
    cert = qs.filter(id=cert_id).first()
    if not cert:
        raise Http404("Certificate request not found in your Barangay.")
    brgy = cert.barangay
    cit = cert.citizen
    actor_name = sp.full_name if sp else (request.user.get_full_name() or request.user.username)
    actor_role = sp.get_role_display() if sp else "System Administrator"
    notice = request.session.pop("bioas_cert_assess_notice", "")

    blotters = list(
        BlotterCase.objects.filter(barangay=brgy).filter(
            Q(respondent_name__icontains=cit.last_name) | Q(complainant_name__icontains=cit.last_name)
        ).order_by("-id")[:20]
    )
    blocking_blotters = [b for b in blotters if getattr(b, "blocks_clearance", False) or getattr(b, "status", "") in ("ACTIVE", "PENDING", "MEDIATION", "HEARING")]
    past_certs = list(CertificateRequest.objects.filter(barangay=brgy, citizen=cit).exclude(id=cert.id).order_by("-id")[:20])
    past_ors = list(OfficialReceipt.objects.filter(barangay=brgy, payor_name__icontains=cit.last_name).order_by("-id")[:15])
    hh_members = list(cit.household.members.all()[:15]) if getattr(cit, "household", None) else []
    resubmission_docs = list(cit.repository_docs.filter(document_title__icontains=cert.control_number).order_by("-id")[:10]) if hasattr(cit, "repository_docs") else []
    councilors = list(BarangayStaffProfile.objects.filter(barangay=brgy, role="COUNCILOR", is_term_active=True, approval_status="ACTIVE"))

    if request.method == "POST":
        dec = request.POST.get("assess_decision", "VERIFY_FORWARD")
        cert.assessment_tags = CertificateRequest.merge_dedup_tags(
            request.POST.getlist("check_tags"),
            request.POST.get("custom_tags", "")
        )
        cert.assessment_remarks = request.POST.get("assessment_remarks", "").strip()
        cert.assessed_by = actor_name
        if dec == "RETURN_CORRECTION":
            cert.status = "RETURNED_FOR_CORRECTION"
            cert.hold_or_delay_reason = cert.assessment_remarks or "Missing or incomplete supporting documents ? please review and resubmit in Citizen Portal."
            cert.save(update_fields=["assessment_tags", "assessment_remarks", "assessed_by", "status", "hold_or_delay_reason"])
            SystemAuditLog.objects.create(barangay=brgy, action_type="CERT_RETURNED_CITIZEN_MIRROR", actor_name=actor_name, actor_role=actor_role, reference_code=cert.control_number, details=f"Returned {cert.control_number} to Citizen Portal: {cert.hold_or_delay_reason}")
            request.session["bioas_cert_assess_notice"] = f"Mirrored to Citizen Portal: {cert.control_number} marked as Returned for Correction / Missing Docs."
        elif dec == "DEROGATORY_HOLD":
            cert.status = "REJECTED_HOLD"
            cert.hold_or_delay_reason = cert.assessment_remarks or "Pending KP Mediation / Unsettled Lupon Case Hold"
            cert.save(update_fields=["assessment_tags", "assessment_remarks", "assessed_by", "status", "hold_or_delay_reason"])
            SystemAuditLog.objects.create(barangay=brgy, action_type="CERT_DEROGATORY_HOLD", actor_name=actor_name, actor_role=actor_role, reference_code=cert.control_number, details=f"Placed {cert.control_number} on KP Mediation Hold: {cert.hold_or_delay_reason}")
            request.session["bioas_cert_assess_notice"] = f"KP Mediation Hold Recorded & Mirrored to Citizen Portal for {cert.control_number}."
        else:
            ov_icn = request.POST.get("override_icn", "").strip().upper()
            if blocking_blotters and not ov_icn:
                request.session["bioas_cert_assess_notice"] = f"Blocked: {cit.full_name} has {len(blocking_blotters)} active/pending blotter match(es). Enter a valid Walk-In Incident Control Number (ICN) to authorize clearance override."
                return redirect(request.get_full_path())
            if blocking_blotters and ov_icn:
                cert.assessment_tags = CertificateRequest.merge_dedup_tags(cert.assessment_tags, f"ICN Hit Override: {ov_icn}")
                SystemAuditLog.objects.create(barangay=brgy, action_type="CERT_BLOTTER_ICN_OVERRIDE", actor_name=actor_name, actor_role=actor_role, reference_code=ov_icn, details=f"Authorized clearance override for {cert.control_number} ({cit.full_name}) despite blotter hit via ICN {ov_icn}: {cert.assessment_remarks}")
            cid = request.POST.get("assigned_councilor_id", "").strip()
            cert.assigned_councilor = BarangayStaffProfile.objects.filter(barangay=brgy, id=cid).first() if cid else cert.assigned_councilor
            try:
                f_val = float(request.POST.get("assessed_fee", cert.fee_amount) or 0)
            except Exception:
                f_val = float(cert.fee_amount or 0)
            cert.fee_amount = max(0.0, f_val)
            cert.is_fee_exempt = (cert.fee_amount <= 0)
            cert.hold_or_delay_reason = ""
            cert.status = "PENDING_OR"
            fee_lbl = "?0.00 / Exempt ? subject to Treasurer Fee Check" if cert.fee_amount <= 0 else f"?{cert.fee_amount:.2f}"
            msg = f"Verified & Mirrored to Citizen Portal: {cert.control_number} routed uniformly to Treasurer Fee/OR Queue ({fee_lbl})."
            cert.save(update_fields=["assessment_tags", "assessment_remarks", "assessed_by", "assigned_councilor", "fee_amount", "is_fee_exempt", "hold_or_delay_reason", "status"])
            SystemAuditLog.objects.create(barangay=brgy, action_type="CERT_360_ASSESSED", actor_name=actor_name, actor_role=actor_role, reference_code=cert.control_number, details=msg)
            request.session["bioas_cert_assess_notice"] = msg
        return redirect(request.get_full_path())

    return render(request, "governance/certificate_assess.html", {
        "cert": cert, "cit": cit, "brgy": brgy, "actor_name": actor_name, "actor_role": actor_role,
        "notice": notice, "blotters": blotters, "blocking_blotters": blocking_blotters,
        "past_certs": past_certs, "past_ors": past_ors, "hh_members": hh_members, "councilors": councilors, "resubmission_docs": resubmission_docs,
    })
