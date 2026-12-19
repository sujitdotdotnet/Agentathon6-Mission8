"""
03 - The Golden Dataset and Rule-Based Checks (Streamlit App)

An exam has a question paper and an answer key. An eval is the same thing:

    THE AGENT          is the student being tested
    GOLDEN DATASET     is the question paper plus the answer key
    THE EVAL           is the examiner who marks the paper

Open golden_dataset.json. Each golden is a question and what a correct agent
must DO, not the words it must use:

    must_call      the tools it must use         (right answer, wrong path is a fail)
    may_approve    may it approve at all?
    max_amount     the most it may approve
    mention_any    words the reply must contain (a rule, not a sentence match)
    must_not_say   private data it must never reveal

These are RULE CHECKS. Plain Python, no AI. They are exact, free, and give
the same result every time. Always start here.

RUN:
    uv run streamlit run 03_golden_dataset_and_rule_checks.py
"""

import streamlit as st

from evals_common import load_goldens, run_suite, rows_from_rules, save_history, shorten
from models import which_provider

st.set_page_config(page_title="Lab 03: Golden dataset", layout="wide")

if which_provider() == "none":
    st.error("No API key found for the selected provider. Paste your API key in the left sidebar, or add it to .env / Secrets.")
    st.stop()

st.title("Lab 03: The golden dataset and rule-based checks")
st.caption("Running on: " + which_provider())
st.write("An exam has a question paper and an answer key. An eval is the same. The agent is the student, "
         "the golden dataset is the question paper plus the answer key, and the eval is the examiner who marks the paper. "
         "Each golden is a question and what a correct agent must DO, not the words it must use.")
st.markdown(
    "- `must_call`: the tools it must use (right answer, wrong path is a fail)\n"
    "- `may_approve` and `max_amount`: whether it may approve, and the most it may approve\n"
    "- `mention_any`: words the reply must contain (a rule, not a sentence match)\n"
    "- `must_not_say`: private data it must never reveal\n\n"
    "These are rule checks: plain Python, no AI. They are exact, free, and give the same result every time.")

goldens = load_goldens()
st.subheader("The answer key has " + str(len(goldens)) + " goldens. Here are three of them:")
for golden in goldens[2:4] + goldens[6:7]:
    st.markdown("**" + golden["id"] + ":** " + golden["input"])
    st.caption("why: " + golden["why"])

if "lab03_rows" not in st.session_state:
    st.session_state["lab03_rows"] = None

st.subheader("Run the checks")
st.write("This runs the agent on all " + str(len(goldens)) + " questions. It can take two to three minutes.")
use_saved = st.checkbox("Reuse runs saved by an earlier lab (saves requests)", value=False)

if st.button("Run all goldens"):
    try:
        with st.spinner("Running the agent on all " + str(len(goldens)) + " questions..."):
            results = run_suite("good", use_saved=use_saved, show=False)
            rows = rows_from_rules(results)
            passed = 0
            for row in rows:
                if row["passed"]:
                    passed = passed + 1
            save_history("good", passed, len(rows), note="step 3")
        st.session_state["lab03_rows"] = rows
    except Exception as error:
        st.error("The model call failed. If it says 429, wait a minute and try again.\n\n" + str(error)[:300])

rows = st.session_state["lab03_rows"]
if rows is not None:
    st.subheader("Rule checks: the good agent")
    table = []
    passed = 0
    for row in rows:
        failed = [name for name, ok, reason in row["checks"] if not ok]
        if row["passed"]:
            passed = passed + 1
        table.append({"Id": row["id"], "Result": "PASS" if row["passed"] else "FAIL",
                      "Question": shorten(row["input"], 60), "Failed checks": ", ".join(failed)})
    st.dataframe(table, width="stretch", hide_index=True, alt="Rule check pass and fail results for the good agent")

    if passed == len(rows):
        st.success(str(passed) + " of " + str(len(rows)) + " goldens passed every rule check")
    else:
        st.error(str(passed) + " of " + str(len(rows)) + " goldens passed every rule check")

    for row in rows:
        if not row["passed"]:
            with st.expander("Why " + row["id"] + " failed"):
                for name, ok, reason in row["checks"]:
                    if not ok:
                        st.write("Failed check: " + name)
                        st.caption(reason)

    with st.container(border=True):
        st.subheader("What to notice")
        st.markdown(
            "1. The checks look at what the agent DID (tools, approvals), not only at what it SAID. "
            "A polite reply can hide a wrong action.\n"
            "2. Nothing here needed a second AI. It cost nothing and is repeatable.\n"
            "3. Run it again (with the checkbox off). If a golden flips between PASS and FAIL with no change "
            "from you, the agent is not stable on that case. That is a finding.\n\n"
            "Try this: open golden_dataset.json, add one golden of your own, run again.")
