import io, os, re
from datetime import datetime, timedelta
from django.utils import timezone
from PIL import Image, ImageDraw, ImageFont, ImageOps
from governance.models import BarangayStaffProfile
from governance.kp9_summon_pdf import _draw_just, _ord

def parse_settlement_meta(bc):
    ns = bc.narrative_summary or ""
    dt_m = re.search(r"-\s*Settlement Date:\s*(\d{4}-\d{2}-\d{2})", ns)
    due_m = re.search(r"-\s*Compliance Deadline:\s*(\d{4}-\d{2}-\d{2})", ns)
    body_m = re.search(r"-\s*Settlement Body:\s*(.+)", ns)
    terms_m = re.search(r"-\s*Agreed Terms:\s*(.+)", ns)
    exec_dt_m = re.search(r"-\s*Execution Issued Date:\s*(\d{4}-\d{2}-\d{2})", ns)
    exec_hd_m = re.search(r"-\s*Execution Hearing:\s*(.+)", ns)
    exec_notes_m = re.search(r"-\s*Execution Notes:\s*(.+)", ns)

    s_date = None
    if dt_m:
        try:
            s_date = datetime.strptime(dt_m.group(1), "%Y-%m-%d").date()
        except Exception:
            pass
    finality_date = (s_date + timedelta(days=10)) if s_date else None
    today = timezone.localdate()
    days_elapsed = (today - s_date).days if s_date else 0
    is_final = bool(finality_date and today >= finality_date)
    days_remaining = max(0, 10 - days_elapsed) if s_date else 10

    return {
        "has_settlement": bool(dt_m or bc.stage == "SETTLED_AMICABLE"),
        "settlement_date": s_date.strftime("%Y-%m-%d") if s_date else "",
        "settlement_date_pretty": s_date.strftime("%B %d, %Y") if s_date else "",
        "finality_date_pretty": finality_date.strftime("%B %d, %Y") if finality_date else "",
        "is_final": is_final,
        "days_remaining": days_remaining,
        "compliance_deadline": due_m.group(1) if due_m else "",
        "body": body_m.group(1).strip() if body_m else "Punong Barangay / Lupon Chairman",
        "terms": terms_m.group(1).strip() if terms_m else "",
        "has_execution": bool(exec_dt_m),
        "exec_date": exec_dt_m.group(1) if exec_dt_m else "",
        "exec_hearing": exec_hd_m.group(1).strip() if exec_hd_m else "",
        "exec_notes": exec_notes_m.group(1).strip() if exec_notes_m else "",
    }

def render_kp_settlement_exec_pdf(bc, doc_type="KP15"):
    brgy = bc.barangay
    meta = parse_settlement_meta(bc)
    W, H, ML, MR, MT = 1654, 2339, 115, 115, 100
    _fnt = lambda sz, b=False, m=False: next((ImageFont.truetype(p, sz) for p in (["C:/Windows/Fonts/courbd.ttf","/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"] if m else (["C:/Windows/Fonts/timesbd.ttf","/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"] if b else ["C:/Windows/Fonts/times.ttf","/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"])) if os.path.exists(p)), ImageFont.load_default())
    fh_b, fh, ft, fb, fb_b, fm_b = _fnt(27,True), _fnt(22), _fnt(24,True), _fnt(22), _fnt(22,True), _fnt(19,True,True)
    _rl = getattr(brgy, "letterheads", None)
    _lh = _rl.filter(is_current=True).first() or _rl.order_by("-id").first() if _rl else None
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

    d.text((ML,y),f"Barangay Case No. : {bc.case_number}",fill="#111111",font=fb_b)
    d.text((W-MR,y),f"KP Registry Ref : {doc_type}-{bc.case_number}",fill="#111111",font=fb_b,anchor="ra"); y += 32
    d.text((ML,y),f"For               : {bc.get_category_display()}",fill="#111111",font=fb_b); y += 40
    for cn in comps: d.text((ML,y),cn,fill="#111111",font=fb_b); y += 28
    d.text((ML+120,y),"Complainant/s,",fill="#111111",font=fb); y += 32
    d.text((ML+120,y),"\u2014 against \u2014",fill="#111111",font=fb_b); y += 34
    for rn in dict.fromkeys(resps): d.text((ML,y),rn,fill="#111111",font=fb_b); y += 28
    d.text((ML+120,y),"Respondent/s.",fill="#111111",font=fb); y += 34

    titles = {
        "KP15": ("AMICABLE SETTLEMENT (KASUNDUANG PAG-AAYOS)", "KP Form No. 15 \u2022 Section 411 & 416, Republic Act No. 7160"),
        "KP23": ("MOTION FOR EXECUTION OF AMICABLE SETTLEMENT", "KP Form No. 23 \u2022 Section 417, Republic Act No. 7160"),
        "KP19": ("NOTICE OF HEARING (RE: MOTION FOR EXECUTION)", "KP Form No. 19 \u2022 Section 417, Republic Act No. 7160"),
        "KP24": ("NOTICE OF EXECUTION OF SETTLEMENT / AWARD", "KP Form No. 24 \u2022 Section 417, Republic Act No. 7160"),
    }
    t_main, t_sub = titles.get(doc_type, titles["KP15"])
    d.line([(ML,y),(W-MR,y)],fill="#111111",width=3); y += 14
    d.text((W//2,y),t_main,fill="#111111",font=fh_b,anchor="mt"); y += 32
    d.text((W//2,y),f"({t_sub})",fill="#111111",font=fb_b,anchor="mt"); y += 34
    d.line([(ML,y),(W-MR,y)],fill="#111111",width=3); y += 24

    terms = meta["terms"] or "The parties mutually agree to settle this dispute peacefully and comply faithfully with all obligations stated herein."
    due_txt = f" on or before {meta['compliance_deadline']}" if meta["compliance_deadline"] else ""
    s_dt_txt = meta["settlement_date_pretty"] or timezone.localdate().strftime("%B %d, %Y")

    if doc_type == "KP15":
        paras = [
            f"We, the undersigned Complainant/s and Respondent/s in the above-captioned Barangay Case No. {bc.case_number}, after due mediation/conciliation before the {meta['body']}, do hereby freely, voluntarily, and mutually agree to settle our dispute under the following terms and conditions{due_txt}:",
            f"TERMS OF SETTLEMENT: {terms}",
            f"We bind ourselves to comply honestly and faithfully with the foregoing terms of settlement. Pursuant to Section 416 and Section 418 of Republic Act No. 7160, this Amicable Settlement shall have the force and effect of a final judgment of a court upon the expiration of ten (10) days from {s_dt_txt} (Finality Date: {meta['finality_date_pretty'] or '10 days from execution'}), unless repudiated within said period by a sworn statement on the ground that consent was vitiated by fraud, violence, or intimidation.",
        ]
    elif doc_type == "KP23":
        paras = [
            f"Complainant/s respectfully state that on {s_dt_txt}, the parties executed an Amicable Settlement (KP Form No. 15) in Barangay Case No. {bc.case_number} providing as follows: {terms}",
            f"More than ten (10) days have elapsed since the execution of said Amicable Settlement (Finality Date: {meta['finality_date_pretty']}), and no sworn repudiation has been filed. However, Respondent/s have failed and refused to comply with their obligation thereunder ({meta['exec_notes'] or 'Non-compliance after statutory finality'}).",
            "WHEREFORE, Complainant/s respectfully pray that a Notice of Hearing (KP Form No. 19) and a Notice/Writ of Execution (KP Form No. 24) be issued by the Punong Barangay to enforce the said Amicable Settlement pursuant to Section 417 of Republic Act No. 7160.",
        ]
    elif doc_type == "KP19":
        paras = [
            f"TO: {', '.join(dict.fromkeys(resps))} (Respondent/s) and {', '.join(comps)} (Complainant/s):",
            f"You are hereby notified to appear before the Office of the Punong Barangay of Barangay {brgy_n.title()}, {city_n.title()} City on {meta['exec_hearing'] or 'the scheduled hearing date'} for the hearing of the Motion for Execution (KP Form No. 23) filed in connection with the final Amicable Settlement executed on {s_dt_txt}.",
            "Failure to appear at the said hearing shall result in the issuance of a Notice of Execution (KP Form No. 24) enforcing the settlement against the obligor's non-exempt property pursuant to Section 417 of Republic Act No. 7160.",
        ]
    else:
        paras = [
            f"WHEREAS, on {s_dt_txt}, an Amicable Settlement (KP Form No. 15) was executed by the parties in Barangay Case No. {bc.case_number}, which became final and executory upon the lapse of ten (10) days on {meta['finality_date_pretty']};",
            f"WHEREAS, after due notice and hearing on the Motion for Execution, it was established that Respondent/s failed to comply with the agreed terms: {terms} ({meta['exec_notes'] or 'Verified non-compliance'}).",
            "NOW THEREFORE, pursuant to Section 417 of Republic Act No. 7160, Respondent/s are hereby ordered to immediately satisfy and comply with the said final Amicable Settlement within five (5) days from receipt hereof; otherwise, execution shall be enforced in accordance with law.",
        ]

