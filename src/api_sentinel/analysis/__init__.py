"""API change analysis (Akanksha's workstream): analysis records, a structured rule baseline, an LLM-only
compatibility classifier and an LLM impact reasoner, run through the existing experiment runner.

    records.py      analysis records: semantic change + resolved evidence + citable evidence items
    rules.py        interpretable rule-based classifier (rules-v1); never uses oasdiff severity
    llm_outputs.py  strict output schemas + validation (structure, evidence grounding, consistency)
    predictors.py   runner predictors: structured_rules, llm_compatibility, llm_impact
    inputs.py       builds data/analysis/pilot_v0.1/{dev,eval_unlabeled}.jsonl
    evaluation.py   turns completed human annotations into labeled eval splits (not used until gold exists)

See docs/CHANGE_ANALYSIS.md.
"""
