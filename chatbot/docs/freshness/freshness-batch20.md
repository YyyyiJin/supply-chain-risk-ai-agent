# Freshness check, batch 20, 2026-11-13T19:32:53Z

## Q: What happened to these advisories that changed since the last run: GHSA-2vgq-wchc-25w7, GHSA-33hq-fvwr-56pm, GHSA-4q55-j62x-fr9h, GHSA-5pm8-86m8-9m6r, GHSA-6889-vf6x-f3g5, GHSA-6cv4-p8m7-4r25, GHSA-6qrw-m8cv-hcxf, GHSA-8qm3-746x-r74r?

_14856 ms, mode structured_

**GHSA-5pm8-86m8-9m6r is exposed in 1 of the tracked tools** (BASE): pm2@5.4.2.

Snapshot: **BASE**

**GHSA-2vgq-wchc-25w7** 🟩 LOW · published 2026-11-10

> Forge: Incomplete PKCS#7 padding validation in AES/DES CBC and ECB decryption

No tool in the selected snapshot installs an affected version.

- **Fix:** `node-forge` fixed in **1.4.1** (released 2026-10-27); affected versions in our data: 1.3.1, 1.3.3, 1.4.0

<details><summary>Exposure in every snapshot</summary>

| Snapshot | Exposed tools |
|---|---|
| 12MO | nuxt@4.1.2 |
| 18MO | nuxt@3.16.1 |
| 24MO | nuxt@3.13.2 |
| 36MO | nuxt@3.7.3 |
| 6MO | nuxt@4.4.2 |
| CUR | nuxt@4.5.2 |

</details>

**GHSA-33hq-fvwr-56pm** 🟩 LOW · published 2026-02-19

> devalue affected by CPU and memory amplification from sparse arrays

No tool in the selected snapshot installs an affected version.

- **Fix:** `devalue` fixed in **5.6.3** (released 2026-02-18); affected versions in our data: 4.3.2, 5.0.0, 5.1.1, 5.3.2

<details><summary>Exposure in every snapshot</summary>

| Snapshot | Exposed tools |
|---|---|
| 12MO | nuxt@4.1.2 |
| 18MO | nuxt@3.16.1 |
| 24MO | nuxt@3.13.2 |
| 36MO | nuxt@3.7.3 |

</details>

**GHSA-4q55-j62x-fr9h** 🟨 MODERATE · published 2026-10-01

> devalue: Malformed null-prototype object keys bypass __proto__ rejection via property-key coercion

No tool in the selected snapshot installs an affected version.

- **Fix:** `devalue` fixed in **5.9.3** (released 2026-09-18); affected versions in our data: 4.3.2, 5.0.0, 5.1.1, 5.3.2, 5.6.4

<details><summary>Exposure in every snapshot</summary>

| Snapshot | Exposed tools |
|---|---|
| 12MO | nuxt@4.1.2 |
| 18MO | nuxt@3.16.1 |
| 24MO | nuxt@3.13.2 |
| 36MO | nuxt@3.7.3 |
| 6MO | nuxt@4.4.2 |

</details>

**GHSA-5pm8-86m8-9m6r** 🟨 MODERATE · published 2026-11-12

> basic-ftp: Uncaught TypeError in MLSD directory-listing parser via __proto__ fact name causes DoS in Client.list()

**Exposed (1):** `pm2@5.4.2` (BASE)

- **pm2@5.4.2** installs `basic-ftp@5.3.1` (indirect)
  - Path: `pm2@5.4.2 → @pm2/agent@2.0.4 → proxy-agent@6.3.1 → pac-proxy-agent@7.2.0 → get-uri@6.0.5 → basic-ftp@5.3.1`
  - Fixed in **6.2.4** (released 2026-10-30)
  - **Wait for upstream**: get-uri@6.0.5 requires basic-ftp@"^5.0.2", which does not allow 6.2.4. The fix arrives only when get-uri (and the packages above it) upgrade.
  - Confirm on your side: `npm ls basic-ftp`

- **Fix:** `basic-ftp` fixed in **6.2.4** (released 2026-10-30); affected versions in our data: 5.0.3, 5.0.5, 5.2.0, 5.3.1

<details><summary>Exposure in every snapshot</summary>

| Snapshot | Exposed tools |
|---|---|
| 12MO | pm2@6.0.13 |
| 18MO | pm2@6.0.5 |
| 24MO | pm2@5.4.2 |
| 36MO | pm2@5.3.0 |
| 6MO | pm2@6.0.14 |
| BASE | pm2@5.4.2 |
| CUR | pm2@7.0.4 |

</details>

**✅ Action**

1. Confirm the version your project really installs: `npm ls basic-ftp` (our data is the typical tree of each tool version, not your lockfile).
2. Force `basic-ftp@6.2.4` with an npm `overrides` entry. ⚠️ Risk: `get-uri@6.0.5` only accepts `basic-ftp@"^5.0.2"`, so this combination was never released or tested by `get-uri`; run your build and tests.
3. Otherwise wait for a `get-uri` release that allows `basic-ftp >= 6.2.4`. Upgrading `basic-ftp` on its own does not work because `get-uri@6.0.5` only accepts `basic-ftp@"^5.0.2"`.

**GHSA-6889-vf6x-f3g5** 🟩 LOW · published 2026-11-10

> Forge: Ed25519 signature verification accepts small-order public keys

No tool in the selected snapshot installs an affected version.

- **Fix:** `node-forge` fixed in **1.4.3** (released 2026-11-04); affected versions in our data: 1.3.1, 1.3.3, 1.4.0

<details><summary>Exposure in every snapshot</summary>

| Snapshot | Exposed tools |
|---|---|
| 12MO | nuxt@4.1.2 |
| 18MO | nuxt@3.16.1 |
| 24MO | nuxt@3.13.2 |
| 36MO | nuxt@3.7.3 |
| 6MO | nuxt@4.4.2 |
| CUR | nuxt@4.5.2 |

</details>

**GHSA-6cv4-p8m7-4r25** 🟨 MODERATE · published 2026-11-10

> Forge: ReDoS in forge.http response header and cookie trimming

No tool in the selected snapshot installs an affected version.

- **Fix:** `node-forge` fixed in **1.4.3** (released 2026-11-04); affected versions in our data: 1.3.1, 1.3.3, 1.4.0

<details><summary>Exposure in every snapshot</summary>

| Snapshot | Exposed tools |
|---|---|
| 12MO | nuxt@4.1.2 |
| 18MO | nuxt@3.16.1 |
| 24MO | nuxt@3.13.2 |
| 36MO | nuxt@3.7.3 |
| 6MO | nuxt@4.4.2 |
| CUR | nuxt@4.5.2 |

</details>

**GHSA-6qrw-m8cv-hcxf** 🟧 HIGH · published 2026-11-10

> Forge: RSA PKCS#1 v1.5 signature forgery via non-canonical DigestInfo encoding

No tool in the selected snapshot installs an affected version.

- **Fix:** `node-forge` fixed in **1.4.1** (released 2026-10-27); affected versions in our data: 1.3.1, 1.3.3, 1.4.0

<details><summary>Exposure in every snapshot</summary>

| Snapshot | Exposed tools |
|---|---|
| 12MO | nuxt@4.1.2 |
| 18MO | nuxt@3.16.1 |
| 24MO | nuxt@3.13.2 |
| 36MO | nuxt@3.7.3 |
| 6MO | nuxt@4.4.2 |
| CUR | nuxt@4.5.2 |

</details>

**GHSA-8qm3-746x-r74r** 🟩 LOW · published 2026-02-19

> devalue `uneval`ed code can create objects with polluted prototypes when `eval`ed

No tool in the selected snapshot installs an affected version.

- **Fix:** `devalue` fixed in **5.6.3** (released 2026-02-18); affected versions in our data: 4.3.2, 5.0.0, 5.1.1, 5.3.2

<details><summary>Exposure in every snapshot</summary>

| Snapshot | Exposed tools |
|---|---|
| 12MO | nuxt@4.1.2 |
| 18MO | nuxt@3.16.1 |
| 24MO | nuxt@3.13.2 |
| 36MO | nuxt@3.7.3 |

</details>

---
**Sources:** [GHSA-2vgq-wchc-25w7](https://osv.dev/vulnerability/GHSA-2vgq-wchc-25w7) · [GHSA-33hq-fvwr-56pm](https://osv.dev/vulnerability/GHSA-33hq-fvwr-56pm) · [GHSA-4q55-j62x-fr9h](https://osv.dev/vulnerability/GHSA-4q55-j62x-fr9h) · [GHSA-5pm8-86m8-9m6r](https://osv.dev/vulnerability/GHSA-5pm8-86m8-9m6r) · [GHSA-6889-vf6x-f3g5](https://osv.dev/vulnerability/GHSA-6889-vf6x-f3g5) · [GHSA-6cv4-p8m7-4r25](https://osv.dev/vulnerability/GHSA-6cv4-p8m7-4r25) · [GHSA-6qrw-m8cv-hcxf](https://osv.dev/vulnerability/GHSA-6qrw-m8cv-hcxf) · [GHSA-8qm3-746x-r74r](https://osv.dev/vulnerability/GHSA-8qm3-746x-r74r) · snapshot BASE (npm resolution as of 2026-11-07)

## Q: What happened to these advisories that changed since the last run: GHSA-9wg5-mj3p-v49q, GHSA-h46v-rmh6-fq4f, GHSA-hx4r-w6wj-j8fg, GHSA-j8rw-jp99-435v, GHSA-mcm9-63f2-9j32, GHSA-mwv9-gp5h-frr4, GHSA-r4jh-29pc-gfqr, GHSA-r9w8-h9r3-54w4?

_7207 ms, mode structured_

**GHSA-r4jh-29pc-gfqr is exposed in 1 of the tracked tools** (BASE): pm2@5.4.2.

Snapshot: **BASE**

**GHSA-9wg5-mj3p-v49q** 🟩 LOW · published 2026-11-10

> Forge: Certificate signature verified with the issuer's RSA signature scheme

No tool in the selected snapshot installs an affected version.

- **Fix:** `node-forge` fixed in **1.4.1** (released 2026-10-27); affected versions in our data: 1.3.1, 1.3.3, 1.4.0

<details><summary>Exposure in every snapshot</summary>

| Snapshot | Exposed tools |
|---|---|
| 12MO | nuxt@4.1.2 |
| 18MO | nuxt@3.16.1 |
| 24MO | nuxt@3.13.2 |
| 36MO | nuxt@3.7.3 |
| 6MO | nuxt@4.4.2 |
| CUR | nuxt@4.5.2 |

</details>

**GHSA-h46v-rmh6-fq4f** 🟨 MODERATE · published 2026-11-10

> Forge: X.509 pathLenConstraint not enforced by verifyCertificateChain() for CA certificates without keyUsage

No tool in the selected snapshot installs an affected version.

- **Fix:** `node-forge` fixed in **1.4.1** (released 2026-10-27); affected versions in our data: 1.3.1, 1.3.3, 1.4.0

<details><summary>Exposure in every snapshot</summary>

| Snapshot | Exposed tools |
|---|---|
| 12MO | nuxt@4.1.2 |
| 18MO | nuxt@3.16.1 |
| 24MO | nuxt@3.13.2 |
| 36MO | nuxt@3.7.3 |
| 6MO | nuxt@4.4.2 |
| CUR | nuxt@4.5.2 |

</details>

**GHSA-hx4r-w6wj-j8fg** 🟨 MODERATE · published 2026-10-01

> devalue: Residual sparse-array CPU amplification in uneval

No tool in the selected snapshot installs an affected version.

- **Fix:** `devalue` fixed in **5.9.3** (released 2026-09-18); affected versions in our data: 4.3.2, 5.0.0, 5.1.1, 5.3.2, 5.6.4

<details><summary>Exposure in every snapshot</summary>

| Snapshot | Exposed tools |
|---|---|
| 12MO | nuxt@4.1.2 |
| 18MO | nuxt@3.16.1 |
| 24MO | nuxt@3.13.2 |
| 36MO | nuxt@3.7.3 |
| 6MO | nuxt@4.4.2 |

</details>

**GHSA-j8rw-jp99-435v** 🟨 MODERATE · published 2026-11-10

> Forge: TLS client crash on a handshake record received without a session

No tool in the selected snapshot installs an affected version.

- **Fix:** `node-forge` fixed in **1.4.3** (released 2026-11-04); affected versions in our data: 1.3.1, 1.3.3, 1.4.0

<details><summary>Exposure in every snapshot</summary>

| Snapshot | Exposed tools |
|---|---|
| 12MO | nuxt@4.1.2 |
| 18MO | nuxt@3.16.1 |
| 24MO | nuxt@3.13.2 |
| 36MO | nuxt@3.7.3 |
| 6MO | nuxt@4.4.2 |
| CUR | nuxt@4.5.2 |

</details>

**GHSA-mcm9-63f2-9j32** 🟧 HIGH · published 2026-10-01

> devalue: Repeated primitive strings cause quadratic expansion in uneval

No tool in the selected snapshot installs an affected version.

- **Fix:** `devalue` fixed in **5.9.3** (released 2026-09-18); affected versions in our data: 4.3.2, 5.0.0, 5.1.1, 5.3.2, 5.6.4

<details><summary>Exposure in every snapshot</summary>

| Snapshot | Exposed tools |
|---|---|
| 12MO | nuxt@4.1.2 |
| 18MO | nuxt@3.16.1 |
| 24MO | nuxt@3.13.2 |
| 36MO | nuxt@3.7.3 |
| 6MO | nuxt@4.4.2 |

</details>

**GHSA-mwv9-gp5h-frr4** 🟩 LOW · published 2026-03-12

> Sveltejs devalue's `devalue.parse` and `devalue.unflatten` emit objects with `__proto__` own properties

No tool in the selected snapshot installs an affected version.

- **Fix:** `devalue` fixed in **5.6.4** (released 2026-03-11); affected versions in our data: 4.3.2, 5.0.0, 5.1.1, 5.3.2

<details><summary>Exposure in every snapshot</summary>

| Snapshot | Exposed tools |
|---|---|
| 12MO | nuxt@4.1.2 |
| 18MO | nuxt@3.16.1 |
| 24MO | nuxt@3.13.2 |
| 36MO | nuxt@3.7.3 |

</details>

**GHSA-r4jh-29pc-gfqr** 🟨 MODERATE · published 2026-11-12

> basic-ftp: Uncaught exception crashes the Node.js process when a password (or resumed-download path) contains CR/LF

**Exposed (1):** `pm2@5.4.2` (BASE)

- **pm2@5.4.2** installs `basic-ftp@5.3.1` (indirect)
  - Path: `pm2@5.4.2 → @pm2/agent@2.0.4 → proxy-agent@6.3.1 → pac-proxy-agent@7.2.0 → get-uri@6.0.5 → basic-ftp@5.3.1`
  - Fixed in **6.2.3** (released 2026-10-09)
  - **Wait for upstream**: get-uri@6.0.5 requires basic-ftp@"^5.0.2", which does not allow 6.2.3. The fix arrives only when get-uri (and the packages above it) upgrade.
  - Confirm on your side: `npm ls basic-ftp`

- **Fix:** `basic-ftp` fixed in **6.2.3** (released 2026-10-09); affected versions in our data: 5.0.3, 5.0.5, 5.2.0, 5.3.1

<details><summary>Exposure in every snapshot</summary>

| Snapshot | Exposed tools |
|---|---|
| 12MO | pm2@6.0.13 |
| 18MO | pm2@6.0.5 |
| 24MO | pm2@5.4.2 |
| 36MO | pm2@5.3.0 |
| 6MO | pm2@6.0.14 |
| BASE | pm2@5.4.2 |
| CUR | pm2@7.0.4 |

</details>

**✅ Action**

1. Confirm the version your project really installs: `npm ls basic-ftp` (our data is the typical tree of each tool version, not your lockfile).
2. Force `basic-ftp@6.2.3` with an npm `overrides` entry. ⚠️ Risk: `get-uri@6.0.5` only accepts `basic-ftp@"^5.0.2"`, so this combination was never released or tested by `get-uri`; run your build and tests.
3. Otherwise wait for a `get-uri` release that allows `basic-ftp >= 6.2.3`. Upgrading `basic-ftp` on its own does not work because `get-uri@6.0.5` only accepts `basic-ftp@"^5.0.2"`.

**GHSA-r9w8-h9r3-54w4** 🟧 HIGH · published 2026-10-01

> devalue: Custom ArrayBuffer revivers can bypass typed-array allocation validation

No tool in the selected snapshot installs an affected version.

- **Fix:** `devalue` fixed in **5.9.3** (released 2026-09-18); affected versions in our data: 4.3.2, 5.0.0, 5.1.1, 5.3.2, 5.6.4

<details><summary>Exposure in every snapshot</summary>

| Snapshot | Exposed tools |
|---|---|
| 12MO | nuxt@4.1.2 |
| 18MO | nuxt@3.16.1 |
| 24MO | nuxt@3.13.2 |
| 36MO | nuxt@3.7.3 |
| 6MO | nuxt@4.4.2 |

</details>

---
**Sources:** [GHSA-9wg5-mj3p-v49q](https://osv.dev/vulnerability/GHSA-9wg5-mj3p-v49q) · [GHSA-h46v-rmh6-fq4f](https://osv.dev/vulnerability/GHSA-h46v-rmh6-fq4f) · [GHSA-hx4r-w6wj-j8fg](https://osv.dev/vulnerability/GHSA-hx4r-w6wj-j8fg) · [GHSA-j8rw-jp99-435v](https://osv.dev/vulnerability/GHSA-j8rw-jp99-435v) · [GHSA-mcm9-63f2-9j32](https://osv.dev/vulnerability/GHSA-mcm9-63f2-9j32) · [GHSA-mwv9-gp5h-frr4](https://osv.dev/vulnerability/GHSA-mwv9-gp5h-frr4) · [GHSA-r4jh-29pc-gfqr](https://osv.dev/vulnerability/GHSA-r4jh-29pc-gfqr) · [GHSA-r9w8-h9r3-54w4](https://osv.dev/vulnerability/GHSA-r9w8-h9r3-54w4) · snapshot BASE (npm resolution as of 2026-11-07)

## Q: What happened to these advisories that changed since the last run: GHSA-rhr8-3pm8-cq29, GHSA-w4xr-hqv8-ch44, GHSA-wf3x-273g-mvxv, GHSA-x5rw-q4pp-hg5g?

_1803 ms, mode structured_

Snapshot: **BASE**

**GHSA-rhr8-3pm8-cq29** 🟧 HIGH · published 2026-11-10

> Forge: ASN.1 resource exhaustion via BIT STRING decoding in asn1.fromDer

No tool in the selected snapshot installs an affected version.

- **Fix:** `node-forge` fixed in **1.4.1** (released 2026-10-27); affected versions in our data: 1.3.1, 1.3.3, 1.4.0

<details><summary>Exposure in every snapshot</summary>

| Snapshot | Exposed tools |
|---|---|
| 12MO | nuxt@4.1.2 |
| 18MO | nuxt@3.16.1 |
| 24MO | nuxt@3.13.2 |
| 36MO | nuxt@3.7.3 |
| 6MO | nuxt@4.4.2 |
| CUR | nuxt@4.5.2 |

</details>

**GHSA-w4xr-hqv8-ch44** 🟨 MODERATE · published 2026-11-10

> Forge: TLS client crash on an unsupported ServerHello compression method

No tool in the selected snapshot installs an affected version.

- **Fix:** `node-forge` fixed in **1.4.3** (released 2026-11-04); affected versions in our data: 1.3.1, 1.3.3, 1.4.0

<details><summary>Exposure in every snapshot</summary>

| Snapshot | Exposed tools |
|---|---|
| 12MO | nuxt@4.1.2 |
| 18MO | nuxt@3.16.1 |
| 24MO | nuxt@3.13.2 |
| 36MO | nuxt@3.7.3 |
| 6MO | nuxt@4.4.2 |
| CUR | nuxt@4.5.2 |

</details>

**GHSA-wf3x-273g-mvxv** 🟩 LOW · published 2026-10-01

> devalue: Sparse arrays emitted by uneval cause eager allocation when evaluated

No tool in the selected snapshot installs an affected version.

- **Fix:** `devalue` fixed in **5.9.3** (released 2026-09-18); affected versions in our data: 4.3.2, 5.0.0, 5.1.1, 5.3.2, 5.6.4

<details><summary>Exposure in every snapshot</summary>

| Snapshot | Exposed tools |
|---|---|
| 12MO | nuxt@4.1.2 |
| 18MO | nuxt@3.16.1 |
| 24MO | nuxt@3.13.2 |
| 36MO | nuxt@3.7.3 |
| 6MO | nuxt@4.4.2 |

</details>

**GHSA-x5rw-q4pp-hg5g** 🟧 HIGH · published 2026-10-01

> devalue: stringifyAsync can cause an unhandled rejection despite a caught returned promise

No tool in the selected snapshot installs an affected version.

---
**Sources:** [GHSA-rhr8-3pm8-cq29](https://osv.dev/vulnerability/GHSA-rhr8-3pm8-cq29) · [GHSA-w4xr-hqv8-ch44](https://osv.dev/vulnerability/GHSA-w4xr-hqv8-ch44) · [GHSA-wf3x-273g-mvxv](https://osv.dev/vulnerability/GHSA-wf3x-273g-mvxv) · [GHSA-x5rw-q4pp-hg5g](https://osv.dev/vulnerability/GHSA-x5rw-q4pp-hg5g) · snapshot BASE (npm resolution as of 2026-11-07)
