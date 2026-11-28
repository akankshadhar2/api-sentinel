# API change report: profiles-bio-maxlength

- Base: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/profiles-bio-maxlength/v1.json`
- Revision: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/profiles-bio-maxlength/v2.json`
- oasdiff 1.39.0: 2 findings -> 1 contract changes
- Labels: BREAKING 1
- LLM impact reasoning: attempted (impact_reasoning/v3, openai/gpt-4.1-2025-04-14): 1 accepted
- Label source: the LLM impact reasoner when its output passed validation, else rules-v1. The oasdiff severity column is the tool's own level, shown for reference only. None of these are gold labels.

| # | Change | Operations | Label | Source | Rules | LLM impact | oasdiff severity |
|---|---|---|---|---|---|---|---|
| 1 | the `bio` request property's maxLength was decreased to `50` | PUT /profiles/{profile_id} | **BREAKING** | llm_impact | BREAKING | accepted: BREAKING | BREAKING |

## Client impact (LLM impact reasoner)

### profiles-bio-maxlength#c-feb8d74a0df1: BREAKING (high)

- What changed: The maxLength constraint on the 'bio' property of the ProfileUpdate request schema was decreased from 200 to 50 characters for the PUT /profiles/{profile_id} operation.
- Fails (affects_all_clients_using_it, direct_specification_evidence): The request no longer conforms to the contract due to the new maxLength restriction.
- Missing context: Actual server-side error handling behavior for over-length 'bio' values is not specified in the evidence.
- Missing context: It is not specified how clients handle server validation errors in practice (e.g., if client-side validation exists, or if they rely on server feedback).


Metadata-only changes (not classified or exported): api-version-changed
