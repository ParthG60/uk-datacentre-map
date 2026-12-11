"""Phase 3 (v3): compile the web bundle for the opposition-map dashboard.

Inputs:  data/tidy/sites_enriched_full.csv, timeline.csv, campaigns.csv, national_petitions.json, issues_taxonomy.json,
         operational_sites.json + operational_clusters.json (05), aigz_zones.geojson (01)
Output:  site/data/uk_dc_dashboard.json

Issue base N = schemes with opposition_status == "Stated issues" ONLY (never diluted by
"Contested (reasons unstated)" or "No opposition recorded"). P(col | row) uses the same base.
"""
import csv, json, re, sys
from collections import Counter
from datetime import date
from itertools import combinations
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from geo_lookup import AIGZ_CIRCLES, in_aigz_circle

ROOT = Path(__file__).resolve().parents[1]
TIDY, SITE = ROOT / "data/tidy", ROOT / "site/data"
SITE.mkdir(parents=True, exist_ok=True)

NUM = {"lat", "lon", "disclosed_mw", "it_capacity_mw", "total_power_mw", "implied_mw", "site_area_ha",
       "floorspace_sqm", "public_objection_count", "developer_claimed_jobs_n", "petition_sig_total",
       "pipeline_same_body_n", "pipeline_same_body_mw", "pipeline_15km_n", "pipeline_15km_mw", "flood_zone_hits"}
BOOL = {"contested", "ai_growth_zone", "ai_growth_zone_confirmed", "ai_growth_zone_claimed",
        "aonb_hit", "ancient_woodland_hit", "green_belt_api_hit"}

taxonomy = json.loads((TIDY / "issues_taxonomy.json").read_text())
ISSUES = [t for t in taxonomy if "keyword_regex" in t]
ISSUE_IDS = [t["id"] for t in ISSUES]
LABEL = {t["id"]: t["label"] for t in ISSUES}


def typed(row):
    out = {}
    for k, v in row.items():
        if k in NUM:
            try:
                out[k] = float(v) if v not in ("", None) else None
            except ValueError:
                out[k] = None
        elif k in BOOL:
            out[k] = {"True": True, "False": False}.get(v, None)
        elif k == "green_belt_verified":
            out[k] = {"True": True, "False": False}.get(v, None)
        elif k == "issues":
            out[k] = [x for x in v.split("|") if x]
        elif k == "sources_json":
            out["sources"] = json.loads(v or "{}")
        elif k in ("claims_opposition", "campaigns_list", "petition_titles"):
            out[k] = [x for x in v.split(" || ") if x]
        else:
            out[k] = v
    out.pop("sources_json", None)
    return out


sites = [typed(r) for r in csv.DictReader((TIDY / "sites_enriched_full.csv").open())]
assert len(sites) == 164, f"expected 164 schemes, got {len(sites)}"

# AIGZ flags come from the shared circles in geo_lookup (same source as 01), so the map and the flags agree.
WASTE_HEAT_RE = re.compile(r"heat network|waste heat|district heat", re.I)
S106_RE = re.compile(r"\bs106\b|section 106|community fund|\bcil\b|community benefit", re.I)
for s in sites:
    s["ai_growth_zone_confirmed"] = in_aigz_circle(s["lat"], s["lon"])
    s["ai_growth_zone_claimed"] = bool(s["ai_growth_zone"]) and not s["ai_growth_zone_confirmed"]
    # proposed benefits: scanned over the same three fields (cooling_water, claims_opposition, public_objections)
    benefit_text = " ".join([s.get("cooling_water") or "", " ".join(s.get("claims_opposition") or []),
                             s.get("public_objections") or ""])
    s["has_waste_heat"] = bool(WASTE_HEAT_RE.search(benefit_text))
    s["has_s106_community"] = bool(S106_RE.search(benefit_text))

timeline = []
for r in csv.DictReader((TIDY / "timeline.csv").open()):
    timeline.append(dict(site_id=r["site_id"], date=r["date"], text=r["event_text"],
                         source_urls=[u for u in r["source_url"].split("|") if u],
                         source_ids=[i for i in r["source_ids"].split("|") if i],
                         source_type=r["source_type"], is_objection=r["is_objection"] == "True"))

campaigns = list(csv.DictReader((TIDY / "campaigns.csv").open()))
national = json.loads((TIDY / "national_petitions.json").read_text())

# ---------- aggregates ----------
N = len(sites)
opposed = [s for s in sites if s["opposition_status"] == "Stated issues"]  # issue base N
base = len(opposed)
assert all(s["issues"] for s in opposed), "Stated issues must carry >=1 tag"
tags = {s["site_id"]: set(s["issues"]) for s in sites}

issue_freq = []
for i in ISSUE_IDS:
    n = sum(i in tags[s["site_id"]] for s in opposed)
    issue_freq.append(dict(issue_id=i, label=LABEL[i], schemes=n, base_n=base,
                           pct_of_stated=round(100 * n / base, 1) if base else 0))

# P(col | row): row-conditional co-occurrence over opposed schemes
cond = []
for i in ISSUE_IDS:
    n_i = sum(i in tags[s["site_id"]] for s in opposed)
    cond.append([round(sum(i in tags[s["site_id"]] and j in tags[s["site_id"]] for s in opposed) / n_i, 3)
                 if n_i else None for j in ISSUE_IDS])
cooc_counts = [[sum(i in tags[s["site_id"]] and j in tags[s["site_id"]] for s in opposed)
                for j in ISSUE_IDS] for i in ISSUE_IDS]

# issue bundles: most common 2- and 3-issue combinations within a scheme
bundle_ct = Counter()
for s in opposed:
    t = sorted(tags[s["site_id"]])
    for k in (2, 3):
        for combo in combinations(t, k):
            bundle_ct[combo] += 1
top_bundles = [dict(issues=list(c), labels=[LABEL[x] for x in c], schemes=n)
               for c, n in bundle_ct.most_common(12) if n >= 2]

outcome_ct = Counter(s["outcome_group"] for s in sites)
mw_cov = dict(
    disclosed_mw=sum(s["disclosed_mw"] is not None for s in sites),
    implied_mw_only=sum(s["disclosed_mw"] is None and s["implied_mw"] is not None for s in sites),
    no_mw=sum(s["disclosed_mw"] is None and s["implied_mw"] is None for s in sites),
    disclosed_total_mw=round(sum(s["disclosed_mw"] or 0 for s in sites), 1),
    implied_total_mw=round(sum(s["implied_mw"] or 0 for s in sites), 1),
)
gb_ct = Counter(s["green_belt_status"] for s in sites)

# water claim check (England, mapped sites only): share of water-citing schemes in EA Serious stress
eng_mapped = [s for s in sites if s["country"] == "England" and s["water_company"] != "Not mapped"]
water_claim = [s for s in eng_mapped if "water_scarcity" in tags[s["site_id"]]]
water_serious = [s for s in water_claim if s["ea_water_stress"] == "Serious"]
gb_claim = [s for s in opposed if "green_belt_countryside" in tags[s["site_id"]] and s["country"] == "England"]
gb_actual = [s for s in gb_claim if s["green_belt_verified"] is True]

claims_vs_reality = [
    dict(claim="Water-supply objections", check="share of water-citing England schemes (mapped) in EA Serious water stress",
         numerator=len(water_serious), denominator=len(water_claim),
         pct=round(100 * len(water_serious) / len(water_claim), 1) if water_claim else None),
    dict(claim="Green Belt / countryside objections", check="share of countryside-citing England schemes verified on Green Belt",
         numerator=len(gb_actual), denominator=len(gb_claim),
         pct=round(100 * len(gb_actual) / len(gb_claim), 1) if gb_claim else None,
         caveat="Tag is broad (farmland, wildlife, countryside); verification uses DCW first, planning.data.gov.uk second."),
]

aggregate = dict(
    schemes=N, opposed_base=base, contested=sum(s["contested"] for s in sites),
    outcome_group=dict(outcome_ct),
    mw_coverage=mw_cov,
    green_belt_status=dict(gb_ct),
    housing_subtag=dict(Counter(s["housing_subtag"] for s in sites if s["housing_subtag"] != "n/a")),
    issue_frequency=issue_freq,
    opposition_status=dict(Counter(s["opposition_status"] for s in sites)),
    lifecycle=dict(Counter(s["lifecycle"] for s in sites)),
    scale_tier=dict(Counter(s["scale_tier"] for s in sites)),
    ai_growth_zone=dict(confirmed=sum(s["ai_growth_zone_confirmed"] for s in sites),
                        claimed_only=sum(s["ai_growth_zone_claimed"] for s in sites)),
    cooccurrence=dict(order=ISSUE_IDS, base="schemes with opposition_status == Stated issues",
                      p_col_given_row=cond, counts=cooc_counts),
    top_issue_bundles=top_bundles,
    claims_vs_reality=claims_vs_reality,
)

# existing UK hubs for the optional master toggle (MW from the project brief where given; others not stated)
existing_hubs = [
    dict(name="Slough Trading Estate", area="Slough", mw=416, mw_basis="approx, project brief"),
    dict(name="Park Royal", area="London (Park Royal)", mw=None, mw_basis="not stated"),
    dict(name="Docklands", area="London (Docklands)", mw=None, mw_basis="not stated"),
    dict(name="Farnborough", area="Hampshire", mw=None, mw_basis="not stated"),
    dict(name="Manchester", area="Greater Manchester", mw=None, mw_basis="not stated"),
    dict(name="Cardiff / Newport", area="South Wales", mw=None, mw_basis="not stated"),
]

operational_sites = json.loads((TIDY / "operational_sites.json").read_text())
operational_clusters = json.loads((TIDY / "operational_clusters.json").read_text())
# GOV.UK-confirmed AI Growth Zone hubs (geometry from geo_lookup.AIGZ_CIRCLES) -> smooth 24-vertex circles
AIGZ_NAMES = {
    "culham-oxfordshire": "Culham (Oxfordshire)",
    "north-east-england": "North East England (Cobalt / Cambois)",
    "north-wales": "North Wales (Anglesey / Trawsfynydd)",
    "south-wales": "South Wales (Bridgend / Cardiff-Newport)",
    "scotland-lanarkshire": "Scotland (Lanarkshire: Airdrie / Chapelhall)",
}
AIGZ_HUBS = [dict(id=k, name=AIGZ_NAMES[k], parts=v) for k, v in AIGZ_CIRCLES.items()]


def circle(lat, lon, r_km, n=24):
    import math
    dlat, dlon = r_km / 111.32, r_km / (111.32 * math.cos(math.radians(lat)))
    ring = [[round(lon + dlon * math.cos(2 * math.pi * k / n), 5), round(lat + dlat * math.sin(2 * math.pi * k / n), 5)]
            for k in range(n)]
    return [ring + [ring[0]]]


aigz_zones = dict(type="FeatureCollection", features=[
    dict(type="Feature",
         properties=dict(id=z["id"], name=z["name"], status="GOV.UK-confirmed AI Growth Zone",
                         label_lat=z["parts"][0][0], label_lon=z["parts"][0][1]),
         geometry=dict(type="MultiPolygon", coordinates=[circle(la, lo, r) for la, lo, r in z["parts"]]))
    for z in AIGZ_HUBS])

# VOA 2026 rating list: data-centre properties by billing authority (from 06 -> 05)
voa_councils = list(csv.DictReader((TIDY / "voa_2026_datacentres_by_council.csv").open()))
voa_props = list(csv.DictReader((TIDY / "voa_2026_datacentres_properties.csv").open()))
for c in voa_councils:
    c["dc_count"], c["total_rv_gbp"], c["gross_rates_gbp"] = int(c["dc_count"]), int(c["total_rv_gbp"]), round(float(c["gross_rates_gbp"]), 2)
matched_uarn = {p["uarn"]: p for s in operational_sites for p in s["voa_properties"]}
rates_history = [dict(list_year=int(r["list_year"]), dc_properties=int(r["dc_properties"]), councils=int(r["councils"]),
                      total_rv_gbp=int(r["total_rv_gbp"]), gross_rates_gbp=round(float(r["gross_rates_gbp"]), 2))
                 for r in csv.DictReader((TIDY / "voa_dc_rates_history.csv").open())]
rates_annual = [dict(year=int(r["year"]), fy=r["fy"], list_year=int(r["list_year"]), dc_properties=int(r["dc_properties"]),
                     councils=int(r["councils"]), total_rv_gbp=int(r["total_rv_gbp"]), gross_rates_gbp=round(float(r["gross_rates_gbp"]), 2),
                     england_gross_gbp=round(float(r["england_gross_gbp"]), 2), wales_gross_gbp=round(float(r["wales_gross_gbp"]), 2),
                     local_baseline_gbp=round(float(r["local_baseline_gbp"]), 2), national_share_gbp=round(float(r["national_share_gbp"]), 2))
                for r in csv.DictReader((TIDY / "voa_dc_rates_annual.csv").open())]
council_rates_summary = dict(
    rates_history=rates_history,
    rates_annual=rates_annual,
    annual_note=("Financial years 2022/23 to 2026/27: governing VOA list (2017 for 2022/23; 2023 for 2023/24 to 2025/26; "
                 "2026 for 2026/27) x that year's E&W multipliers. Full list, no effective-date cutoff. Nominal £."),
    history_note=("Same Data Centre filter across 2017, 2023 and 2026 baseline lists. Nominal £ (no inflation adjustment). "
                  "2017: England 0.479 (RV >= 51,000) / 0.466, Wales 0.499. 2023: England 0.512 / 0.499 (threshold 51,000), "
                  "Wales 0.535. 2026 as above."),
    source="VOA Non-Domestic Rating List 2026, baseline epoch 0005 (England & Wales; change updates 02/03 not applied)",
    filter="Primary description CO1 (computer centre family) or description containing DATA CENTRE/CENTER",
    multiplier_note=("2026-27 NDR multipliers applied per property to RV. England: 0.508 (RV >= 500,000), 0.499 (below). "
                     "Wales (Business Wales): 0.515 (RV > 100,000), 0.502 (at or below). Scotland and Northern Ireland "
                     "are not in the VOA England & Wales list."),
    uk_totals=dict(dc_properties=len(voa_props), councils=len(voa_councils),
                   total_rv_gbp=sum(c["total_rv_gbp"] for c in voa_councils),
                   gross_rates_gbp=round(sum(c["gross_rates_gbp"] for c in voa_councils), 2),
                   local_baseline_gbp=rates_annual[-1]["local_baseline_gbp"],
                   national_share_gbp=rates_annual[-1]["national_share_gbp"],
                   matched_operational_sites=sum(s["voa_rv_gbp"] is not None for s in operational_sites),
                   matched_voa_properties=len(matched_uarn),
                   matched_rv_gbp=sum(p["rv_gbp"] for p in matched_uarn.values()),
                   matched_gross_rates_gbp=round(sum(float(p["gross_rates_gbp"]) for p in voa_props if p["uarn"] in matched_uarn), 2)),
    top_by_rv=voa_councils[:15],
    top_by_gross=sorted(voa_councils, key=lambda c: -c["gross_rates_gbp"])[:15],
)

bundle = dict(
    generated=date.today().isoformat(),
    counts=dict(schemes=N, timeline=len(timeline), campaigns=len(campaigns), national_petitions=len(national),
                operational_sites=len(operational_sites),
                operational_sites_ge5mw=sum(x["mw_threshold_pass"] for x in operational_sites)),
    taxonomy=taxonomy,
    aggregate_stats=aggregate,
    existing_hubs=existing_hubs,
    operational_sites=operational_sites,
    operational_clusters=operational_clusters,
    council_rates_summary=council_rates_summary,
    aigz_zones=aigz_zones,
    national_petitions=national,
    campaigns=campaigns,
    sites=sites,
    timeline=timeline,
)
(SITE / "uk_dc_dashboard.json").write_text(json.dumps(bundle, ensure_ascii=False))
print("schemes:", N, "| timeline:", len(timeline), "| campaigns:", len(campaigns), "| national:", len(national))
print("opposed base:", base, "| outcome:", dict(outcome_ct))
print("mw coverage:", mw_cov)
print("issue freq (N=Stated issues=%d):" % base, {x["issue_id"]: x["schemes"] for x in issue_freq})
print("opposition_status:", aggregate["opposition_status"], "| lifecycle:", aggregate["lifecycle"])
print("operational:", len(operational_sites), "| >=5 MW:", bundle["counts"]["operational_sites_ge5mw"],
      "| clusters:", len(operational_clusters))
