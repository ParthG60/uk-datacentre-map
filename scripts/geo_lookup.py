"""Postcode-area lookup: water company, EA water stress, DNO operator. Shared by 03 and 05.

Keyed on the postcode area (leading letters of the outward code). Approximate: company and DNO boundaries do
not follow postcode areas, so every row carries basis="postcode-area lookup (approx.)". Hand-verified sites
(MAP in 03) override this. Water stress = EA 2021 classification by company, not by water resource zone.
"""
import re
from math import asin, cos, radians, sin, sqrt

# ---- water company by postcode area (England + Wales border areas; Wales/Scotland/NI handled by country) ----
_WATER = {
    "Thames Water": "E EC N NW SE SW W WC BR CR HA KT TW UB SM SL RG OX SN",
    "Affinity Water": "AL WD LU SG HP EN",
    "Essex & Suffolk Water": "CM CO IG RM SS",
    "Anglian Water": "IP NR NN LN MK",
    "Cambridge Water": "CB",
    "South East Water": "DA ME TN CT RH GU",
    "Southern Water": "SO BN BH DT SP",
    "Portsmouth Water": "PO",
    "Wessex Water": "BA BS TA",
    "South West Water": "EX PL TQ TR",
    "Severn Trent Water": "B CV DE DY LE NG ST TF WS WV WR HR SY",
    "Yorkshire Water": "BD DN HD HG HU HX LS S WF YO",
    "Northumbrian Water": "DH DL NE SR TS",
    "United Utilities": "BB BL CA CH CW FY L LA M OL PR SK WA WN",
}
WATER_OF = {a: c for c, areas in _WATER.items() for a in areas.split()}

# ---- DNO by postcode area (England) ----
_DNO = {
    "UKPN": "E EC N NW SE SW W WC BR CR DA EN HA IG KT RM SM TW UB CM CO SS IP NR CB PE CT ME TN BN RH AL WD LU SG MK",
    "SSEN Southern": "RG SL OX SN HP GU SO PO BH DT SP",
    "NGED": "BS BA TA EX TQ TR PL B CV DE DY LE NG NN LN ST TF WS WV WR HR SY CF NP SA LD",
    "ENW": "BB BL CA CH CW FY L LA M OL PR SK WA WN",
    "NPG": "BD DH DL DN HD HG HU HX LS NE S SR TS WF YO",
    "SPEN": "EH G KA ML PA DG FK TD KY LL",
    "SSEN Scottish Hydro": "AB IV KW HS ZE PH DD",
}
DNO_OF = {a: d for d, areas in _DNO.items() for a in areas.split()}

# ---- EA 2021 water stress by company ----
STRESS = {
    "Thames Water": "Serious", "Affinity Water": "Serious", "Anglian Water": "Serious",
    "Essex & Suffolk Water": "Serious", "South East Water": "Serious", "Southern Water": "Serious",
    "Cambridge Water": "Moderate", "Portsmouth Water": "Moderate",
    "Wessex Water": "Moderate", "Severn Trent Water": "Moderate",
    "Yorkshire Water": "Low", "United Utilities": "Low", "Northumbrian Water": "Low",
    "South West Water": "Low",
    "Dŵr Cymru Welsh Water": "N/A (Wales)", "Scottish Water": "N/A (Scotland)", "NI Water": "N/A (Northern Ireland)",
}

COUNTRY_WATER = {"Scotland": "Scottish Water", "Wales": "Dŵr Cymru Welsh Water", "Northern Ireland": "NI Water"}
COUNTRY_DNO = {"Scotland": None, "Wales": None, "Northern Ireland": "NIE Networks"}

# ---- AI Growth Zones (GOV.UK hubs) as circles: (lat, lon, radius_km). Single source for 01 flags and 04 polygons. ----
AIGZ_CIRCLES = {
    "culham-oxfordshire": [(51.67, -1.22, 20)],
    "north-east-england": [(55.07, -1.55, 22)],
    "north-wales": [(53.42, -4.47, 18), (52.92, -3.95, 18)],
    "south-wales": [(51.53, -3.28, 28)],  # 28 km covers Bridgend, Cardiff and Newport (era4-the-mill-newport, Vantage CWL1)
    "scotland-lanarkshire": [(55.86, -3.97, 18)],
}


def haversine_km(la1, lo1, la2, lo2):
    la1, lo1, la2, lo2 = map(radians, [la1, lo1, la2, lo2])
    d = sin((la2 - la1) / 2) ** 2 + cos(la1) * cos(la2) * sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371 * asin(sqrt(d))


def in_aigz_circle(lat, lon):
    """True if (lat, lon) sits inside any AIGZ circle. Returns False for missing coordinates."""
    if lat in (None, "") or lon in (None, ""):
        return False
    lat, lon = float(lat), float(lon)
    return any(haversine_km(lat, lon, c_lat, c_lon) <= r
               for circles in AIGZ_CIRCLES.values() for (c_lat, c_lon, r) in circles)


_PC_AREA = re.compile(r"^([A-Z]+)")


def area_of(postcode):
    m = _PC_AREA.match((postcode or "").strip().upper())
    return m.group(1) if m else None


def lookup(postcode, country):
    """Return (water_company, ea_water_stress, dno_operator) or (None, None, None) if the area is unknown."""
    if country == "Northern Ireland":
        return COUNTRY_WATER[country], STRESS[COUNTRY_WATER[country]], COUNTRY_DNO[country]
    a = area_of(postcode)
    if country == "Scotland":
        wc, dno = "Scottish Water", DNO_OF.get(a, "SPEN")
    elif country == "Wales":
        wc, dno = "Dŵr Cymru Welsh Water", DNO_OF.get(a, "NGED")
    else:
        wc, dno = WATER_OF.get(a), DNO_OF.get(a)
        if wc is None or dno is None:
            return None, None, None
    stress = STRESS[wc] if wc in STRESS else f"N/A ({country})"
    return wc, stress, dno
