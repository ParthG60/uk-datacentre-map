"""Run the full pipeline in order: 01 -> 02 -> 03 -> 06 -> 05 -> 04.

Each step's stdout/stderr goes to logs/<step>.log (not the terminal); the last lines of a failing step are printed.
"""
import subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOGS = ROOT / "logs"
LOGS.mkdir(exist_ok=True)
STEPS = ["01_collect_sites_campaigns.py", "02_enrich_planning_land.py", "03_enrich_water_grid.py",
         "06_fetch_voa_rates.py", "05_collect_operational_dcs.py", "04_build_web_bundle.py"]

for step in STEPS:
    log = LOGS / f"{Path(step).stem}.log"
    print(f"[run] {step}", flush=True)
    with log.open("w") as f:
        rc = subprocess.run([sys.executable, str(ROOT / "scripts" / step)], stdout=f, stderr=subprocess.STDOUT, cwd=ROOT).returncode
    if rc != 0:
        print(f"[fail] {step} (rc={rc}); last lines of {log.name}:")
        print("".join(log.read_text().splitlines(keepends=True)[-8:]))
        sys.exit(rc)
    print(f"[ok]  {step} -> {log.name}", flush=True)
print("[done] site/data/uk_dc_dashboard.json refreshed")
