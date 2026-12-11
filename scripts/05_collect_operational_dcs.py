"""Phase 2c (v3): UK operational data centres (>=5 MW soft threshold + named hub facilities).

Sources (cached under data/raw/, re-fetch by deleting the cache file):
  - PeeringDB  https://www.peeringdb.com/api/fac?country=GB&depth=0  (lat/lon, net_count, website, org)
    NB: the default (depth>0) request is throttled for anonymous users; depth=0 works.
  - DataCenterDispatch UK  https://www.map.datacenterdispatch.org/regions/united-kingdom.html
    (MW, operator, city; rows link to PeeringDB via '#peeringdb/<id>'; JSON-LD gives coordinates)
  - MapOfDataCenters UK  https://mapofdatacenters.com/country/united-kingdom/
    (status + Power MW; name-matched, used only as MW fallback and for the Operating filter)
  - postcodes.io reverse geocode -> country + local authority district (for rates regime and LAD pay ratio)

Outputs (data/tidy/): operational_sites.json, operational_clusters.json
Benefits vs footprint: NO £ cost formulas. Rates regime is stated as text; pay ratio is a lookup only.
"""
import csv, json, re, subprocess, urllib.request
from collections import Counter, defaultdict
from math import asin, cos, radians, sin, sqrt
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from geo_lookup import lookup as geo_lookup

ROOT = Path(__file__).resolve().parents[1]
RAW, TIDY = ROOT / "data/raw", ROOT / "data/tidy"
TIDY.mkdir(parents=True, exist_ok=True)
MIN_MW = 5.0
LAD_CSV = ROOT / "data/tidy/lad_pay_ratio_rank_latest.csv"  # sibling-of-repo path per brief; absent -> "Not available"

PDB_URL = "https://www.peeringdb.com/api/fac?country=GB&depth=0"
DISPATCH_URL = "https://www.map.datacenterdispatch.org/regions/united-kingdom.html"
MAP_URL = "https://mapofdatacenters.com/country/united-kingdom/"

# hub centre (lat, lon), match radius km
HUBS = {
    "Slough": [(51.5225, -0.6300)],
    "Docklands": [(51.5050, -0.0200)],
    "Park Royal": [(51.5335, -0.2700)],
    "Farnborough": [(51.2790, -0.7600)],
    "Manchester": [(53.4650, -2.2400)],
    "Cardiff / Newport": [(51.4800, -3.1700), (51.5800, -3.0000)],
    "Lanarkshire": [(55.8450, -3.9460)],
}
HUB_RADIUS_KM = 12.0

RATES = {
    "England": ("England: 50% central share of business rates (statutory); the 50% local share is retained by the "
                "billing authority, subject to tariff/top-up. Slough audited benchmark: GBP 45.28m gross -> 20.6% / "
                "GBP 9.33m net local capture. Plant and machinery exclusion (SI 2000/540) is a valuation question."),
    "Scotland": "Scotland: national non-domestic rates pool; Scottish Government sets poundage and redistributes by population (no local retention).",
    "Wales": "Wales: national non-domestic rates pool; Welsh Government sets poundage and redistributes (no local retention).",
}
HEAT = "None disclosed"  # no heat-network source scraped in v3; labelled as not verified
NOT_DISCLOSED = "Not disclosed"


def get_json(url, cache):
    if not cache.exists():
        subprocess.run(["curl", "-sL", "-m", "60", url, "-o", str(cache)], check=False)
    return json.loads(cache.read_text())


def get_text(url, cache):
    if not cache.exists() or cache.stat().st_size == 0:
        subprocess.run(["curl", "-sL", "-m", "60", url, "-o", str(cache)], check=False)
    return cache.read_text(errors="ignore")


def strip(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s)).replace("&amp;", "&").strip()


def mw_num(txt):
    m = re.search(r"([\d,]*\.?\d+)", txt or "")
    return float(m.group(1).replace(",", "")) if m else None


def haversine(a, b):
    la1, lo1, la2, lo2 = map(radians, [a[0], a[1], b[0], b[1]])
    d = sin((la2 - la1) / 2) ** 2 + cos(la1) * cos(la2) * sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371 * asin(sqrt(d))


def hub_of(lat, lon):
    if lat is None or lon is None:
        return ""
    best, bd = "", HUB_RADIUS_KM
    for name, centres in HUBS.items():
        for c in centres:
            d = haversine((lat, lon), c)
            if d <= bd:
                best, bd = name, d
    return best


# ---------- 1. PeeringDB ----------
pdb_cache = RAW / "peeringdb_fac_gb.json"
pdb_raw = get_json(PDB_URL, pdb_cache)
if "data" not in pdb_raw:
    pdb_cache.unlink()  # don't keep a throttled response as cache
    raise SystemExit(f"PeeringDB returned no data (throttled?): {pdb_raw.get('message', '')[:120]}; "
                     f"delete {pdb_cache.name} and retry later")
pdb = {f["id"]: f for f in pdb_raw["data"] if f.get("country") == "GB" and f.get("status") == "ok"}
print("PeeringDB GB facilities:", len(pdb))

# ---------- 2. DataCenterDispatch (MW + city + operator + PeeringDB id + coords) ----------
disp_html = get_text(DISPATCH_URL, RAW / "dispatch_uk.html")
geo_by_name = {}
for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', disp_html, re.S):
    try:
        for it in json.loads(block).get("itemListElement", []):
            p = it.get("item", {})
            g = p.get("geo")
            if g:
                geo_by_name[p.get("name", "")] = (float(g["latitude"]), float(g["longitude"]))
    except (json.JSONDecodeError, KeyError, TypeError):
        pass
disp = []
for row in re.findall(r"<tr[^>]*>(.*?)</tr>", disp_html, re.S):
    cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
    if len(cells) < 9:
        continue
    pid = re.search(r"#peeringdb/(\d+)", cells[0])
    name = strip(cells[0])
    disp.append(dict(name=name, pdb_id=int(pid.group(1)) if pid else None, operator=strip(cells[1]),
                     city=strip(cells[2]), mw=mw_num(strip(cells[5])), type=strip(cells[7]),
                     geo=geo_by_name.get(name)))
print("Dispatch UK rows:", len(disp), "| with PeeringDB id:", sum(d["pdb_id"] is not None for d in disp))

# ---------- 3. MapOfDataCenters (Operating + Power MW, name-matched) ----------
map_html = get_text(MAP_URL, RAW / "mapofdatacenters_uk.html")
map_op = {}
for row in re.findall(r"<tr>(.*?)</tr>", map_html, re.S):
    if "Operating" not in row:
        continue
    cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
    if len(cells) < 5:
        continue
    map_op[re.sub(r"[^a-z0-9]", "", strip(cells[0]).lower())] = dict(
        name=strip(cells[0]), mw=mw_num(strip(cells[4])), operator=strip(cells[2]))
print("MapOfDataCenters Operating rows:", len(map_op))


def map_mw(name):
    key = re.sub(r"[^a-z0-9]", "", name.lower())
    hit = map_op.get(key)
    if hit and hit["mw"]:
        return hit["mw"]
    # loose match: Map name contained in (or containing) the facility name
    for k, v in map_op.items():
        if len(k) >= 8 and (k in key or key in k) and v["mw"]:
            return v["mw"]
    return None


# ---------- 4. union by PeeringDB id (Dispatch rows first, then PeeringDB-only facilities) ----------
facs = {}
for d in disp:
    key = d["pdb_id"] if d["pdb_id"] is not None else f"dispatch:{d['name']}"
    p = pdb.get(d["pdb_id"], {}) if d["pdb_id"] is not None else {}
    lat = p.get("latitude") or (d["geo"][0] if d["geo"] else None)
    lon = p.get("longitude") or (d["geo"][1] if d["geo"] else None)
    facs[key] = dict(name=d["name"], operator=d["operator"] or p.get("org_name", ""), city=d["city"] or p.get("city", ""),
                     lat=lat, lon=lon, mw=d["mw"], mw_source="DataCenterDispatch" if d["mw"] else "",
                     pdb_id=d["pdb_id"], net_count=p.get("net_count"), website=p.get("website", ""), dtype=d["type"])
for pid, p in pdb.items():
    if pid in {d["pdb_id"] for d in disp}:
        continue
    facs[pid] = dict(name=p["name"], operator=p.get("org_name", ""), city=p.get("city", ""),
                     lat=p.get("latitude"), lon=p.get("longitude"), mw=None, mw_source="", pdb_id=pid,
                     net_count=p.get("net_count"), website=p.get("website", ""), dtype="")
for f in facs.values():  # MapOfDataCenters MW fallback
    if f["mw"] is None:
        m = map_mw(f["name"])
        if m:
            f["mw"], f["mw_source"] = m, "MapOfDataCenters"

# Exclusions (PeeringDB ids): closed LHR21 record; SloughIX is an internet exchange, not a data-centre building.
EXCLUDE_PDB = {79: "Digital Realty London LHR21 (closed)", 571: "SloughIX (internet exchange)"}
# Duplicate tenant pin: EXA GS2 sits inside Global Switch London East (pdb-47). Keep pdb-47; carry MW over if it has none.
DUP_OF = {11970: 47}
for dup, keep in DUP_OF.items():
    d = facs.pop(dup, None)
    if d and d["mw"] and facs.get(keep) and facs[keep]["mw"] is None:
        facs[keep]["mw"], facs[keep]["mw_source"] = d["mw"], d["mw_source"] + " (carried over from EXA GS2 tenant pin)"
for pid in EXCLUDE_PDB:
    facs.pop(pid, None)

# ---------- 5. keep >=5 MW or hub facility; reverse-geocode country + LAD ----------
kept = [f for f in facs.values() if (f["mw"] or 0) >= MIN_MW or hub_of(f["lat"], f["lon"])]
kept = [f for f in kept if f["lat"] is not None and f["lon"] is not None]
print("kept (>=5 MW or hub, with coords):", len(kept), "| >=5 MW:", sum((f["mw"] or 0) >= MIN_MW for f in kept))

cache_pc = RAW / "postcodes_reverse_cache.json"
pc = json.loads(cache_pc.read_text()) if cache_pc.exists() else {}
todo = [f for f in kept if "postcode" not in pc.get(f"{f['lat']:.5f},{f['lon']:.5f}", {})]
for i in range(0, len(todo), 100):
    batch = todo[i:i + 100]
    body = json.dumps({"geolocations": [dict(longitude=f["lon"], latitude=f["lat"], radius=1000, limit=1) for f in batch]}).encode()
    req = urllib.request.Request("https://api.postcodes.io/postcodes", data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        res = json.load(r)["result"]
    for f, item in zip(batch, res):
        hit = (item.get("result") or [None])[0] or {}
        pc[f"{f['lat']:.5f},{f['lon']:.5f}"] = dict(country=hit.get("country", ""), lad=hit.get("admin_district", ""),
                                                  lad_code=(hit.get("codes") or {}).get("admin_district", ""),
                                                  postcode=hit.get("postcode", ""))
cache_pc.write_text(json.dumps(pc))

# Manual record: Vantage CWL1 (Newport) is not in PeeringDB/DCD with coordinates; MW from Savills H1 2026 / Vantage.
MANUAL = [dict(sid="manual-vantage-cwl1", name="Vantage Data Centers Cardiff / Newport (CWL1)", operator="Vantage Data Centers",
               city="Newport", lat=51.553, lon=-3.038, mw=130.0, mw_source="Savills H1 2026 / Vantage", pdb_id=None,
               net_count=None, website="", dtype="", postcode="NP10 8UW",
               geo_country="Wales", geo_lad="Newport", geo_lad_code="W06000022",
               voa_extra_pcs=["NP108DE"])]  # CWL13 Celtic Lakes VOA unit, same campus, different postcode
for m in MANUAL:
    pc[f"{m['lat']:.5f},{m['lon']:.5f}"] = dict(country=m["geo_country"], lad=m["geo_lad"], lad_code=m["geo_lad_code"], postcode=m["postcode"])
    kept.append(m)

# ---------- 5b. VOA 2026 data-centre match (from 06_fetch_voa_rates.py) ----------
# Rule: same postcode (no spaces) AND a distinctive name token shared with the VOA firm/number/address -> "postcode+name";
# else the postcode holds exactly one VOA data-centre property -> "postcode (unique)"; else unmatched.
voa_path = TIDY / "voa_2026_datacentres_properties.csv"
voa = list(csv.DictReader(voa_path.open())) if voa_path.exists() else []
voa_by_pc = defaultdict(list)
for r in voa:
    voa_by_pc[r["postcode_nospace"]].append(r)
VOA_STOP = {"DATA", "CENTRE", "CENTER", "DC", "LONDON", "UK", "LTD", "LIMITED", "THE", "AND", "UNIT", "SITE", "PREMISES",
            "CAMPUS", "SERVICES", "GROUP", "MANCHESTER", "SLOUGH", "PARK", "ROAD", "AVENUE", "WAY",
            "HOUSE", "HOTEL", "SERVER", "HOSTING", "IOMART", "MELBOURNE"}


def toks(s):
    return {t for t in re.findall(r"[A-Z0-9]{3,}", (s or "").upper()) if t not in VOA_STOP}


def voa_match(name, operator, postcode):
    """Name match uses the facility's own name only: operator tokens ('Melbourne Server Hosting') falsely linked
    iomart Turing House (pdb-1243) to Reynolds House units that belong to iomart DC7 Reynolds (pdb-1264)."""
    cands = voa_by_pc.get(postcode, [])
    if not cands:
        return "", []
    nt = toks(name)
    named = [c for c in cands if nt & toks(f"{c['firm_name']} {c['number_or_name']} {c['full_property_id']}")]
    if named:
        return "postcode+name", named
    if len(cands) == 1:
        return "postcode (unique)", cands
    return "", []


for f in kept:
    f["postcode"] = pc[f"{f['lat']:.5f},{f['lon']:.5f}"].get("postcode", "")
    f["geo"] = geo_lookup(f["postcode"], pc[f"{f['lat']:.5f},{f['lon']:.5f}"].get("country", ""))
    f["voa_method"], f["voa_hits"] = voa_match(f["name"], f["operator"], f["postcode"].replace(" ", ""))
    extra = [r for pc_ in f.get("voa_extra_pcs", []) for r in voa_by_pc.get(pc_, [])]  # manual sites: campus postcodes
    if extra:
        f["voa_method"] = f["voa_method"] or "manual postcode list"
        f["voa_hits"] = f["voa_hits"] + extra

# LAD pay ratio (file currently absent -> stated as not available)
lad_pay = {}
if LAD_CSV.exists():
    rd = list(csv.DictReader(LAD_CSV.open()))
    name_col = next((c for c in rd[0].keys() if re.search(r"name|nm|lad", c, re.I)), None)
    val_col = next((c for c in rd[0].keys() if "ratio" in c.lower()), None)
    if name_col and val_col:
        lad_pay = {r[name_col].strip().lower(): r[val_col] for r in rd}
LAD_NOTE = "" if LAD_CSV.exists() else "Not available (lad_pay_ratio_rank_latest.csv not found)"

# ---------- 6. output ----------
sites = []
for f in kept:
    g = pc[f"{f['lat']:.5f},{f['lon']:.5f}"]
    ctry = g["country"] or ""
    rates = RATES.get(ctry, "Not verified in this build (outside England/Scotland/Wales)")
    lad = g["lad"]
    sites.append(dict(
        id=f.get("sid") or (f"pdb-{f['pdb_id']}" if f["pdb_id"] is not None else f"dispatch-{re.sub(r'[^a-z0-9]+', '-', f['name'].lower())}"),
        name=f["name"], operator=f["operator"], city=f["city"], country=ctry, lat=round(f["lat"], 5), lon=round(f["lon"], 5),
        mw=f["mw"], mw_source=f["mw_source"] or "none", mw_threshold_pass=(f["mw"] or 0) >= MIN_MW,
        hub=hub_of(f["lat"], f["lon"]), facility_type=f["dtype"],
        peeringdb_url=f"https://www.peeringdb.com/fac/{f['pdb_id']}" if f["pdb_id"] is not None else "",
        net_count=f["net_count"], website=f["website"],
        local_authority=lad, lad_code=g["lad_code"],
        lad_pay_ratio=lad_pay.get(lad.lower(), "No match") if lad_pay else LAD_NOTE,
        business_rates_rule=rates, heat_network=HEAT,
        water_company=f["geo"][0] or "Not mapped", ea_water_stress=f["geo"][1] or "Not mapped",
        dno_operator=f["geo"][2] or "Not mapped", cooling_water=NOT_DISCLOSED,
        postcode=f["postcode"], voa_match_method=f["voa_method"] or "none", voa_property_count=len(f["voa_hits"]),
        voa_rv_gbp=sum(int(h["rv_gbp"]) for h in f["voa_hits"]) if f["voa_hits"] else None,
        voa_gross_rates_gbp=round(sum(float(h["gross_rates_gbp"]) for h in f["voa_hits"]), 2) if f["voa_hits"] else None,
        voa_properties=[dict(uarn=h["uarn"], address=h["full_property_id"], rv_gbp=int(h["rv_gbp"]),
                             council=h["council_name"]) for h in f["voa_hits"]],
    ))
# Same-facility exclusions: live PeeringDB record that is the same DCW pipeline site (Under construction / Approved).
# Explicit map on purpose: nearby live campuses (Equinix LD4-10, Global Switch, Iron Mountain LON-1, Telehouse Docklands)
# are separate buildings from the pipeline expansions and stay live.
PIPELINE_SAME_FACILITY = {"pdb-15214": "ada-docklands-west-silvertown"}  # Ada Infrastructure (Docklands)
DCW_PIPE = {r["site_id"]: r["lifecycle"] for r in csv.DictReader((TIDY / "sites_enriched_full.csv").open())}
for pid, sid in PIPELINE_SAME_FACILITY.items():
    assert DCW_PIPE.get(sid) in ("Under Construction", "Approved (not built)"), f"{sid} not a pipeline site"
n_before = len(sites)
sites = [s for s in sites if PIPELINE_SAME_FACILITY.get(s["id"]) is None]
print("excluded pipeline-duplicate operational sites:", n_before - len(sites))
sites.sort(key=lambda s: -(s["mw"] or 0))
(TIDY / "operational_sites.json").write_text(json.dumps(sites, indent=2, ensure_ascii=False))

clusters = []
for hub, centres in HUBS.items():
    members = [s for s in sites if s["hub"] == hub]
    disclosed = [s for s in members if s["mw"] is not None]
    uarns = {p["uarn"]: p for s in members for p in s["voa_properties"]}  # dedupe shared VOA properties
    clusters.append(dict(
        hub=hub, lat=round(sum(c[0] for c in centres) / len(centres), 4), lon=round(sum(c[1] for c in centres) / len(centres), 4),
        facility_count=len(members), facility_count_ge5mw=sum(s["mw_threshold_pass"] for s in members),
        disclosed_mw_facilities=len(disclosed), disclosed_mw_total=round(sum(s["mw"] for s in disclosed), 1),
        operators=sorted({s["operator"] for s in members if s["operator"]}),
        voa_matched_facilities=sum(s["voa_rv_gbp"] is not None for s in members),
        voa_rv_gbp=sum(p["rv_gbp"] for p in uarns.values()) or None,
        voa_gross_rates_gbp=round(sum(float(h["gross_rates_gbp"]) for h in voa if h["uarn"] in uarns), 2) or None,
    ))
(TIDY / "operational_clusters.json").write_text(json.dumps(clusters, indent=2, ensure_ascii=False))
print("operational_sites:", len(sites), "| >=5 MW:", sum(s["mw_threshold_pass"] for s in sites),
      "| clusters:", {c["hub"]: c["facility_count"] for c in clusters})
print("VOA match:", dict(Counter(s["voa_match_method"] for s in sites)),
      "| VOA properties matched (unique UARN):", len({p["uarn"] for s in sites for p in s["voa_properties"]}),
      "| of", len(voa), "| matched RV GBP (sum over sites, may double count):", sum(s["voa_rv_gbp"] or 0 for s in sites))
