"""Data interfaces used by the chatbot.

The chatbot never talks to a database directly. It talks to three interfaces,
one per store in the design document:

  RelationalStore  -> Azure SQL Database   (facts: severity, dates, closures)
  DocumentStore    -> Cosmos DB for NoSQL  (advisory/package documents, hybrid search)
  GraphStore       -> Cosmos DB for Gremlin (dependency paths, reverse impact)

Each interface has a local implementation over the offline files in data/
and a reference Azure implementation. See DATA_INTERFACES.md for the method
contracts and the parameters each Azure implementation needs.

All keys follow the design's natural keys:
  packageKey  "npm:<name>"             e.g. npm:esbuild
  versionKey  "npm:<name>@<version>"   e.g. npm:esbuild@0.21.5
  osvId       as published             e.g. GHSA-67mh-4wv8-2f99
  snapshot    Snapshot.Label           e.g. BASE, CUR, 6MO, W2026_44
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


# ------------------------------------------------------------------ records

@dataclass
class SnapshotInfo:
    label: str
    snapshot_type: str          # BASE | DATED | WEEKLY
    as_of_date: str
    is_live: bool


@dataclass
class ApplicationInfo:
    name: str
    category: str
    # snapshot label -> root version of the application in that snapshot
    versions: dict[str, str] = field(default_factory=dict)


@dataclass
class AdvisoryFacts:
    osv_id: str
    summary: str | None
    severity: str               # UNKNOWN | LOW | MODERATE | HIGH | CRITICAL
    cvss_score: float | None
    cvss_vector: str | None
    published_at: str | None
    modified_at: str | None
    withdrawn_at: str | None
    cwe_ids: list[str] = field(default_factory=list)


@dataclass
class AffectedVersion:
    osv_id: str
    version_key: str
    fixed_version: str | None
    fix_published_at: str | None


@dataclass
class ClosureHit:
    """One application whose closure contains a given version in a snapshot."""
    snapshot: str
    application: str
    app_version: str
    version_key: str
    relation: str               # SELF | DIRECT | INDIRECT


@dataclass
class PathStep:
    version_key: str
    # requirement range the previous step declared for this version; None for the root
    requirement: str | None = None
    dependency_type: str | None = None


@dataclass
class DependencyPath:
    snapshot: str
    application: str
    steps: list[PathStep]

    def text(self) -> str:
        return " → ".join(s.version_key.removeprefix("npm:") for s in self.steps)


@dataclass
class PackageFacts:
    package_key: str
    name: str
    description: str | None
    maintainers: list[str]
    first_published_at: str | None
    last_published_at: str | None
    repository_url: str | None
    latest_deprecated: bool = False


@dataclass
class SearchHit:
    key: str                    # osvId for advisories, packageKey for packages
    score: float
    document: dict


# ------------------------------------------------------------------ interfaces

class RelationalStore(Protocol):
    """Facts and closure membership. Production: Azure SQL (Silver tables)."""

    def live_snapshots(self) -> list[SnapshotInfo]: ...

    def applications(self) -> list[ApplicationInfo]: ...

    def advisory_facts(self, osv_ids: list[str]) -> dict[str, AdvisoryFacts]: ...

    def find_advisory_ids(self, alias_or_id: str) -> list[str]:
        """Exact OsvId match; implementations may also resolve CVE aliases."""
        ...

    def affected_versions(self, osv_ids: list[str]) -> list[AffectedVersion]: ...

    def closure_hits(self, version_keys: list[str], snapshots: list[str]) -> list[ClosureHit]: ...

    def app_exposures(self, application: str, snapshot: str) -> list[tuple[AffectedVersion, str]]:
        """(affected version, relation) for every non-withdrawn advisory in the app's closure."""
        ...

    def package_facts(self, package_keys: list[str]) -> dict[str, PackageFacts]: ...

    def package_versions(self, package_key: str) -> list[tuple[str, str | None]]:
        """(version, publishedAt) for every stored version of a package."""
        ...

    def packages_by_maintainer(self, username: str) -> list[str]: ...

    def concentration(self, snapshot: str, top: int = 10) -> list[tuple[str, int]]:
        """(versionKey, number of applications above it), most shared first."""
        ...

    def snapshot_summary(self, snapshot: str) -> dict: ...

    def alerts(self, snapshot: str | None = None) -> list[dict]: ...


class DocumentStore(Protocol):
    """Advisory and package documents. Production: Cosmos DB for NoSQL."""

    def advisory(self, osv_id: str) -> dict | None: ...

    def package(self, package_key: str) -> dict | None: ...

    def search_advisories(self, text: str, top: int = 5,
                          packages: list[str] | None = None) -> list[SearchHit]:
        """Hybrid search (vector + full text, reciprocal rank fusion)."""
        ...

    def search_packages(self, text: str, top: int = 5) -> list[SearchHit]: ...

    def advisories_for_alias(self, alias: str) -> list[str]:
        """osvIds whose id or aliases equal `alias` (e.g. a CVE id)."""
        ...

    def advisories_for_package(self, name: str) -> list[str]:
        """osvIds of advisories that name the npm package (design query Q5)."""
        ...


class GraphStore(Protocol):
    """Dependency graph. Production: Cosmos DB for Gremlin."""

    def paths(self, application: str, snapshot: str, version_key: str,
              limit: int = 3) -> list[DependencyPath]:
        """Shortest dependency paths from the application's root version down
        to version_key, inside the application's own closure."""
        ...

    def parents(self, version_key: str, snapshot: str) -> list[tuple[str, str | None]]:
        """(parent versionKey, requirement) for every version that depends on version_key."""
        ...
