# Before / after: vite 5.4.9 + GHSA-67mh-4wv8-2f99 (rule-based, no model)

## After

**Yes, GHSA-67mh-4wv8-2f99 affects vite@5.4.9**: its dependency tree installs `esbuild@0.21.5` (direct), which is in the affected range.

Snapshot: **BASE**

**GHSA-67mh-4wv8-2f99** 🟨 MODERATE · CVSS 5.3 · published 2025-02-10

> esbuild enables any website to send any requests to the development server and read the response

**Exposed (1):** `vite@5.4.9` (BASE)

- **vite@5.4.9** installs `esbuild@0.21.5` (direct)
  - Path: `vite@5.4.9 → esbuild@0.21.5`
  - Fixed in **0.25.0** (released 2025-02-08)
  - **Wait for upstream**: vite@5.4.9 pins esbuild@"^0.21.3", which does not allow 0.25.0. Upgrading esbuild on its own will not work; wait for a vite release that depends on esbuild >= 0.25.0, or force it with npm "overrides" at your own risk.
  - Confirm on your side: `npm ls esbuild`
  - Upgrade target: vite@6.2.2 (snapshot 18MO) is the lowest covered version whose tree no longer contains an affected version. Versions in between were not resolved.
- Also exposed in BASE: nuxt@3.13.2, storybook@8.3.5

- **Fix:** `esbuild` fixed in **0.25.0** (released 2025-02-08); affected versions in our data: 0.18.20, 0.19.3, 0.20.2, 0.21.5, 0.23.1

<details><summary>Exposure in every snapshot</summary>

| Snapshot | Exposed tools |
|---|---|
| 24MO | nuxt@3.13.2, storybook@8.3.2, vite@5.4.7 |
| 36MO | nuxt@3.7.3, storybook@7.4.4, vite@4.4.9 |
| BASE | nuxt@3.13.2, storybook@8.3.5, vite@5.4.9 |

</details>

**✅ Action**

1. Confirm the version your project really installs: `npm ls esbuild` (our data is the typical tree of each tool version, not your lockfile).
2. Wait for a `vite` release that allows `esbuild >= 0.25.0`. Upgrading `esbuild` alone does not work because `vite@5.4.9` only accepts `esbuild@"^0.21.3"`.
3. If you cannot wait, force `esbuild@0.25.0` with an npm `overrides` entry and test it: `vite@5.4.9` was not released against that version.
4. Or upgrade to **vite@6.2.2**, the lowest version in our data whose tree no longer contains an affected version.

## Before

Snapshot: **BASE**

**GHSA-67mh-4wv8-2f99** 🟨 MODERATE · CVSS 5.3 · published 2025-02-10

> esbuild enables any website to send any requests to the development server and read the response

**Exposed (1):** `vite@5.4.9` (BASE)

- **vite@5.4.9** installs `esbuild@0.21.5` (direct)
  - Path: `vite@5.4.9 → esbuild@0.21.5`
  - Fixed in **0.25.0** (released 2025-02-08)
  - **Wait for upstream**: vite@5.4.9 pins esbuild@"^0.21.3", which does not allow 0.25.0. Upgrading esbuild on its own will not work; wait for a vite release that depends on esbuild >= 0.25.0, or force it with npm "overrides" at your own risk.
  - Confirm on your side: `npm ls esbuild`
  - Upgrade target: vite@6.2.2 (snapshot 18MO) is the lowest covered version whose tree no longer contains an affected version. Versions in between were not resolved.
- Also exposed in BASE: nuxt@3.13.2, storybook@8.3.5

- **Fix:** `esbuild` fixed in **0.25.0** (released 2025-02-08); affected versions in our data: 0.18.20, 0.19.3, 0.20.2, 0.21.5, 0.23.1

<details><summary>Exposure in every snapshot</summary>

| Snapshot | Exposed tools |
|---|---|
| 24MO | nuxt@3.13.2, storybook@8.3.2, vite@5.4.7 |
| 36MO | nuxt@3.7.3, storybook@7.4.4, vite@4.4.9 |
| BASE | nuxt@3.13.2, storybook@8.3.5, vite@5.4.9 |

</details>
