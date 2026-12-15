# Nissan Z (RZ34) repair documentation archive — from Nissan TechInfo

Pulled 2026-12-15 during a 1-day TechInfo viewing subscription. All content is © Nissan; personal use.

> **In git you only get** this README, `FINDINGS.md`, `INDEX_ALL_YEARS.csv`, `z_tsbs.json`,
> `z_tsb_links.jsonl` and `tsbs/INDEX.csv`. The per-year manual trees (`*Z/`) and the TSB PDFs
> (`tsbs/Z/`) are gitignored (2+ GB, copyrighted) and live only on the homelab box.

```
docs/esm/
  FINDINGS.md            <- openpilot/coding/CAN answers from the ESM (start here)
  INDEX_ALL_YEARS.csv    <- 23,932 section rows: year,l1,l2,l3,title,sie_number,dtc,file,search
  tsbs/Z/                <- 84 Z-applicable TSBs/TechTalk/CP PDFs + tsbs/INDEX.csv
  2023Z/ ... 2027Z/      <- full service manual per model year
    si/                  <- raw section HTML (page per SIE, with its folder/class)
    <year>Z/sie/...      <- direct tree of HTML + illustration GIFs + WD PDFs + CSS/JS
    INDEX.csv            <- this year's sections
    TEXT.txt             <- all page text concatenated (~9 MB/year) for grep
    allsie.xml           <- ESM's master table of contents (source of INDEX/TEXT)
```

## What each year contains
- 2023 (SM23E00Z34U5): 5,930 pages · 2024 (SM24E00Z34U10): 5,981 · 2025 (SM25E00Z34U8): 6,014 ·
  2026 (SM26E00Z34U6): 6,007 · 2027 (SM27E00Z34U0): in progress at write-time.
- Every section from the factory manual: engine mechanical (incl. VR30DDTT turbocharger removal/install,
  spark plugs), transmission/driveline, brakes, steering (EPS), suspension, restraints, body, HVAC,
  electrical & power control, LAN/CAN, driver assistance (ICC, LDW, AEB, BSW, RCTA, sonar, cameras),
  maintenance, and the wiring diagram PDFs (images/WD_pdf, 77 per manual).
- Illustrations: ~3,800 GIFs per manual (same folders as the HTML references).

## Search tips
```
grep -n -i "turbocharger" docs/esm/2023Z/TEXT.txt | head
grep -n -A40 "Re/programming, Configuration" docs/esm/2025Z/TEXT.txt | head -60
python3 - <<'PY'   # find the HTML page for a hit
import csv
for r in csv.DictReader(open('docs/esm/INDEX_ALL_YEARS.csv')):
    if 'turbocharger' in r['title'].lower() and r['year']=='2023Z': print(r)
PY
```
HTML pages open directly in a browser from `docs/esm/<year>Z/sie/<file>` (the CSS/JS/GIF paths in
the page match this tree, so they render correctly).

## Key pages (2023–2026 all agree; IDs from the 2025 manual)
| Topic | Page id |
|---|---|
| EPS system description & signal flow | SIEMDU-01204370 |
| EPS CONSULT functions / Re-programming Configuration | SIEMDU-01204378 |
| EPS module replacement + programming procedure | SIEMDU-01204394 |
| EPS DTC index | SIEMDU-01204386 |
| EPS wiring diagram PDF | images/WD_pdf/jtgwa6096gb.pdf |
| CAN system specification chart (bus ↔ ECU map) | SIEMDU-01205399 |
| CAN communication signal chart (who sends what) | SIEMDU-01205402 |
| ADAS control unit configuration | SIEMDU-01206094 / SIEMDU-01206096 |
| Front camera unit configuration (server-generated) | SIEMDU-01206531 |
| BCM configuration list (example of a true setting list) | SIEMDU-01205339 |

## TSBs (84) — highlights
ICC/AEB radar obstruction (`NTB19033`), silicone lubricant damaging connectors (`NTB23053`), door glass
bind (`NTB23010`), AXLE click (`NTB12055`), battery testing/storage (`NTB23049`, `NTB09022`), plus 36
TechTalk tech notes. Full list: `tsbs/INDEX.csv` (docType SB/CP/TT, Z model years, file).

## Notes / gaps
- 2027 manual was still downloading when this was written; 2024's 23 year-unique illustration/WD PDFs
  were pending a fresh viewer session (all other 2024 assets were copied from other years' identical files).
- Viewer session tokens live ~20–25 min and are per manual; downloads had to be resumed with fresh tokens.
