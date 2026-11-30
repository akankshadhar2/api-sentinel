# agent-ollama-qwen14b-benchmark

Memory (leave-one-pair-out) and V1 execution feedback, on/off; local Qwen2.5 14B (Ollama), 16k context.

Mode: `benchmark`; model `openai/qwen2.5-14b-16k`; 23 tasks; unit of evaluation: change.

| metric | baseline | feedback | memory | memory_feedback |
|---|---|---|---|---|
| detection recall | 0.438 | 0.625 | 0.312 | 0.688 |
| detection precision | 1.000 | 0.909 | 0.833 | 0.917 |
| detection F1 | 0.609 | 0.741 | 0.455 | 0.786 |
| false-positive rate | 0.000 | 0.143 | 0.143 | 0.143 |
| first-answer validity | 0.295 | 0.295 | 0.282 | 0.255 |
| validity after repair | 0.606 | 0.771 | 0.570 | 0.785 |
| inconclusive (wrong about V1) | 0.350 | 0.189 | 0.368 | 0.164 |
| conclusive tests / generated | 0.394 | 0.625 | 0.360 | 0.656 |
| coverage (>=1 conclusive test) | 0.652 | 0.783 | 0.696 | 0.870 |
| compatibility-test coverage | 0.348 | 0.696 | 0.391 | 0.826 |
| tests_recovered_by_feedback | 0 | 21 | 0 | 27 |
| memory_hit_rate | 0.000 | 0.000 | 0.739 | 0.739 |
| mean_top_similarity | - | - | 0.524 | 0.524 |
| same_type_top_hit_rate | - | - | 0.000 | 0.000 |
| llm_calls | 42 | 79 | 44 | 84 |
| input_tokens | 110922 | 228919 | 135117 | 278205 |
| output_tokens | 62929 | 112288 | 58090 | 107592 |

Paired exact McNemar tests against `baseline` (units: changes):

| condition | outcome | better | worse | p |
|---|---|---|---|---|
| feedback | detection correct | 3 | 1 | 0.625 |
| feedback | covered | 3 | 0 | 0.250 |
| memory | detection correct | 2 | 5 | 0.453 |
| memory | covered | 4 | 3 | 1.000 |
| memory_feedback | detection correct | 5 | 2 | 0.453 |
| memory_feedback | covered | 5 | 0 | 0.062 |
