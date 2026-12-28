const PSGC_DATA = JSON.parse(document.getElementById('psgcTreeData')?.textContent || '[]');
let feState = { regIdx: null, provIdx: null, cityIdx: null, brgyIdx: null };

function el(tag, css, text) {
  const n = document.createElement(tag);
  if (css) n.style.cssText = css;
  if (text !== undefined) n.textContent = text;
  return n;
}

function buildDirTree(q) {
  q = (q || '').trim().toLowerCase();
  const host = document.getElementById('psgcSideTree');
  if (!host) return;
  host.innerHTML = '';
  PSGC_DATA.forEach((r, ri) => {
    const rMatch = !q || r.region.toLowerCase().includes(q) || r.provinces.some(p => p.name.toLowerCase().includes(q) || p.cities.some(c => c.name.toLowerCase().includes(q) || c.brgys.some(b => b.name.toLowerCase().includes(q))));
    if (!rMatch) return;
    const rOpen = feState.regIdx === ri || !!q;
    const row = el('div', 'display:flex;align-items:center;justify-content:space-between;padding:5px 8px;border-radius:6px;cursor:pointer;font-size:11.5px;margin-bottom:2px;color:' + (feState.regIdx === ri && feState.provIdx === null ? '#fff;background:#1e3a8a' : '#cbd5e1'));
    row.appendChild(el('span', 'overflow:hidden;text-overflow:ellipsis;white-space:nowrap', (rOpen ? '\u25BE ' : '\u25B8 ') + r.region));
    if (r.is_live) row.appendChild(el('span', 'width:7px;height:7px;border-radius:50%;background:#22c55e;flex-shrink:0'));
    row.onclick = () => navFe(ri, null, null, null);
    host.appendChild(row);
    if (rOpen) {
      const subP = el('div', 'padding-left:10px;border-left:1px solid #334155;margin:2px 0 4px 8px');
      r.provinces.forEach((p, pi) => {
        const pMatch = !q || p.name.toLowerCase().includes(q) || p.cities.some(c => c.name.toLowerCase().includes(q) || c.brgys.some(b => b.name.toLowerCase().includes(q)));
        if (!pMatch) return;
        const pOpen = (feState.regIdx === ri && feState.provIdx === pi) || !!q;
        const pRow = el('div', 'display:flex;align-items:center;justify-content:space-between;padding:4px 8px;border-radius:6px;cursor:pointer;font-size:11px;margin-bottom:2px;color:' + (feState.regIdx === ri && feState.provIdx === pi && feState.cityIdx === null ? '#fff;background:#1e3a8a' : '#cbd5e1'));
        pRow.appendChild(el('span', 'overflow:hidden;text-overflow:ellipsis;white-space:nowrap', (pOpen ? '\u25BE ' : '\u25B8 ') + p.name));
        if (p.is_live) pRow.appendChild(el('span', 'width:6px;height:6px;border-radius:50%;background:#4ade80;flex-shrink:0'));
        pRow.onclick = () => navFe(ri, pi, null, null);
        subP.appendChild(pRow);
        if (pOpen && p.cities.length) {
          const subC = el('div', 'padding-left:10px;border-left:1px solid #334155;margin:2px 0 4px 8px');
          p.cities.forEach((c, ci) => {
            const cMatch = !q || c.name.toLowerCase().includes(q) || c.brgys.some(b => b.name.toLowerCase().includes(q));
            if (!cMatch) return;
            const cOpen = (feState.regIdx === ri && feState.provIdx === pi && feState.cityIdx === ci) || !!q;
            const cRow = el('div', 'display:flex;align-items:center;justify-content:space-between;padding:4px 8px;border-radius:6px;cursor:pointer;font-size:11px;margin-bottom:2px;color:' + (feState.regIdx === ri && feState.provIdx === pi && feState.cityIdx === ci && feState.brgyIdx === null ? '#fff;background:#1e3a8a' : '#cbd5e1'));
            cRow.appendChild(el('span', 'overflow:hidden;text-overflow:ellipsis;white-space:nowrap', (cOpen ? '\u25BE ' : '\u25B8 ') + c.name));
            if (c.is_live) cRow.appendChild(el('span', 'color:#4ade80;font-size:10px', '\u2713'));
            cRow.onclick = () => navFe(ri, pi, ci, null);
            subC.appendChild(cRow);
            if (cOpen && c.brgys.length) {
              const subB = el('div', 'padding-left:10px;margin:2px 0');
              c.brgys.forEach((b, bi) => {
                if (q && !b.name.toLowerCase().includes(q) && !c.name.toLowerCase().includes(q)) return;
                const bRow = el('div', 'display:flex;align-items:center;justify-content:space-between;padding:4px 8px;border-radius:6px;cursor:pointer;font-size:11px;margin-bottom:2px;color:' + (feState.regIdx === ri && feState.provIdx === pi && feState.cityIdx === ci && feState.brgyIdx === bi ? '#fff;background:#1e3a8a' : '#94a3b8'));
                bRow.appendChild(el('span', '', '\u2022 Brgy. ' + b.name));
                bRow.appendChild(el('span', 'color:#4ade80;font-size:9px;font-weight:800', 'LIVE'));
                bRow.onclick = () => navFe(ri, pi, ci, bi);
                subB.appendChild(bRow);
              });
              subC.appendChild(subB);
            }
          });
          subP.appendChild(subC);
        }
      });
      host.appendChild(subP);
    }
  });
}
function filterPsgcDir(q) { buildDirTree(q); }
function navFe(ri, pi, ci, bi) {
  feState = { regIdx: ri, provIdx: pi, cityIdx: ci, brgyIdx: bi };
  const inp = document.getElementById('feSearchInp');
  if (inp) inp.value = '';
  if (typeof dlgShow === 'function') dlgShow('overview');
  buildDirTree(document.getElementById('psgcSideSearch')?.value || '');
  renderFe();
}
function makeFeCard(icon, title, sub, foot, live, onClick) {
  const card = el('div', 'background:' + (live ? '#f0fdf4' : '#fff') + ';border:1px solid ' + (live ? '#86efac' : '#e2e8f0') + ';border-radius:12px;padding:14px 12px;cursor:pointer;display:flex;flex-direction:column;justify-content:space-between;transition:transform .14s');
  card.onmouseenter = () => { card.style.transform = 'translateY(-2px)'; card.style.borderColor = '#2563eb'; };
  card.onmouseleave = () => { card.style.transform = ''; card.style.borderColor = live ? '#86efac' : '#e2e8f0'; };
  card.onclick = onClick;
  const top = el('div');
  top.appendChild(el('div', 'font-size:22px;margin-bottom:6px', icon));
  top.appendChild(el('div', 'font-size:12.5px;font-weight:800;color:#0f172a;line-height:1.35', title));
  if (sub) top.appendChild(el('div', 'font-size:10.5px;color:#64748b;margin-top:2px', sub));
  const bot = el('div', 'margin-top:10px;display:flex;justify-content:space-between;align-items:center');
  bot.appendChild(el('span', 'font-size:10.5px;color:#64748b;font-weight:700', foot));
  bot.appendChild(el('span', 'font-size:9.5px;font-weight:800;padding:2px 7px;border-radius:99px;background:' + (live ? '#dcfce7;color:#166534' : '#f1f5f9;color:#64748b'), live ? '\u2713 LIVE' : 'Pre-Onboard'));
  card.appendChild(top);
  card.appendChild(bot);
  return card;
}

function renderFe() {
  const bc = document.getElementById('feBreadcrumb');
  const cv = document.getElementById('feCanvas');
  if (!bc || !cv) return;
  const q = (document.getElementById('feSearchInp')?.value || '').trim().toLowerCase();
  const { regIdx, provIdx, cityIdx, brgyIdx } = feState;
  bc.innerHTML = '';
  const addCrumb = (label, fn) => {
    const b = el('button', 'background:none;border:0;color:#1e3a8a;font-weight:800;cursor:pointer;padding:2px 5px;border-radius:5px;font-size:12px', label);
    b.type = 'button'; b.onclick = fn; bc.appendChild(b);
  };
  addCrumb('\uD83C\uDDF5\uD83C\uDDED Philippines (' + PSGC_DATA.length + ' Regions)', () => navFe(null, null, null, null));
  if (regIdx !== null) {
    const r = PSGC_DATA[regIdx];
    bc.appendChild(el('span', '', '\u203A')); addCrumb(r.region, () => navFe(regIdx, null, null, null));
    if (provIdx !== null) {
      const p = r.provinces[provIdx];
      bc.appendChild(el('span', '', '\u203A')); addCrumb(p.name, () => navFe(regIdx, provIdx, null, null));
      if (cityIdx !== null) {
        const c = p.cities[cityIdx];
        bc.appendChild(el('span', '', '\u203A')); addCrumb(c.name, () => navFe(regIdx, provIdx, cityIdx, null));
        if (brgyIdx !== null) { bc.appendChild(el('span', '', '\u203A')); bc.appendChild(el('span', 'color:#0f172a;font-weight:800', 'Brgy. ' + c.brgys[brgyIdx].name)); }
      }
    }
  }
  cv.innerHTML = ''; cv.classList.remove('psgc-anim'); void cv.offsetWidth; cv.classList.add('psgc-anim');
  const grid = el('div', 'display:grid;grid-template-columns:repeat(auto-fill,minmax(168px,1fr));gap:12px');
  if (regIdx === null) {
    PSGC_DATA.forEach((r, ri) => { if (!q || r.region.toLowerCase().includes(q)) grid.appendChild(makeFeCard(r.is_live ? '\uD83D\uDCC2' : '\uD83D\uDCC1', r.region, '', r.provinces.length + ' Province(s)', r.is_live, () => navFe(ri, null, null, null))); });
    cv.appendChild(grid); return;
  }
  const r = PSGC_DATA[regIdx];
  if (provIdx === null) {
    r.provinces.forEach((p, pi) => { if (!q || p.name.toLowerCase().includes(q)) grid.appendChild(makeFeCard(p.is_live ? '\uD83D\uDCC2' : '\uD83D\uDCC1', p.name, 'PSGC: ' + p.code, p.cities.length + ' LGU(s)', p.is_live, () => navFe(regIdx, pi, null, null))); });
    cv.appendChild(grid); return;
  }
  const p = r.provinces[provIdx];
  if (cityIdx === null) {
    const matches = p.cities.map((c, ci) => ({ c, ci })).filter(x => !q || x.c.name.toLowerCase().includes(q));
    if (!matches.length) {
      const empty = el('div', 'background:#f8fafc;border:1px solid #cbd5e1;border-radius:12px;padding:20px;text-align:center');
      empty.appendChild(el('strong', 'font-size:14px;display:block', p.name + ' (PSGC: ' + p.code + ') \u2014 Pre-Onboard Province'));
      empty.appendChild(el('p', 'font-size:12.5px;color:#64748b;margin:6px 0 14px', '0 Citizens Enrolled \u2022 0 Clearances Issued \u2022 Awaiting Seat Activation'));
      const btn = el('a', 'display:inline-block;background:#1e3a8a;color:#fff;padding:9px 16px;border-radius:8px;font-size:12px;font-weight:800;text-decoration:none', 'Activate Provincial / LGU Seat \u2192');
      btn.href = '/apply-seat/'; btn.target = '_blank'; empty.appendChild(btn); cv.appendChild(empty); return;
    }
    matches.forEach(({ c, ci }) => grid.appendChild(makeFeCard(c.is_live ? '\uD83D\uDCC2' : '\uD83D\uDCC1', c.name, 'PSGC: ' + c.code, c.brgys.length + ' Brgy(s)', c.is_live, () => navFe(regIdx, provIdx, ci, null))));
    cv.appendChild(grid); return;
  }
  const c = p.cities[cityIdx];
  if (brgyIdx === null) {
    const matches = c.brgys.map((b, bi) => ({ b, bi })).filter(x => !q || x.b.name.toLowerCase().includes(q));
    if (!matches.length) {
      const empty = el('div', 'background:#f8fafc;border:1px solid #cbd5e1;border-radius:12px;padding:20px;text-align:center');
      empty.appendChild(el('strong', 'font-size:14px;display:block', c.name + ', ' + p.name + ' \u2014 Pre-Onboard LGU'));
      empty.appendChild(el('p', 'font-size:12.5px;color:#64748b;margin:6px 0 14px', '0 Barangays Activated \u2022 0 Citizens Enrolled'));
      const btn = el('a', 'display:inline-block;background:#1e3a8a;color:#fff;padding:9px 16px;border-radius:8px;font-size:12px;font-weight:800;text-decoration:none', 'Activate LGU / Barangay Seat \u2192');
      btn.href = '/apply-seat/'; btn.target = '_blank'; empty.appendChild(btn); cv.appendChild(empty); return;
    }
    matches.forEach(({ b, bi }) => grid.appendChild(makeFeCard('\uD83D\uDCC4', 'Brgy. ' + b.name, 'Code: ' + b.code, '201 Master File', true, () => navFe(regIdx, provIdx, cityIdx, bi))));
    cv.appendChild(grid); return;
  }
  const b = c.brgys[brgyIdx];
  const box = el('div', 'background:#f0fdf4;border:1px solid #86efac;border-radius:12px;padding:20px');
  box.appendChild(el('span', 'background:#16a34a;color:#fff;font-size:10px;font-weight:800;padding:3px 9px;border-radius:99px', '\u2713 LIVE BARANGAY 201 DOSSIER'));
  box.appendChild(el('h3', 'margin:8px 0 2px;font-size:17px;color:#0f172a', 'Barangay ' + b.name + ' (' + b.code + ')'));
  box.appendChild(el('div', 'font-size:12px;color:#475569;margin-bottom:12px', c.name + ', ' + p.name + ' \u2022 ' + r.region));
  const row = el('div', 'display:flex;gap:8px;flex-wrap:wrap');
  const a1 = el('a', 'background:#1e3a8a;color:#fff;padding:9px 14px;border-radius:8px;font-size:12px;font-weight:800;text-decoration:none', 'Load Compliance Ledger \u2192');
  a1.href = '?tier=DILG&psgc_city=' + encodeURIComponent(c.code) + '&tenant=' + encodeURIComponent(b.code);
  const b2 = el('button', 'background:#fff;color:#0f172a;border:1px solid #cbd5e1;padding:9px 14px;border-radius:8px;font-size:12px;font-weight:700;cursor:pointer', '\u2190 Back to ' + c.name);
  b2.type = 'button'; b2.onclick = () => navFe(regIdx, provIdx, cityIdx, null);
  row.appendChild(a1); row.appendChild(b2); box.appendChild(row); cv.appendChild(box);
}
buildDirTree(''); renderFe();
