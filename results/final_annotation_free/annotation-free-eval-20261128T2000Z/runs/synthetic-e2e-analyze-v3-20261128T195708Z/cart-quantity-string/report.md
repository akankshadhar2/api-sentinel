# API change report: cart-quantity-string

- Base: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/cart-quantity-string/v1.json`
- Revision: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/cart-quantity-string/v2.json`
- oasdiff 1.39.0: 2 findings -> 1 contract changes
- Labels: BREAKING 1
- LLM impact reasoning: attempted (impact_reasoning/v3, openai/gpt-4.1-2025-04-14): 1 rejected
- Label source: the LLM impact reasoner when its output passed validation, else rules-v1. The oasdiff severity column is the tool's own level, shown for reference only. None of these are gold labels.

| # | Change | Operations | Label | Source | Rules | LLM impact | oasdiff severity |
|---|---|---|---|---|---|---|---|
| 1 | the `quantity` request property `type` changed from `integer` to `string` | POST /cart/items | **BREAKING** | rules | BREAKING | rejected (failed validation) | BREAKING |

## LLM impact not used

These changes fell back to rules-v1. No LLM impact was passed to test generation for them (impact: null). Raw output and all validation errors are in results.jsonl / impacts.jsonl.

- `cart-quantity-string#c-5541917d9032` (rejected): $.failing_behaviors[0]: a failure claimed for all clients must rest on direct specification evidence, not inference

Metadata-only changes (not classified or exported): api-version-changed
