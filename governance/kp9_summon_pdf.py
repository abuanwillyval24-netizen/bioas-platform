import io, re, textwrap
from django.utils import timezone
from PIL import Image, ImageDraw, ImageFont, ImageOps
from governance.models import BarangayStaffProfile
def _draw_just(d, text, x, y, max_w, font, fill='#111111', line_h=30):
    words = text.split()
    if not words: return y
    lines, cur = [], []
    for w in words:
        t = ' '.join(cur + [w])
        if d.textlength(t, font=font) <= max_w or not cur: cur.append(w)
        else: lines.append(cur); cur = [w]
    if cur: lines.append(cur)
    for i, lw in enumerate(lines):
        if i == len(lines) - 1 or len(lw) == 1: d.text((x, y), ' '.join(lw), fill=fill, font=font)
        else:
            gap = (max_w - sum(d.textlength(w, font=font) for w in lw)) / (len(lw) - 1); cx = float(x)
            for w in lw: d.text((int(round(cx)), y), w, fill=fill, font=font); cx += d.textlength(w, font=font) + gap
        y += line_h
    return y
def _ord(n): return f'{n}{"th" if 11<=n%100<=13 else {1:"st",2:"nd",3:"rd"}.get(n%10,"th")}'
def render_kp9_summon_pdf(bc, as_png=False, attempt_num=None):
    brgy = bc.barangay; W, H, ML, MR, MT = 1654, 2339, 115, 115, 100
    def _fnt(sz, b=False, m=False):
        ps = ['C:/Windows/Fonts/courbd.ttf','/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf'] if (m and b) else (['C:/Windows/Fonts/cour.ttf','/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf'] if m else (['C:/Windows/Fonts/timesbd.ttf','/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf'] if b else ['C:/Windows/Fonts/times.ttf','/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf']))
        for p in ps:
            try: return ImageFont.truetype(p, sz)
            except Exception: pass
        return ImageFont.load_default()
    fh_b, fh, ft, fb, fb_b, fm_b = _fnt(27,True), _fnt(22), _fnt(24,True), _fnt(22), _fnt(22,True), _fnt(19,True,True)
    _lh = brgy.letterheads.filter(is_current=True).first() or brgy.letterheads.order_by('-id').first() if hasattr(brgy,'letterheads') else None
    _cm = getattr(brgy,'city_municipality',None); _pv = getattr(brgy,'province',None) or getattr(_cm,'province',None)
    prov_n = (getattr(_pv,'name',str(_pv)) if _pv else '').upper()
    city_n = re.sub(r'(^CITY\s+OF\s+|\s+CITY$)','',(getattr(_cm,'name',str(_cm)) if _cm else ''),flags=re.I).strip().upper()
    brgy_n = re.sub(r'^BARANGAY\s+','',(brgy.name or ''),flags=re.I).strip().upper()
    pg = Image.new('RGB',(W,H),'white'); d = ImageDraw.Draw(pg)
    def _seal(fld, x, lbl):
        try:
            with fld.open('rb') as f: im = ImageOps.contain(Image.open(f).convert('RGBA'),(132,132))
            pg.paste(im,(x+(132-im.width)//2,MT+(132-im.height)//2),im); return
        except Exception: pass
        d.ellipse([x,MT,x+132,MT+132],outline='#475569',width=3); d.text((x+66,MT+66),lbl,fill='#334155',font=fm_b,anchor='mm')
    _seal((_lh.city_logo if (_lh and _lh.city_logo) else getattr(_cm,'official_seal',None)), ML, 'LGU\nSEAL')
    _seal((_lh.barangay_logo if (_lh and _lh.barangay_logo) else None), W-MR-132, 'BRGY\nSEAL')
    y = MT + 4
    for txt, fnt in [('REPUBLIC OF THE PHILIPPINES',fh),(f'PROVINCE OF {prov_n}' if prov_n else '',fh),(f'CITY OF {city_n}' if city_n else '',fh),(f'BARANGAY {brgy_n}',fh_b),('OFFICE OF THE LUPONG TAGAPAMAYAPA',ft)]:
        if txt: d.text((W//2, y), txt, fill='#111111', font=fnt, anchor='mt'); y += 31
    y = max(y + 12, MT + 148); d.line([(ML,y),(W-MR,y)],fill='#111111',width=4); y += 22
    cur_att = attempt_num or bc.current_attempt_number
    sm_list = list(bc.summons.select_related('recipient_citizen').filter(attempt_number=cur_att).order_by('id')) or list(bc.summons.select_related('recipient_citizen').order_by('-attempt_number','id'))
    s0 = sm_list[0] if sm_list else None
    comps = [bc.complainant_name or (bc.complainant_citizen.full_name if bc.complainant_citizen else 'Complainant')]
    resps, resp_rows, all_rows = [], [], []
    for sm in sm_list:
        c = sm.recipient_citizen; nm = c.full_name; adr = f'{c.purok}, Barangay {brgy_n.title()}, {city_n.title()} City' if getattr(c,'purok','') else f'Barangay {brgy_n.title()}, {city_n.title()} City'
        st_lbl = 'Attended' if sm.status=='ATTENDED' else ('Acknowledged' if sm.status=='ACKNOWLEDGED' else 'Served via BIOAS e-Summon Portal')
        if sm.party_role == 'COMPLAINANT':
            if nm not in comps: comps.append(nm)
        elif sm.party_role == 'RESPONDENT':
            if nm not in resps: resps.append(nm); resp_rows.append((nm, adr))
            all_rows.append((nm, st_lbl))
        else: all_rows.append((f'{nm} (Witness)', st_lbl))
    if not resps and bc.respondent_name: resps.append(bc.respondent_name); resp_rows.append((bc.respondent_name, f'Barangay {brgy_n.title()}, {city_n.title()} City'))
    d.text((ML,y),f'Barangay Case No. : {bc.case_number}',fill='#111111',font=fb_b); d.text((W-MR,y),f'Summon Ref No. : SUM-{bc.case_number}-R{cur_att}',fill='#111111',font=fb_b,anchor='ra'); y += 32
    d.text((ML,y),f'For               : {bc.get_category_display()}',fill='#111111',font=fb_b); y += 42
    for cn in comps: d.text((ML,y),cn,fill='#111111',font=fb_b); y += 28
    d.text((ML+120,y),'Complainant/s,',fill='#111111',font=fb); y += 34; d.text((ML+120,y),'— against —',fill='#111111',font=fb_b); y += 36
    for rn in resps: d.text((ML,y),rn,fill='#111111',font=fb_b); y += 28
    d.text((ML+120,y),'Respondent/s.',fill='#111111',font=fb); y += 38; d.line([(ML,y),(W-MR,y)],fill='#111111',width=3); y += 14
    d.text((W//2,y),'S U M M O N S',fill='#111111',font=fh_b,anchor='mt'); y += 32; d.text((W//2,y),'(KP Form No. 9)',fill='#111111',font=fb_b,anchor='mt'); y += 34
    d.line([(ML,y),(W-MR,y)],fill='#111111',width=3); y += 24
    for idx_r,(rn,adr) in enumerate(resp_rows): d.text((ML,y),f'TO: {rn} — {adr}' if idx_r==0 else f'    {rn} — {adr}',fill='#111111',font=fb_b); y += 30
    y += 16; hd_str = f'{_ord(s0.hearing_date.day)} day of {s0.hearing_date.strftime("%B, %Y")}' if s0 else 'scheduled date'
    ht_str = s0.hearing_time.strftime('%I:%M %p').lstrip('0') if s0 else '9:00 AM'
    vn_str = f'{s0.venue}, Barangay {brgy_n.title()}, {city_n.title()} City' if s0 else f'Barangay Session Hall / Lupon Mediation Room, Barangay {brgy_n.title()}, {city_n.title()} City'
    p_body = f'You are hereby summoned to appear before me in person, together with your witnesses, on the {hd_str} at {ht_str}, at the {vn_str}, then and there to answer to a complaint made before me, copy of which is attached hereto, for mediation/conciliation of your dispute with complainant/s.'
    y = _draw_just(d, p_body, ML, y, W - ML - MR, fb, '#111111', 30)
    y += 14
    y = _draw_just(d, 'You are hereby notified that if you refuse or willfully fail to appear in obedience to this summons, you may be barred from filing any counterclaim arising from said complaint, and the Lupong Tagapamayapa may proceed to issue a Certificate to File Action (CFA) elevating this dispute to the proper court or office.', ML, y, W - ML - MR, fb, '#111111', 30)
    y += 14; d.text((ML,y),'Your personal appearance is earnestly enjoined for the peaceful settlement of this matter at the Barangay level.',fill='#111111',font=fb_b); y += 36
    td = timezone.localdate(); d.text((ML,y),f'Done this {_ord(td.day)} day of {td.strftime("%B, %Y")}.',fill='#111111',font=fb); y += 64
    cap_m = re.search(r'Punong Barangay:\s*([^,\]]+)', bc.narrative_summary or ''); sec_m = re.search(r'Barangay Secretary:\s*([^,\]]+)', bc.narrative_summary or '')
    cap_obj = BarangayStaffProfile.objects.filter(barangay=brgy,role='CAPTAIN',is_term_active=True).first(); sec_obj = BarangayStaffProfile.objects.filter(barangay=brgy,role='SECRETARY',is_term_active=True).first()
    cap_nm = (cap_m.group(1).strip() if cap_m else (cap_obj.full_name if cap_obj else (bc.presiding_officer or 'PUNONG BARANGAY'))).upper()
    sec_nm = (sec_m.group(1).strip() if sec_m else (sec_obj.full_name if sec_obj else 'BARANGAY SECRETARY')).upper()
    d.line([(W-MR-470,y),(W-MR,y)],fill='#111111',width=2); y += 8; d.text((W-MR-470,y),cap_nm,fill='#111111',font=fb_b); y += 26; d.text((W-MR-470,y),'Punong Barangay / Lupon Chairman',fill='#111111',font=fb); y += 36
    d.text((ML,y),'ATTESTED BY:',fill='#111111',font=fb_b); y += 54; d.line([(ML,y),(ML+470,y)],fill='#111111',width=2); y += 8; d.text((ML,y),sec_nm,fill='#111111',font=fb_b); y += 26; d.text((ML,y),'Barangay Secretary / Lupon Secretary',fill='#111111',font=fb); y += 38
    d.line([(ML,y),(W-MR,y)],fill='#111111',width=3); y += 14; d.text((W//2,y),"OFFICER'S RETURN / SERVICE LOG",fill='#111111',font=fb_b,anchor='mt'); y += 32; d.line([(ML,y),(W-MR,y)],fill='#111111',width=2); y += 18
    d.text((ML,y),'Served upon Respondent/s via BIOAS Verified e-Summon Portal & Personal Service:',fill='#111111',font=fb); y += 30
    for idx_a,(nm,st) in enumerate(all_rows[:8],1): d.text((ML+16,y),f'{idx_a}. {nm} — Status: {st}',fill='#111111',font=fb); y += 28
    buf = io.BytesIO()
    if as_png:
        pg_small = pg.resize((1100, int(1100 * H / W)), Image.Resampling.LANCZOS)
        pg.close()
        pg_small.save(buf, format='PNG', optimize=True)
        pg_small.close()
        return buf.getvalue()
    pg_opt = pg.convert('P', palette=Image.ADAPTIVE, colors=64)
    pg.close()
    pg_opt.save(buf, format='PDF', resolution=150.0)
    pg_opt.close()
    return buf.getvalue()
