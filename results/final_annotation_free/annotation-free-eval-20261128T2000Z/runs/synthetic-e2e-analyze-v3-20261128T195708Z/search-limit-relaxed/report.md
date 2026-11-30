# API change report: search-limit-relaxed

- Base: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/search-limit-relaxed/v1.json`
- Revision: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/search-limit-relaxed/v2.json`
- oasdiff 1.39.0: 2 findings -> 1 contract changes
- Labels: NON_BREAKING 1
- LLM impact reasoning: attempted (impact_reasoning/v3, openai/gpt-4.1-2025-04-14): 1 accepted
- Label source: the LLM impact reasoner when its output passed validation, else rules-v1. The oasdiff severity column is the tool's own level, shown for reference only. None of these are gold labels.

| # | Change | Operations | Label | Source | Rules | LLM impact | oasdiff severity |
|---|---|---|---|---|---|---|---|
| 1 | for the `query` request parameter `limit`, the max was increased from `50.00` to `100.00` | GET /search | **NON_BREAKING** | llm_impact | NON_BREAKING | accepted: NON_BREAKING | NON_BREAKING |

## Client impact (LLM impact reasoner)

### search-limit-relaxed#c-605f17a7bf88: NON_BREAKING (high)

- What changed: The maximum allowed value for the GET /search query parameter 'limit' was increased from 50 to 100 in the revised specification.
- Missing context: No information about client expectations or use of values above the previous maximum.
- Missing context: No details about server-side resource constraints or rate limiting policies.


Metadata-only changes (not classified or exported): api-version-changed
