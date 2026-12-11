"""Phase 1 (v2): parse all 164 DCW schemes + datacentremap petitions into tidy tables.

Inputs (cached, no re-scrape): data/raw/dcw_home.html, data/raw/schemes/*.html, data/raw/dcmap_petitions.html
Outputs (data/tidy/): sites.csv (164 rows), campaigns.csv, national_petitions.json,
                      timeline.csv (with source_url), issues_taxonomy.json

Taxonomy (9 categories) is applied ONLY to opposition text:
petition titles + campaigns_list + claims_opposition + objection timeline lines.
"""
import csv, html, json, re, subprocess, sys
from difflib import SequenceMatcher
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from geo_lookup import AIGZ_CIRCLES, in_aigz_circle

ROOT = Path(__file__).resolve().parents[1]
RAW, TIDY = ROOT / "data/raw", ROOT / "data/tidy"
PET_DIR = RAW / "petitions"
TIDY.mkdir(parents=True, exist_ok=True)
(RAW / "schemes").mkdir(parents=True, exist_ok=True)
SEP = " || "

# ---------- 9-category zero-conflation taxonomy (opposition text only) ----------
BENEFIT_NOUN = r"(?:jobs?|benefits?|employment|local|community|economic|investment|revenue|business rates|return|skills)"
QUALIFIER = r"(?:limited|low-level|few|little|lack of|not enough)"
TAXONOMY = [
    {"id": "green_belt_countryside", "label": "Green Belt / Countryside",
     "keywords": r"green belt|grey belt|greenfield|green field|farmland|farm land|countryside|agricultur|arable|rural|green space|open land|strategic gap|regional park|green wedge|open space|grazing"},
    {"id": "ecology_wildlife", "label": "Ecology / Wildlife",
     "keywords": r"wildlife|ecolog|habitat|biodivers|nature conservation|nature reserve|species|woodland|\bbats?\b|\bbirds?\b|sssi|ramsar|wetland|hedgerow|protected site"},
    {"id": "flood_risk", "label": "Flood Risk",
     "keywords": r"flood"},
    {"id": "water_scarcity", "label": "Water Scarcity / Supply",
     "keywords": r"water (?:supply|shortage|scarcity|stress|use|usage|demand|consumption|resources|abstraction|company|bills?)|abstraction|aquifer|reservoir|drought|cooling water|thames water|affinity water|welsh water|scottish water"},
    {"id": "grid_energy_bills", "label": "Grid Strain / Energy Bills",
     "keywords": r"\bgrid\b|energy bills?|electricity bills?|\bbills\b|electricity|power demand|power supply|energy demand|energy consumption|\bgwh\b|substation|pylon|energy prices?|power (?:grid|network|lines?)|ratepayer|cost of energy|power[- ]hungry|energy[- ]hungry|power[- ]intensive|energy[- ]intensive"},
    {"id": "air_fossil_pollution", "label": "Air / Fossil Pollution (incl. diesel)",
     "keywords": r"diesel|generators?\b|emission|pollut|air quality|fumes|smoke|\bnox\b|particulate|fossil|gas[- ]fired|gas turbine|gas plant|incinerator|exhaust|carbon|\bco2\b|soot|smog|on-site gas|methane|combustion"},
    {"id": "noise", "label": "Noise",
     "keywords": r"noise|noisy|\bhum\b|humming|vibration|acoustic|decibel|\bdb\b|loud"},
    {"id": "housing_displacement", "label": "Housing Displacement",
     "keywords": r"housing|\bhomes?\b|residential|displac|evict|dwelling|neighbourhood|neighborhood|council estate|tenants?"},
    {"id": "low_local_benefit", "label": "Low Local Benefit",
     # skeptical qualifier must sit next to a benefit noun (or be an explicit phrase)
     "keywords": (r"dumping ground|no (?:local )?benefit|eight jobs|"
                  rf"\b{QUALIFIER}\b[^.;]{{0,40}}\b{BENEFIT_NOUN}\b|"
                  rf"\b{BENEFIT_NOUN}\b[^.;]{{0,40}}\b{QUALIFIER}\b")},
]
TAG_RE = {t["id"]: re.compile(t["keywords"], re.I) for t in TAXONOMY}
HOUSING_SOCIAL = re.compile(r"social housing|affordable|council housing|council estate|tenants?|social rent|housing association", re.I)
HOUSING_PRIVATE = re.compile(r"private|local plan|allocat|speculative|market|housing supply|housing target", re.I)
SKEPTIC = re.compile(r"oppos|object|refus|against|reject|harm|insufficient|concern|unacceptab|would have refused", re.I)
OBJ_RE = re.compile(r"objection|object|oppos|petition|campaign|residents|refus|protest|complain|judicial review|challenge|calls? for|demonstrat|campaigners|councillor", re.I)
NATIONAL_RE = re.compile(r"moratorium|pause|national|parliament|uk-wide|nationwide|all (?:new )?data cent|every data cent|\bban\b|government|westminster", re.I)
URBAN_PREV = re.compile(r"industrial|brownfield|warehouse|office|car park|airport|former|depot|trading estate|retail|hospital|mill", re.I)
EVIDENCE_TEXT = {"A": "Strong: official documents", "B": "Medium: official status; size from developer or press",
                 "C": "Weak: developer or press claims", "D": "Very weak: unverified claims"}


# ---------- v3: manual adjudication of the 6 contested=False & issues>0 leakage sites (source text checked) ----------
LEAK_FIX = {
    "meridian-one-hickstead": dict(contested=True, clear=False),  # CPRE Sussex publishes objections (10 Nov 2026)
    "graven-hill": dict(contested=True, clear=False),  # Ambrosden PC: concerns on power, water, noise, vibration
    "saunderton": dict(contested=True, clear=False),  # Bledlow-cum-Saunderton PC objects to noise-condition variation
    "conesby-data-centre-campus-scunthorpe": dict(contested=True, clear=False),  # Flixborough PC/residents: noise, water
    "alliance-park-acton": dict(contested=False, clear=True),  # false match: 'substation' in approval line; no objectors
    "cyrusone-lon6-iver-heath": dict(contested=False, clear=True),  # false match: PC concern on a house demolition application
}

def scale_tier(mw):
    if mw is None:
        return "Undisclosed"
    return ("Hyperscale (>=100 MW)" if mw >= 100 else "Large (20-99 MW)" if mw >= 20
            else "Mid (5-19 MW)" if mw >= 5 else "Sub-5 MW urban infill")


def lifecycle(s):
    st = s["stage"]
    if re.search(r"under construction|operational", st, re.I):
        return "Under Construction"
    if re.search(r"^Approved|approved on appeal|approved by ministers", st, re.I):
        return "Approved (not built)"
    if re.search(r"^(refused|withdrawn)$", st, re.I):
        return "Refused / Withdrawn"
    if re.search(r"^early stage", st, re.I):
        return "Early / Pre-app"
    return "In Planning / Appeal"


def petition_page_text(url):
    """meta description / og / title from a linked petition page (cached under data/raw/petitions/)"""
    if not url:
        return ""
    PET_DIR.mkdir(parents=True, exist_ok=True)
    dest = PET_DIR / (re.sub(r"[^a-z0-9]+", "-", url.lower())[:120] + ".html")
    raw = fetch(url, dest)
    bits = re.findall(r'<meta[^>]+(?:name|property)="(?:description|og:description|og:title)"[^>]*content="([^"]*)"', raw)
    bits += re.findall(r"<title>(.*?)</title>", raw, re.S)
    return " . ".join(clean(b) for b in bits)


PW_LIBS = Path("/tmp/opencode/nsslibs/lib")  # conda-forge nss/nspr/alsa (no sudo on this box)
PW_CODE = ("import sys; from playwright.sync_api import sync_playwright\n"
           "with sync_playwright() as p:\n"
           " b=p.chromium.launch(args=['--no-sandbox']); pg=b.new_page(locale='en-GB')\n"
           " pg.goto(sys.argv[1], timeout=60000); pg.wait_for_timeout(8000)\n"
           " sys.stdout.write(pg.content()); b.close()")


def pw_fetch(url):
    """Change.org sits behind an AWS WAF challenge (curl gets 202, empty body). Headless Chromium passes it."""
    import os
    env = dict(os.environ, LD_LIBRARY_PATH=f"{PW_LIBS}:{os.environ.get('LD_LIBRARY_PATH', '')}")
    r = subprocess.run([sys.executable, "-c", PW_CODE, url], capture_output=True, text=True, env=env, timeout=150)
    return r.stdout if r.returncode == 0 and "<html" in r.stdout.lower() else ""


def fetch(url, dest):
    if not dest.exists() or dest.stat().st_size == 0:
        subprocess.run(["curl", "-sL", "-m", "40", url, "-o", str(dest)], check=False)
        if dest.stat().st_size == 0 and "change.org" in url:
            dest.write_text(pw_fetch(url), errors="ignore")
    return dest.read_text(errors="ignore")


def clean(s):
    s = re.sub(r"(?s)<(script|style).*?</\1>", " ", s or "")
    s = re.sub(r"(?s)<sup.*?</sup>", " ", s)  # drop citation markers from prose
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def mw_from(txt):
    m = re.search(r"(\d[\d,]*\.?\d*)\s*(GW|MW)\b", txt or "")
    if not m:
        return None
    v = float(m.group(1).replace(",", ""))
    return round(v * 1000 if m.group(2) == "GW" else v, 1)


def num(txt):
    m = re.search(r"(\d[\d,]*\.?\d*)", txt or "")
    return float(m.group(1).replace(",", "")) if m else None


def section(raw, heading):
    m = re.search(rf"<h[23][^>]*>{re.escape(heading)}</h[23]>(.*?)(?:</section>|<h[23])", raw, re.S)
    return m.group(1) if m else ""


def norm(x):
    x = re.sub(r"\(.*?\)", " ", x.lower())
    x = re.sub(r"\b(data|centre|center|campus|ai|hyperscale|the|of|near|and|at|in|site|scheme)\b", " ", x)
    return re.sub(r"[^a-z0-9 ]", " ", x).split()


def sim(a, b):
    ta, tb = set(norm(a)), set(norm(b))
    if not ta or not tb:
        return 0.0
    jac = len(ta & tb) / len(ta | tb)
    return max(jac, SequenceMatcher(None, " ".join(norm(a)), " ".join(norm(b))).ratio() * 0.9)


def contain(a, b):
    """share of scheme-name tokens (b) found in text (a): robust to long petition titles"""
    tb, ta = set(norm(b)), set(norm(a))
    return len(tb & ta) / len(tb) if tb else 0.0


# ---------- 1. homepage: 164 schemes ----------
home = fetch("https://datacentrewatch.uk/", RAW / "dcw_home.html")
coords = {m[0]: (float(m[1]), float(m[2])) for m in
          re.findall(r'\["([^"]+)", ([\d.-]+), ([\d.-]+), "([^"]*)"\]', home)}
tbody = home[home.find('<tbody id="schemerows">'):]
tbody = tbody[:tbody.find("</tbody>")]
sites = []
for attrs, body in re.findall(r"<tr([^>]*)>(.*?)</tr>", tbody, re.S):
    cells = [clean(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", body, re.S)]
    slug = re.search(r'href="/scheme/([^"/]+)/"', body).group(1)
    name, where, size, stage, evidence, decides = (cells + [""] * 6)[:6]
    lat, lon = coords.get(slug, (None, None))
    sites.append(dict(site_id=slug, site_name=name, where=where, country=re.search(r'data-n="([^"]+)"', attrs).group(1),
                      size_text=size, homepage_mw=mw_from(size), planning_status_home=stage,
                      evidence_grade=evidence, decision_body=decides, lat=lat, lon=lon))
print("homepage rows:", len(sites), "| with coords:", sum(s["lat"] is not None for s in sites))


# ---------- 2. per-scheme pages ----------
def dd(raw, key):
    """(clean text, cited source ids) for one <dt>/<dd> fact"""
    m = re.search(rf"<dt>{re.escape(key)}</dt>\s*<dd>(.*?)</dd>", raw, re.S)
    if not m:
        return "", []
    return clean(m.group(1)), list(dict.fromkeys(re.findall(r'href="#([A-Z]+\d+)"', m.group(1))))


def parse_scheme(s):
    raw = fetch(f"https://datacentrewatch.uk/scheme/{s['site_id']}/", RAW / "schemes" / f"{s['site_id']}.html")
    flat = clean(raw)
    g = lambda k: dd(raw, k)[0]

    # sources: [S1] -> URL (li id, first link inside the entry)
    src = {}
    for sid, body in re.findall(r'<li id="([A-Z]+\d+)"><b>\[[A-Z]+\d+\]</b>(.*?)</li>', raw, re.S):
        href = re.search(r'href="([^"]+)"', body)
        src[sid] = html.unescape(href.group(1)) if href else ""

    # claims (role-tagged): "<b>Name</b> (role): text"
    claims = []
    for li in re.findall(r"<li>(.*?)</li>", section(raw, "Claims"), re.S):
        t = clean(li)
        m = re.match(r"(.*?)\s*\(([a-z][a-z ]*)\):\s*(.*)", t)
        if m:
            claims.append(dict(name=m.group(1).strip(), role=m.group(2).strip(), text=m.group(3).strip()))
    opp_claims = [c for c in claims if c["role"].startswith(("campaign", "object"))
                  or (c["role"] == "council" and SKEPTIC.search(c["text"]))]
    claims_opp = [f"{c['name']}: {c['text']}" if c["name"] else c["text"] for c in opp_claims]
    council_opposed = any(c["role"] == "council" and SKEPTIC.search(c["text"]) for c in claims)

    campaigns = [clean(li) for li in re.findall(r"<li[^>]*>(.*?)</li>", section(raw, "Campaigns"), re.S) if clean(li)]

    jobs_m = re.search(r"<h3[^>]*>Jobs claimed</h3>\s*<ul[^>]*>(.*?)</ul>", raw, re.S)
    if jobs_m:
        first = clean(re.findall(r"<li[^>]*>(.*?)</li>", jobs_m.group(1), re.S)[0]).split(" Source:")[0]
        jobs_txt, jobs_n = first, num(first)
    else:
        jobs_txt, jobs_n = "Not stated", None

    # timeline with cited source ids
    events = []
    tl = re.search(r'<ol class="tl">(.*?)</ol>', raw, re.S)
    for d, body in (re.findall(r'<li><div class="d">(.*?)</div>(.*?)</li>', tl.group(1), re.S) if tl else []):
        ids = list(dict.fromkeys(re.findall(r'href="#([A-Z]+\d+)"', body)))
        text = clean(body)
        events.append(dict(date=clean(d), text=text, ids=ids,
                           urls=[src[i] for i in ids if src.get(i)],
                           is_objection=bool(OBJ_RE.search(text))))

    # AI Growth Zone: only a positive when the Public backing entry opens with it (negations say "no AI Growth Zone")
    pb_clean = clean(section(raw, "Public backing"))
    ai_growth = bool(re.match(r"AI Growth Zone", pb_clean))
    ai_basis = (re.search(r"\((.*?)\)", pb_clean).group(1) if ai_growth and re.search(r"\((.*?)\)", pb_clean) else "")

    ft_blob = " ".join(g(k) for k in ["Decided by", "References", "Designations", "Council decision", "Stage", "Status"])
    if re.search(r"Local Development Order|\bLDO\b", ft_blob):
        fast = "LDO"
    elif re.search(r"Simplified Planning Zone|Special Planning Zone|\bSPZ\b", ft_blob):
        fast = "SPZ"
    elif re.search(r"\bNSIP\b|Nationally Significant", " ".join(g(k) for k in ["Stage", "Status", "Decided by", "Council decision"])):
        fast = "NSIP"
    else:
        fast = "None"

    ev = re.search(r"Evidence: <b>([A-D])</b>", raw)
    ev_letter = ev.group(1) if ev else s["evidence_grade"]
    quality = EVIDENCE_TEXT.get(ev_letter, "Not graded")

    area_txt = g("Site area")
    ha = None
    if re.search(r"([\d.,]+)\s*ha\b", area_txt):
        ha = num(re.search(r"([\d.,]+)\s*ha\b", area_txt).group(1))
    elif re.search(r"([\d.,]+)\s*acres", area_txt):
        ha = round(num(re.search(r"([\d.,]+)\s*acres", area_txt).group(1)) * 0.404686, 2)
    b = g("Buildings")
    sqm = None
    if re.search(r"([\d,]+)\s*sq ?m", b):
        sqm = num(re.search(r"([\d,]+)\s*sq ?m", b).group(1))
    elif re.search(r"([\d,]+)\s*sq ?ft", b):
        sqm = round(num(re.search(r"([\d,]+)\s*sq ?ft", b).group(1)) * 0.092903)

    it_mw = mw_from(g("IT capacity"))
    tot_mw = mw_from(g("Total power"))
    disclosed = it_mw or tot_mw or s["homepage_mw"]
    d_src = "IT capacity" if it_mw else "Total power" if tot_mw else "homepage size" if s["homepage_mw"] else ""
    implied, basis = None, ""
    if disclosed is None:
        if ha:
            implied, basis = round(ha * 2.5, 1), "ESTIMATE: ha x 2.5"
        elif sqm:
            implied, basis = round(sqm / 1300, 1), "ESTIMATE: sqm GEA / 1300"
    fp_parts = [f"{ha:g} ha" if ha else "", f"{sqm:,.0f} sqm GEA" if sqm else ""]
    fp = " / ".join(x for x in fp_parts if x)

    cm = re.search(r"Westminster constituency: (.*?) MP:", flat)
    obj_n = num(g("Public objections"))
    s.update(
        applicant=g("Applicant"), constituency=cm.group(1).strip() if cm else "",
        stage=g("Stage") or s["planning_status_home"], status=g("Status"), decided_by=g("Decided by"),
        council_decision=g("Council decision"),
        it_capacity_mw=it_mw, total_power_mw=tot_mw, disclosed_mw=disclosed, disclosed_mw_source=d_src,
        implied_mw=implied, mw_basis=basis or ("disclosed" if disclosed else "none"), footprint_text=fp,
        site_area_ha=ha, floorspace_sqm=sqm,
        designations=g("Designations"), previous_use=g("Previous use"), green_belt_dcw=g("Green Belt"),
        cooling_water=g("Cooling and water"), backup_generators=g("Backup generators")[:300],
        public_objections=g("Public objections"), public_objection_count=int(obj_n) if obj_n is not None else None,
        developer_claimed_jobs=jobs_txt, developer_claimed_jobs_n=jobs_n,
        claims_opposition=claims_opp, campaigns_list=campaigns, council_opposed=council_opposed,
        sources=src, timeline=events, formed_date=events[0]["date"] if events else "",
        source_quality=quality, evidence_letter=ev_letter,
        ai_growth_zone=ai_growth, ai_growth_zone_basis=ai_basis, fast_track=fast,
    )
    return s


for s in sites:
    parse_scheme(s)
print("schemes parsed:", len(sites), "| with disclosed MW:", sum(s["disclosed_mw"] is not None for s in sites),
      "| with implied MW:", sum(s["implied_mw"] is not None for s in sites))


# ---------- 3. petitions ----------
pet_raw = (RAW / "dcmap_petitions.html").read_text(errors="ignore")
petitions = []
for li in re.findall(r'<li class="pt-row"[^>]*>(.*?)</li>', pet_raw, re.S):
    g = lambda pat: clean(re.search(pat, li, re.S).group(1)) if re.search(pat, li, re.S) else ""
    acts = re.search(r'<div class="pt-acts">(.*?)</div>', li, re.S)
    links = re.findall(r'<a (?!class="pri")[^>]*href="(/[^"]+)"[^>]*>(.*?)</a>', acts.group(1), re.S) if acts else []
    pri = re.search(r'class="pri" href="([^"]+)"', li)
    started = re.search(r"Started (\d{1,2} \w{3} \d{4})", g(r'<p class="pt-meta">(.*?)</p>'))
    src = g(r'<p class="pt-src">(.*?)</p>')
    petitions.append(dict(
        campaign_name=g(r'<h3 class="pt-title">(.*?)</h3>'), country_scope=src.split("·")[0].strip(),
        platform=src.split("·")[1].strip() if "·" in src else "",
        petition_signatures=int((g(r'<div class="pt-n"><b>(.*?)</b>') or "0").replace(",", "")),
        petition_url=html.unescape(pri.group(1)) if pri else "",
        petition_meta=g(r'<p class="pt-meta">(.*?)</p>'), formed_date=started.group(1) if started else "",
        scheme_links=[(p, clean(l)) for p, l in links],
    ))

slug_map = {s["site_id"]: s for s in sites}
# datacentremap slug -> DCW site_id, where names match but slugs differ (checked by hand)
MANUAL_ALIAS = {
    "devon-data-campus-valeon-alverdiscott": "torridge-xlinks-valeon",
    "shelford-data-centre-broad-oak": "era4-shelford-canterbury",
    "truman-brewery-data-centre": "brick-lane",
    "spodegreen-data-centre-campus": "lymm-spodegreen",
}
# change.org petition slug -> DCW site_id, name-checked against the scheme (no pt-acts link on these rows)
PETITION_ALIAS = {
    "stop-the-clearstone-ai-data-centre-in-ebbsfleet-kent": "dartford-new-barn-road",  # Ebbsfleet AI campus, Southfleet
}
national, unmatched = [], []
for p in petitions:
    p["site_id"], p["match_method"], p["match_score"] = "", "", 0.0
    # national: UK-wide / Parliament petitions pointing at the have-your-say hub
    if p["country_scope"].startswith("UK-wide") or (
            any("have-your-say" in path for path, _ in p["scheme_links"]) and NATIONAL_RE.search(p["campaign_name"])):
        p["match_method"] = "national"
        national.append(p)
        continue
    # 1) exact slug from the pt-acts link; 1b) manual alias (name-checked)
    for path, label in p["scheme_links"]:
        slug = path.strip("/").split("/")[-1]
        if slug in slug_map:
            p["site_id"], p["match_method"], p["match_score"] = slug, "pt-acts slug", 1.0
            break
        if slug in MANUAL_ALIAS:
            p["site_id"], p["match_method"], p["match_score"] = MANUAL_ALIAS[slug], "manual alias (name-checked)", 1.0
            break
    pslug = p["petition_url"].rstrip("/").split("/")[-1]
    if not p["site_id"] and pslug in PETITION_ALIAS:
        p["site_id"], p["match_method"], p["match_score"] = PETITION_ALIAS[pslug], "petition-slug alias (name-checked)", 1.0
    # 2) fuzzy fallback: pt-acts label/slug vs scheme name; 3) petition title vs scheme name
    if not p["site_id"]:
        cands = []
        for s in sites:
            sc_link = max([max(contain(l, s["site_name"]), contain(path.replace("-", " "), s["site_id"].replace("-", " ")))
                           for path, l in p["scheme_links"]] or [0.0])
            sc_title = max(contain(p["campaign_name"], s["site_name"]), sim(p["campaign_name"], s["site_name"]))
            cands.append((max(sc_link, sc_title), "fuzzy: pt-acts label/slug" if sc_link >= sc_title else "fuzzy: title", s))
        score, method, best = max(cands, key=lambda x: x[0])
        if score >= 0.6:
            p["site_id"], p["match_method"], p["match_score"] = best["site_id"], method, round(score, 2)
    if not p["site_id"]:
        blob = " ".join([p["campaign_name"], p["petition_meta"], p["country_scope"]])
        (national if NATIONAL_RE.search(blob) and not p["scheme_links"] else unmatched).append(p)
print("petitions:", len(petitions), "| matched:", sum(bool(p["site_id"]) for p in petitions),
      "| national:", len(national), "| unmatched:", len(unmatched))
for p in unmatched:
    print("  UNMATCHED:", p["campaign_name"][:80])


# ---------- 4. per-site structural fields + taxonomy ----------
def outcome(s):
    st = s["stage"]
    all_txt = " ".join([st, s["status"], s["decided_by"], s["council_decision"]])
    if re.search(r"appeal (?:lodged|pending|inquiry|in progress)|public inquiry|under appeal|judicial review|pending|not yet determined", all_txt, re.I):
        return "Open Fight"
    if re.search(r"approved|granted|permitted|under construction|operational|consent", st, re.I):
        return ("Resolved: Ministerial Override"
                if re.search(r"minist|secretary of state|called in|recovered|on appeal|inspector|council refused", all_txt, re.I)
                else "Resolved: Approved")
    if re.search(r"refus|withdrawn|dismissed|rejected|declined|not approved|quashed", st, re.I):
        return "Resolved: Refused / Withdrawn"
    return "Open Fight"


for s in sites:
    s["site_petitions"] = [p for p in petitions if p["site_id"] == s["site_id"]]
    s["petition_titles"] = [p["campaign_name"] for p in s["site_petitions"]]
    s["petition_sig_total"] = sum(p["petition_signatures"] for p in s["site_petitions"])
    council_claim = s["council_opposed"] or bool(
        re.search(r"refus|opposed|objected|would have refused", s["stage"] + " " + s["council_decision"], re.I))
    s["contested"] = bool(s["site_petitions"] or s["campaigns_list"] or (s["public_objection_count"] or 0) > 0 or council_claim)
    s["outcome_group"] = outcome(s)

    # v3: scan public_objections + linked petition pages as well (fetched once, cached)
    s["petition_page_text"] = " . ".join(petition_page_text(p["petition_url"]) for p in s["site_petitions"] if p["petition_url"])
    opp_text = s["petition_titles"] + s["campaigns_list"] + s["claims_opposition"] + \
        [e["text"] for e in s["timeline"] if e["is_objection"]] + \
        [s["public_objections"], s["petition_page_text"]]
    text = " . ".join(t for t in opp_text if t)
    grid_text = re.sub(r"delegated powers", " ", text, flags=re.I)  # excluded from grid_energy_bills
    tags = [t["id"] for t in TAXONOMY
            if TAG_RE[t["id"]].search(grid_text if t["id"] == "grid_energy_bills" else text)]
    if s["site_id"] in LEAK_FIX:
        fix = LEAK_FIX[s["site_id"]]
        s["contested"] = fix["contested"]
        if fix["clear"]:
            tags = []
    s["issues_list"] = tags
    s["issues"] = "|".join(tags)
    s["opposition_status"] = ("Stated issues" if s["contested"] and tags else
                              "Contested (reasons unstated)" if s["contested"] else "No opposition recorded")
    s["lifecycle"] = lifecycle(s)
    mw_for_tier = s["disclosed_mw"] if s["disclosed_mw"] is not None else s["implied_mw"]
    s["scale_tier"] = scale_tier(mw_for_tier)
    s["ai_growth_zone_confirmed"] = in_aigz_circle(s["lat"], s["lon"])
    s["ai_growth_zone_claimed"] = bool(s["ai_growth_zone"]) and not s["ai_growth_zone_confirmed"]
    if "housing_displacement" in tags:
        s["housing_subtag"] = ("Social/Affordable" if HOUSING_SOCIAL.search(text)
                               else "Private/Local Plan" if HOUSING_PRIVATE.search(text) else "None")
    else:
        s["housing_subtag"] = "n/a"
    s["n_sources"] = len([k for k, v in s["sources"].items() if v])

# ---------- 5. write tidy outputs ----------
(TIDY / "issues_taxonomy.json").write_text(json.dumps(
    [{"id": t["id"], "label": t["label"], "keyword_regex": t["keywords"],
      "rule": "opposition text only (petition titles, campaigns_list, claims_opposition, objection timeline lines)"
              + ("; 'delegated powers' excluded" if t["id"] == "grid_energy_bills" else "")
              + ("; requires skeptical qualifier next to a benefit noun" if t["id"] == "low_local_benefit" else "")}
     for t in TAXONOMY] + [{"id": "housing_subtag", "label": "Housing sub-tag",
                            "values": ["Social/Affordable", "Private/Local Plan", "None", "n/a (housing not triggered)"]}],
    indent=2))

site_cols = ["site_id", "site_name", "where", "country", "lat", "lon", "stage", "status", "outcome_group",
             "decision_body", "decided_by", "council_decision", "applicant", "constituency", "source_quality",
             "disclosed_mw", "disclosed_mw_source", "it_capacity_mw", "total_power_mw",
             "implied_mw", "mw_basis", "footprint_text", "site_area_ha", "floorspace_sqm",
             "designations", "previous_use", "green_belt_dcw", "cooling_water", "backup_generators",
             "public_objections", "public_objection_count", "developer_claimed_jobs", "developer_claimed_jobs_n",
             "claims_opposition", "campaigns_list", "petition_titles", "petition_sig_total",
             "contested", "issues", "opposition_status", "lifecycle", "scale_tier", "housing_subtag",
             "ai_growth_zone", "ai_growth_zone_confirmed", "ai_growth_zone_claimed", "ai_growth_zone_basis", "fast_track",
             "formed_date", "size_text", "n_sources", "sources_json"]

def _circle_ring(lat, lon, r_km, n=24):
    import math
    dlat, dlon = r_km / 111.32, r_km / (111.32 * math.cos(math.radians(lat)))
    ring = [[round(lon + dlon * math.cos(2 * math.pi * k / n), 5), round(lat + dlat * math.sin(2 * math.pi * k / n), 5)]
            for k in range(n)]
    return [ring + [ring[0]]]


(TIDY / "aigz_zones.geojson").write_text(json.dumps({
    "type": "FeatureCollection",
    "features": [{"type": "Feature", "properties": dict(id=zid, status="GOV.UK-confirmed AI Growth Zone"),
                  "geometry": {"type": "MultiPolygon", "coordinates": [_circle_ring(la, lo, r) for la, lo, r in parts]}}
                 for zid, parts in AIGZ_CIRCLES.items()]}, indent=2))


def row_for(s):
    r = {k: s.get(k, "") for k in site_cols}
    r.update(
        decision_body=s["decision_body"],
        claims_opposition=SEP.join(s["claims_opposition"]), campaigns_list=SEP.join(s["campaigns_list"]),
        petition_titles=SEP.join(s["petition_titles"]),
        sources_json=json.dumps(s["sources"], ensure_ascii=False),
    )
    return r


with open(TIDY / "sites.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=site_cols, extrasaction="ignore")
    w.writeheader()
    for s in sites:
        w.writerow(row_for(s))

camp_cols = ["campaign_id", "campaign_name", "site_id", "match_method", "match_score", "country_scope", "platform",
             "petition_signatures", "formed_date", "petition_url", "petition_meta", "issues"]
with open(TIDY / "campaigns.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=camp_cols, extrasaction="ignore")
    w.writeheader()
    for i, p in enumerate([p for p in petitions if p["match_method"] != "national"], 1):
        tags = [t["id"] for t in TAXONOMY
                if TAG_RE[t["id"]].search(re.sub(r"delegated powers", " ", p["campaign_name"], flags=re.I)
                                          if t["id"] == "grid_energy_bills" else p["campaign_name"])]
        w.writerow(dict(p, campaign_id=f"C{i:03d}", issues="|".join(tags)))

national_out = [{k: v for k, v in p.items() if k != "scheme_links"} for p in national]
(TIDY / "national_petitions.json").write_text(json.dumps(national_out, indent=2, ensure_ascii=False))

tl_cols = ["site_id", "date", "event_text", "source_ids", "source_url", "source_type", "is_objection"]
n_tl = 0
with open(TIDY / "timeline.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=tl_cols)
    w.writeheader()
    for s in sites:
        for e in s["timeline"]:
            w.writerow(dict(site_id=s["site_id"], date=e["date"], event_text=e["text"],
                            source_ids="|".join(e["ids"]),
                            source_url="|".join(e["urls"]) or f"https://datacentrewatch.uk/scheme/{s['site_id']}/",
                            source_type="datacentrewatch_timeline", is_objection=e["is_objection"]))
            n_tl += 1
    dropped = []
    for p in petitions:
        if p["formed_date"] and p["match_method"] != "national":
            if not p["site_id"]:  # guard: never write a null site_id; keep the petition in campaigns.csv only
                dropped.append(p["campaign_name"][:70])
                continue
            w.writerow(dict(site_id=p["site_id"], date=p["formed_date"],
                            event_text=f"Petition started: {p['campaign_name']}", source_ids="",
                            source_url=p["petition_url"] or f"https://datacentrewatch.uk/scheme/{p['site_id']}/",
                            source_type="datacentremap_petition", is_objection=True))
            n_tl += 1
    print("timeline petitions dropped (unmatched, no site_id):", len(dropped), dropped)
print("timeline rows:", n_tl, "| contested:", sum(s["contested"] for s in sites),
      "| national petitions:", len(national))
