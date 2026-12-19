"""Metadata catalog for the Mission 8 Streamlit labs (01 through 08)."""

LABS: list[dict[str, str]] = [
    {
        "file": "01_agent_under_test_app.py",
        "title": "01. Agent under test",
        "icon": ":material/support_agent:",
        "url_path": "01-agent",
        "help": (
            "Chat with the expense claims assistant, try sample prompts, "
            "and inspect the policy and register."
        ),
    },
    {
        "file": "02_manual_testing_problem.py",
        "title": "02. Manual testing",
        "icon": ":material/bug_report:",
        "url_path": "02-manual-testing",
        "help": (
            "See why manual vibe checks and exact-match tests break down "
            "when an agent varies its wording."
        ),
    },
    {
        "file": "03_golden_dataset_and_rule_checks.py",
        "title": "03. Golden dataset & rules",
        "icon": ":material/checklist:",
        "url_path": "03-golden-dataset",
        "help": (
            "Run deterministic Python rule checks against the golden dataset "
            "to verify tools, approvals, and privacy."
        ),
    },
    {
        "file": "04_synthetic_golden_dataset.py",
        "title": "04. Synthetic dataset",
        "icon": ":material/auto_awesome:",
        "url_path": "04-synthetic-dataset",
        "help": (
            "Have a model draft new test cases, verify the answer key "
            "yourself, save them, and run your own evals."
        ),
    },
    {
        "file": "05_llm_as_judge.py",
        "title": "05. LLM as a judge",
        "icon": ":material/gavel:",
        "url_path": "05-llm-judge",
        "help": (
            "Score saved replies with a rubric-based AI judge and test "
            "whether the judge agrees with known labels."
        ),
    },
    {
        "file": "06_ready_made_metrics_deepeval.py",
        "title": "06. DeepEval metrics",
        "icon": ":material/analytics:",
        "url_path": "06-deepeval",
        "help": (
            "Evaluate saved runs with DeepEval GEval and Answer Relevancy "
            "using your own judge model."
        ),
    },
    {
        "file": "07_regression_and_tracing.py",
        "title": "07. Regression & tracing",
        "icon": ":material/timeline:",
        "url_path": "07-regression-tracing",
        "help": (
            "Inspect step-by-step traces, compare good vs changed prompts "
            "for regressions, and diagnose failures."
        ),
    },
    {
        "file": "08_capstone_evaluation_app.py",
        "title": "08. Capstone evaluation",
        "icon": ":material/dashboard:",
        "url_path": "08-capstone",
        "help": (
            "All-in-one Quality Desk to ask the agent with traces, run the "
            "eval suite, and review run history."
        ),
    },
]
