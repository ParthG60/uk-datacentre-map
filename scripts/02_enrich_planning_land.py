"""Phase 2a (v2): planning-land constraints for all 164 schemes + local pipeline context.

Green Belt logic (DCW first, planning.data.gov.uk second):
  1. DCW designations / Green Belt fact / previous use decide when they state a position.
  2. If DCW is silent and the site is England, the planning.data.gov.uk green-belt hit is used.
  3. Urban previous use with DCW silent is treated as not Green Belt (API is not trusted there).

Inputs:  data/tidy/sites.csv (from 01), data/raw/planning_api_cache.json (keyed by URL)
Output:  data/tidy/sites_enriched_land.csv
"""
import csv, json, math, re, time, urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW, TIDY = ROOT / "data/raw", ROOT / "data/tidy"
CACHE_F = RAW / "planning_api_cache.json"
DATASETS = ["green-belt", "flood-risk-zone", "ancient-woodland", "area-of-outstanding-natural-beauty"]
BASE = "https://www.planning.data.gov.uk/entity.json?latitude={lat}&longitude={lon}" + \
       "".join(f"&dataset={d}" for d in DATASETS) + "&limit=50"
RADIUS_KM = 15

cache = json.loads(CACHE_F.read_text()) if CACHE_F.exists() else {}
stats = Counter()


def api(url):
    if url in cache:
        stats["api_cache_hit"] += 1
        return cache[url]
    time.sleep(0.2)
    stats["api_live_call"] += 1
    try:
        with urllib.request.urlopen(url, timeout=40) as r:
            data = json.load(r)
    except Exception as e:
        stats["api_error"] += 1
        return {"error": str(e)}
    cache[url] = data
    return data


def haversine_km(a, b):
    la1, lo1, la2, lo2 = map(math.radians, [a[0], a[1], b[0], b[1]])
    d = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(d))


GB_POS = re.compile(r"\bgreen belt\b", re.I)
GB_NEG = re.compile(r"not in the green belt|outside the green belt|not green belt|not in green belt", re.I)
GREY = re.compile(r"grey belt", re.I)
URBAN = re.compile(r"industrial|brownfield|warehouse|office|car park|airport|former|depot|trading estate|retail|hospital|mill", re.I)
# non-England (DCW previous_use only): greenfield/countryside vs urban/brownfield cues
NON_ENG_GREEN = re.compile(r"greenfield|farmland|agricultur|grassland|moorland|countryside|green wedge|green belt|"
                           r"woodland|scrub|open space|open land|fields?\b|pasture|meadow|moss\b", re.I)
NON_ENG_BROWN = re.compile(r"brownfield|former|industrial|factory|works|depot|airfield|airport|\btips?\b|landfill|"
                           r"demolish|power station|colliery|opencast|open cast|mine\b|warehouse|park and ride|"
                           r"steelworks|smelter|ibm|enterprise zone|derelict|radiator|mill\b|firing range|"
                           r"ministry of defence|\bmod\b|oil and gas|vacant|disused|aluminium", re.I)


def green_belt(s):
    """returns (status, verified_bool_or_None, source)"""
    dcw = " ".join([s.get("designations", ""), s.get("previous_use", ""), s.get("green_belt_dcw", "")])
    dcw = re.sub(r"Not stated in the sources we hold", " ", dcw)
    if GB_NEG.search(dcw):
        return "Not Green Belt (DCW)", False, "DCW"
    if GB_POS.search(dcw):
        if re.search(r"partly|part of|part\)", dcw, re.I):
            return "Partly Green Belt (DCW)", True, "DCW"
        if GREY.search(dcw):
            return "Grey belt (reclassified from Green Belt)", True, "DCW"
        return "Designated Green Belt", True, "DCW"
    if s["country"].strip() != "England":
        # no planning.data.gov.uk coverage outside England: classify land from DCW previous use (no GB stated)
        pu = s.get("previous_use", "")
        g, b = bool(NON_ENG_GREEN.search(pu)), bool(NON_ENG_BROWN.search(pu))
        if g and b:
            return "Mixed brownfield + greenfield (DCW previous use; no GB stated)", None, "DCW previous_use"
        if g:
            return "Countryside / greenfield (DCW previous use; no GB stated)", None, "DCW previous_use"
        if b:
            return "Urban / brownfield (DCW previous use; no GB stated)", None, "DCW previous_use"
        return "Unknown (DCW silent)", None, "none"
    if s.get("_api_gb") is not None:
        if s["_api_gb"]:
            return "Designated Green Belt (planning.data.gov.uk)", True, "planning.data.gov.uk"
        if URBAN.search(s.get("previous_use", "")):
            return "Not Green Belt (urban previous use)", False, "DCW previous use"
        return "Not Green Belt (no API hit)", False, "planning.data.gov.uk"
    return "Unknown", None, "none"


sites = list(csv.DictReader((TIDY / "sites.csv").open()))
rows = []
for s in sites:
    row = dict(s)
    if s["country"].strip() == "England" and s["lat"] and s["lon"]:
        stats["england"] += 1
        d = api(BASE.format(lat=float(s["lat"]), lon=float(s["lon"])))
        ents = d.get("entities", []) if "error" not in d else []
        ds = Counter(e.get("dataset", "") for e in ents)
        s["_api_gb"] = ds["green-belt"] > 0
        row.update(flood_zone_hits=ds["flood-risk-zone"], ancient_woodland_hit=ds["ancient-woodland"] > 0,
                   aonb_hit=ds["area-of-outstanding-natural-beauty"] > 0)
    else:
        s["_api_gb"] = None
        row.update(flood_zone_hits="", ancient_woodland_hit="", aonb_hit="")
    status, verified, src = green_belt(s)
    row.update(green_belt_status=status, green_belt_verified=verified, green_belt_source=src,
               green_belt_api_hit=s["_api_gb"] if s["_api_gb"] is not None else "")
    rows.append(row)

# pipeline context: same decision body and 15 km neighbours (disclosed MW only where known)
def mw(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


for r in rows:
    others = [o for o in rows if o["site_id"] != r["site_id"]]
    same = [o for o in others if o["decision_body"] == r["decision_body"] and r["decision_body"]]
    near = [o for o in others if o["lat"] and r["lat"] and
            haversine_km((float(r["lat"]), float(r["lon"])), (float(o["lat"]), float(o["lon"]))) <= RADIUS_KM]
    r.update(pipeline_same_body_n=len(same), pipeline_same_body_mw=round(sum(mw(o["disclosed_mw"]) for o in same), 1),
             pipeline_15km_n=len(near), pipeline_15km_mw=round(sum(mw(o["disclosed_mw"]) for o in near), 1))

# non-England "Unknown (DCW silent)": inherit from nearest classified non-England site within 2 km (same land)
for r in rows:
    if r["country"].strip() == "England" or not r["green_belt_status"].startswith("Unknown") or not r["lat"]:
        continue
    cands = [(haversine_km((float(r["lat"]), float(r["lon"])), (float(o["lat"]), float(o["lon"]))), o) for o in rows
             if o["country"].strip() != "England" and o["lat"] and o["site_id"] != r["site_id"]
             and not o["green_belt_status"].startswith("Unknown")]
    cands = [c for c in cands if c[0] <= 2]
    if cands:
        d, o = min(cands, key=lambda c: c[0])
        r.update(green_belt_status=f"{o['green_belt_status']} (inherited from {o['site_id']}, {d:.1f} km)",
                 green_belt_verified=None, green_belt_source="inherited")

CACHE_F.write_text(json.dumps(cache))
fields = list(dict.fromkeys(k for r in rows for k in r.keys()))
with (TIDY / "sites_enriched_land.csv").open("w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=fields, restval="")
    w.writeheader()
    w.writerows(rows)
print("rows:", len(rows), "| stats:", dict(stats), "| cache entries:", len(cache))
print("green belt:", dict(Counter(r["green_belt_status"] for r in rows)))
