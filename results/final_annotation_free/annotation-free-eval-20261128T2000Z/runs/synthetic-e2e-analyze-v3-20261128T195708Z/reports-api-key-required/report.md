# API change report: reports-api-key-required

- Base: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/reports-api-key-required/v1.json`
- Revision: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/reports-api-key-required/v2.json`
- oasdiff 1.39.0: 3 findings -> 2 contract changes
- Labels: BREAKING 1, UNCLASSIFIED 1
- LLM impact reasoning: attempted (impact_reasoning/v3, openai/gpt-4.1-2025-04-14): 1 accepted, 1 rejected
- Label source: the LLM impact reasoner when its output passed validation, else rules-v1. The oasdiff severity column is the tool's own level, shown for reference only. None of these are gold labels.

| # | Change | Operations | Label | Source | Rules | LLM impact | oasdiff severity |
|---|---|---|---|---|---|---|---|
| 1 | the endpoint no longer allows anonymous access and now only accepts `APIKeyHeader` | GET /reports | **BREAKING** | llm_impact | abstained (no_rule_matched) | accepted: BREAKING | BREAKING |
| 2 | the component security scheme `APIKeyHeader` was added |  | **UNCLASSIFIED** | unclassified | abstained (no_rule_matched) | rejected (failed validation) | NON_BREAKING |

## Client impact (LLM impact reasoner)

### reports-api-key-required#c-bb011cd7b07c: BREAKING (high)

- What changed: The GET /reports operation has changed to require an APIKeyHeader for authentication; anonymous access is no longer allowed by contract.
- Fails (affects_all_clients_using_it, direct_specification_evidence): Request is contractually no longer allowed; the client request does not conform to the new authentication requirements.
- Missing context: Exact wording and requirements of authentication in both base and revision specifications are not present; confirming whether anonymous access was explicitly allowed before is based on the absence of APIKeyHeader in the base spec, which must be verified via manual lookup.
- Missing context: The error returned by the server for omitted or incorrect APIKeyHeader is not specified.


## LLM impact not used

These changes fell back to rules-v1. No LLM impact was passed to test generation for them (impact: null). Raw output and all validation errors are in results.jsonl / impacts.jsonl.

- `reports-api-key-required#c-43b21f622fb1` (rejected): $.what_changed: cites no specification evidence (supplied: ['base.element', 'revision.element']) (+1 more)

Metadata-only changes (not classified or exported): api-version-changed
