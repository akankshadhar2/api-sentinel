# API change report: orders-status-required

- Base: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/orders-status-required/v1.json`
- Revision: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/orders-status-required/v2.json`
- oasdiff 1.39.0: 4 findings -> 3 contract changes
- Labels: BREAKING 3
- LLM impact reasoning: attempted (impact_reasoning/v3, openai/gpt-4.1-2025-04-14): 3 accepted
- Label source: the LLM impact reasoner when its output passed validation, else rules-v1. The oasdiff severity column is the tool's own level, shown for reference only. None of these are gold labels.

| # | Change | Operations | Label | Source | Rules | LLM impact | oasdiff severity |
|---|---|---|---|---|---|---|---|
| 1 | the `query` request parameter `status` became required | GET /orders | **BREAKING** | llm_impact | BREAKING | accepted: BREAKING | BREAKING |
| 2 | `query` request parameter `status` list-of-types was narrowed by removing types `null` | GET /orders | **BREAKING** | llm_impact | abstained (no_rule_matched) | accepted: BREAKING | BREAKING |
| 3 | the `query` request parameter `status` became not nullable | GET /orders | **BREAKING** | llm_impact | BREAKING | accepted: BREAKING | BREAKING |

## Client impact (LLM impact reasoner)

### orders-status-required#c-31ac2af33106: BREAKING (high)

- What changed: The 'status' query parameter for the 'GET /orders' operation changed from optional (not required, type: string|null) in the base specification to required (type: string) in the revision.
- Fails (affects_all_clients_using_it, direct_specification_evidence): Requests without the 'status' parameter are no longer valid according to the revised specification.
- Missing context: The specific server behavior when handling missing required query parameters (such as error response codes or messages) is not specified in the available evidence.
- Missing context: It is unknown how many existing clients omit the 'status' parameter in practice.

### orders-status-required#c-4b70eaa3a703: BREAKING (high)

- What changed: The `status` query parameter for the `GET /orders` operation was changed from accepting values of type `string` or `null` (optional) to accepting only type `string` and being required.
- Fails (affects_all_clients_using_it, direct_specification_evidence): Request that omits `status` is no longer valid under the revised contract.
- Fails (depends_on_client_behavior, inferred_client_impact): Requests with `null` value for `status` are no longer accepted by the contract.
- Missing context: How servers handled null or omitted parameters previously and whether any defaulting existed is unspecified.
- Missing context: It is unclear how clients represent or transmit explicit `null` values in requests (e.g., as query parameters with no value, the string 'null', explicit JSON nulls, etc.).

### orders-status-required#c-803dfd0cd31c: BREAKING (high)

- What changed: The 'status' query parameter for the 'GET /orders' operation became required and is no longer nullable. In the base specification, it was optional and could explicitly be null, while in the revision, it is mandatory and only allows non-null strings.
- Fails (affects_all_clients_using_it, direct_specification_evidence): Request no longer conforms to the revised contract, as the parameter is now required.
- Fails (affects_all_clients_using_it, direct_specification_evidence): Request no longer conforms to the revised contract, as null values are no longer permitted for 'status'.
- Missing context: Unclear whether servers will provide default or fallback behavior if 'status' is omitted or null (not specified in OpenAPI alone).
- Missing context: No information on real client usage patterns for the 'status' parameter; may affect prevalence of breakage.


Metadata-only changes (not classified or exported): api-version-changed
