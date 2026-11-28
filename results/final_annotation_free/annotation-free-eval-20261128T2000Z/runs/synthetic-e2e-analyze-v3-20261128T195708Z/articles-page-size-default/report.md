# API change report: articles-page-size-default

- Base: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/articles-page-size-default/v1.json`
- Revision: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/articles-page-size-default/v2.json`
- oasdiff 1.39.0: 2 findings -> 1 contract changes
- Labels: POTENTIALLY_BREAKING 1
- LLM impact reasoning: attempted (impact_reasoning/v3, openai/gpt-4.1-2025-04-14): 1 accepted
- Label source: the LLM impact reasoner when its output passed validation, else rules-v1. The oasdiff severity column is the tool's own level, shown for reference only. None of these are gold labels.

| # | Change | Operations | Label | Source | Rules | LLM impact | oasdiff severity |
|---|---|---|---|---|---|---|---|
| 1 | for the `query` request parameter `page_size`, default value was changed from `20.00` to `10.00` | GET /articles | **POTENTIALLY_BREAKING** | llm_impact | POTENTIALLY_BREAKING | accepted: POTENTIALLY_BREAKING | NON_BREAKING |

## Client impact (LLM impact reasoner)

### articles-page-size-default#c-7e405fe69f6e: POTENTIALLY_BREAKING (high)

- What changed: The default value for the optional 'page_size' query parameter of the GET /articles operation changed from 20 in the base specification to 10 in the revised specification.
- Fails (depends_on_client_behavior, inferred_client_impact): The server may now return only 10 articles by default when 'page_size' is not specified.
- Missing context: Actual server-side implementation: whether the server used the 'default' value in logic, or had a different hardcoded behavior.
- Missing context: Usage patterns: whether clients commonly omit 'page_size' or always specify it.


Metadata-only changes (not classified or exported): api-version-changed
