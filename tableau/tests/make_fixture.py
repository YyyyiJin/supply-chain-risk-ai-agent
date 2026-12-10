#!/usr/bin/env python3
"""Create a tiny fixture database with the ERD schema, for testing the Gold views.

Story: three applications (vite, nuxt, express). esbuild@0.21.5 is affected by
GHSA-67mh-4wv8-2f99 (fixed in 0.25.0); vite and nuxt carry it until CUR, and
the weekly snapshot has moved vite to a version with esbuild@0.25.0.
qs@6.10.0 is affected by a HIGH advisory and sits under express in 36MO only.
"""

import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def build(path: Path) -> None:
    path.unlink(missing_ok=True)
    c = sqlite3.connect(path)
    c.executescript((HERE / "erd_schema_sqlite.sql").read_text())

    c.executemany("INSERT INTO Severity VALUES (?,?,?)",
                  [(1, "UNKNOWN", 0), (2, "LOW", 1), (3, "MODERATE", 2), (4, "HIGH", 3), (5, "CRITICAL", 4)])
    c.execute("INSERT INTO License VALUES (1, 'MIT')")

    packages = [  # id, name, last published
        (1, "vite", "2026-10-01"), (2, "nuxt", "2026-09-30"), (3, "express", "2026-09-15"),
        (4, "esbuild", "2026-08-01"), (5, "qs", "2023-01-10"), (6, "left-pad", "2019-01-01"),
    ]
    c.executemany("INSERT INTO Package (PackageID, PackageKey, Ecosystem, Name, LastPublishedAt) VALUES (?,?,?,?,?)",
                  [(i, f"npm:{n}", "npm", n, d) for i, n, d in packages])

    versions = [  # id, package id, version, published
        (10, 1, "4.0.0", "2023-01-01"), (11, 1, "5.4.9", "2024-10-01"), (12, 1, "6.0.0", "2026-01-10"),
        (20, 2, "3.0.0", "2023-01-01"), (21, 2, "3.13.2", "2024-09-01"),
        (30, 3, "4.18.0", "2022-04-01"), (31, 3, "4.21.1", "2024-10-08"),
        (40, 4, "0.21.5", "2024-06-01"), (41, 4, "0.25.0", "2025-02-08"),
        (50, 5, "6.10.0", "2021-03-01"), (51, 5, "6.13.0", "2024-07-01"),
        (60, 6, "1.3.0", "2019-01-01"),
    ]
    c.executemany("INSERT INTO PackageVersion (PackageVersionID, PackageID, VersionKey, Version, PublishedAt, IsDeprecated, LicenseID) VALUES (?,?,?,?,?,0,1)",
                  [(i, p, f"npm:{dict((x[0], x[1]) for x in packages)[p]}@{v}", v, d) for i, p, v, d in versions])

    c.executemany("INSERT INTO Application VALUES (?,?,?,NULL)",
                  [(1, 1, "Build tools"), (2, 2, "Frameworks"), (3, 3, "Servers")])

    c.executemany("INSERT INTO Maintainer VALUES (?,?)", [(1, "evanw"), (2, "yyx"), (3, "ljharb"), (4, "dougwilson")])
    c.executemany("INSERT INTO PackageMaintainer VALUES (?,?,?,?)", [
        (4, 1, "2026-01-01", "2026-10-20"),                       # esbuild: one maintainer
        (5, 3, "2026-01-01", "2026-10-20"),                       # qs: one maintainer
        (6, 4, "2026-01-01", "2026-10-20"),                       # left-pad: one, stale
        (1, 2, "2026-01-01", "2026-10-20"), (1, 1, "2026-01-01", "2026-10-20"),
        (3, 4, "2026-01-01", "2026-03-01"),                       # old pair, not current
        (3, 2, "2026-01-01", "2026-10-20"),
    ])

    c.executemany("INSERT INTO Snapshot (SnapshotID, Label, SnapshotType, AsOfDate, IsFrozen, IsLive) VALUES (?,?,?,?,?,1)", [
        (1, "BASE", "BASE", "2026-10-02", 1), (2, "36MO", "DATED", "2023-09-22", 1),
        (3, "12MO", "DATED", "2025-09-22", 1), (4, "CUR", "DATED", "2026-09-22", 1),
        (5, "W2026_43", "WEEKLY", "2026-10-19", 0),
    ])

    def closure(snap, app, members):
        c.executemany("INSERT INTO ClosureMember VALUES (?,?,?,?,0)", [(snap, app, v, r) for v, r in members])

    # BASE: pinned seeds
    closure(1, 1, [(11, "SELF"), (40, "DIRECT"), (60, "INDIRECT")])
    closure(1, 2, [(21, "SELF"), (11, "DIRECT"), (40, "INDIRECT")])
    closure(1, 3, [(31, "SELF"), (51, "DIRECT")])
    # 36MO
    closure(2, 1, [(10, "SELF"), (60, "DIRECT")])
    closure(2, 2, [(20, "SELF"), (10, "DIRECT")])
    closure(2, 3, [(30, "SELF"), (50, "DIRECT")])
    # 12MO
    closure(3, 1, [(11, "SELF"), (40, "DIRECT")])
    closure(3, 2, [(21, "SELF"), (11, "DIRECT"), (40, "INDIRECT")])
    closure(3, 3, [(31, "SELF"), (51, "DIRECT")])
    # CUR
    closure(4, 1, [(11, "SELF"), (40, "DIRECT")])
    closure(4, 2, [(21, "SELF"), (11, "DIRECT"), (40, "INDIRECT")])
    closure(4, 3, [(31, "SELF"), (51, "DIRECT")])
    # Weekly: vite upgraded
    closure(5, 1, [(12, "SELF"), (41, "DIRECT")])
    closure(5, 2, [(21, "SELF"), (11, "DIRECT"), (40, "INDIRECT")])
    closure(5, 3, [(31, "SELF"), (51, "DIRECT")])

    c.executemany("INSERT INTO Advisory VALUES (?,?,?,?,?,?,NULL,?,?,?)", [
        (1, "GHSA-67mh-4wv8-2f99", "GHSA", "esbuild dev server", 3, 5.3, "2025-02-10", "2025-02-10", None),
        (2, "GHSA-hrpp-h998-j3pp", "GHSA", "qs prototype pollution", 4, 7.5, "2022-11-26", "2022-11-26", None),
        (3, "GHSA-xxxx-with-drawn", "GHSA", "withdrawn", 5, 9.8, "2024-01-01", "2024-01-01", "2024-02-01"),
    ])
    c.executemany("INSERT INTO AdvisoryAffectedVersion VALUES (?,?,?,?,?)", [
        (1, 40, "0.25.0", "2025-02-08", "2026-10-02"),
        (2, 50, "6.10.3", "2022-12-06", "2026-10-02"),
        (3, 60, None, None, "2026-10-02"),
    ])
    c.execute("INSERT INTO AdvisoryCwe VALUES (1, 'CWE-346')")

    c.executemany("INSERT INTO ExposureDaily VALUES (?,?,?,?,?,?)", [
        (2, "2026-10-25", 1, 1, 1, "2026-10-25T03:00:00"), (2, "2026-10-26", 1, 1, 1, "2026-10-26T03:00:00"),
        (4, "2026-10-26", 1, 1, 1, "2026-10-26T03:00:00"),
    ])
    c.executemany("INSERT INTO GraphMetric VALUES (?,?,?,?,?)", [
        (5, 40, 1, 2, "2026-10-19T04:00:00"), (5, 11, 1, 1, "2026-10-19T04:00:00"),
        (5, 41, 1, 1, "2026-10-19T04:00:00"), (5, 51, 1, 1, "2026-10-19T04:00:00"),
    ])
    c.execute("INSERT INTO Alert VALUES (1, 1, 2, 40, 5, 'nuxt@3.13.2 > vite@5.4.9 > esbuild@0.21.5', 'NEW', '2026-10-19T05:00:00')")
    c.commit()
    c.close()


if __name__ == "__main__":
    build(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "fixture.db")
