# API change report: tickets-status-enum-added

- Base: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/tickets-status-enum-added/v1.json`
- Revision: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/tickets-status-enum-added/v2.json`
- oasdiff 1.39.0: 2 findings -> 1 contract changes
- Labels: POTENTIALLY_BREAKING 1
- LLM impact reasoning: attempted (impact_reasoning/v3, openai/gpt-4.1-2025-04-14): 1 accepted
- Label source: the LLM impact reasoner when its output passed validation, else rules-v1. The oasdiff severity column is the tool's own level, shown for reference only. None of these are gold labels.

| # | Change | Operations | Label | Source | Rules | LLM impact | oasdiff severity |
|---|---|---|---|---|---|---|---|
| 1 | added the new `archived` enum value to the `status` response property for the response status `200` | GET /tickets/{ticket_id} | **POTENTIALLY_BREAKING** | llm_impact | POTENTIALLY_BREAKING | accepted: POTENTIALLY_BREAKING | BREAKING |

## Client impact (LLM impact reasoner)

### tickets-status-enum-added#c-c23d0f999362: POTENTIALLY_BREAKING (high)

- What changed: The enum for the 'status' property in the Ticket schema, returned by the GET /tickets/{ticket_id} operation, was extended to include a new value: 'archived'.
- Fails (depends_on_client_behavior, inferred_client_impact): Failure to deserialize, exception, or incorrect handling if 'archived' is returned.
- Missing context: No information on actual client implementations (e.g., if they use open or closed enums).
- Missing context: No information about server-side response policies or guidance for handling unknown enum values in responses.


Metadata-only changes (not classified or exported): api-version-changed
