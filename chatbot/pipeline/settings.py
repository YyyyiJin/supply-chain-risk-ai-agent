"""Shared settings for the offline build pipeline.

The pipeline mirrors the design document's bulk load (section 7) but runs as a
plain Python process on one machine and writes a local SQLite database instead
of Azure SQL / Cosmos DB.
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = Path(os.environ.get("SCRI_RAW_DIR", ROOT / "data" / "raw"))
DB_PATH = Path(os.environ.get("SCRI_DB_PATH", ROOT / "data" / "scri.db"))
DOCS_DIR = Path(os.environ.get("SCRI_DOCS_DIR", ROOT / "data" / "docs"))

NPM_REGISTRY = os.environ.get("NPM_REGISTRY", "https://registry.npmjs.org")
OSV_NPM_ARCHIVE = "https://osv-vulnerabilities.storage.googleapis.com/npm/all.zip"

# The 20 seed applications, pinned (design document section 2.2).
SEEDS: list[tuple[str, str, str]] = [
    ("vite", "5.4.9", "Build tools"),
    ("webpack-cli", "5.1.4", "Build tools"),
    ("rollup", "4.24.0", "Build tools"),
    ("parcel", "2.12.0", "Build tools"),
    ("next", "14.2.15", "Frameworks"),
    ("nuxt", "3.13.2", "Frameworks"),
    ("@angular/cli", "18.2.9", "Frameworks"),
    ("create-react-app", "5.0.1", "Frameworks"),
    ("storybook", "8.3.5", "Developer tooling"),
    ("eslint", "9.12.0", "Developer tooling"),
    ("jest", "29.7.0", "Test runners"),
    ("cypress", "13.15.0", "Test runners"),
    ("express", "4.21.1", "Servers"),
    ("fastify", "5.0.0", "Servers"),
    ("@nestjs/cli", "10.4.5", "Servers"),
    ("pm2", "5.4.2", "Operations"),
    ("nodemon", "3.1.7", "Operations"),
    ("typeorm", "0.3.20", "Data access"),
    ("prisma", "5.20.0", "Data access"),
    ("socket.io", "4.8.0", "Realtime"),
]

# Snapshot definitions. "cutoff" is the resolution date: only npm versions
# published on or before it are eligible (npm --before). BASE keeps the pinned
# seed versions and resolves as of the baseline measurement date.
CUR_DATE = "2026-09-22"
SNAPSHOTS: list[dict] = [
    # Same date as Azure's BASE snapshot (frozen, live since 2026-11-07); agreed
    # with D on 2026-12-01. In SOURCE=azure mode BASE comes straight from Azure;
    # this only keeps the npm+OSV fallback close.
    {"code": "BASE", "kind": "BASE", "cutoff": "2026-11-07", "frozen": True},
    {"code": "CUR", "kind": "DATED", "cutoff": "2026-09-22", "frozen": True},
    {"code": "6MO", "kind": "DATED", "cutoff": "2026-03-22", "frozen": True},
    {"code": "12MO", "kind": "DATED", "cutoff": "2025-09-22", "frozen": True},
    {"code": "18MO", "kind": "DATED", "cutoff": "2025-03-22", "frozen": True},
    {"code": "24MO", "kind": "DATED", "cutoff": "2024-09-22", "frozen": True},
    {"code": "36MO", "kind": "DATED", "cutoff": "2023-09-22", "frozen": True},
    # The first rolling weekly snapshot is created by the build itself, so a
    # live week exists from day one (fixes review issue 1). Its code and cutoff
    # are filled in at build time from the current date.
    {"code": "WEEK", "kind": "WEEKLY", "cutoff": None, "frozen": False},
]


def package_key(name: str) -> str:
    return f"npm:{name}"


def version_key(name: str, version: str) -> str:
    return f"npm:{name}@{version}"
