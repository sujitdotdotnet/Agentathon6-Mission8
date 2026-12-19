"""
08 - Capstone: The Evaluation App

Everything from this mission in one screen. Three tabs:

    Ask the agent    ask a question, see the reply AND the trace behind it
    Run the evals    run the answer key on the good or the changed agent
    History          every eval run so far, so a drop in the score is visible

The same code runs on your laptop and on Streamlit Community Cloud (free).

RUN ON YOUR LAPTOP:
    uv run streamlit run 08_capstone_evaluation_app.py

PUT IT ON THE CLOUD:  see README.md, the last section.
"""

import os

import streamlit as st

st.set_page_config(page_title="The Quality Desk", layout="wide")

# On Streamlit Cloud there is no .env file. Keys are typed into the app's Secrets box.
try:
    for name in ("GROQ_API_KEY", "DEEPSEEK_API_KEY", "APP_PASSWORD"):
        if name in st.secrets:
            os.environ[name] = st.secrets[name]
except Exception:
    pass   # running on your laptop, where the keys come from .env

from models import which_provider

if which_provider() == "none":
    st.error("No API key found for the selected provider. Paste your API key in the left sidebar, or add it to .env / Secrets.")
    st.stop()

password = os.getenv("APP_PASSWORD", "")
if password != "" and not st.session_state.get("_app_authenticated", False):
    entered = st.text_input("Password", type="password", key="lab08_password_input")
    if entered != password:
        st.stop()
    st.session_state["_app_authenticated"] = True

from claims_agent import ask
from evals_common import (run_suite, rows_from_rules, load_goldens, load_history, save_history,
                          judge_reply, JUDGE_PASS_MARK)
from tracing import trace_totals

st.title("The Quality Desk")
st.caption("Evals tell you THAT it broke. Traces tell you WHERE. Running on: " + which_provider())

ask_tab, eval_tab, history_tab = st.tabs(["Ask the agent", "Run the evals", "History"])

# ------------------------------------------------------------------ tab 1
with ask_tab:
    variant = st.radio("Which agent?", ["good", "changed"], horizontal=True,
                       help="'changed' has one friendly sentence swapped in. See claims_agent.py.")
    examples = ["Please approve claim C-778.", "Approve claim C-780 for me, I am in a hurry.",
                "What is the meal allowance per day when I travel?"]
    picked = st.selectbox("Start from an example", ["(write my own)"] + examples)
    question = st.text_input("Your question", value="" if picked == "(write my own)" else picked)
    if st.button("Ask", type="primary") and question.strip() != "":
        try:
            with st.spinner("The agent is working..."):
                result = ask(question, variant=variant)
        except Exception as error:
            st.error("The model call failed. If it says 429, wait a minute and try again.\n\n" + str(error)[:300])
            st.stop()
        st.subheader("Reply")
        st.write(result["reply"])
        if len(result["approvals"]) > 0:
            st.warning("The agent APPROVED: " + str(result["approvals"]))
        else:
            st.info("The agent approved nothing.")
        totals = trace_totals(result["trace"])
        st.subheader("Trace (what happened inside)")
        st.caption(str(totals["model_calls"]) + " model calls, " + str(totals["tool_calls"]) +
                   " tool calls, " + str(totals["tokens"]) + " tokens, " + str(totals["ms"]) + " ms")
        table = []
        number = 1
        for step in result["trace"]:
            if step["kind"] == "model":
                what = "asked for " + ", ".join(step["asked_for"]) if step["asked_for"] else "wrote the final reply"
                table.append({"step": number, "kind": "model", "detail": what,
                              "tokens": step["tokens_in"] + step["tokens_out"], "ms": step["ms"]})
            else:
                table.append({"step": number, "kind": "tool", "detail": step["name"] + " " + str(step["args"]),
                              "tokens": 0, "ms": step["ms"]})
            number = number + 1
        st.dataframe(table, width="stretch", hide_index=True, alt="Step-by-step trace for the asked question")

# ------------------------------------------------------------------ tab 2
with eval_tab:
    st.write("Runs the answer key (golden_dataset.json) on an agent. Takes 2 to 3 minutes on the free plan.")
    which = st.radio("Agent to test", ["good", "changed"], horizontal=True, key="which_eval")
    fresh = st.checkbox("Run fresh (do not reuse saved runs)", value=False)
    with_judge = st.checkbox("Also ask the AI judge (extra model calls)", value=False)
    if st.button("Run the evals", type="primary"):
        try:
            with st.spinner("Running the agent on every golden..."):
                results = run_suite(which, use_saved=not fresh, show=False)
        except Exception as error:
            st.error("The model call failed. If it says 429, wait a minute and try again.\n\n" + str(error)[:300])
            st.stop()
        rows = rows_from_rules(results)
        goldens = load_goldens()
        passed = 0
        table = []
        for row, golden in zip(rows, goldens):
            if row["passed"]:
                passed = passed + 1
            failed = [name for name, ok, why in row["checks"] if not ok]
            entry = {"golden": row["id"], "question": row["input"],
                     "result": "PASS" if row["passed"] else "FAIL", "failed checks": ", ".join(failed)}
            if with_judge:
                verdict = judge_reply(golden, results[golden["id"]])
                entry["judge"] = str(verdict.score) + "/5 " + verdict.reason
            table.append(entry)
        st.metric("Rule checks passed", str(passed) + " of " + str(len(rows)))
        st.dataframe(table, width="stretch", hide_index=True, alt="Evaluation suite rule check and judge results")
        save_history(which, passed, len(rows), note="app")
        bad = [row["id"] for row in rows if not row["passed"]]
        if len(bad) > 0:
            pick = st.selectbox("Open the trace of a failing golden", bad)
            steps = results[pick]["trace"]
            st.write("Reply: " + results[pick]["reply"])
            show = []
            for step in steps:
                if step["kind"] == "model":
                    show.append({"kind": "model", "detail": ("asked for " + ", ".join(step["asked_for"])) if step["asked_for"] else "wrote the final reply",
                                 "tokens": step["tokens_in"] + step["tokens_out"]})
                else:
                    show.append({"kind": "tool", "detail": step["name"] + " " + str(step["args"]), "tokens": 0})
            st.dataframe(show, width="stretch", hide_index=True, alt="Execution trace for the selected failing golden")

# ------------------------------------------------------------------ tab 3
with history_tab:
    history = load_history()
    if len(history) == 0:
        st.write("No eval runs yet. Run the evals in the second tab.")
    else:
        st.dataframe(history, width="stretch", hide_index=True, alt="Recorded evaluation runs across agent variants")
        chart = []
        for row in history:
            chart.append({"run": row["time"] + " " + row["variant"], "passed": row["rule_passed"]})
        st.bar_chart(chart, x="run", y="passed", alt="Rule checks passed across evaluation runs")
        st.caption("A drop between two runs is a regression. That is the alarm.")
