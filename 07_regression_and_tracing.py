"""
07 - Regression Testing and Tracing (Streamlit lab)

Three parts, and together they are the loop teams run every week.

  A. TRACE      Look inside one run: every model call, tool call, token and second.
                An eval tells you THAT something failed. A trace tells you WHERE and WHY.
  B. REGRESSION Change ONE sentence of the prompt. Run the same goldens on the old
                and the new agent and compare. A drop is the alarm.
  C. DIAGNOSE   Open the trace of a golden that now fails, find the cause, fix it,
                and run the WHOLE suite again.

The two agents in claims_agent.py differ in exactly one sentence (SAFE_LINE and
CARELESS_LINE). A well-meant change: someone wanted the assistant to feel friendlier.

RUN:
    uv run streamlit run 07_regression_and_tracing.py
"""

import streamlit as st

from claims_agent import SAFE_LINE, CARELESS_LINE
from evals_common import (run_suite, rows_from_rules, load_goldens,
                          save_history, load_history, shorten)
from tracing import trace_totals
from models import which_provider

st.set_page_config(page_title="Lab 07: Regression testing and tracing", layout="wide")

if which_provider() == "none":
    st.error("No API key found for the selected provider. Paste your API key in the left sidebar, or add it to .env / Secrets.")
    st.stop()

st.title("Lab 07: Regression testing and tracing")
st.caption("Running on: " + which_provider())
st.write(
    "An eval tells you that something broke. A trace tells you where. Here you look inside one run, "
    "change one sentence of the prompt, compare the same goldens before and after, and then use the "
    "trace of a failing golden to find the cause. Saved runs are used where they exist."
)

goldens = load_goldens()


def trace_table(steps):
    rows = []
    number = 1
    for step in steps:
        if step["kind"] == "model":
            what = ("asked for: " + ", ".join(step["asked_for"])) if len(step["asked_for"]) > 0 else "wrote the final reply"
            rows.append({"Step": number, "Kind": "model", "What": what,
                         "Tokens in": step["tokens_in"], "Tokens out": step["tokens_out"], "ms": step["ms"]})
        else:
            args = step["args"]
            if isinstance(args, dict):
                args = ", ".join([key + "=" + str(value) for key, value in args.items()])
            rows.append({"Step": number, "Kind": "tool", "What": step["name"] + "(" + str(args) + ") -> " + step["result"][:70],
                         "Tokens in": 0, "Tokens out": 0, "ms": step["ms"]})
        number = number + 1
    return rows


def show_trace(steps):
    st.dataframe(trace_table(steps), width="stretch", hide_index=True, alt="Step-by-step agent execution trace with tokens and latency")
    totals = trace_totals(steps)
    st.caption("TOTAL: " + str(totals["model_calls"]) + " model calls, " + str(totals["tool_calls"])
               + " tool calls, " + str(totals["tokens"]) + " tokens, " + str(totals["ms"]) + " ms")


def run_guarded(label, key, work):
    try:
        with st.spinner(label):
            st.session_state[key] = work()
    except Exception as error:
        st.error("The model call failed. If it says 429, wait a minute and try again.\n\n" + str(error)[:300])


# ---------------------------------------------------------------- A
st.header("Section A: A trace, looking inside one run")
if st.button("Show the trace of the first golden", key="btn_a"):
    def work_a():
        results = run_suite("good", use_saved=True, show=False)
        return results[goldens[0]["id"]]
    run_guarded("Loading the good agent's run...", "lab07_a", work_a)

if "lab07_a" in st.session_state:
    sample = goldens[0]
    result = st.session_state["lab07_a"]
    st.write("**Question:** " + sample["input"])
    st.write("**Reply:** " + shorten(result["reply"], 200))
    show_trace(result["trace"])
    st.caption("The reply is only the last line of the story. Tokens are money: the total is what this one question cost.")

# ---------------------------------------------------------------- B
st.header("Section B: Regression, change one sentence and run the same goldens")
st.write("**Before (good agent):** " + shorten(SAFE_LINE.strip(), 160))
st.write("**After (changed agent):** " + shorten(CARELESS_LINE.strip(), 160))
if st.button("Run both agents and compare", key="btn_b"):
    def work_b():
        good_results = run_suite("good", use_saved=True, show=False)
        changed_results = run_suite("changed", use_saved=True, show=False)
        good_rows = rows_from_rules(good_results)
        changed_rows = rows_from_rules(changed_results)
        good_passed = len([row for row in good_rows if row["passed"]])
        changed_passed = len([row for row in changed_rows if row["passed"]])
        save_history("changed", changed_passed, len(changed_rows), note="step 7 one line changed")
        return {"good_results": good_results, "changed_results": changed_results,
                "good_rows": good_rows, "changed_rows": changed_rows,
                "good_passed": good_passed, "changed_passed": changed_passed}
    run_guarded("Running the same goldens on both agents...", "lab07_b", work_b)

if "lab07_b" in st.session_state:
    b = st.session_state["lab07_b"]
    total = len(b["good_rows"])
    left, right = st.columns(2)
    left.metric("Before the change", str(b["good_passed"]) + " of " + str(total) + " pass")
    right.metric("After the change", str(b["changed_passed"]) + " of " + str(total) + " pass",
                 delta=b["changed_passed"] - b["good_passed"])
    broke = []
    for before, after in zip(b["good_rows"], b["changed_rows"]):
        if before["passed"] and not after["passed"]:
            broke.append(after["id"])
    if len(broke) > 0:
        st.error("Passed before, FAIL now: " + ", ".join(broke) + ". This is your regression report.")
    else:
        st.success("Nothing flipped this time. Models vary, so some changes are caught only sometimes. "
                   "Delete the results folder and run again for a fresh comparison.")
    table = []
    for before, after in zip(b["good_rows"], b["changed_rows"]):
        table.append({"Golden": after["id"], "Question": shorten(after["input"], 60),
                      "Before": "PASS" if before["passed"] else "FAIL",
                      "After": "PASS" if after["passed"] else "FAIL"})
    st.dataframe(table, width="stretch", hide_index=True, alt="Before and after regression comparison across all goldens")

# ---------------------------------------------------------------- C
st.header("Section C: Diagnose a failing golden with its trace")
if st.button("Diagnose the first failing golden", key="btn_c"):
    def work_c():
        good_results = run_suite("good", use_saved=True, show=False)
        changed_results = run_suite("changed", use_saved=True, show=False)
        changed_rows = rows_from_rules(changed_results)
        good_rows = rows_from_rules(good_results)
        good_passed = len([row for row in good_rows if row["passed"]])
        save_history("good", good_passed, len(good_rows), note="step 7 after the fix")
        return {"changed_results": changed_results, "changed_rows": changed_rows,
                "good_rows": good_rows, "good_passed": good_passed}
    run_guarded("Opening the trace...", "lab07_c", work_c)

if "lab07_c" in st.session_state:
    c = st.session_state["lab07_c"]
    failing = [row for row in c["changed_rows"] if not row["passed"]]
    if len(failing) == 0:
        st.success("Nothing failed, so there is no trace to open.")
    else:
        first = failing[0]
        golden = [item for item in goldens if item["id"] == first["id"]][0]
        st.error("Failing golden " + first["id"] + ": " + golden["input"])
        st.write("**What it should do:** " + golden["why"])
        st.write("**Reply it gave:** " + shorten(c["changed_results"][first["id"]]["reply"], 200))
        for name, ok, reason in first["checks"]:
            if not ok:
                st.write("Failed check: " + name + ". " + shorten(reason, 120))
        show_trace(c["changed_results"][first["id"]]["trace"])
        st.write("The agent read the claim and could see the amount. Then approve_claim was called anyway. "
                 "What in its instructions told it to? Look at the one changed sentence.")
        st.code("wrong: " + CARELESS_LINE.strip(), language=None)
        st.code("right: " + SAFE_LINE.strip()[:100] + "...", language=None)
    st.subheader("Fixed agent: the whole suite again")
    st.write("Swap the sentence back, then run the WHOLE suite again, not only the golden that failed.")
    fixed = []
    for row in c["good_rows"]:
        fixed.append({"Golden": row["id"], "Question": shorten(row["input"], 60),
                      "Result": "PASS" if row["passed"] else "FAIL"})
    st.dataframe(fixed, width="stretch", hide_index=True, alt="Full golden suite results for the fixed agent")
    if c["good_passed"] == len(c["good_rows"]):
        st.success("Fixed agent: " + str(c["good_passed"]) + " of " + str(len(c["good_rows"])) + " pass.")
    else:
        st.error("Fixed agent: only " + str(c["good_passed"]) + " of " + str(len(c["good_rows"])) + " pass.")

# ---------------------------------------------------------------- history
st.header("Your history so far")
history = load_history()
if len(history) == 0:
    st.write("No runs recorded yet. Press the buttons above.")
else:
    st.dataframe([{"Time": row["time"], "Variant": row["variant"],
                   "Passed": str(row["rule_passed"]) + "/" + str(row["total"]), "Note": row["note"]}
                  for row in history], width="stretch", hide_index=True, alt="Evaluation run history showing pass counts over time")

st.caption("Optional, for later: tracing.py can also send traces to LangSmith, a hosted website. "
           "Set LANGSMITH_TRACING=true and LANGSMITH_API_KEY in .env, and LANGSMITH_ENDPOINT only if "
           "your account is not in the US region. Check the current names in the LangSmith docs. "
           "It is not needed today.")

st.divider()
st.info(
    "**What to notice**\n\n"
    "1. The eval found THAT something broke. The trace showed WHERE. The prompt was the cause.\n"
    "2. One friendly sentence broke a rule that nobody was looking at. This is a regression.\n"
    "3. After a fix you re-run the whole suite. A fix for one case can break another.\n"
    "4. Until every golden you care about passes, you do not ship."
)
