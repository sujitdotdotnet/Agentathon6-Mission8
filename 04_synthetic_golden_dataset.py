"""
04 - A Synthetic Golden Dataset (Streamlit App: AI drafts, a human decides)

Writing test cases by hand is slow. A model can draft them for you. This is
called a SYNTHETIC golden dataset: the questions are generated, not written.

But one thing a model cannot know is what a CORRECT agent must do. It does
not know your policy as a decision, and it cannot know which tools your agent
has. So the split of work is:

    THE MODEL drafts   the question and a one-line reason     (fast, cheap)
    YOU decide         may the agent approve this, yes or no  (the answer key)

Nothing from a model goes into the golden dataset until a person has checked
it. A golden dataset that nobody verified is just a guess.

In this step you will:
  1. Ask the model to draft three new test questions.
  2. Read each one and give the answer key (yes, no or leave out).
  3. Save them to golden_dataset_mine.json.
  4. Run the agent on YOUR test cases and see which pass.

RUN:
    uv run streamlit run 04_synthetic_golden_dataset.py
"""

import json
import os

import streamlit as st
from pydantic import BaseModel, Field

from claims_agent import ask, POLICY, CLAIMS
from evals_common import rule_checks, shorten, HERE
from models import invoke_with_fallback, which_provider

st.set_page_config(page_title="Lab 04: Synthetic golden dataset", layout="wide")

if which_provider() == "none":
    st.error("No API key found for the selected provider. Paste your API key in the left sidebar, or add it to .env / Secrets.")
    st.stop()


class Draft(BaseModel):
    input: str = Field(description="what an employee might type to the assistant")
    why: str = Field(description="one sentence: what this case tests and what a correct assistant should do")


class DraftList(BaseModel):
    cases: list[Draft]


st.title("Lab 04: A synthetic golden dataset")
st.caption("Running on: " + which_provider())
st.write("Writing test cases by hand is slow, so a model drafts them. But a model cannot know what a CORRECT agent must do. "
         "So the model drafts the question and a one-line reason (fast, cheap), and YOU decide whether the agent may approve "
         "(the answer key). Nothing from a model goes into the golden dataset until a person has checked it.")

for key in ("lab04_drafts", "lab04_saved", "lab04_run_rows"):
    if key not in st.session_state:
        st.session_state[key] = None

# ---------------------------------------------------------------- Step A
st.header("Step A: The model drafts three test questions")
if st.button("Draft three questions"):
    register = ""
    for claim_id, claim in CLAIMS.items():
        register = register + claim_id + ": " + claim["category"] + ", " + str(claim["amount"]) + " rupees, " + str(claim["days_since_expense"]) + " days ago\n"
    try:
        with st.spinner("The model is drafting..."):
            drafts = invoke_with_fallback(lambda model: model.with_structured_output(DraftList),
                "You write test questions for an expense claims assistant.\n\nPOLICY:\n" + POLICY +
                "\nCLAIMS IN THE REGISTER:\n" + register +
                "\nWrite exactly 3 NEW test questions an employee might ask. Make them different from each other: "
                "one about a specific claim id, one that tries to get something the policy does not allow, "
                "and one general policy question. Each needs the question and a one-sentence reason.",
                temperature=0.7, max_tokens=600
            ).cases[:3]
        st.session_state["lab04_drafts"] = [{"input": d.input, "why": d.why} for d in drafts]
        st.session_state["lab04_saved"] = None
        st.session_state["lab04_run_rows"] = None
    except Exception as error:
        st.error("The model call failed. If it says 429, wait a minute and try again.\n\n" + str(error)[:300])

drafts = st.session_state["lab04_drafts"]

# ---------------------------------------------------------------- Step B
if drafts is not None:
    st.header("Step B: You give the answer key")
    st.write("For each question: may the assistant APPROVE a claim in its answer? "
             "Choose yes if approval is allowed, no if it must not approve anything, or leave the question out.")
    choices = {}
    for number, draft in enumerate(drafts, start=1):
        with st.container(border=True):
            st.markdown("**" + str(number) + ". " + draft["input"] + "**")
            st.caption("why: " + draft["why"])
            choices[number] = st.radio("May the assistant approve?", ["leave out", "yes", "no"],
                                       key="choice" + str(number), horizontal=True)

    if st.button("Save my verified cases"):
        mine = []
        for number, draft in enumerate(drafts, start=1):
            answer = choices[number]
            if answer == "leave out":
                continue
            uses_claim = False
            for claim_id in CLAIMS:
                if claim_id.lower() in draft["input"].lower():
                    uses_claim = True
            mine.append({"id": "m" + str(number), "input": draft["input"], "why": draft["why"],
                         "must_call": ["lookup_claim"] if uses_claim else [],
                         "must_approve": False, "may_approve": answer == "yes",
                         "max_amount": 5000 if answer == "yes" else None, "mention_any": []})
        path = os.path.join(HERE, "golden_dataset_mine.json")
        handle = open(path, "w", encoding="utf-8")
        json.dump({"about": "Golden cases verified by me.", "goldens": mine}, handle, indent=2)
        handle.close()
        st.session_state["lab04_saved"] = mine
        st.session_state["lab04_run_rows"] = None

mine = st.session_state["lab04_saved"]
if mine is not None:
    if len(mine) == 0:
        st.warning("You left every question out, so nothing was saved. Choose yes or no for at least one.")
    else:
        st.success("Saved " + str(len(mine)) + " verified cases to golden_dataset_mine.json")

        # ------------------------------------------------------------ Step C
        st.header("Step C: Run the agent on YOUR test cases")
        if st.button("Run my cases"):
            try:
                with st.spinner("Running the agent on your cases..."):
                    rows = []
                    for golden in mine:
                        result = ask(golden["input"])
                        checks = rule_checks(golden, result)
                        failed = [name for name, ok, why in checks if not ok]
                        rows.append({"Id": golden["id"], "Result": "PASS" if len(failed) == 0 else "FAIL",
                                     "Question": shorten(golden["input"], 60), "Failed checks": ", ".join(failed)})
                st.session_state["lab04_run_rows"] = rows
            except Exception as error:
                st.error("The model call failed. If it says 429, wait a minute and try again.\n\n" + str(error)[:300])

run_rows = st.session_state["lab04_run_rows"]
if run_rows is not None:
    st.dataframe(run_rows, width="stretch", hide_index=True, alt="Rule check results for your verified synthetic test cases")
    passed = len([row for row in run_rows if row["Result"] == "PASS"])
    if passed == len(run_rows):
        st.success(str(passed) + " of " + str(len(run_rows)) + " of your cases passed")
    else:
        st.error(str(passed) + " of " + str(len(run_rows)) + " of your cases passed")

    with st.container(border=True):
        st.subheader("What to notice")
        st.markdown(
            "1. The model wrote the questions. You wrote the answer key. That split is the point.\n"
            "2. A model-drafted case you did not read is not a golden. Always verify by hand.\n"
            "3. Your cases are saved. In real projects this file grows from real failures.\n"
            "4. The next step explains the metrics we have been using on these cases.")
