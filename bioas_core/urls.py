from governance.geo_engine import api_geo_children, geo_restructure_action
from governance.supervisory_auth import supervisory_login, activate_official_invite, download_inter_tier_vault, apply_seat_wizard, api_seat_occupancy, supervisory_seat_action, geo_change_action, download_seat_application_pdf, serve_seat_application_proof, update_supervisory_profile, download_profile_amendment_pdf, confirm_official_email
from citizens.views import protected_citizen_media_serve
from bioas_core.pwa_views import pwa_manifest, pwa_service_worker, pwa_icon, pwa_install_qr
from django.contrib import admin
from django.urls import path, re_path
from bioas_core.hybrid_sync import hybrid_sync_pull
from sk_youth.views import sk_portal
from governance.views import public_anonymous_report, update_staff_avatar
from django.conf import settings
from django.views.static import serve
from governance.views import command_dashboard, official_account_workspace, theme_settings, staff_login, staff_logout, api_icn_201_lookup, api_icn_verify
from governance.cert_assess_view import certificate_assess_page
from governance.blotter_assess_view import blotter_assess_page, blotter_annex_serve, blotter_print_page, blotter_merged_pdf, blotter_summon_pdf, blotter_cfa_pdf, blotter_settlement_pdf, blotter_resolution_pdf
from governance.template_studio import template_studio_page
from governance.portal_info import portal_info
from governance.staff_turnover import staff_roster_and_turnover, approve_staff_account, download_term_archive
from citizens.views import citizen_portal, citizen_home, approve_citizen, review_citizen_photo, update_report_status, citizen_docs_repository, citizen_201_inspect, citizen_proof_pdf, citizen_live_sync_api, citizen_account_recovery, citizen_reveal_secret_answer_api, citizen_verify_current_pw_api
from citizens.views import citizen_vault_upload, citizen_vault_scan_id, citizen_vault_serve, citizen_vault_delete, citizen_vault_export_pdf
from documents.views import issue_certificate_counter, print_certificate
from treasury.views import export_treasury_excel, issue_or_and_unlock

urlpatterns = [
    path("office/account/", official_account_workspace, name="official_account_workspace"),
    path("manifest.webmanifest", pwa_manifest, name="pwa_manifest"),
    path("service-worker.js", pwa_service_worker, name="pwa_service_worker"),
    path("pwa-icon/<int:size>.png", pwa_icon, name="pwa_icon"),
    path("pwa-install-qr.png", pwa_install_qr, name="pwa_install_qr"),
    path("admin/", admin.site.urls),
    path("login/", staff_login, name="staff_login"),
    path("supervisory-login/", supervisory_login, name="supervisory_login"),
    path("activate-official/<str:token>/", activate_official_invite, name="activate_official_invite"),
    path("confirm-official-email/<str:token>/", confirm_official_email, name="confirm_official_email"),
    path("apply-seat/", apply_seat_wizard, name="apply_seat_wizard"),
    path("api/seat-occupancy/", api_seat_occupancy, name="api_seat_occupancy"),
    path("supervisory-seat-action/", supervisory_seat_action, name="supervisory_seat_action"),
    path("api/geo-children/", api_geo_children, name="api_geo_children"),
    path("geo-restructure-action/", geo_restructure_action, name="geo_restructure_action"),
    path("seat-application-proof/<str:app_ref>/", serve_seat_application_proof, name="serve_seat_application_proof"),
    path("seat-application-pdf/<str:app_ref>/", download_seat_application_pdf, name="download_seat_application_pdf"),
    path("seat-application-pdf/<str:app_ref>/", download_seat_application_pdf, name="download_seat_application_pdf"),
    path("logout/", staff_logout, name="staff_logout"),
    path("portal-info/", portal_info, name="portal_info"),
    path("", command_dashboard, name="command_dashboard"),
    path("theme-settings/", theme_settings, name="theme_settings"),
    path("staff-roster/", staff_roster_and_turnover, name="staff_roster"),
    path("staff/update-avatar/", update_staff_avatar, name="update_staff_avatar"),
    path("staff-roster/approve/<int:profile_id>/<str:new_status>/", approve_staff_account, name="approve_staff"),
    path("staff-roster/archive/<int:archive_id>/", download_term_archive, name="download_term_archive"),
    path("portal/", citizen_portal, name="citizen_portal"),
    path("anonymous-report/", public_anonymous_report, name="public_anonymous_report"),
    path('recover-account/', citizen_account_recovery, name='citizen_account_recovery'),
    path("citizen-home/", citizen_home, name="citizen_home"),
    path("citizen/vault/scan-id/", citizen_vault_scan_id, name="citizen_vault_scan_id"),
    path("citizen/vault/upload/", citizen_vault_upload, name="citizen_vault_upload"),
    path("citizen/vault/serve/<int:item_id>/<str:side>/", citizen_vault_serve, name="citizen_vault_serve"),
    path("citizen/vault/delete/<int:item_id>/", citizen_vault_delete, name="citizen_vault_delete"),
    path("citizen/vault/export-pdf/", citizen_vault_export_pdf, name="citizen_vault_export_pdf"),
    path("citizen/api/reveal-secret-answer/", citizen_reveal_secret_answer_api, name="citizen_reveal_secret_answer_api"),
    path("citizen/api/verify-current-password/", citizen_verify_current_pw_api, name="citizen_verify_current_pw_api"),
    path("citizen/api/live-sync/", citizen_live_sync_api, name="citizen_live_sync_api"),
    path("sk-portal/", sk_portal, name="sk_portal"),
    path("citizen-docs/<str:qr_id>/", citizen_docs_repository, name="citizen_docs_repository"),
    path("citizen-inspect/<int:citizen_id>/", citizen_201_inspect, name="citizen_201_inspect"),
    path("citizen-proof/<int:citizen_id>/", citizen_proof_pdf, name="citizen_proof_pdf"),
    path("approve-citizen/<int:citizen_id>/", approve_citizen, name="approve_citizen"),
    path("citizen-photo-review/<int:citizen_id>/", review_citizen_photo, name="review_citizen_photo"),
    path("report-status/<int:report_id>/<str:new_status>/", update_report_status, name="update_report_status"),
    path("issue-certificate/", issue_certificate_counter, name="issue_certificate_counter"),
    path("certificate-assess/<int:cert_id>/", certificate_assess_page, name="certificate_assess_page"),
    path("blotter-assess/<int:blotter_id>/", blotter_assess_page, name="blotter_assess_page"),
    path("blotter-annex/<int:annex_id>/", blotter_annex_serve, name="blotter_annex_serve"),
    path("blotter-print/<int:case_id>/", blotter_print_page, name="blotter_print_page"),
    path("blotter-merged-pdf/<int:case_id>/", blotter_merged_pdf, name="blotter_merged_pdf"),
    path("blotter-summon-pdf/<int:case_id>/", blotter_summon_pdf, name="blotter_summon_pdf"),
    path("blotter-cfa-pdf/<int:case_id>/", blotter_cfa_pdf, name="blotter_cfa_pdf"),
    path("blotter-settlement-pdf/<int:case_id>/", blotter_settlement_pdf, name="blotter_settlement_pdf"),
    path("blotter-resolution-pdf/<int:case_id>/", blotter_resolution_pdf, name="blotter_resolution_pdf"),
    path("template-studio/<int:tpl_id>/", template_studio_page, name="template_studio_page"),
    path("certificate/<str:control_number>/", print_certificate, name="print_certificate"),
    path("treasury-export/", export_treasury_excel, name="export_treasury_excel"),
    path("issue-or/<int:cert_id>/", issue_or_and_unlock, name="issue_or_and_unlock"),
    path("api/hybrid-sync/pull/", hybrid_sync_pull, name="hybrid_sync_pull"),
    path("api/icn-201-lookup/", api_icn_201_lookup, name="api_icn_201_lookup"),
    path("api/icn-verify/", api_icn_verify, name="api_icn_verify"),
    re_path(r"^media/(?P<path>(?:citizen_201|citizens/repository_docs|citizen_docs|citizen_vault)/.*)$", protected_citizen_media_serve, name="protected_citizen_media_serve"),
    re_path(r"^media/(?!inter_tier_vault/|citizen_201/|citizens/repository_docs/|citizen_docs/|citizen_vault/)(?P<path>.*)$", serve, {"document_root": settings.MEDIA_ROOT}),
]
from django.views.generic import RedirectView
urlpatterns += [path("citizen-digital-id/<int:citizen_id>/", RedirectView.as_view(url="/citizen-home/", permanent=False))]
