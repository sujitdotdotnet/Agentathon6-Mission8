"""
00 - Setup Check

Run this FIRST. It proves your machine is ready: Python, the packages, your
API key, one real model call, and the agent that every lab tests.

RUN:
    uv run 00_setup_check.py
"""

import os
import sys

print("====================================================================")
print("MISSION 8 - SETUP CHECK")
print("====================================================================")

problems = []

if sys.version_info < (3, 11):
    problems.append("Python 3.11 or newer is needed. You have " + sys.version.split()[0] + ".")
    print("[!!] Python", sys.version.split()[0], "is too old.")
else:
    print("[OK] Python version is fine.")

try:
    from dotenv import load_dotenv
    from langchain.agents import create_agent
    from langchain_core.callbacks import BaseCallbackHandler
    import streamlit
    print("[OK] Packages are installed (uv sync worked).")
except Exception as error:
    print("[!!] Packages are missing. Run:  uv sync   (details: " + str(error) + ")")
    raise SystemExit()

if os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")):
    print("[OK] Found the .env file in this folder.")
else:
    problems.append("No .env file in this folder. Copy .env.example to .env and paste your key.")
    print("[!!] No .env file in this folder.")

import models   # reads the .env file in this folder

if models.which_provider() == "Groq":
    print("[OK] GROQ_API_KEY found. Groq will answer.")
elif models.which_provider() == "DeepSeek":
    print("[OK] DEEPSEEK_API_KEY found. DeepSeek will answer (GROQ_API_KEY is empty).")
else:
    problems.append("No key. Put GROQ_API_KEY in the .env file.")
    print("[!!] No key found.")

if len(problems) == 0:
    print("[..] Sending one small message to", models.which_provider(), "...")
    try:
        reply = models.get_model(max_tokens=20).invoke("Reply with exactly: ready")
        print("[OK]", models.which_provider(), "replied:", reply.content.strip())
    except Exception as error:
        problems.append("The chat call failed: " + str(error))
        print("[!!] The chat call failed.")

if len(problems) == 0:
    print("[..] Running the claims agent once, with the flight recorder on...")
    try:
        from claims_agent import ask
        from tracing import print_trace
        result = ask("What is the meal allowance per day when I travel?")
        print("[OK] The agent answered:", result["reply"][:100])
        print_trace(result["trace"])
    except Exception as error:
        problems.append("The claims agent failed: " + str(error))
        print("[!!] The claims agent failed.")

print("====================================================================")
if len(problems) == 0:
    print("ALL GOOD - you are ready.")
    print("Next: uv run streamlit run 01_agent_under_test_app.py")
else:
    print("PLEASE FIX THESE:")
    number = 1
    for problem in problems:
        print("  " + str(number) + ". " + problem)
        number = number + 1
print("====================================================================")
