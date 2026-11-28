# API change report: tickets-priority-enum-removed

- Base: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/tickets-priority-enum-removed/v1.json`
- Revision: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/tickets-priority-enum-removed/v2.json`
- oasdiff 1.39.0: 2 findings -> 1 contract changes
- Labels: BREAKING 1
- LLM impact reasoning: attempted (impact_reasoning/v3, openai/gpt-4.1-2025-04-14): 1 accepted
- Label source: the LLM impact reasoner when its output passed validation, else rules-v1. The oasdiff severity column is the tool's own level, shown for reference only. None of these are gold labels.

| # | Change | Operations | Label | Source | Rules | LLM impact | oasdiff severity |
|---|---|---|---|---|---|---|---|
| 1 | removed the enum value `medium` from the property `anyOf[subschema #1: Priority]` of the `query` request parameter `priority` | GET /tickets | **BREAKING** | llm_impact | BREAKING | accepted: BREAKING | BREAKING |

## Client impact (LLM impact reasoner)

### tickets-priority-enum-removed#c-a0867f519547: BREAKING (high)

- What changed: The enum value 'medium' was removed from the allowed values for the 'priority' query parameter (which uses the 'Priority' enum within an 'anyOf' structure) in the GET /tickets endpoint.
- Fails (affects_all_clients_using_it, direct_specification_evidence): Request is no longer valid under the revised API contract if 'medium' is provided as the value of 'priority'.
- Missing context: What specific error or rejection (if any) a compliant server would return if 'medium' is sent, since the runtime details are not established by the specification evidence.
- Missing context: Whether any clients actually use the value 'medium' in practice.


Metadata-only changes (not classified or exported): api-version-changed
