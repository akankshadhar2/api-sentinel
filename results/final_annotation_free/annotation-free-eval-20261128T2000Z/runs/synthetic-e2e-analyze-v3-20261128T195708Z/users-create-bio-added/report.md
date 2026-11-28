# API change report: users-create-bio-added

- Base: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/users-create-bio-added/v1.json`
- Revision: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/users-create-bio-added/v2.json`
- oasdiff 1.39.0: 2 findings -> 1 contract changes
- Labels: NON_BREAKING 1
- LLM impact reasoning: attempted (impact_reasoning/v3, openai/gpt-4.1-2025-04-14): 1 accepted
- Label source: the LLM impact reasoner when its output passed validation, else rules-v1. The oasdiff severity column is the tool's own level, shown for reference only. None of these are gold labels.

| # | Change | Operations | Label | Source | Rules | LLM impact | oasdiff severity |
|---|---|---|---|---|---|---|---|
| 1 | added the new optional request property `bio` | POST /users | **NON_BREAKING** | llm_impact | NON_BREAKING | accepted: NON_BREAKING | NON_BREAKING |

## Client impact (LLM impact reasoner)

### users-create-bio-added#c-e39edee4fab8: NON_BREAKING (high)

- What changed: A new optional request property 'bio' was added to the 'NewUser' schema in the request body for the POST /users operation.
- Missing context: How server handles requests containing the new 'bio' property: does it simply ignore it if missing or reject extraneous data from clients still sending only the base property set?
- Missing context: Whether any downstream tooling, code generation, or validation processes rely on an exact match to the request schema.


Metadata-only changes (not classified or exported): api-version-changed
