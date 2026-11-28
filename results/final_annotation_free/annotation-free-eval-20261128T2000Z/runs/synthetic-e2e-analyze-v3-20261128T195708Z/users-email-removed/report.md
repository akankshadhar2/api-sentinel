# API change report: users-email-removed

- Base: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/users-email-removed/v1.json`
- Revision: `results/final_annotation_free/annotation-free-eval-20261128T2000Z/inputs/benchmark/v0.1/cases/users-email-removed/v2.json`
- oasdiff 1.39.0: 2 findings -> 1 contract changes
- Labels: POTENTIALLY_BREAKING 1
- LLM impact reasoning: attempted (impact_reasoning/v3, openai/gpt-4.1-2025-04-14): 1 accepted
- Label source: the LLM impact reasoner when its output passed validation, else rules-v1. The oasdiff severity column is the tool's own level, shown for reference only. None of these are gold labels.

| # | Change | Operations | Label | Source | Rules | LLM impact | oasdiff severity |
|---|---|---|---|---|---|---|---|
| 1 | removed the required property `email` from the response with the `200` status | GET /users/{user_id} | **POTENTIALLY_BREAKING** | llm_impact | BREAKING | accepted: POTENTIALLY_BREAKING | BREAKING |

## Client impact (LLM impact reasoner)

### users-email-removed#c-b8b41e70e9c4: POTENTIALLY_BREAKING (high)

- What changed: The required property `email` was removed from the schema for the response of the GET /users/{user_id} operation. In the base specification, `email` was a required field of the User schema in the 200 response, but it is no longer present in the revision.
- Fails (depends_on_client_behavior, inferred_client_impact): The client may encounter runtime errors such as missing property exceptions, null dereference, or validation failures if it assumes `email` is always present.
- Missing context: Whether servers provide `email` as an optional property or omit it entirely.
- Missing context: How clients have implemented model validation, error handling, and response parsing.


Metadata-only changes (not classified or exported): api-version-changed
