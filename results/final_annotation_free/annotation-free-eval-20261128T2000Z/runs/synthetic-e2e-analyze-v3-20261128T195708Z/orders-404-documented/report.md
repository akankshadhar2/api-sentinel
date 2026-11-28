# API change report: orders-404-documented

- Base: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/orders-404-documented/v1.json`
- Revision: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/orders-404-documented/v2.json`
- oasdiff 1.39.0: 2 findings -> 1 contract changes
- Labels: POTENTIALLY_BREAKING 1
- LLM impact reasoning: attempted (impact_reasoning/v3, openai/gpt-4.1-2025-04-14): 1 accepted
- Label source: the LLM impact reasoner when its output passed validation, else rules-v1. The oasdiff severity column is the tool's own level, shown for reference only. None of these are gold labels.

| # | Change | Operations | Label | Source | Rules | LLM impact | oasdiff severity |
|---|---|---|---|---|---|---|---|
| 1 | added the non-success response with the status `404` | GET /orders/{order_id} | **POTENTIALLY_BREAKING** | llm_impact | POTENTIALLY_BREAKING | accepted: POTENTIALLY_BREAKING | NON_BREAKING |

## Client impact (LLM impact reasoner)

### orders-404-documented#c-6d7ae96d1cd1: POTENTIALLY_BREAKING (high)

- What changed: A 404 (Not Found) response was added to the GET /orders/{order_id} operation. In the base specification, this response was not defined, and in the revision specification, it is now present with a JSON body referencing an Error schema.
- Fails (depends_on_client_behavior, inferred_client_impact): Client-specific error handling or failure (e.g., exception thrown, unknown status error, or silent ignoring of the 404 response).
- Missing context: How servers responded to missing orders before the 404 response was documented—e.g., were 404 responses ever returned before, or was another status (like 400 or 200 with an error body) used?
- Missing context: How tolerant existing clients are of undocumented response status codes and bodies.


Metadata-only changes (not classified or exported): api-version-changed
