"""Phase 2b (v2): water company, EA water stress, WRMP24 headline, DNO, business-rates framework.

Input:  data/tidy/sites_enriched_land.csv (from 02)
Output: data/tidy/sites_enriched_full.csv

Water/DNO: 40 hand-verified sites (MAP) override a postcode-area lookup (geo_lookup.py) that covers every site.
Postcode comes from the postcodes.io reverse cache (raw/postcodes_reverse_cache.json), fetched when missing.
Basis column says which rule applied. Water stress = EA 2021 classification by company (not by WRZ).
"""
import csv
import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from geo_lookup import STRESS, lookup as geo_lookup

ROOT = Path(__file__).resolve().parents[1]
TIDY = ROOT / "data/tidy"

WRMP = {
    "Thames Water": "Largest London/Thames supply-demand gap; WRMP24 centres on SESRO (Abingdon-area reservoir) plus leakage and demand cuts.",
    "Affinity Water": "Serious stress; Herts/Bucks gap closed mainly by demand management and new groundwater/transfer options in WRMP24.",
    "Anglian Water": "Serious stress (East Anglia); WRMP24 relies on Fens Reservoir and regional transfers.",
    "Essex & Suffolk Water": "Serious stress; WRMP24 deficit in Essex addressed through demand management and bulk transfers.",
    "South East Water": "Serious stress (Kent/Sussex); WRMP24 deficit closed by demand management and new resource schemes.",
    "Southern Water": "Serious stress; WRMP24 requires new resource and Kent-Sussex transfers.",
    "Wessex Water": "Moderate stress (Bristol); WRMP24 relies on demand management and new supply options.",
    "Yorkshire Water": "Not in serious stress; WRMP24 surplus-to-moderate, no large reservoir headline.",
    "United Utilities": "Not in serious stress; north-west supply broadly balanced in WRMP24.",
    "Northumbrian Water": "Not in serious stress; WRMP24 north-east supply broadly balanced.",
    "Dŵr Cymru Welsh Water": "Not subject to EA stress test; WRMP24 Wales-wide, leakage and reservoir maintenance focus.",
    "Scottish Water": "Not subject to EA stress test; SEPA/Scottish Water abstraction limits apply.",
}

# site_id -> (water company, DNO)
MAP = {
    "abbots-langley": ("Affinity Water", "UKPN"),
    "dare-dc-st-cleres-stanford-le-hope": ("Essex & Suffolk Water", "UKPN"),
    "longmarsh-green-energy": ("Anglian Water", "UKPN"),
    "loughton-nscale": ("Essex & Suffolk Water", "UKPN"),
    "north-weald": ("Essex & Suffolk Water", "UKPN"),
    "norwich-apex": ("Anglian Water", "UKPN"),
    "quest-park": ("Anglian Water", "UKPN"),
    "south-mimms": ("Affinity Water", "UKPN"),
    "thurrock-arena-essex": ("Essex & Suffolk Water", "UKPN"),
    "tylers-way-hertsmere": ("Affinity Water", "UKPN"),
    "brick-lane": ("Thames Water", "UKPN"),
    "east-havering": ("Essex & Suffolk Water", "UKPN"),
    "kao-frogmore-park-royal": ("Thames Water", "UKPN"),
    "wansbeck": ("Northumbrian Water", "NPG"),
    "platform-bank-quay-warrington": ("United Utilities", "ENW"),
    "silicon-sands-blackpool": ("United Utilities", "ENW"),
    "court-lane-iver": ("Thames Water", "SSEN Southern"),
    "culham": ("Thames Water", "SSEN Southern"),
    "dartford-new-barn-road": ("South East Water", "UKPN"),
    "purchas-road-didcot": ("Thames Water", "SSEN Southern"),
    "slough-manor-farm": ("Thames Water", "SSEN Southern"),
    "thames-valley-park-reading": ("Thames Water", "SSEN Southern"),
    "wapseys-wood": ("Thames Water", "SSEN Southern"),
    "woodlands-park-iver": ("Thames Water", "SSEN Southern"),
    "avonmouth-data-centre": ("Wessex Water", "NGED"),
    "skelton-grange-leeds": ("Yorkshire Water", "NPG"),
    "auchtertool": ("Scottish Water", "SPEN"),
    "bishopbriggs": ("Scottish Water", "SPEN"),
    "chapelcross": ("Scottish Water", "SPEN"),
    "chapelhall-dv4": ("Scottish Water", "SPEN"),
    "cockenzie": ("Scottish Water", "SPEN"),
    "hunterston": ("Scottish Water", "SPEN"),
    "larbert": ("Scottish Water", "SPEN"),
    "ravenscraig-west": ("Scottish Water", "SPEN"),
    "wester-hermiston": ("Scottish Water", "SPEN"),
    "dunbar": ("Scottish Water", "SPEN"),
    "amlwch-octel": ("Dŵr Cymru Welsh Water", "SPEN"),
    "cardiff-east-park-and-ride": ("Dŵr Cymru Welsh Water", "NGED"),
    "mwyndy-cross-data-centre": ("Dŵr Cymru Welsh Water", "NGED"),
    "teesworks": ("Northumbrian Water", "NPG"),
    "caernarfon": ("Dŵr Cymru Welsh Water", "SPEN"),
}


# Statutory framework (verified against legislation.gov.uk title for SI 2000/540; rate-split figures are the
# standard published framework and should be re-checked against the MHCLG/Scottish Government/Welsh Government guidance).
RATES = {
    "England": ("50% central share; 50% retained locally (fire authority takes 1% of total; the rest to the billing "
                "authority, subject to tariff/top-up and safety net). Plant and machinery excluded from rateable value "
                "under The Valuation for Rating (Plant and Machinery) (England) Regulations 2000 (SI 2000/540). Whether "
                "servers fall within that exclusion is a valuation question, not settled by the title."),
    "Scotland": "National non-domestic rates pool; Scottish Government sets the poundage and redistributes to councils by population.",
    "Wales": "National non-domestic rates pool; Welsh Government sets the poundage and redistributes to councils.",
    "Northern Ireland": "Not verified in this build; rates set regionally, no England-style 50% central share.",
}

RAW = ROOT / "data/raw"
cache_pc = RAW / "postcodes_reverse_cache.json"
pc = json.loads(cache_pc.read_text()) if cache_pc.exists() else {}
rows = list(csv.DictReader((TIDY / "sites_enriched_land.csv").open()))
key = lambda r: f"{float(r['lat']):.5f},{float(r['lon']):.5f}"
todo = [r for r in rows if "postcode" not in pc.get(key(r), {})]
for i in range(0, len(todo), 100):  # postcodes.io bulk reverse, same as 05
    batch = todo[i:i + 100]
    body = json.dumps({"geolocations": [dict(longitude=float(r["lon"]), latitude=float(r["lat"]), radius=1000, limit=1) for r in batch]}).encode()
    req = urllib.request.Request("https://api.postcodes.io/postcodes", data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        res = json.load(resp)["result"]
    for r, item in zip(batch, res):
        hit = (item.get("result") or [None])[0] or {}
        pc[key(r)] = dict(country=hit.get("country", ""), lad=hit.get("admin_district", ""),
                          lad_code=(hit.get("codes") or {}).get("admin_district", ""), postcode=hit.get("postcode", ""))
if todo:
    cache_pc.write_text(json.dumps(pc))

out = []
for r in rows:
    ctry = r["country"].strip()
    g = pc.get(key(r), {})
    postcode = g.get("postcode", "")
    if r["site_id"] in MAP:
        wc, dno = MAP[r["site_id"]]
        stress = STRESS[wc] if wc in STRESS else f"N/A ({ctry})"
        basis = "hand-verified by location"
    else:
        wc, stress, dno = geo_lookup(postcode, ctry)
        basis = f"postcode-area lookup ({postcode or 'no postcode'}; approx.)"
    wc, stress, dno = wc or "Not mapped", stress or "Not mapped", dno or "Not mapped"
    r.update(
        postcode=postcode, lad_2021=g.get("lad", ""),
        water_company=wc, water_company_basis=basis,
        ea_water_stress=stress,
        wrmp24_headline=WRMP.get(wc, ""),
        dno_operator=dno,
        business_rates_framework=RATES.get(ctry, RATES["Northern Ireland"]),
    )
    out.append(r)

fields = list(dict.fromkeys(k for r in out for k in r.keys()))
with (TIDY / "sites_enriched_full.csv").open("w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=fields, restval="")
    w.writeheader()
    w.writerows(out)
from collections import Counter
print("rows written:", len(out), "| Not mapped water:", sum(r["water_company"] == "Not mapped" for r in out), "| Not mapped DNO:", sum(r["dno_operator"] == "Not mapped" for r in out))
