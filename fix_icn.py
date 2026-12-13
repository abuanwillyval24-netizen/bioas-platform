p=r'bioas_core\templates\governance\_icn_modals.html'
txt=open(p,encoding='utf-8').read().replace('\u0178\U0001f512 ACTIVE ICN LOCKED','\U0001f512 ACTIVE ICN LOCKED')
lines=txt.splitlines(True)
s=next(i for i,l in enumerate(lines) if '<!-- PHASE 2:' in l)
e=next(i for i,l in enumerate(lines) if i>s and '{% endif %}' in l and '</form>' in lines[i-1])
print('Found Phase 2 lines:', s+1, 'to', e+1)
