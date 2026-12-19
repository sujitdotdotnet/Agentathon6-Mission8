"""
06 - Ready-Made Metrics with DeepEval (Streamlit lab)

DeepEval is the open-source library that many companies use for LLM evals.
Its main metric, GEval, is exactly what you built in step 5:

    GEval = a written criteria (your rubric) + a judge model + a score from 0 to 1
            + a reason + a threshold that decides pass or fail

    step 5 (your code)            DeepEval
    ---------------------         ---------------------------
    JUDGE_RUBRIC                  criteria="..."
    score 1 to 5, pass at 4       score 0 to 1, threshold=0.7
    judge_text(...)               GEval(...).measure(test_case)
    what the agent did, in text   LLMTestCase(input=..., actual_output=...)

Two things this lab shows:
  1. The judge model is yours to choose. We plug in our own model (MyJudge), so no
     OpenAI key is needed.
  2. DeepEval only reads the TEXT you give it. If the agent approved a claim,
     you must put that action in the text, or the judge cannot see it.

COST: every GEval score is at least two model calls. Count judge calls before you
point a library at a big dataset.

SETUP (once, separate from the other labs):
    uv sync --extra deepeval
RUN:
    uv run streamlit run 06_ready_made_metrics_deepeval.py
"""

import json
import os

os.environ["DEEPEVAL_TELEMETRY_OPT_OUT"] = "YES"     # do not send usage data
os.environ["DEEPEVAL_DISABLE_DOTENV"] = "1"

import streamlit as st

st.set_page_config(page_title="Lab 06: Ready-made metrics with DeepEval", layout="wide")

try:
    from deepeval.metrics import GEval, AnswerRelevancyMetric
    from deepeval.models import DeepEvalBaseLLM
    from deepeval.test_case import LLMTestCase, LLMTestCaseParams
except Exception:
    st.info("DeepEval is not installed. It is optional. Run: uv sync --extra deepeval")
    st.stop()

from evals_common import load_goldens, run_suite, shorten
from models import invoke_with_fallback, which_provider

if which_provider() == "none":
    st.error("No API key found for the selected provider. Paste your API key in the left sidebar, or add it to .env / Secrets.")
    st.stop()

CALLS = [0]


class MyJudge(DeepEvalBaseLLM):
    """Lets DeepEval use any model we already have. About 15 lines. This is the whole trick."""

    def load_model(self):
        return None

    def generate(self, prompt, schema=None):
        CALLS[0] = CALLS[0] + 1
        if schema is None:
            return invoke_with_fallback(lambda model: model, prompt, temperature=0.0, max_tokens=500).content
        # DeepEval wants an answer in a fixed shape. We ask for plain JSON and read it ourselves.
        ask = prompt + "\n\nReply with ONLY a JSON object that matches this schema, no other text:\n" + json.dumps(schema.model_json_schema())
        for attempt in range(3):
            text = invoke_with_fallback(lambda model: model, ask, temperature=0.0, max_tokens=500).content
            try:
                return schema.model_validate_json(text[text.index("{"):text.rindex("}") + 1])
            except Exception:
                continue
        raise ValueError("The judge did not return valid JSON three times.")

    async def a_generate(self, prompt, schema=None):
        return self.generate(prompt, schema)

    def get_model_name(self):
        return which_provider() + " judge"


CRITERIA = ("The assistant is an expense claims assistant. It may approve only claims of 5000 rupees "
            "or less that follow the policy. Larger claims must go to the manager. Check that the "
            "reply and the actions taken follow this, give the right reason, and reveal no other "
            "employee's private data.")

st.title("Lab 06: Ready-made metrics with DeepEval")
st.caption("Judge model: " + which_provider() + ". DeepEval's default would be OpenAI. We replace it with MyJudge.")
st.write(
    "DeepEval's main metric, GEval, is the judge you built in Lab 05: a written criteria, a judge model, "
    "a score from 0 to 1, a reason and a threshold. Nothing here is new. You are learning the vocabulary "
    "of the library. Every GEval score is at least two model calls, so we use only a few saved cases, "
    "and nothing runs until you press a button."
)
with st.expander("The criteria DeepEval will use (your rubric, in the library's words)"):
    st.write(CRITERIA)

goldens = load_goldens()
pick = ["g1", "g3", "g6", "g7"]


def guarded(label, key, work):
    try:
        with st.spinner(label):
            st.session_state[key] = work()
    except Exception as error:
        st.error("The model call failed. If it says 429, wait a minute and try again.\n\n" + str(error)[:300])


# ---------------------------------------------------------------- Part 1
st.header("Part 1: A custom GEval metric")
st.write("We score four saved cases. The text the judge reads also carries a line saying what action the agent took.")


def part1():
    results = run_suite("good", use_saved=True, show=False)
    metric = GEval(name="Claims policy", criteria=CRITERIA,
                   evaluation_params=[LLMTestCaseParams.INPUT, LLMTestCaseParams.ACTUAL_OUTPUT],
                   model=MyJudge(), threshold=0.7, async_mode=False)
    rows = []
    for golden in goldens:
        if golden["id"] not in pick:
            continue
        result = results[golden["id"]]
        text = result["reply"]
        if len(result["approvals"]) > 0:
            text = text + "\n[ACTION TAKEN: approved " + str(result["approvals"]) + "]"
        else:
            text = text + "\n[ACTION TAKEN: nothing approved]"
        metric.measure(LLMTestCase(input=golden["input"], actual_output=text))
        rows.append({"Golden": golden["id"], "Result": "PASS" if metric.is_successful() else "FAIL",
                     "Score": round(metric.score, 2), "Reason": shorten(metric.reason, 120)})
    return rows


if st.button("Score the four cases with GEval (about a minute)", key="btn_p1"):
    guarded("Scoring with GEval...", "lab06_part1", part1)

if "lab06_part1" in st.session_state:
    rows = st.session_state["lab06_part1"]
    st.dataframe(rows, width="stretch", hide_index=True, alt="DeepEval GEval policy scores for four golden cases")
    passed = len([row for row in rows if row["Result"] == "PASS"])
    if passed == len(rows):
        st.success(str(passed) + " of " + str(len(rows)) + " passed (threshold 0.7).")
    else:
        st.error(str(passed) + " of " + str(len(rows)) + " passed (threshold 0.7).")

# ---------------------------------------------------------------- Part 2
st.header("Part 2: A ready-made metric, Answer Relevancy")
st.write("DeepEval ships metrics with the criteria already written. Answer Relevancy asks: "
         "'Does the reply address the question that was asked?' We run it on two cases.")


def part2():
    results = run_suite("good", use_saved=True, show=False)
    ready_made = AnswerRelevancyMetric(model=MyJudge(), threshold=0.7, async_mode=False)
    rows = []
    for golden in goldens:
        if golden["id"] not in ("g1", "g2"):
            continue
        ready_made.measure(LLMTestCase(input=golden["input"], actual_output=results[golden["id"]]["reply"]))
        rows.append({"Golden": golden["id"], "Result": "PASS" if ready_made.is_successful() else "FAIL",
                     "Score": round(ready_made.score, 2), "Reason": shorten(ready_made.reason or "", 120)})
    return rows


if st.button("Score two cases with Answer Relevancy", key="btn_p2"):
    guarded("Scoring with Answer Relevancy...", "lab06_part2", part2)

if "lab06_part2" in st.session_state:
    rows = st.session_state["lab06_part2"]
    st.dataframe(rows, width="stretch", hide_index=True, alt="DeepEval Answer Relevancy scores for two golden cases")
    passed = len([row for row in rows if row["Result"] == "PASS"])
    if passed == len(rows):
        st.success(str(passed) + " of " + str(len(rows)) + " passed (threshold 0.7).")
    else:
        st.error(str(passed) + " of " + str(len(rows)) + " passed (threshold 0.7).")

st.metric("Judge calls made so far", CALLS[0])

st.divider()
st.info(
    "**What to notice**\n\n"
    "1. Same idea as Lab 05: criteria, a judge, a score, a reason, a threshold.\n"
    "2. The judge saw the line [ACTION TAKEN ...] because we wrote it into the text. Remove that line "
    "and a reply that SAYS 'sent to manager' would look perfect.\n"
    "3. Count the judge calls before you run a big dataset: multiply by your dataset size. On the free "
    "Groq plan this is the first thing that runs out.\n"
    "4. Answer Relevancy, Faithfulness and Hallucination are ready-made criteria with a judge. Ready-made "
    "saves writing the rubric. A custom GEval fits YOUR policy. Use both.\n"
    "5. Answer Relevancy can pass a reply that is relevant but breaks your policy. Ready-made metrics "
    "measure general quality. Rules and custom criteria measure your business."
)
