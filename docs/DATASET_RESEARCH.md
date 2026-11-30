# Dataset source discovery and collection plan (draft v2, for review)

> **Status:** planning only. Nothing has been downloaded, labeled or added to `data/`.
> **Revision:** v2 (2026-11-19). The target scale was revised from "≈25–30 pairs from 4 APIs" to
> **20–30 API identities, 50–100 real pairs and ≈500–1,000 candidate records**, to support claims about generalization.
> **Owner:** Akanksha (dataset collection, annotation, QC, documentation).
> **Evidence markers:** ✅ = verified on the primary page or PDF during this research. ⚠️ = reported by a secondary
> source or inferred, **needs manual verification**. ❓ = unknown.

## Bottom line

1. **No existing public dataset provides** raw base→revision OpenAPI pairs with **human change-level
   breaking/non-breaking labels** and **client-impact annotations** (§1). We build that benchmark ourselves.
   Existing corpora are used only to **discover** candidate APIs and histories. Their tool-generated classifications
   are never used as gold labels.
2. **Enough permissively licensed official sources exist** for the revised target: **18 vendor families** have been verified
   so far (§2), several with several distinct API products. Together with APIs.guru, that reaches 20–30 API identities.
3. **Pair counts will not be inflated:** a pair is two consecutive *meaningful versions* (release, versioned file, or a
   documented snapshot rule for commit-only repos), with a changed checksum and at least one non-documentation change (§4).
4. **Gold labels come only from human review.** oasdiff levels are recorded as a feature and a sampling stratum, never as labels.
5. **The full target is gated on a pilot** (§9) that measures annotation time, pair yield and agreement.

## 1. Existing research datasets and studies

| # | Candidate | APIs / scale | Version pairs | Raw V1/V2 specs? | Change-level labels? | Label taxonomy | Client impact? | License | Suitability |
|---|---|---|---|---|---|---|---|---|---|
| R1 | **APIstic** (Serbout & Pautasso, MSR 2024). Zenodo, DOI 10.5281/zenodo.20525072 | ✅ 1,275,568 valid OpenAPI specs (GitHub, SwaggerHub, BigQuery, APIs.guru) | ❌ not an evolution dataset | ❌ **metrics only** (one CSV, ✅ 1.5 GB) | ❌ | n/a | ❌ | ✅ CC BY 4.0 | **Low** for labels. Useful for describing how our sample compares to the population (size, structure). The secondary host `openapi.inf.usi.ch` refused connections. |
| R2 | **"To deprecate or to simply drop operations?"** (Di Lauro, Serbout, Pautasso, ICWE 2022) | ✅ 149,704 APIs, 407,028 commits, 1,192,664 operations (abstract). After filtering: 137,059 APIs, 333,936 commits. GitHub mined Dec 2020 to Dec 2021. | ✅ commit histories (implicit pairs) | ❌ no data link in the paper (✅ PDF read) | ❌ automated **operation-level** states only (created, deprecated, removed) | Operation lifecycle | ❌ | ❓ | **Low** directly. A strong related-work citation: 14.1% of operations were removed without deprecation. |
| R3 | **"GitHub-Sourced Web API Evolution: A Large-Scale OpenAPI Dataset"** (Di Lauro, ICWE 2024, DOI 10.1007/978-3-031-62362-2_26) | ⚠️ about 660k artifacts and 2.8M commits over about 3 years | ⚠️ via commit histories | ⚠️ unclear. The paper cites the crawler `github.com/jindosanda/openapi-crawler`. **No dataset DOI found.** | ❌ (no evidence of labels) | n/a | ❌ | ❓ | **Medium if the data is obtainable.** It would be a large pool of GitHub spec histories. Manual check needed: full text, crawler README, ask the authors. |
| R4 | **ICSA 2022 replication package**, "Web APIs Structures and Data Models Analysis" (Serbout, Di Lauro, Pautasso) | ✅ 40,042 OpenAPI specs | ❌ | ❌ **links only** (`raw_github` URLs) plus metrics, in `OASCollection_and_metrics.json.zip` | ❌ | n/a | ❌ | ✅ CDLA-Permissive-2.0 | **Low.** Spec links may be stale; no pairs. |
| R5 | **Yasmin, Tian, Yang**, "A First Look at the Deprecation of RESTful APIs" (ICSME 2020, arXiv 2008.12808) | ✅ (as cited in R2) 1,368 APIs, 2,224 OAS from APIs.guru. ⚠️ thesis version: 1,586 APIs, 2,563 OAS. | ✅ multi-version corpus (each OAS vs. its previous version) | ⚠️ a replication package "with preprocessed data" exists; **link not yet located** | ⚠️ **deprecation labels** on a manually labeled sample (✅ per R2: 50 API versions, 3,444 operations) | Deprecated / not deprecated | ❌ | ❓ | **Medium.** The closest prior work on versioned OAS pairs. Its labels cover deprecation, not breaking-ness. |
| R6 | **Wang, Keivanloo, Zou**, "How Do Developers React to RESTful API Evolution?" (ICSOC 2014) | ✅ 11 web APIs (Twitter, Blogger, Bitly, MusicBrainz, FriendFeed, Tumblr, Sunlight Congress, OpenStreetMap, Groupon, Yelp, NYT Article Search) | ✅ 14 consecutive version pairs | ❌ **HTML documentation**, not OpenAPI; no data published (✅ PDF read) | ✅ **460 manually identified changes** in 21 change types | API, method and parameter change types (not breaking/non-breaking) | ⚠️ indirect: StackOverflow question volume per change type | n/a (paper) | **Taxonomy and related work only.** Supports our client-impact angle: deleted methods drew the most-discussed questions. |
| R7 | **Li et al.**, "How Does Web Service API Evolution Affect Clients?" (ICWS 2013) | ⚠️ 5 web APIs (cited in R2 and R6) | ⚠️ | ❌ (pre-OpenAPI) | ⚠️ 16 change patterns | Change patterns | ⚠️ discusses client migration problems | n/a | **Related work / taxonomy only.** Not read first-hand. |
| R8 | **Koçi et al.**, "Classification of Changes in API Evolution" (EDOC 2019) | ⚠️ one platform (DHIS2) | ❌ | ❌ | ⚠️ classification framework | Changes plus reasons | ❌ | n/a | **Taxonomy reference only.** |
| R9 | **Routebase**, "Three Years Later: What Happened to 1,927 Public API Specs" (blog, 2026-09-24) | ✅ 1,927 APIs.guru spec URLs re-fetched; 493 standalone pairs compared | ✅ 2023 vs. 2026 snapshots | ⚠️ "pseudonymised raw data" in `routebase-dev/openapi-corpus-study`, **not checked** | ⚠️ **vendor tool** verdicts; ✅ 10 verdicts spot-checked by hand | Breaking / not (tool) | ❌ | ✅ data CC BY 4.0, script MIT (per the page) | **Low to medium.** A useful statistic: 88.8% of breaking specs kept their major version. Labels are tool output. |
| R10 | **"When Agents Break Contracts"** (Guruju, Zenodo DOI 10.5281/zenodo.24296909, preprint 2026-11-17) | ✅ 4,402 of 361,296 AI-agent PRs touch API definitions; 150-PR sample, 108 diffable | ✅ PR-level before/after | ⚠️ `repro.zip` (18.6 kB), not inspected | ⚠️ tool-diffed: 14 of 108 PRs breaking (PR level) | Breaking / not, per PR | ❌ | ✅ CC BY 4.0 | **Low.** A position paper. Source corpus is AIDev on Hugging Face (license ❓). |
| R11 | **PRAB, "A Public Benchmark of REST APIs"** (Decrop et al., MSR 2025) | ✅ 60 APIs (abstract); README badge says 59 | ❌ one current spec per API | ✅ current spec only | ❌ | n/a | ❌ | ❓ **no LICENSE file** in the repo | **Low.** Not an evolution dataset. |

**Conclusion for §1:** we cannot reuse an existing labeled breaking-change dataset for OpenAPI, because none was found.
R2, R3, R5 and R6 position our work. R5 and R6 give taxonomies to compare against.

## 2. Candidate source repositories

Verified by reading each repository's landing page, LICENSE, README and tags or releases page (no specs downloaded).
**Identity** means one API product. A vendor may contribute several identities (e.g. Xero Accounting and Xero Payroll AU).

### 2a. Eligible: official, permissive license, OpenAPI spec present, history available

| # | Vendor / repo | License | Spec format | History type | Notes and risks |
|---|---|---|---|---|---|
| S1 | **Stripe**, `stripe/openapi` | ✅ MIT | ✅ OAS3 JSON/YAML (`latest/`, `preview/`) | **Releases** ✅ (≈1,000 tags, `v26xx`) | Initial source. Very large spec. Use `latest/` only and treat `preview/` as excluded. |
| S2 | **GitHub**, `github/rest-api-description` | ✅ MIT | ✅ OAS 3.0 and 3.1, bundled | Tags ✅ (sparse, last Oct 2022) plus commits | Initial source. Needs a snapshot rule (§4). Very large. |
| S3 | **Twilio**, `twilio/twilio-oai` | ✅ MIT | ⚠️ OAS version not stated; `spec/json`, `spec/yaml`; **many per-product files** | **Tags** ✅ (2.x.y, latest 2026-11-17) | Initial source. Several product identities (Messaging, Voice, …). `CHANGES.md` is evidence for label validation. |
| S4 | **DigitalOcean**, `digitalocean/openapi` | ✅ Apache-2.0 | ✅ OAS3; split source (`resources/`, `shared/`); entry file `DigitalOcean-public.v2.yaml` | **Commits only** ✅ (860, no tags) | Initial source. Needs bundling and a snapshot rule. |
| S5 | **Xero**, `XeroAPI/Xero-OpenAPI` | ✅ MIT | ✅ OAS 3.0; **one YAML per product** (accounting, payroll AU/UK/NZ, assets, files, projects, bankfeeds, …) | **Tags** ✅ (semantic-release; 20.1.0 on 2026-11-12) | ✅ Uses oasdiff in CI and marks breaking commits with `!` / `BREAKING CHANGE:`. That is useful evidence, but **circular** with our oasdiff baseline, so it is never gold. |
| S6 | **Okta**, `okta/okta-management-openapi-spec` | ⚠️ Apache-2.0 per a README badge only, **no LICENSE file** | ✅ OAS3 in `dist/current/`; **every historical release kept in `dist/` (YYYY.MM.POINT)** | **Versioned folders** ✅ plus tags | Clean pairs, but the license must be confirmed before use. |
| S7 | **Docker Engine**, `moby/moby` `api/` | ✅ Apache-2.0 | ✅ `api/openapi.yaml` is **OAS 3.2.0**; generated `swagger.yaml` is 2.0 | **API tags** ✅ (`api/vX.Y.Z`) plus versioned docs ⚠️ | ⚠️ Check oasdiff 1.39.0 support for 3.2 (the docs say 3.0–3.2). `api/docs/CHANGELOG.md` is evidence. |
| S8 | **Netlify**, `netlify/open-api` | ✅ MIT | ✅ **Swagger 2.0** (`swagger.yml`) | **Tags** ✅ (release-please, latest 2026-10-29) | Needs Swagger 2.0→OAS3 conversion, which must be documented. |
| S9 | **Linode**, `linode/linode-api-docs` | ✅ Apache-2.0 | ✅ "OpenAPI 3", `openapi.json` | **Tags** ✅ (one per spec update, to Nov 2025) | ✅ Archived 2026-06-08. The successor `linode/linode-api-openapi` is not checked. A stable, closed history. |
| S10 | **OpenAI**, `openai/openai-openapi` | ✅ MIT | ✅ OAS 3.1 | Commits ✅ (710; only 2 tags) | Snapshot rule. High contamination risk (§11). |
| S11 | **Discord**, `discord/discord-api-spec` | ✅ MIT | ✅ OAS 3.1 (`specs/openapi.json`, preview excluded) | Commits ✅ (328, no tags) | "Public preview", which may be noisy. Snapshot rule. |
| S12 | **Adyen**, `Adyen/adyen-openapi` | ✅ MIT | ✅ OAS 3.1; `json/`, `yaml/`; `x-addedInVersion` / `x-deprecatedInVersion` | Commits ✅ (1,077) ⚠️ possibly one file per API version | Probably several product identities (Checkout, Management, …). Folder layout unverified. |
| S13 | **Square**, `square/connect-api-specification` | ✅ Apache-2.0 | ⚠️ `api.json`, version not stated | Commits ✅ (311) | Snapshot rule. Check the format. |
| S14 | **Cloudflare**, `cloudflare/api-schemas` | ✅ BSD-3-Clause | ⚠️ `openapi.yaml` + `common.yaml` | Commits ✅ (**34,263**, highest **inflation risk**) | Snapshot rule is mandatory. Very large. |
| S15 | **Gitea**, `go-gitea/gitea` `templates/swagger/` | ✅ MIT | ⚠️ `v1-openapi3.generated.json` (OAS3 by file name) | Product tags ✅ (v28.x) | Generated spec inside a product repo. Pair on minor releases. |
| S16 | **Box**, `box/box-openapi` | ✅ Apache-2.0 | ✅ OAS3 JSON; versioned files (`openapi-v2025.0.json`) | Commits ✅ plus versioned files | |
| S17 | **Kubernetes**, `kubernetes/kubernetes` `api/openapi-spec/v3/` | ✅ Apache-2.0 | ⚠️ 64 JSON files, one per API group/version (OAS version unverified) | **Release tags** ✅ (v1.34–v1.38) | Identity choice: use a few groups (e.g. `apps/v1`, core `v1`) as identities, all in one **split group**. |
| S18 | **Ory Kratos**, `ory/kratos` | ✅ Apache-2.0 | ⚠️ `spec/` folder; file unverified | **Tags** ✅ (v0.11 … v26.2) | Release notes mention endpoint changes, which is evidence. |
| — | **APIs.guru**, `APIs-guru/openapi-directory` | ⚠️ mixed (§3, item 3) | ✅ OAS 2.0 and 3.x | Git history plus version folders | For breadth only, under the license rule in §3. |

### 2b. Excluded or on hold

| Repo | Reason |
|---|---|
| `plaid/plaid-openapi`, `Asana/openapi`, `PagerDuty/api-schema` | ✅ **No license file or sidebar license.** Not permissive on the evidence. Could be reconsidered with written permission. |
| `mattermost/mattermost` `api/` | ✅ API docs under **CC BY-NC-SA 3.0** (non-commercial, share-alike) |
| `hashicorp/vault` | ✅ **Business Source License 1.1**, and no OpenAPI file at the top level |
| `1Password/connect` | ✅ No spec and no license |
| `sendgrid/sendgrid-oai` | ✅ HTTP 404 (moved or removed). Its successor may be in Twilio's repos. |
| `apache/airflow`, `keycloak/keycloak` | Apache-2.0, but **the spec location has not been found yet**. On hold. |
| `elastic/elasticsearch-specification` | Apache-2.0, but OpenAPI is *generated* from TypeScript, and only 3 tags exist. Low priority. |
| `kubernetes` `swagger.json` (v2) | Use `v3/` instead |
| Azure `azure-rest-api-specs` | Stretch goal only. ✅ MIT. ✅ Dated api-version folders (`stable/YYYY-MM-DD`). ⚠️ Likely Swagger 2.0 / TypeSpec, which needs conversion. ⚠️ PR labels `BreakingChangeReviewRequired` / `Approved-BreakingChange` reported by a secondary source but not verified. ✅ Its diff tool `oad` was retired on 2026-07-01. |

**Count:** 18 eligible vendor families (S1–S18). With multi-product vendors (Twilio, Xero, Adyen, Kubernetes) counted separately,
there are roughly 25–35 candidate identities **before** filtering. That is enough to reach 20–30 identities after the yield
losses measured in the pilot, plus APIs.guru for diversity.

## 3. Collection strategy

1. **Initial sources:** Stripe (S1), GitHub (S2), Twilio (S3) and DigitalOcean (S4). These four go into the pilot (§9) together with Xero (S5) and Netlify (S8),
   which cover a multi-product vendor and the Swagger 2.0 conversion path.
2. **Expansion:** S5–S18 in priority order:
   - **Releases or versioned files first** (Xero, Okta, Docker, Netlify, Linode, Box, Kubernetes, Kratos).
   - **Commit-only repos next**, under the snapshot rule (OpenAI, Discord, Adyen, Square, Cloudflare, Gitea).
3. **APIs.guru for diversity, with a license rule.** ✅ The README says contributed definitions are CC0 and
   public-source ones are "fair use". ✅ **It does not say how to tell them apart.** Each spec has an `x-origin` (its source URL),
   but the README does not state that this indicates the license. Proposed rule:
   - Include an APIs.guru API **only if its `x-origin` source** is itself under a permissive license, or the definition is
     shown to be author-contributed (CC0).
   - Otherwise, store **only the reference** (source URL, revision, checksum) and a fetch script, and commit no spec bytes.
   - Record the license evidence per API.
4. **Existing corpora as discovery sources only.** Use R2/R3/R4 link lists (`raw_github` URLs, the ICWE 2024 crawler) and
   R5/R9 (APIs.guru-based) to *find* repositories and APIs with multi-version histories. Then:
   - fetch from the **original source**, never from the corpus copy;
   - apply the same license, validity and pair rules;
   - **never import their classifications or tool verdicts as labels**.
5. **Prefer multiple consecutive versions per identity**, up to the per-identity cap (§6), so that within-API evolution
   is represented without one API dominating.

## 4. What counts as a pair (no inflation)

**Version unit, by history type:**

| History type | Version = | Pair = |
|---|---|---|
| Releases / tags (S1, S3, S5, S8, S9, S18, S15, S17, S7) | A published release or tag | Two **consecutive** releases of the same identity |
| Versioned files or folders (S6 Okta `dist/`, S16 Box, S7 versioned docs) | One versioned file | Two consecutive version files |
| Commit-only (S2, S4, S10–S14) | A **snapshot** chosen by a documented rule: (a) a commit that changes `info.version`; otherwise (b) the last commit of each calendar month that changed the spec | Two consecutive snapshots |

**A candidate pair is excluded when any of these hold** (each exclusion is logged with its reason):

1. The base and revision files are **byte-identical** or **semantically identical** (same SHA-256 after canonical JSON serialization).
2. Either spec **fails validation**, or oasdiff fails to parse it (exit code ≠ 0).
3. oasdiff reports **no findings** (documentation-only changes such as descriptions or examples).
4. It is a preview, beta or alpha spec, unless declared as its own identity.
5. It duplicates another pair (same content hashes reached through a different path, branch or mirror).
6. The license or provenance cannot be established.

Pairs with very large diffs (major redesigns) are **kept** but **sampled** (§6), never dropped silently.

## 5. Provenance recorded for every pair

Proposed per-pair manifest `data/specs/<pair_id>/provenance.yaml`. It is kept separate from the shared `SpecPair` schema, which is
not modified here; folding fields into it is a later schema-review decision.

```yaml
pair_id: xero-accounting--19.1.0--20.0.0
vendor: xero
api_identity: xero-accounting
split_group: xero              # all identities of one vendor share a split (§7)
source_repo: https://github.com/XeroAPI/Xero-OpenAPI
history_type: release          # release | versioned_file | snapshot
snapshot_rule: null            # for history_type=snapshot: "info.version change" | "monthly last commit"
base:     {ref: "19.1.0", commit: <sha>, path: xero_accounting.yaml, raw_url: <url>,
           retrieved_at: <iso8601>, sha256: <hex>, openapi_version: "3.0.0", info_version: <str>}
revision: {ref: "20.0.0", commit: <sha>, path: xero_accounting.yaml, raw_url: <url>,
           retrieved_at: <iso8601>, sha256: <hex>, openapi_version: "3.0.0", info_version: <str>}
license:  {spdx: MIT, evidence_url: <LICENSE URL at that commit>, redistributable: true}
preprocessing: []              # e.g. [{step: bundle, tool: "...", version: "..."}, {step: swagger2-to-oas3, ...}]
oasdiff:  {version: 1.39.0, findings: <int>, by_level: {ERR: n, WARN: n, INFO: n}}
inclusion: {included: true, reason: null}
```

There is also a **collection log** (`data/specs/COLLECTION_LOG.csv`) listing every candidate pair considered, including
excluded ones with the reason. This is the evidence that pair counts were not inflated.

## 6. Targets, caps and sampling

| Quantity | Target | Cap or rule |
|---|---|---|
| API identities | **20–30** | |
| Vendor families (split groups) | ≥15 | |
| Real historical pairs | **50–100** | **≤5 pairs per identity** (≤8 for identities with clean release histories, if needed to reach the floor) |
| Candidate change records | **≈500–1,000** | All findings of the selected pairs |
| Records per pair in the annotation sample | ≈10 on average | **≤20 per pair**, stratified by oasdiff level × `change_type`. Oversample ERR/WARN so that `BREAKING` and `POTENTIALLY_BREAKING` have enough support. Record sampling weights. |
| Share of one vendor | | **≤10% of the final evaluation records** |
| Gold labels | **100% of records in the final evaluation set** are human-reviewed | Unreviewed candidates are never scored |

Arithmetic check: 20–30 identities × 2.5–4 pairs ≈ 50–100 pairs; × ≈10 sampled records ≈ 500–1,000 records.

## 7. Evaluation splits

- **Unit of splitting: the split group (vendor family)**, which is a *stricter* form of "by API identity". No API identity
  ever appears in more than one split, and identities from the same vendor stay together. This prevents leakage through
  shared vendor conventions and shared component schemas (for example Twilio products, Xero products, Kubernetes groups).
- **Ratio:** ≈60/20/20 **by number of identities**, adjusted to whole groups. With ~25 identities in ~16 groups, that is
  ≈15/5/5 identities. Groups are assigned with a fixed seed, **balancing** spec size, history type and label distribution as far as whole groups allow.
- **Order:** splits are fixed and recorded **before** any prompt engineering or rule tuning. The test split is not looked at during development.
- **Contamination:** where a group has a choice, the **test** split prefers groups and pairs released **after the evaluated model's training cutoff**.
- **Synthetic suite:** a **separate dataset** (`data/synthetic/<version>/`). It is never merged into the dev or test splits and is always reported
  separately. It has a designed coverage matrix (`change_type` × `direction`) for rare cases: enum removal in a request,
  readOnly/allOf, security scope changes. The existing `data/sample/v0.1` stays unchanged as the infrastructure smoke-test set.

## 8. Coverage and distribution reporting

Each published dataset version ships a `DATASET_CARD.md` and a machine-readable `stats.json` with:

- **Per split:** groups, identities, pairs and records. The identity list itself (to prove the splits are disjoint).
- **Per identity:** pairs, records, history type, OAS version, license.
- **Class distribution:** gold labels per split and per identity, `change_type` × label, `direction` × label.
- **Descriptive only, computed after labeling:** oasdiff level vs. gold label. This is not used for labeling.
- **Annotation:** agreement (Cohen's κ) on the double-annotated subset, adjudication counts, and annotator hours.

## 9. Pilot and the effort gate (before committing to the full target)

| Step | Pilot scope |
|---|---|
| Sources | 4–6 identities: Stripe, Twilio (one product), DigitalOcean, Xero (one product), Netlify (Swagger 2.0 path), plus optionally GitHub |
| Pairs | 2–3 per identity, **≈12–15 pairs** |
| Records | **≈100–150** sampled candidate records |
| Measure | Pair yield (candidate → included), oasdiff runtime per pair, records per pair, **median minutes per record**, share needing spec lookups, share marked ambiguous, κ on ≈30 double-annotated records |
| Output | `docs/PILOT_REPORT.md` with the measured numbers and a recommended final size |

**Gate (proposed):** projected full-annotation time = median min/record × target records, plus adjudication.
- If it fits the remaining schedule, aim for the **upper target**.
- If it doesn't, scale to the **lower bound (≈500 records, ≈50 pairs)** and keep ≥20 identities, cutting records per pair first and identities last.
- If κ is below an agreed threshold (e.g. 0.6), **revise the guidelines before scaling**.

Schedule context: the final presentation is Dec 7 and the repository is due Dec 15.

## 10. Labeling rules (summary; full guidelines to be written before the pilot)

- **Unit:** one candidate `ChangeRecord`.
- **Gold label:** `BREAKING` / `POTENTIALLY_BREAKING` / `NON_BREAKING`, per written criteria, plus a short client-impact rationale.
- **Allowed evidence:** the two specs, vendor changelogs and upgrade guides.
- **Never** copy labels from oasdiff, provider tooling (e.g. Xero's oasdiff CI) or corpus classifications. These may only be
  recorded as metadata for later analysis.
- **Shared-schema fan-out** (one component change producing N per-operation findings): the labeling unit must be decided **before** the pilot (see decision list).

## 11. Risks

1. **Contamination:** popular vendor specs and changelogs are likely in LLM training data. This is mitigated by the test-split preference in §7 and reported as a limitation.
2. **APIs.guru licensing is ambiguous** (§3, item 3). This is mitigated by the reference-only fallback.
3. **Domination by giant specs** (Stripe, GitHub, Cloudflare, Kubernetes). This is mitigated by per-pair, per-identity and per-vendor caps.
4. **Commit-only repos** could inflate pair counts. This is mitigated by the snapshot rule and the collection log.
5. **Format conversion** (Swagger 2.0, OAS 3.2) and **bundling** of multi-file specs add preprocessing that must be versioned and recorded.
6. **Annotation budget:** this is the reason the pilot gate exists.

## 12. Still needs manual verification

- [ ] S3 Twilio, S13 Square, S14 Cloudflare, S15 Gitea, S17 Kubernetes `v3/`, S18 Kratos: exact OpenAPI version and main file.
- [ ] S6 Okta: an actual LICENSE file, or written confirmation of Apache-2.0.
- [ ] S7 Docker: oasdiff 1.39.0 parses OAS 3.2.0 (to test in the pilot), and where the versioned `v*.yaml` docs live.
- [ ] S9 Linode: the successor repo `linode/linode-api-openapi` (license, history).
- [ ] S12 Adyen: whether `json/` and `yaml/` hold one file per API *version*.
- [ ] APIs.guru: how to determine CC0-contributed vs. fair-use per API (inspect `x-origin` on a sample; ask the maintainers).
- [ ] R3: is the ICWE 2024 dataset downloadable, and under what license? R5: the Yasmin et al. replication package link.
- [ ] R9: the contents of `routebase-dev/openapi-corpus-study`. R10: the contents of `repro.zip`.
- [ ] Airflow and Keycloak: the spec location.

## Decisions for review

1. **Split unit:** vendor family (recommended; stricter) or individual API identity?
2. **Snapshot rule** for commit-only repos: `info.version` change, else the monthly last commit. Acceptable?
3. **Caps:** ≤5 pairs per identity, ≤20 sampled records per pair, ≤10% per vendor. Acceptable?
4. **APIs.guru license rule:** permissive-origin or proven-CC0 only, with everything else reference-only?
5. **Okta (S6):** use it only after its license is confirmed?
6. **The pilot set** (Stripe, Twilio, DigitalOcean, Xero, Netlify, optional GitHub) and the **effort gate** thresholds (κ ≥ 0.6?).
7. **The labeling unit for shared-schema fan-out**: one label per operation finding, or one per underlying change?
8. **The second annotator** for the agreement subset.

> Note: `docs/SCHEMAS.md` still lists Sriya as the dataset reviewer. The dataset is now owned by Akanksha. It is unchanged here
> per the "do not modify schemas" constraint, and should be updated when the schemas go to review.

## Sources

Research datasets and papers:
[APIstic, Zenodo](https://zenodo.org/records/20525072) ·
[APIstic, MSR 2024 page](https://2024.msrconf.org/details/msr-2024-technical-papers/37/APIstic-A-Large-Collection-of-OpenAPI-Metrics) ·
[Di Lauro et al., ICWE 2022 (PDF)](https://souhaila-serbout.me/pdfs/di2022deprecate.pdf) ·
[Springer chapter, ICWE 2022](https://link.springer.com/chapter/10.1007/978-3-031-16697-6_3) ·
[GitHub-Sourced Web API Evolution, ICWE 2024](https://link.springer.com/chapter/10.1007/978-3-031-62362-2_26) ·
[ICSA 2022 replication package](https://github.com/USI-INF-Software/ICSA2022-Web-APIs-Structures-and-Data-Models-Analysis) ·
[Yasmin et al., arXiv 2008.12808](https://arxiv.org/abs/2008.12808v1) ·
[Wang et al., ICSOC 2014 (PDF)](https://seal-queensu.github.io/publications/pdf/ICSOC-Shaohua-2014.pdf) ·
[Koçi et al., EDOC 2019](https://core.ac.uk/download/288625673.pdf) ·
[Serbout & Pautasso, semantic versioning (PDF)](https://souhaila-serbout.me/pdfs/2024_APIACE_ICWE_VersioningVsChange.pdf) ·
[Routebase corpus study](https://routebase.dev/blog/public-api-specs-three-years-later/) ·
[When Agents Break Contracts, Zenodo](https://zenodo.org/records/24296909) ·
[PRAB benchmark](https://github.com/alixdecr/PRAB) ·
[PRAB publication page](https://snail.info.unamur.be/publication/decrop-2025/)

Eligible source repositories:
[stripe/openapi](https://github.com/stripe/openapi) ·
[github/rest-api-description](https://github.com/github/rest-api-description) ·
[twilio/twilio-oai](https://github.com/twilio/twilio-oai) ·
[digitalocean/openapi](https://github.com/digitalocean/openapi) ·
[XeroAPI/Xero-OpenAPI](https://github.com/XeroAPI/Xero-OpenAPI) ·
[okta/okta-management-openapi-spec](https://github.com/okta/okta-management-openapi-spec) ·
[moby/moby api/](https://github.com/moby/moby/tree/master/api) ·
[netlify/open-api](https://github.com/netlify/open-api) ·
[linode/linode-api-docs](https://github.com/linode/linode-api-docs) ·
[openai/openai-openapi](https://github.com/openai/openai-openapi) ·
[discord/discord-api-spec](https://github.com/discord/discord-api-spec) ·
[Adyen/adyen-openapi](https://github.com/Adyen/adyen-openapi) ·
[square/connect-api-specification](https://github.com/square/connect-api-specification) ·
[cloudflare/api-schemas](https://github.com/cloudflare/api-schemas) ·
[go-gitea/gitea templates/swagger](https://github.com/go-gitea/gitea/tree/main/templates/swagger) ·
[box/box-openapi](https://github.com/box/box-openapi) ·
[kubernetes api/openapi-spec/v3](https://github.com/kubernetes/kubernetes/tree/master/api/openapi-spec/v3) ·
[ory/kratos](https://github.com/ory/kratos) ·
[APIs-guru/openapi-directory](https://github.com/APIs-guru/openapi-directory)

Excluded or on hold (checked):
[plaid/plaid-openapi](https://github.com/plaid/plaid-openapi) ·
[Asana/openapi](https://github.com/Asana/openapi) ·
[PagerDuty/api-schema](https://github.com/PagerDuty/api-schema) ·
[mattermost api/](https://github.com/mattermost/mattermost/tree/master/api) ·
[hashicorp/vault](https://github.com/hashicorp/vault) ·
[1Password/connect](https://github.com/1Password/connect) ·
[elastic/elasticsearch-specification](https://github.com/elastic/elasticsearch-specification) ·
[apache/airflow](https://github.com/apache/airflow) ·
[keycloak/keycloak](https://github.com/keycloak/keycloak) ·
[Azure/azure-rest-api-specs](https://github.com/Azure/azure-rest-api-specs) ·
[Azure/openapi-diff](https://github.com/Azure/openapi-diff) ·
[oasdiff breaking-changes catalogue](https://www.oasdiff.com/docs/breaking-changes)
