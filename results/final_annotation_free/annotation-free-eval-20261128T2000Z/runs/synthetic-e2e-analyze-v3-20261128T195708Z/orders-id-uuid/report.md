# API change report: orders-id-uuid

- Base: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/orders-id-uuid/v1.json`
- Revision: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/orders-id-uuid/v2.json`
- oasdiff 1.39.0: 2 findings -> 1 contract changes
- Labels: BREAKING 1
- LLM impact reasoning: attempted (impact_reasoning/v3, openai/gpt-4.1-2025-04-14): 1 accepted
- Label source: the LLM impact reasoner when its output passed validation, else rules-v1. The oasdiff severity column is the tool's own level, shown for reference only. None of these are gold labels.

| # | Change | Operations | Label | Source | Rules | LLM impact | oasdiff severity |
|---|---|---|---|---|---|---|---|
| 1 | for the `path` request parameter `order_id`, the `type/format` was changed from `integer` to `string/uuid` | GET /orders/{order_id} | **BREAKING** | llm_impact | BREAKING | accepted: BREAKING | BREAKING |

## Client impact (LLM impact reasoner)

### orders-id-uuid#c-c52cff566684: BREAKING (high)

- What changed: The type of the required path parameter 'order_id' for the operation GET /orders/{order_id} changed from 'integer' in the base specification to 'string' with format 'uuid' in the revised specification.
- Fails (affects_all_clients_using_it, direct_specification_evidence): Request no longer conforms to the revised specification, which requires the 'order_id' to be a string formatted as a uuid.
- Missing context: How the server responds to requests with integer path segments under the revised contract.
- Missing context: Whether some clients were already sending UUIDs as strings, even before the type change.


Metadata-only changes (not classified or exported): api-version-changed
