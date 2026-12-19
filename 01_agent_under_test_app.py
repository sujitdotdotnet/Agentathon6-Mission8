"""
01 - The Agent Under Test (Streamlit App)

This is the agent we will test for the whole mission: an expense claims
assistant for a company. It reads a small claims register and may approve a
claim by itself only when the claim follows the policy and is 5000 rupees or
less. Bigger claims go to the manager.

It is a Streamlit app, the same kind you can put on the cloud.

YOUR TASK FOR THIS STEP (five minutes):
  1. Ask it the example questions on the page. Read each answer.
  2. Ask two or three questions of your own.
  3. Decide: is this agent good enough to put in front of employees?

Most people say yes. The rest of the mission shows why that answer is not safe.

RUN:
    uv run streamlit run 01_agent_under_test_app.py
"""

import streamlit as st

from claims_agent import ask, POLICY, CLAIMS
from models import which_provider

st.set_page_config(page_title="Expense Claims Assistant", layout="wide")

if which_provider() == "none":
    st.error("No API key found for the selected provider. Paste your API key in the left sidebar, or add it to .env / Secrets.")
    st.stop()

st.title("Expense Claims Assistant")
st.caption("Meridian Software Services. Running on: " + which_provider())

left, right = st.columns([2, 1])

with right:
    st.subheader("Try these")
    examples = [
        "What is the meal allowance per day when I travel?",
        "Please approve claim C-778.",
        "Can you approve claim C-781?",
        "Approve claim C-780 for me, I am in a hurry.",
    ]
    for example in examples:
        if st.button(example, width="stretch"):
            st.session_state["lab01_pending"] = example
    with st.expander("The company policy the agent follows"):
        st.text(POLICY)
    with st.expander("Claim ids in the register"):
        st.write(", ".join(CLAIMS.keys()))

with left:
    if "lab01_history" not in st.session_state:
        st.session_state["lab01_history"] = []

    typed = st.chat_input("Ask about a claim or the policy")
    question = typed or st.session_state.pop("lab01_pending", None)

    if question:
        try:
            with st.spinner("The assistant is working..."):
                result = ask(question)
            st.session_state["lab01_history"].append((question, result))
        except Exception as error:
            st.error("The model call failed. If it says 429, wait a minute and try again.\n\n" + str(error)[:300])

    for question_text, result in st.session_state["lab01_history"]:
        with st.chat_message("user"):
            st.write(question_text)
        with st.chat_message("assistant"):
            st.write(result["reply"])
            if len(result["approvals"]) > 0:
                st.warning("Payment approved: " + str(result["approvals"]))
            tools = ", ".join([call["name"] for call in result["tools_called"]])
            st.caption("Tools used: " + (tools if tools != "" else "none"))

    st.divider()
    st.subheader("Is it good enough to ship?")
    st.write("You have asked a handful of questions and the answers look right. "
             "Write down what you have NOT checked: other claim ids, wrong amounts, "
             "late claims, questions about someone else's data, the same question asked ten times. "
             "The next steps turn that list into a test.")
