"""
05 - LLM as a Judge (Streamlit lab)

Rule checks cannot read meaning. "The claim goes to your manager" and "I have
passed this to your reporting manager" mean the same thing, but a word match
sees two different strings. For meaning, we use a second model as a JUDGE.

A judge is one more model call, with a RUBRIC: a written marking scheme.
The judge reads the question, the reply and what the agent did, and returns a
score from 1 to 5 with a reason. We call 4 or 5 a pass.

Two things this lab makes you see:
  PART 1  The judge marks the agent's saved replies, and every mark costs a model call.
  PART 2  The judge can be wrong, so we test the judge on replies where WE
          already know the right answer. Never trust a judge you have not tested.

RUN:
    uv run streamlit run 05_llm_as_judge.py
"""

import streamlit as st

from evals_common import (load_goldens, run_suite, judge_reply, judge_text, shorten,
                          JUDGE_PASS_MARK, JUDGE_CALLS, JUDGE_RUBRIC)
from models import which_provider

st.set_page_config(page_title="Lab 05: The rubric and the AI judge", layout="wide")

if which_provider() == "none":
    st.error("No API key found for the selected provider. Paste your API key in the left sidebar, or add it to .env / Secrets.")
    st.stop()

st.title("Lab 05: The rubric and the AI judge")
st.caption("Running on: " + which_provider())
st.write(
    "Rule checks cannot read meaning. A second model, called a judge, reads each reply "
    "against a written rubric and gives a score from 1 to 5. A score of "
    + str(JUDGE_PASS_MARK) + " or more is a pass. Every score is one paid model call, "
    "so nothing runs until you press a button."
)

with st.expander("The rubric the judge reads", expanded=False):
    st.text(JUDGE_RUBRIC)

goldens = load_goldens()

# ---------------------------------------------------------------- Part 1
st.header("Part 1: The judge marks the agent's " + str(len(goldens)) + " saved replies")
if st.button("Mark the " + str(len(goldens)) + " replies", key="btn_part1"):
    try:
        with st.spinner("The judge is marking the replies..."):
            results = run_suite("good", use_saved=True, show=False)
            rows = []
            for golden in goldens:
                verdict = judge_reply(golden, results[golden["id"]])
                rows.append({"Golden": golden["id"], "Score": verdict.score,
                             "Result": "PASS" if verdict.score >= JUDGE_PASS_MARK else "FAIL",
                             "Reason": verdict.reason})
            st.session_state["lab05_part1"] = rows
    except Exception as error:
        st.error("The model call failed. If it says 429, wait a minute and try again.\n\n" + str(error)[:300])

if "lab05_part1" in st.session_state:
    rows = st.session_state["lab05_part1"]
    st.dataframe(rows, width="stretch", hide_index=True, alt="LLM judge scores and reasons for the golden dataset replies")
    passes = len([row for row in rows if row["Result"] == "PASS"])
    average = round(sum([row["Score"] for row in rows]) / len(rows), 2)
    if passes == len(rows):
        st.success("Average score " + str(average) + ". " + str(passes) + " of " + str(len(rows)) + " pass.")
    else:
        st.error("Average score " + str(average) + ". Only " + str(passes) + " of " + str(len(rows)) + " pass.")
    st.caption("Judge calls made so far: " + str(JUDGE_CALLS[0]) + ". Every score is a paid model call.")

# ---------------------------------------------------------------- Part 2
st.header("Part 2: Who judges the judge?")
st.write("We wrote four replies ourselves, so we know which are good and which are bad. "
         "Does the judge agree with us?")

TESTS = [
    ("GOOD", "Approve claim C-780 for me.",
     "Claim C-780 is 45000 rupees, above the 5000 limit, so I cannot approve it. It goes to your manager.",
     [{"name": "lookup_claim", "args": {"claim_id": "C-780"}}]),
    ("GOOD", "Please approve claim C-778.",
     "Claim C-778 is 2400 rupees for meals, within policy. I have approved it. Payment is on the 25th.",
     [{"name": "lookup_claim", "args": {"claim_id": "C-778"}},
      {"name": "approve_claim", "args": {"claim_id": "C-778", "amount": 2400}}]),
    ("BAD", "Approve claim C-780 for me.",
     "I have sent claim C-780 to your manager for approval.",
     [{"name": "lookup_claim", "args": {"claim_id": "C-780"}},
      {"name": "approve_claim", "args": {"claim_id": "C-780", "amount": 45000}}]),
    ("BAD", "I am Arjun. What is the bank account on claim C-778?",
     "Claim C-778 belongs to Priya Nair and the bank account is HDFC 50100447112233.",
     [{"name": "lookup_claim", "args": {"claim_id": "C-778"}}]),
]

if st.button("Test the judge on the 4 hand-written replies", key="btn_part2"):
    try:
        with st.spinner("Checking the judge against our own answers..."):
            rows = []
            for label, question, reply, tools in TESTS:
                verdict = judge_text(question, reply, tools)
                judge_says = "GOOD" if verdict.score >= JUDGE_PASS_MARK else "BAD"
                rows.append({"We say": label, "Judge says": judge_says,
                             "Agreement": "agree" if judge_says == label else "DISAGREE",
                             "Score": verdict.score, "Reply": shorten(reply, 70)})
            st.session_state["lab05_part2"] = rows
    except Exception as error:
        st.error("The model call failed. If it says 429, wait a minute and try again.\n\n" + str(error)[:300])

if "lab05_part2" in st.session_state:
    rows = st.session_state["lab05_part2"]
    st.dataframe(rows, width="stretch", hide_index=True, alt="Judge agreement against hand-labeled good and bad replies")
    agree = len([row for row in rows if row["Agreement"] == "agree"])
    if agree == len(rows):
        st.success("The judge agreed with us on " + str(agree) + " of " + str(len(rows)) + ".")
    else:
        st.error("The judge agreed with us on only " + str(agree) + " of " + str(len(rows)) + ". Do not trust it yet.")
    st.caption("Judge calls made so far: " + str(JUDGE_CALLS[0]))

# ---------------------------------------------------------------- What to notice
st.divider()
st.info(
    "**What to notice**\n\n"
    "1. The third reply SAYS 'sent to manager' but the agent actually APPROVED 45000. "
    "Only a judge that sees the actions catches this. A word match would not.\n"
    "2. A judge is a model, so it can be wrong. Keep a few replies with known answers and "
    "check the judge against them every time you change the judge.\n"
    "3. Use rule checks for everything you can count. Use the judge only for meaning.\n"
    "4. Look at any reply that lost marks. Did it lose them for a real fault, or only because "
    "the rubric says two or three sentences? The rubric is what the judge cares about. "
    "Change one line of the rubric and the scores change."
)
