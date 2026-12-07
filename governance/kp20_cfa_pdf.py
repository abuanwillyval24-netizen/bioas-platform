import io, os, re
from django.utils import timezone
from PIL import Image, ImageDraw, ImageFont, ImageOps
from governance.models import BarangayStaffProfile
from governance.kp9_summon_pdf import _draw_just, _ord

def render_kp20_cfa_pdf(bc):
    brgy = bc.barangay; W, H, ML, MR, MT = 1654, 2339, 115, 115, 100
    _fnt = lambda sz, b=False, m=False: next((ImageFont.truetype(p, sz) for p in (["C:/Windows/Fonts/courbd.ttf","/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"] if m else (["C:/Windows/Fonts/timesbd.ttf","/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"] if b else ["C:/Windows/Fonts/times.ttf","/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"])) if os.path.exists(p)), ImageFont.load_default())
    fh_b, fh, ft, fb, fb_b, fm_b = _fnt(27,True), _fnt(22), _fnt(24,True), _fnt(22), _fnt(22,True), _fnt(19,True,True)
    _lh = brgy.letterheads.filter(is_current=True).first() or brgy.letterheads.order_by("-id").first() if hasattr(brgy,"letterheads") else None
    _cm = getattr(brgy,"city_municipality",None); _pv = getattr(brgy,"province",None) or getattr(_cm,"province",None)
    prov_n = (getattr(_pv,"name",str(_pv)) if _pv else "").upper()
    city_n = re.sub(r"(^CITY\s+OF\s+|\s+CITY$)","",(getattr(_cm,"name",str(_cm)) if _cm else ""),flags=re.I).strip().upper()
    brgy_n = re.sub(r"^BARANGAY\s+","",(brgy.name or ""),flags=re.I).strip().upper()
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
    d.text((ML,y),f"Barangay Case No. : {bc.case_number}",fill="#111111",font=fb_b); d.text((W-MR,y),f"CFA Ref No. : CFA-{bc.case_number}",fill="#111111",font=fb_b,anchor="ra"); y += 32
    d.text((ML,y),f"For               : {bc.get_category_display()}",fill="#111111",font=fb_b); y += 42
    for cn in comps: d.text((ML,y),cn,fill="#111111",font=fb_b); y += 28
    d.text((ML+120,y),"Complainant/s,",fill="#111111",font=fb); y += 34; d.text((ML+120,y),"— against —",fill="#111111",font=fb_b); y += 36
    for rn in dict.fromkeys(resps): d.text((ML,y),rn,fill="#111111",font=fb_b); y += 28
    d.text((ML+120,y),"Respondent/s.",fill="#111111",font=fb); y += 38; d.line([(ML,y),(W-MR,y)],fill="#111111",width=3); y += 14
    d.text((W//2,y),"CERTIFICATION TO FILE ACTION",fill="#111111",font=fh_b,anchor="mt"); y += 32
    d.text((W//2,y),"(KP Form No. 20 / 20-A / 20-B • RA 7160 Katarungang Pambarangay)",fill="#111111",font=fb_b,anchor="mt"); y += 34
    d.line([(ML,y),(W-MR,y)],fill="#111111",width=3); y += 28; d.text((ML,y),"THIS IS TO CERTIFY THAT:",fill="#111111",font=fb_b); y += 38
    rel_m = re.search(r"\[Released to Higher Court / CFA Issued[^\]]*\]:\s*(.+)", bc.narrative_summary or "")
    grounds = rel_m.group(1).strip() if rel_m else "No amicable settlement or conciliation was reached between the parties despite due notice and mandatory Patawag proceedings before the Lupong Tagapamayapa."
    for ptxt in ["1. There has been a personal confrontation between the parties before the Punong Barangay / Pangkat ng Tagapagkasundo, or due summons were issued and served upon the respondent/s;", f"2. {grounds}", "3. Therefore, the corresponding complaint for the dispute may now be filed in the proper Court or Government Office pursuant to Chapter 7, Title I, Book III of Republic Act No. 7160 (Local Government Code of 1991)."]:
        y = _draw_just(d,ptxt,ML,y,W-ML-MR,fb,"#111111",30); y += 18
    td = timezone.localdate(); y += 12
    d.text((ML,y),f"Issued this {_ord(td.day)} day of {td.strftime('%B, %Y')} at Barangay {brgy_n.title()}, {city_n.title()} City, Philippines.",fill="#111111",font=fb); y += 74
    cap_obj = BarangayStaffProfile.objects.filter(barangay=brgy,role="CAPTAIN",is_term_active=True).first()
    sec_obj = BarangayStaffProfile.objects.filter(barangay=brgy,role="SECRETARY",is_term_active=True).first()
    cap_nm = (cap_obj.full_name if cap_obj else (bc.presiding_officer or "PUNONG BARANGAY")).upper()
    sec_nm = (sec_obj.full_name if sec_obj else "BARANGAY SECRETARY").upper()
    d.text((ML,y),"Prepared & Certified Correct:",fill="#111111",font=fb); d.text((W-MR-440,y),"Attested By:",fill="#111111",font=fb); y += 78
    d.line([(ML,y),(ML+440,y)],fill="#111111",width=2); d.line([(W-MR-440,y),(W-MR,y)],fill="#111111",width=2); y += 8
    d.text((ML,y),sec_nm,fill="#111111",font=fb_b); d.text((W-MR-440,y),cap_nm,fill="#111111",font=fb_b); y += 26
    d.text((ML,y),"Lupon / Barangay Secretary",fill="#111111",font=fb); d.text((W-MR-440,y),"Punong Barangay / Lupon Chairman",fill="#111111",font=fb); y += 64
    d.rectangle([ML,y,W-MR,y+86],outline="#991b1b",width=2)
    d.text((ML+18,y+16),f"BIOAS OFFICIAL VERIFICATION RECORD • CASE {bc.case_number} • CFA-{bc.case_number}",fill="#991b1b",font=fm_b)
    d.text((ML+18,y+46),"Digitally Sealed & Logged via BIOAS Katarungang Pambarangay Release Registry",fill="#334155",font=fm_b)
    buf = io.BytesIO(); pg.save(buf,format="PDF",resolution=200.0); return buf.getvalue()
