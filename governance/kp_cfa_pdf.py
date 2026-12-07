import io, os, re
from django.utils import timezone
from PIL import Image, ImageDraw, ImageFont, ImageOps
from governance.models import BarangayStaffProfile
from governance.kp9_summon_pdf import _draw_just, _ord

CFA_GROUND_META = {
    "NON_APPEARANCE_RESPONDENT": {
        "label": "Willful Non-Appearance of Respondent (After 3 Mandatory Summonses)",
        "form_default": "KP Form No. 20-A",
        "title": "CERTIFICATION TO FILE ACTION",
        "clause": "2. Despite due service of three (3) mandatory summonses (Patawag) issued by the Office of the Punong Barangay / Lupong Tagapamayapa, the respondent/s willfully failed or refused to appear for mediation and conciliation proceedings without justifiable cause;",
    },
    "FAILED_MEDIATION_CONCILIATION": {
        "label": "No Amicable Settlement Reached After Mediation / Conciliation",
        "form_default": "KP Form No. 20",
        "title": "CERTIFICATION TO FILE ACTION",
        "clause": "2. Personal confrontation and mediation/conciliation proceedings were duly conducted before the Punong Barangay / Pangkat ng Tagapagkasundo, but no amicable settlement or compromise agreement was reached between the parties;",
    },
    "REPUDIATION_OF_SETTLEMENT": {
        "label": "Sworn Repudiation of Amicable Settlement (Within 10 Days due to Fraud, Violence, or Intimidation)",
        "form_default": "KP Form No. 20",
        "title": "CERTIFICATION TO FILE ACTION",
        "clause": "2. Although an amicable settlement was previously executed by the parties, a sworn statement of repudiation was duly filed within ten (10) days from the date thereof on the ground that consent was vitiated by fraud, violence, or intimidation pursuant to Section 418 of Republic Act No. 7160;",
    },
    "BREACH_RESCISSION": {
        "label": "Non-Compliance / Breach of Settlement (Complainant Elects Rescission)",
        "form_default": "KP Form No. 20",
        "title": "CERTIFICATION TO FILE ACTION",
        "clause": "2. The respondent/s failed to comply with the terms of the amicable settlement / arbitration award within the stipulated period, and the aggrieved complainant has elected to rescind the settlement and enforce the original cause of action pursuant to Section 417 of Republic Act No. 7160;",
    },
    "LAPSE_OF_PERIOD": {
        "label": "Lapse of Statutory Conciliation Period / Failure to Constitute Pangkat (Without Complainant Fault)",
        "form_default": "KP Form No. 20",
        "title": "CERTIFICATION TO FILE ACTION",
        "clause": "2. The statutory period for mediation and conciliation under Republic Act No. 7160 has lapsed without an amicable settlement having been reached, or the Pangkat ng Tagapagkasundo could not be constituted, without any fault or neglect attributable to the complainant/s;",
    },
    "NON_APPEARANCE_COMPLAINANT": {
        "label": "Willful Non-Appearance of Complainant (After 3 Mandatory Summonses)",
        "form_default": "KP Form No. 21",
        "title": "CERTIFICATION TO BAR ACTION",
        "clause": "2. Despite due notice and three (3) mandatory summonses (Patawag), the complainant/s willfully failed or refused to appear for mediation and conciliation proceedings without justifiable cause, thereby barring the complainant/s from seeking judicial recourse on the same cause of action pursuant to Section 410(d) of Republic Act No. 7160;",
    },
}

def render_kp_cfa_pdf(bc, as_png=False):
    brgy = bc.barangay
    W, H, ML, MR, MT = 1654, 2339, 115, 115, 100
    _fnt = lambda sz, b=False, m=False: next((ImageFont.truetype(p, sz) for p in (["C:/Windows/Fonts/courbd.ttf","/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"] if m else (["C:/Windows/Fonts/timesbd.ttf","/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"] if b else ["C:/Windows/Fonts/times.ttf","/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"])) if os.path.exists(p)), ImageFont.load_default())
    fh_b, fh, ft, fb, fb_b, fm_b = _fnt(27,True), _fnt(22), _fnt(24,True), _fnt(22), _fnt(22,True), _fnt(19,True,True)
    _lh = brgy.letterheads.filter(is_current=True).first() or brgy.letterheads.order_by("-id").first() if hasattr(brgy,"letterheads") else None
    _cm = getattr(brgy,"city_municipality",None); _pv = getattr(brgy,"province",None) or getattr(_cm,"province",None)
    prov_n = (getattr(_pv,"name",str(_pv)) if _pv else "").upper()
    city_n = re.sub(r"(^CITY\s+OF\s+|\s+CITY$)","",(getattr(_cm,"name",str(_cm)) if _cm else ""),flags=re.I).strip().upper()
    brgy_n = re.sub(r"^BARANGAY\s+","",(brgy.name or ""),flags=re.I).strip().upper()

    ns = bc.narrative_summary or ""
    g_m = re.search(r"-\s*Ground Code:\s*([A-Z_]+)", ns)
    f_m = re.search(r"-\s*KP Form:\s*(KP Form No\.\s*[0-9A-Z-]+)", ns)
    b_m = re.search(r"-\s*Presiding Body:\s*(.+)", ns)
    rep_m = re.search(r"-\s*Sworn Repudiation Date:\s*(.+)", ns)
    att_m = re.search(r"-\s*Attestation:\s*(.+)", ns)

    gcode = g_m.group(1).strip() if g_m else "NON_APPEARANCE_RESPONDENT"
    meta = CFA_GROUND_META.get(gcode, CFA_GROUND_META["NON_APPEARANCE_RESPONDENT"])
    kp_form = f_m.group(1).strip() if f_m else meta["form_default"]
    is_pangkat = bool((b_m and "PANGKAT" in b_m.group(1).upper()) or "20-B" in kp_form)
    is_bar = (gcode == "NON_APPEARANCE_COMPLAINANT" or "21" in kp_form)

    pg = Image.new("RGB",(W,H),"white"); d = ImageDraw.Draw(pg)
    for fld, x, lbl in [((_lh.city_logo if (_lh and _lh.city_logo) else getattr(_cm,"official_seal",None)),ML,"LGU\nSEAL"),((_lh.barangay_logo if (_lh and _lh.barangay_logo) else None),W-MR-132,"BRGY\nSEAL")]:
        try:
            with fld.open("rb") as f: im = ImageOps.contain(Image.open(f).convert("RGBA"),(132,132))
            pg.paste(im,(x+(132-im.width)//2,MT+(132-im.height)//2),im)
        except Exception:
            d.ellipse([x,MT,x+132,MT+132],outline="#475569",width=3); d.text((x+66,MT+66),lbl,fill="#334155",font=fm_b,anchor="mm")

    y = MT + 4
    for txt, fnt in [("REPUBLIC OF THE PHILIPPINES",fh),(f"PROVINCE OF {prov_n}" if prov_n else "",fh),(f"CITY OF {city_n}" if city_n else "",fh),(f"BARANGAY {brgy_n}",fh_b),("OFFICE OF THE LUPONG TAGAPAMAYAPA",ft)]:
        if txt: d.text((W//2,y),txt,fill="#111111",font=fnt,anchor="mt"); y += 31
    y = max(y+12,MT+148); d.line([(ML,y),(W-MR,y)],fill="#111111",width=4); y += 22

    comps = [bc.complainant_name or (bc.complainant_citizen.full_name if bc.complainant_citizen else "Complainant")]
    resps = [sm.recipient_citizen.full_name for sm in bc.summons.select_related("recipient_citizen").order_by("id") if sm.party_role == "RESPONDENT"]
    if not resps and bc.respondent_name: resps = [bc.respondent_name]
    h_dates = list(dict.fromkeys([sm.hearing_date.strftime("%b %d, %Y") for sm in bc.summons.order_by("attempt_number","id") if sm.hearing_date]))

    d.text((ML,y),f"Barangay Case No. : {bc.case_number}",fill="#111111",font=fb_b)
    d.text((W-MR,y),f"Certificate Ref : CFA-{bc.case_number}",fill="#111111",font=fb_b,anchor="ra"); y += 32
    d.text((ML,y),f"For               : {bc.get_category_display()}",fill="#111111",font=fb_b); y += 42
    for cn in comps: d.text((ML,y),cn,fill="#111111",font=fb_b); y += 28
    d.text((ML+120,y),"Complainant/s,",fill="#111111",font=fb); y += 34
    d.text((ML+120,y),"— against —",fill="#111111",font=fb_b); y += 36
    for rn in dict.fromkeys(resps): d.text((ML,y),rn,fill="#111111",font=fb_b); y += 28
    d.text((ML+120,y),"Respondent/s.",fill="#111111",font=fb); y += 36

    d.line([(ML,y),(W-MR,y)],fill="#111111",width=3); y += 14
    d.text((W//2,y),meta["title"],fill="#111111",font=fh_b,anchor="mt"); y += 32
    d.text((W//2,y),f"({kp_form} • Chapter 7, Title I, Book III, Republic Act No. 7160)",fill="#111111",font=fb_b,anchor="mt"); y += 34
    d.line([(ML,y),(W-MR,y)],fill="#111111",width=3); y += 26

    d.text((ML,y),"THIS IS TO CERTIFY THAT:",fill="#111111",font=fb_b); y += 36
    h_str = f" (Hearing/Summons Date/s: {', '.join(h_dates)})" if h_dates else ""
    p1 = f"1. A formal complaint under Barangay Case No. {bc.case_number} was duly filed before the Office of the Lupong Tagapamayapa of Barangay {brgy_n.title()}, and mandatory notices/summonses were issued accordingly{h_str};"
    p2 = meta["clause"]
    if rep_m:
        p2 += f" (Date of Sworn Repudiation Statement: {rep_m.group(1).strip()})."
    if is_bar:
        p3 = "3. Therefore, the complainant/s is/are hereby BARRED from filing the corresponding action in court or any government office for adjudication on the same cause of action pursuant to Republic Act No. 7160."
    else:
        p3 = "3. Therefore, the corresponding complaint for the dispute may now be filed in the proper Court or Government Office for adjudication pursuant to Chapter 7, Title I, Book III of Republic Act No. 7160 (Local Government Code of 1991)."

    for ptxt in [p1, p2, p3]:
        y = _draw_just(d,ptxt,ML,y,W-ML-MR,fb,"#111111",29); y += 16

    if att_m:
        y = _draw_just(d,f"Official Lupon Attestation Note: {att_m.group(1).strip()}",ML,y,W-ML-MR,fb_b,"#1e293b",28); y += 16

    td = timezone.localdate(); y += 8
    d.text((ML,y),f"Issued this {_ord(td.day)} day of {td.strftime('%B, %Y')} at Barangay {brgy_n.title()}, {city_n.title()} City, Philippines.",fill="#111111",font=fb); y += 68

    cap_obj = BarangayStaffProfile.objects.filter(barangay=brgy,role="CAPTAIN",is_term_active=True).first()
    sec_obj = BarangayStaffProfile.objects.filter(barangay=brgy,role="SECRETARY",is_term_active=True).first()
    cap_nm = (cap_obj.full_name if cap_obj else (bc.presiding_officer or "PUNONG BARANGAY")).upper()
    sec_nm = (sec_obj.full_name if sec_obj else "BARANGAY SECRETARY").upper()

    d.text((ML,y),"Prepared & Certified Correct:",fill="#111111",font=fb)
    d.text((W-MR-440,y),"Attested By:",fill="#111111",font=fb); y += 74
    d.line([(ML,y),(ML+440,y)],fill="#111111",width=2); d.line([(W-MR-440,y),(W-MR,y)],fill="#111111",width=2); y += 8
    d.text((ML+220,y),sec_nm,fill="#111111",font=fb_b,anchor="mt")
    d.text((W-MR-220,y),cap_nm,fill="#111111",font=fb_b,anchor="mt"); y += 26
    d.text((ML+220,y),"Barangay Secretary / Lupon Secretary",fill="#111111",font=fb,anchor="mt")
    d.text((W-MR-220,y),"Punong Barangay / Lupon Chairman",fill="#111111",font=fb,anchor="mt")

    buf = io.BytesIO()
    if as_png:
        pg.save(buf, format="PNG")
    else:
        pg.save(buf, format="PDF", resolution=200.0)
    return buf.getvalue()
