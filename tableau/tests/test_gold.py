#!/usr/bin/env python3
"""Check the Gold views against the hand-built fixture (tests/make_fixture.py).

Run: python tests/test_gold.py      (no test framework needed)
"""

import csv
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import make_fixture  # noqa: E402


def read(out: Path, name: str) -> list[dict]:
    with open(out / name, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        db, out = Path(tmp) / "fixture.db", Path(tmp) / "out"
        make_fixture.build(db)
        subprocess.run([sys.executable, str(HERE.parent / "build_extracts.py"), "--db", str(db),
                        "--out", str(out), "--no-hyper"], check=True, capture_output=True)

        # The withdrawn advisory never counts; BASE has one moderate advisory over vite and nuxt.
        summary = {r["SnapshotLabel"]: r for r in read(out, "checks/check_snapshot_summary.csv")}
        assert summary["BASE"]["Advisories"] == "1" and summary["BASE"]["ExposedApplications"] == "2"
        assert summary["36MO"]["HighAdvisories"] == "1"
        assert summary["W2026_43"]["IsReference"] == "1"

        # Remediation: vite left esbuild@0.21.5 in the weekly snapshot; nuxt still has it.
        lag = {(r["AppName"], r["OsvId"]): r for r in read(out, "checks/check_remediation_lag.csv")}
        vite = lag[("vite", "GHSA-67mh-4wv8-2f99")]
        assert vite["RemediationStatus"] == "Remediated"
        assert (vite["LagDaysMin"], vite["LagDaysMax"]) == ("589", "616")
        assert lag[("nuxt", "GHSA-67mh-4wv8-2f99")]["RemediationStatus"] == "Still exposed"
        assert lag[("express", "GHSA-hrpp-h998-j3pp")]["FirstClearSnapshot"] == "12MO"

        # Lead time: esbuild fix 2 days before the advisory, qs fix 10 days after.
        lead = {r["OsvId"]: r for r in read(out, "checks/check_disclosure_lead_time.csv")}
        assert lead["GHSA-67mh-4wv8-2f99"]["LeadTimeDays"] == "2"
        assert lead["GHSA-hrpp-h998-j3pp"]["LeadTimeCategory"] == "Fix after advisory"

        # Maintainer risk uses current maintainers only (dougwilson's old express pair is ignored).
        risk = {r["PackageName"]: r for r in read(out, "checks/check_maintainer_risk.csv")}
        assert risk["qs"]["RiskCategory"] == "Single maintainer and no release in 24 months"
        assert risk["esbuild"]["ApplicationCount"] == "2"
        assert "left-pad" not in risk  # only in BASE/36MO, not in the reference week

        conc = [r for r in read(out, "checks/check_concentration_package.csv") if r["SnapshotLabel"] == "BASE"]
        assert {r["PackageName"]: r["ApplicationCount"] for r in conc}["esbuild"] == "2"

        snaps = {r["SnapshotLabel"]: r for r in read(out, "tables/dim_snapshot.csv")}
        assert snaps["CUR"]["NextSnapshotLabel"] == "W2026_43" and snaps["W2026_43"]["NextSnapshotDate"] == ""
        assert snaps["BASE"]["NextSnapshotDate"] == ""

        alerts = read(out, "tables/fact_alert.csv")
        assert len(alerts) == 1 and alerts[0]["IsCurrentWeek"] == "1" and alerts[0]["AppVersionLabel"] == "nuxt@3.13.2"
    print("all Gold view checks passed")


if __name__ == "__main__":
    main()
