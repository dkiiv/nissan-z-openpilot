#!/usr/bin/env python3
import os, re, html, csv
base='docs/esm'
def strip(t):
    t=re.sub(r'<script.*?</script>','',t,flags=re.S|re.I); t=re.sub(r'<style.*?</style>','',t,flags=re.S|re.I)
    t=re.sub(r'<(?:br|/p|/div|/tr|/h\d|/td|/th|/li)[^>]*>','\n',t,flags=re.I)
    t=re.sub(r'<[^>]+>',' ',t); t=html.unescape(t)
    t=re.sub(r'[ \t]+',' ',t); t=re.sub(r'\n\s*\n+','\n',t)
    return t.strip()
for d in sorted(os.listdir(base)):
    csvp=os.path.join(base,d,'INDEX.csv')
    if not os.path.exists(csvp): continue
    out=os.path.join(base,d,'TEXT.txt')
    if os.path.exists(out) and os.path.getsize(out)>100000: print('skip', d); continue
    n=0
    with open(out,'w') as w:
        for rec in csv.DictReader(open(csvp)):
            p=os.path.join(base,d,'sie',rec['file'])
            if not os.path.exists(p): continue
            t=strip(open(p,'rb').read().decode('utf-8','ignore'))
            w.write(f"\n\n===== [{rec['l1']} > {rec['l2']} > {rec['l3']}] {rec['title']} ({rec['sie_number']}) =====\n")
            w.write(t[:60000]); n+=1
    print(d, n, 'pages ->', os.path.getsize(out)//1024, 'KB')
