# API change report: accounts-code-pattern-changed

- Base: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/accounts-code-pattern-changed/v1.json`
- Revision: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/accounts-code-pattern-changed/v2.json`
- oasdiff 1.39.0: 2 findings -> 1 contract changes
- Labels: BREAKING 1
- LLM impact reasoning: attempted (impact_reasoning/v3, openai/gpt-4.1-2025-04-14): 1 accepted
- Label source: the LLM impact reasoner when its output passed validation, else rules-v1. The oasdiff severity column is the tool's own level, shown for reference only. None of these are gold labels.

| # | Change | Operations | Label | Source | Rules | LLM impact | oasdiff severity |
|---|---|---|---|---|---|---|---|
| 1 | changed the pattern of the request property `code` from `^[A-Z0-9]{3,10}$` to `^[A-Z]{3}[0-9]{3}$` | POST /accounts | **BREAKING** | llm_impact | POTENTIALLY_BREAKING | accepted: BREAKING | POTENTIALLY_BREAKING |

## Client impact (LLM impact reasoner)

### accounts-code-pattern-changed#c-8a1b832944e4: BREAKING (high)

- What changed: The pattern constraint on the required request property `code` in the `NewAccount` schema (used by the POST /accounts operation) was changed from `^[A-Z0-9]{3,10}$` (allowing 3-10 uppercase letters or digits in any order) to `^[A-Z]{3}[0-9]{3}$` (requiring exactly 3 uppercase letters followed by exactly 3 digits).
- Fails (affects_all_clients_using_it, direct_specification_evidence): Such requests are now contract-invalid against the revised API.
- Missing context: The mechanism and strictness with which the pattern is enforced by the server are not specified. Actual runtime errors or status codes resulting from pattern mismatches are unknown.


Metadata-only changes (not classified or exported): api-version-changed
