#!/usr/bin/env python3
import csv, os, xml.etree.ElementTree as ET
base='docs/esm'
allrows=[]
for d in sorted(os.listdir(base)):
    p=os.path.join(base,d,'allsie.xml')
    if not os.path.exists(p): continue
    root=ET.parse(p).getroot()
    for r in root.findall('row'):
        a=r.attrib
        rec={'year':d,'l1':a.get('LEVEL1_NAME',''),'l2':a.get('LEVEL2_NAME',''),'l3':a.get('LEVEL3_NAME',''),
             'title':a.get('SIE_TITLE',''),'sie_number':a.get('SIE_NUMBER',''),'dtc':a.get('DTC_CODE',''),
             'file':a.get('SIE_FILEPATH','').lstrip('./'),'search':a.get('SEARCHSTRING','')}
        allrows.append(rec)
    # per-year csv
    with open(os.path.join(base,d,'INDEX.csv'),'w',newline='') as f:
        w=csv.DictWriter(f, fieldnames=['l1','l2','l3','title','sie_number','dtc','file'])
        w.writeheader()
        for rec in allrows:
            if rec['year']==d: w.writerow({k:rec[k] for k in w.fieldnames})
with open(os.path.join(base,'INDEX_ALL_YEARS.csv'),'w',newline='') as f:
    w=csv.DictWriter(f, fieldnames=['year','l1','l2','l3','title','sie_number','dtc','file','search'])
    w.writeheader(); w.writerows(allrows)
print('rows', len(allrows))
import collections
print(collections.Counter(r['year'] for r in allrows))
