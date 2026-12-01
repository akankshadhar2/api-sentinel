# API change report: orders-sort-added

- Base: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/orders-sort-added/v1.json`
- Revision: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/orders-sort-added/v2.json`
- oasdiff 1.39.0: 2 findings -> 1 contract changes
- Labels: NON_BREAKING 1
- LLM impact reasoning: attempted (impact_reasoning/v3, openai/gpt-4.1-2025-04-14): 1 accepted
- Label source: the LLM impact reasoner when its output passed validation, else rules-v1. The oasdiff severity column is the tool's own level, shown for reference only. None of these are gold labels.

| # | Change | Operations | Label | Source | Rules | LLM impact | oasdiff severity |
|---|---|---|---|---|---|---|---|
| 1 | added the new optional `query` request parameter `sort` | GET /orders | **NON_BREAKING** | llm_impact | NON_BREAKING | accepted: NON_BREAKING | NON_BREAKING |

## Client impact (LLM impact reasoner)

### orders-sort-added#c-e832f4aec43e: NON_BREAKING (high)

- What changed: A new optional query parameter named 'sort' of type string with enum values 'asc' and 'desc' (SortOrder) was added to the GET /orders operation.
- Missing context: Whether the server's default sort order or response has changed when 'sort' is not provided.
- Missing context: Whether documentation or guidance on the recommended usage of 'sort' was also updated.


Metadata-only changes (not classified or exported): api-version-changed
