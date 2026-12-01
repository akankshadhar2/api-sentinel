# API change report: products-category-param-removed

- Base: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/products-category-param-removed/v1.json`
- Revision: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/products-category-param-removed/v2.json`
- oasdiff 1.39.0: 2 findings -> 1 contract changes
- Labels: POTENTIALLY_BREAKING 1
- LLM impact reasoning: attempted (impact_reasoning/v3, openai/gpt-4.1-2025-04-14): 1 accepted
- Label source: the LLM impact reasoner when its output passed validation, else rules-v1. The oasdiff severity column is the tool's own level, shown for reference only. None of these are gold labels.

| # | Change | Operations | Label | Source | Rules | LLM impact | oasdiff severity |
|---|---|---|---|---|---|---|---|
| 1 | deleted the `query` request parameter `category` | GET /products | **POTENTIALLY_BREAKING** | llm_impact | POTENTIALLY_BREAKING | accepted: POTENTIALLY_BREAKING | POTENTIALLY_BREAKING |

## Client impact (LLM impact reasoner)

### products-category-param-removed#c-01f95dc05595: POTENTIALLY_BREAKING (high)

- What changed: The optional query parameter 'category' was removed from the 'GET /products' operation in the revised specification.
- Fails (depends_on_client_behavior, inferred_client_impact): Such requests no longer conform to the revised API contract and may be rejected or ignored by the server.
- Missing context: How the server handles unexpected query parameters—whether it fails, ignores, or continues to process the request.
- Missing context: Whether clients rely on the presence of the 'category' parameter in response filtering or pagination.


Metadata-only changes (not classified or exported): api-version-changed
