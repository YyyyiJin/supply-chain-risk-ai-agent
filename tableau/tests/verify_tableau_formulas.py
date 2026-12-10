#!/usr/bin/env python3
"""Re-compute every Tableau calculated field in TABLEAU_GUIDE.md with pandas, from
extracts/tables/, and compare the results with the SQL results in extracts/checks/.

Each block names the guide section it mirrors. A FIXED LOD is a groupby().transform();
a row-level calculation is a column expression. Prints the check values the guide
quotes for the reference snapshot.

Run after build_extracts.py:  python tests/verify_tableau_formulas.py [extracts folder]
"""

import sys
from pathlib import Path

import pandas as pd

EXTRACTS = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "extracts"
DATES = ("On", "Date", "At")


def load(folder: str, name: str) -> pd.DataFrame:
    df = pd.read_csv(EXTRACTS / folder / f"{name}.csv", keep_default_na=True)
    for c in df.columns:
        if c.endswith(DATES):
            df[c] = pd.to_datetime(df[c], errors="coerce")
    return df


def days(a, b):
    """DATEDIFF('day', a, b)."""
    return (b - a).dt.days


def check(label: str, got, expected) -> None:
    ok = got == expected
    shown = got if len(str(got)) <= 160 else f"{len(got)} values"
    print(f"{'OK ' if ok else 'FAIL'} {label}: {shown}" + ("" if ok else f" (SQL says {expected})"))
    if not ok:
        check.failed = True


check.failed = False

snap = load("tables", "dim_snapshot")
ref = snap[snap.IsReference == 1].iloc[0]
REF_ID, REF_LABEL, REF_DATE = ref.SnapshotID, ref.SnapshotLabel, ref.SnapshotDate
print(f"Reference snapshot: {REF_LABEL} ({REF_DATE.date()})\n")

cm = load("tables", "fact_closure_member")
fx = load("tables", "fact_exposure")
summary = load("checks", "check_snapshot_summary").set_index("SnapshotLabel")

# --- 2. KPI tiles ----------------------------------------------------------
print("2. KPI tiles")
c = cm[cm.SnapshotID == REF_ID]
f = fx[fx.SnapshotID == REF_ID]
s = summary.loc[REF_LABEL]
check("Applications = COUNTD(ApplicationID)", c.ApplicationID.nunique(), s.Applications)
check("Packages = COUNTD(PackageID)", c.PackageID.nunique(), s.Packages)
check("Exposed Applications", f.ApplicationID.nunique(), s.ExposedApplications)
check("Advisories", f.AdvisoryID.nunique(), s.Advisories)
check("Critical Advisories", f[f.Severity == "CRITICAL"].AdvisoryID.nunique(), s.CriticalAdvisories)
check("High Advisories", f[f.Severity == "HIGH"].AdvisoryID.nunique(), s.HighAdvisories)

# --- 3. Staleness curve ----------------------------------------------------
print("\n3. Staleness curve")
ed = load("tables", "fact_exposure_daily")
ed["Latest Calculation Date"] = ed.groupby("SnapshotID").CalculatedOn.transform("max")
latest = ed[ed.CalculatedOn == ed["Latest Calculation Date"]].set_index("SnapshotLabel")
for lbl in ("36MO", "CUR", REF_LABEL):
    check(f"{lbl} latest VulnerablePackages", latest.loc[lbl].VulnerablePackages, summary.loc[lbl].VulnerablePackages)

# --- 4. Concentration ------------------------------------------------------
print("\n4. Concentration")
cc = load("checks", "check_concentration_package")
cm["Apps Above (LOD)"] = (cm.assign(a=cm.ApplicationID.where(cm.Relation != "SELF"))
                          .groupby(["SnapshotID", "PackageID"]).a.transform("nunique"))
for sid, lbl in ((REF_ID, REF_LABEL), (snap.set_index("SnapshotLabel").loc["BASE"].SnapshotID, "BASE")):
    x = cm[(cm.SnapshotID == sid) & (cm.Relation != "SELF")]
    got = x[x["Apps Above (LOD)"] >= 5].PackageID.nunique()
    exp = (cc[(cc.SnapshotLabel == lbl) & (cc.ApplicationCount >= 5)]).shape[0]
    check(f"{lbl} packages under 5+ apps", got, exp)
x = cm[(cm.SnapshotID == REF_ID) & (cm.Relation != "SELF")]
top = x.groupby("PackageName").ApplicationID.nunique().sort_values(ascending=False)
print("   top 5:", ", ".join(f"{k} ({v})" for k, v in top.head(5).items()))

# --- 5. Severity over time -------------------------------------------------
print("\n5. Severity over time")
sv = load("checks", "check_severity_by_snapshot")
got = fx.groupby(["SnapshotLabel", "Severity"]).AdvisoryID.nunique()
exp = sv[sv.AdvisoryCount > 0].set_index(["SnapshotLabel", "Severity"]).AdvisoryCount
check("COUNTD(AdvisoryID) by snapshot x severity (non-zero cells)", got.sort_index().to_dict(), exp.sort_index().to_dict())

# --- 6. Disclosure lead time -----------------------------------------------
print("\n6. Disclosure lead time")
af = load("tables", "fact_advisory_fix")
af["FixedVersionKey"] = af.FixedVersion.fillna("none")
af["Fix Published (group)"] = af.groupby(["AdvisoryID", "PackageID", "FixedVersionKey"]).FixPublishedOn.transform("min")
af["Lead Time Days"] = days(af["Fix Published (group)"], af.AdvisoryPublishedOn)
af["Lead Time Category"] = "Fix after advisory"
af.loc[af["Lead Time Days"] == 0, "Lead Time Category"] = "Same day"
af.loc[af["Lead Time Days"] > 0, "Lead Time Category"] = "Fix before advisory"
af.loc[af["Fix Published (group)"].isna(), "Lead Time Category"] = "No fix released"
af["Fix Key"] = af.AdvisoryID.astype(str) + "|" + af.PackageID.astype(str) + "|" + af.FixedVersionKey
got = af.groupby("Lead Time Category")["Fix Key"].nunique().to_dict()
exp = load("checks", "check_disclosure_lead_time").LeadTimeCategory.value_counts().to_dict()
check("COUNTD(Fix Key) by Lead Time Category", got, exp)
med = af.drop_duplicates("Fix Key")["Lead Time Days"].median()
print(f"   median Lead Time Days: {med}")

# --- 7. Remediation lag ----------------------------------------------------
print("\n7. Remediation lag")
r = fx.copy()
r["On Timeline"] = r.SnapshotKind != "BASE"
r["Pair Key"] = r.ApplicationID.astype(str) + "|" + r.AdvisoryID.astype(str)
g = r.assign(d=r.SnapshotDate.where(r["On Timeline"]), fp=r.FixPublishedOn.where(r["On Timeline"])).groupby(["ApplicationID", "AdvisoryID"])
r["First Exposed"] = g.d.transform("min")
r["Last Exposed"] = g.d.transform("max")
r["Fix Published (pair)"] = g.fp.transform("min")
r["Clock Start"] = r.AdvisoryPublishedOn.where(~(r["Fix Published (pair)"] > r.AdvisoryPublishedOn), r["Fix Published (pair)"])
r["First Clear"] = (r.assign(n=r.NextSnapshotDate.where(r["On Timeline"] & (r.SnapshotDate == r["Last Exposed"])))
                    .groupby(["ApplicationID", "AdvisoryID"]).n.transform("max"))
r["Remediation Status"] = "Remediated"
r.loc[r["First Clear"] <= r["Clock Start"], "Remediation Status"] = "Moved on before fix or advisory"
r.loc[r["First Clear"].isna(), "Remediation Status"] = "Still exposed"
fixed = r["First Clear"] > r["Clock Start"]
r["Lag Days Max"] = days(r["Clock Start"], r["First Clear"]).where(fixed)
r["Lag Days Min"] = days(r["Clock Start"], r["Last Exposed"]).clip(lower=0).where(fixed)
pairs = r[r["First Exposed"].notna()].drop_duplicates("Pair Key")
rl = load("checks", "check_remediation_lag")
check("COUNTD(Pair Key) by Remediation Status", pairs["Remediation Status"].value_counts().to_dict(),
      rl.RemediationStatus.value_counts().to_dict())
m = pairs.merge(rl, on=["ApplicationID", "AdvisoryID"])
check("Lag Days Min/Max equal SQL for every pair",
      bool(((m["Lag Days Max"].fillna(-1) == m.LagDaysMax.fillna(-1)) & (m["Lag Days Min"].fillna(-1) == m.LagDaysMin.fillna(-1))).all()), True)
print(f"   median Lag Days Max (remediated): {pairs[pairs['Remediation Status'] == 'Remediated']['Lag Days Max'].median()}")

print("\n7b. Remediation by snapshot")
k = ["SnapshotID", "ApplicationID", "AdvisoryID"]
gg = r.groupby(k)
r["Pair Fix Available"] = gg.FixAvailableAtSnapshot.transform("max")
r["Pair Days Fix Available"] = gg.DaysFixAvailableAtSnapshot.transform("max")
r["Pair Rows"] = gg.AdvisoryID.transform("count")
rb = load("checks", "check_remediation_by_snapshot").set_index("SnapshotLabel")
for lbl in ("CUR", REF_LABEL, "36MO"):
    x = r[r.SnapshotLabel == lbl]
    fa = x[x["Pair Fix Available"] == 1]
    with_fix = fa["Pair Key"].nunique()
    avg = round((fa["Pair Days Fix Available"] / fa["Pair Rows"]).sum() / with_fix, 1) if with_fix else None
    check(f"{lbl} Exposure Pairs", x["Pair Key"].nunique(), rb.loc[lbl].ExposurePairs)
    check(f"{lbl} Pairs With Fix Available", with_fix, rb.loc[lbl].PairsWithFixAvailable)
    check(f"{lbl} Avg Days Fix Available", avg, rb.loc[lbl].AvgDaysFixAvailable)

# --- 8. Maintainer risk ----------------------------------------------------
print("\n8. Maintainer risk")
pk = load("tables", "dim_package")
pk["Days Since Last Release"] = days(pk.LastReleaseOn, pd.Series(REF_DATE, index=pk.index))
pk["Risk Category"] = "No flag"
pk.loc[pk["Days Since Last Release"] >= 731, "Risk Category"] = "No release in 24 months"
pk.loc[pk.CurrentMaintainerCount == 1, "Risk Category"] = "Single maintainer"
pk.loc[(pk.CurrentMaintainerCount == 1) & (pk["Days Since Last Release"] >= 731), "Risk Category"] = \
    "Single maintainer and no release in 24 months"
pk.loc[pk.CurrentMaintainerCount == 0, "Risk Category"] = "No maintainer data"
used = cm[(cm.SnapshotID == REF_ID) & (cm.Relation != "SELF")]
apps = used.groupby("PackageID").ApplicationID.nunique().rename("Apps Using")
mr = pk.merge(apps, left_on="PackageID", right_index=True)
check("COUNTD(PackageID) by Risk Category", mr["Risk Category"].value_counts().to_dict(),
      load("checks", "check_maintainer_risk").RiskCategory.value_counts().to_dict())
wide = mr[(mr["Apps Using"] >= 5) & (mr["Risk Category"] != "No flag")]
print(f"   widely used (5+ apps) and flagged: {len(wide)} packages")

print("\n8b. Maintainer reach")
br = load("tables", "bridge_package_maintainer")
j = br.merge(used[["PackageID", "ApplicationID"]], on="PackageID")
reach = j.groupby("NpmUsername").ApplicationID.nunique()
sole = j[j.PackageMaintainerCount == 1].groupby("NpmUsername").ApplicationID.nunique()
mx = load("checks", "check_maintainer_reach").set_index("NpmUsername")
check("Applications Reached, every maintainer", reach.sort_index().to_dict(), mx.ApplicationsReached.sort_index().to_dict())
check("Applications Reached As Sole Maintainer (non-zero)", sole.sort_index().to_dict(),
      mx[mx.ApplicationsReachedAsSoleMaintainer > 0].ApplicationsReachedAsSoleMaintainer.sort_index().to_dict())
print("   top 5 sole reach:", ", ".join(f"{k} ({v})" for k, v in sole.sort_values(ascending=False).head(5).items()))

# --- 9. Alerts -------------------------------------------------------------
print("\n9. New alerts")
al = load("tables", "fact_alert")
print(f"   current week alerts: {(al.IsCurrentWeek == 1).sum()}, by status: {al.Status.value_counts().to_dict()}")

sys.exit(1 if check.failed else 0)
