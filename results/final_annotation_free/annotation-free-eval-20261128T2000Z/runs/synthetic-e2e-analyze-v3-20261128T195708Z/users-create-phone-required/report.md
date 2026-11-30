# API change report: users-create-phone-required

- Base: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/users-create-phone-required/v1.json`
- Revision: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/users-create-phone-required/v2.json`
- oasdiff 1.39.0: 2 findings -> 1 contract changes
- Labels: BREAKING 1
- LLM impact reasoning: attempted (impact_reasoning/v3, openai/gpt-4.1-2025-04-14): 1 accepted
- Label source: the LLM impact reasoner when its output passed validation, else rules-v1. The oasdiff severity column is the tool's own level, shown for reference only. None of these are gold labels.

| # | Change | Operations | Label | Source | Rules | LLM impact | oasdiff severity |
|---|---|---|---|---|---|---|---|
| 1 | added the new required request property `phone` | POST /users | **BREAKING** | llm_impact | BREAKING | accepted: BREAKING | BREAKING |

## Client impact (LLM impact reasoner)

### users-create-phone-required#c-f8f4da613fb9: BREAKING (high)

- What changed: The property 'phone' was added as a new required field to the 'NewUser' request schema used by the 'POST /users' operation.
- Fails (affects_all_clients_using_it, direct_specification_evidence): The request is no longer valid according to the API contract and will be rejected.
- Missing context: Whether any downstream logic on the server also changed in response to the new requirement (beyond request validation).
- Missing context: What, if any, default values or error handling approaches are used by clients when required properties change.


Metadata-only changes (not classified or exported): api-version-changed
