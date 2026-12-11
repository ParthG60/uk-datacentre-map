# UK Datacentre Buildout Tracker

Interactive map of UK data-centre planning applications, local opposition, Green Belt designations, and VOA business rates.

**Live:** https://parthgoyal.uk/uk-datacentre-map/

## What is mapped

- **UK data-centre pipeline:** planning applications and proposed sites, plus operational facilities at 5 MW or more.
- **Designations:** Green Belt, Areas of Outstanding Natural Beauty (AONB), and Ancient Woodland overlaps for each site.
- **Business rates:** Valuation Office Agency (VOA) rateable values for data-centre premises.
- **Petitions:** UK Parliament petitions that mention data centres.
- **Grid:** Distribution Network Operator (DNO) connection queues where available.
- **Opposition:** local planning objections and campaigns, tagged from news coverage.

Capacity is disclosed where stated. Otherwise it is an estimate from site area or floorspace. Jobs are developer claims.

## Data sources

- planning.data.gov.uk (planning applications and designations)
- Environment Agency water-stress data
- UK Valuation Office Agency (business rates)
- UK Parliament petitions
- DNO connection queue data
- GOV.UK AI Growth Zones
- DataCentreWatch, DataCentreMap, PeeringDB, DataCenterDispatch (site records)

## Repo layout

- `docs/`: the static site served by GitHub Pages (`main`, `/docs`).
- `docs/data/uk_dc_dashboard.json`: the bundle the site reads.
- `scripts/`: the Python pipeline (`01` to `06`), `geo_lookup.py`, and `refresh_all.py`.

The scripts write to a local `data/` directory that is not committed, so re-running them needs the raw inputs in place. Raw caches and logs are excluded through `.gitignore`.

## Running locally

Serve `docs/` with any static server:

    python3 -m http.server --directory docs 8000

Then open http://localhost:8000.

## Caveats

- Opposition coverage depends on what was reported and indexed. Quiet local campaigns may be missing.
- Designation flags are spatial checks against the published layers, not a planning opinion on any site.
- Developer job claims are reported as claims.
