# agent-gpt41-benchmark

Memory (leave-one-pair-out) and V1 execution feedback, on/off, gpt-4.1, controlled benchmark.

Mode: `benchmark`; model `openai/gpt-4.1-2025-04-14`; 23 tasks; unit of evaluation: change.

| metric | baseline | feedback | memory | memory_feedback |
|---|---|---|---|---|
| detection recall | 0.750 | 0.750 | 0.812 | 0.875 |
| detection precision | 1.000 | 1.000 | 0.929 | 0.933 |
| detection F1 | 0.857 | 0.857 | 0.867 | 0.903 |
| false-positive rate | 0.000 | 0.000 | 0.143 | 0.143 |
| first-answer validity | 0.900 | 0.900 | 0.892 | 0.934 |
| validity after repair | 0.988 | 0.988 | 0.989 | 0.977 |
| inconclusive (wrong about V1) | 0.118 | 0.036 | 0.102 | 0.012 |
| conclusive tests / generated | 0.872 | 0.953 | 0.888 | 0.966 |
| coverage (>=1 conclusive test) | 1.000 | 1.000 | 1.000 | 1.000 |
| compatibility-test coverage | 0.913 | 0.957 | 0.957 | 1.000 |
| tests_recovered_by_feedback | 0 | 6 | 0 | 5 |
| memory_hit_rate | 0.000 | 0.000 | 0.739 | 0.739 |
| mean_top_similarity | - | - | 0.524 | 0.524 |
| same_type_top_hit_rate | - | - | 0.000 | 0.000 |
| llm_calls | 30 | 39 | 30 | 37 |
| input_tokens | 76928 | 102092 | 91290 | 112664 |
| output_tokens | 25642 | 32354 | 27296 | 32296 |

Paired exact McNemar tests against `baseline` (units: changes):

| condition | outcome | better | worse | p |
|---|---|---|---|---|
| feedback | detection correct | 0 | 0 | 1.000 |
| feedback | covered | 0 | 0 | 1.000 |
| memory | detection correct | 1 | 1 | 1.000 |
| memory | covered | 0 | 0 | 1.000 |
| memory_feedback | detection correct | 2 | 1 | 1.000 |
| memory_feedback | covered | 0 | 0 | 1.000 |
