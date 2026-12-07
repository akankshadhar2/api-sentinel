# agent-gpt41-end-to-end

WS1 hand-off -> WS2 generation (+impact) -> execution, memory/feedback on/off, gpt-4.1.

Mode: `handoff`; model `openai/gpt-4.1-2025-04-14`; 27 tasks; unit of evaluation: pair.

| metric | baseline | memory_feedback |
|---|---|---|
| detection recall | 0.750 | 0.875 |
| detection precision | 0.923 | 1.000 |
| detection F1 | 0.828 | 0.933 |
| false-positive rate | 0.143 | 0.000 |
| first-answer validity | 0.880 | 0.895 |
| validity after repair | 0.972 | 0.969 |
| inconclusive (wrong about V1) | 0.125 | 0.000 |
| conclusive tests / generated | 0.851 | 0.969 |
| coverage (>=1 conclusive test) | 0.957 | 0.957 |
| compatibility-test coverage | 0.870 | 0.957 |
| tests_recovered_by_feedback | 0 | 3 |
| memory_hit_rate | 0.000 | 0.778 |
| mean_top_similarity | - | 0.511 |
| same_type_top_hit_rate | - | 0.048 |
| llm_calls | 35 | 48 |
| input_tokens | 111321 | 176806 |
| output_tokens | 30420 | 39272 |

Paired exact McNemar tests against `baseline` (units: spec pairs):

| condition | outcome | better | worse | p |
|---|---|---|---|---|
| memory_feedback | detection correct | 3 | 0 | 0.250 |
| memory_feedback | covered | 0 | 0 | 1.000 |
