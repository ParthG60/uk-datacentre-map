"""Phase 2d: VOA Non-Domestic Rating Lists -> data-centre properties by billing authority.

Lists (England & Wales, baseline CSV, change updates NOT applied):
  2017 (epoch 0060), 2023 (epoch 0024), 2026 (epoch 0005)
Data-centre filter (identical across years): primary description code starts with CO1 (Computer Centre family)
OR description contains DATA CENTRE / DATA CENTER. NB the brief's SCAT 427 is market stalls, not data centres.

Gross rates, per property, by list year (ba_code >= 6800 = Wales, else England):
  2017 list: England 0.479 (RV >= 51k) / 0.466 below; Wales 0.499
  2023 list: England 0.512 (RV >= 51k) / 0.499 below; Wales 0.535
  2026 list: England 0.508 (RV >= 500k) / 0.499 below; Wales 0.515 (RV > 100k) / 0.502 otherwise

Outputs (data/tidy/):
  voa_2026_datacentres_by_council.csv, voa_2026_datacentres_properties.csv   (2026, as before)
  voa_dc_rates_history.csv  (revaluation years only: list_year, dc_properties, councils, total_rv_gbp, gross_rates_gbp)
  voa_dc_rates_annual.csv   (financial years 2022/23..2026/27: fy, year, list_year, dc_properties, councils,
                             total_rv_gbp, gross_rates_gbp, england_gross_gbp, wales_gross_gbp,
                             local_baseline_gbp (=0.50 x England), national_share_gbp (=0.50 x England + Wales);
                             governing list x FY multipliers, full list)
"""
import csv, io, re, subprocess, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TIDY = ROOT / "data/tidy"
WORK = Path("/tmp/opencode/voa_2026")
WORK.mkdir(parents=True, exist_ok=True)
BASE = "https://voaratinglists.blob.core.windows.net/downloads/"
SPEC_URL = "https://voaratinglists.blob.core.windows.net/html/documents/Compiled%20Rating%20List%20and%20Summary%20Valuation%20Data%20Specification.pdf"
WALES_BA_MIN = 6800

# list year -> (zip url, cached zip name, csv inside zip)
LISTS = {
    2017: ("uk-englandwales-ndr-2017-listentries-compiled-epoch-0060-baseline-csv.zip", "ndr-2017-base.zip",
           "uk-englandwales-ndr-2017-listentries-compiled-epoch-0060-baseline-csv.csv"),
    2023: ("uk-englandwales-ndr-2023-listentries-compiled-epoch-0024-baseline-csv.zip", "ndr-2023-base.zip",
           "uk-englandwales-ndr-2023-listentries-compiled-epoch-0024-baseline-csv.csv"),
    2026: ("uk-englandwales-ndr-2026-listentries-compiled-epoch-0005-baseline-csv.zip", "base-listentries.zip",
           "uk-englandwales-ndr-2026-listentries-compiled-epoch-0005-baseline-csv.csv"),
}


def multiplier(year, ba_code, rv):
    wales = int(ba_code) >= WALES_BA_MIN
    if year == 2017:
        return 0.499 if wales else (0.479 if rv >= 51_000 else 0.466)
    if year == 2023:
        return 0.535 if wales else (0.512 if rv >= 51_000 else 0.499)
    if wales:
        return 0.515 if rv > 100_000 else 0.502
    return 0.508 if rv >= 500_000 else 0.499


def fetch(url, dest):
    if not dest.exists() or dest.stat().st_size == 0:
        subprocess.run(["curl", "-sL", "-m", "900", url, "-o", str(dest)], check=True)
    return dest


def ba_names():
    import pypdf
    spec = fetch(SPEC_URL, WORK / "spec.pdf")
    txt = "\n".join(p.extract_text() for p in pypdf.PdfReader(str(spec)).pages)
    sec = txt[txt.index("Appendix 1 - Billing authority codes", txt.index("Appendix 1 - Billing authority codes") + 40):]
    names = {}
    for m in re.finditer(r"^(\d{4})\s+(.+?)\s*$", sec, re.M):
        names.setdefault(m.group(1), m.group(2).strip().title())
    return names


def scan(year, names):
    url_name, cache, csv_name = LISTS[year]
    zip_path = fetch(BASE + url_name, WORK / cache)
    props = []
    with zipfile.ZipFile(zip_path) as z, z.open(csv_name) as f:
        for line in io.TextIOWrapper(f, encoding="latin-1"):
            p = line.rstrip("\r\n").split("*")
            if len(p) < 22:
                continue
            pdc, desc = p[4].strip(), p[5].strip()
            dc = pdc.startswith("CO1") or "DATA CENTRE" in desc.upper() or "DATA CENTER" in desc.upper()
            if not dc:
                continue
            try:
                rv = int(p[17])
            except ValueError:
                continue
            ba = p[1].strip()
            mult = multiplier(year, ba, rv)
            props.append(dict(
                ba_code=ba, council_name=names.get(ba, ""), ba_ref=p[3].strip(), uarn=p[6].strip(),
                pdc=pdc, description=desc, full_property_id=p[7].strip(), firm_name=p[8].strip(),
                number_or_name=p[9].strip(), street=p[10].strip(), town=p[11].strip(), postal_district=p[12].strip(),
                postcode=re.sub(r"\s+", " ", p[14].strip().upper()), postcode_nospace=re.sub(r"\s", "", p[14].upper()),
                rv_gbp=rv, multiplier=mult, gross_rates_gbp=round(rv * mult, 2),
                scat=p[21].strip(), assessment_ref=p[19].strip(), effective_date=p[15].strip(),
            ))
    return props


def councils_of(props):
    by = {}
    for r in props:
        b = by.setdefault(r["ba_code"], dict(ba_code=r["ba_code"], council_name=r["council_name"], dc_count=0,
                                             total_rv_gbp=0, gross_rates_gbp=0.0))
        b["dc_count"] += 1
        b["total_rv_gbp"] += r["rv_gbp"]
        b["gross_rates_gbp"] += r["gross_rates_gbp"]
    councils = sorted(by.values(), key=lambda b: -b["total_rv_gbp"])
    for b in councils:
        b["gross_rates_gbp"] = round(b["gross_rates_gbp"], 2)
    return councils


names = ba_names()
print("BA names parsed:", len(names))

history = []
scanned = {}
for year in (2017, 2023, 2026):
    props = scanned[year] = scan(year, names)
    props.sort(key=lambda r: -r["rv_gbp"])
    councils = councils_of(props)
    history.append(dict(
        list_year=year, dc_properties=len(props), councils=len(councils),
        total_rv_gbp=sum(r["rv_gbp"] for r in props),
        gross_rates_gbp=round(sum(r["gross_rates_gbp"] for r in props), 2),
    ))
    print(history[-1])
    if year == 2026:
        with (TIDY / "voa_2026_datacentres_properties.csv").open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(props[0].keys()))
            w.writeheader()
            w.writerows(props)
        with (TIDY / "voa_2026_datacentres_by_council.csv").open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(councils[0].keys()))
            w.writeheader()
            w.writerows(councils)

with (TIDY / "voa_dc_rates_history.csv").open("w", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(history[0].keys()))
    w.writeheader()
    w.writerows(history)

# Annual FY series: governing list x that FY's multipliers (no effective-date cutoff).
# hi = England RV >= 51k, lo = England below, wales = flat. 2026 list: 2026 multipliers.
def fy_mult(hi, lo, wales):
    return lambda ba, rv: wales if int(ba) >= WALES_BA_MIN else (hi if rv >= 51_000 else lo)


SCHED = [
    (2022, "2022/23", 2017, fy_mult(0.512, 0.499, 0.535)),
    (2023, "2023/24", 2023, fy_mult(0.512, 0.499, 0.535)),
    (2024, "2024/25", 2023, fy_mult(0.546, 0.499, 0.562)),
    (2025, "2025/26", 2023, fy_mult(0.555, 0.499, 0.568)),
    (2026, "2026/27", 2026, None),
]
annual = []
for yr, fy, lst, fm in SCHED:
    keep = scanned[lst]
    per = lambda r: r["gross_rates_gbp"] if fm is None else r["rv_gbp"] * fm(r["ba_code"], r["rv_gbp"])
    eng = sum(per(r) for r in keep if int(r["ba_code"]) < WALES_BA_MIN)
    wal = sum(per(r) for r in keep if int(r["ba_code"]) >= WALES_BA_MIN)
    gross = eng + wal
    annual.append(dict(year=yr, fy=fy, list_year=lst, dc_properties=len(keep),
                       councils=len({r["ba_code"] for r in keep}),
                       total_rv_gbp=sum(r["rv_gbp"] for r in keep), gross_rates_gbp=round(gross, 2),
                       england_gross_gbp=round(eng, 2), wales_gross_gbp=round(wal, 2),
                       local_baseline_gbp=round(eng * 0.50, 2),
                       national_share_gbp=round(eng * 0.50 + wal, 2)))
    print(annual[-1])
with (TIDY / "voa_dc_rates_annual.csv").open("w", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(annual[0].keys()))
    w.writeheader()
    w.writerows(annual)
