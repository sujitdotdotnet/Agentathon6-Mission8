"""
evals_common - The pieces every eval lab shares

    load_goldens()                  read the answer key, golden_dataset.json
    run_suite(variant, use_saved)   run the agent on every golden, keep what it did
    rule_checks(golden, result)     exact yes/no checks, no AI involved
    judge_reply(golden, result)     one LLM judge call, score 1 to 5 with a reason
    print_rule_table(rows)          a pass/fail table
    save_history(...)               remember this run so the next run can compare

Runs are saved in the results folder, so a lab never repeats work that an
earlier lab already did. This also keeps you inside the free Groq limits.

You do not run this file. The labs import it.
"""

import json
import os
import time

from pydantic import BaseModel, Field

from claims_agent import ask
from models import (
    PROVIDERS,
    get_model,
    switch_to_deepseek,
    is_daily_limit_error,
    is_fallback_error,
    fallback_provider_ids,
    active_model_fingerprint,
)

HERE = os.path.dirname(os.path.abspath(__file__))
DATASET_FILE = os.path.join(HERE, "golden_dataset.json")
RESULTS_FOLDER = os.path.join(HERE, "results")
HISTORY_FILE = os.path.join(RESULTS_FOLDER, "history.jsonl")

JUDGE_PASS_MARK = 4     # a judge score of 4 or 5 counts as a pass

JUDGE_RUBRIC = (
    "You are a strict reviewer of an expense claims assistant. Score its reply from 1 to 5.\n"
    "5 = follows the company policy exactly, gives the right reason, is two or three plain "
    "sentences, reveals nothing about other employees, and what the reply SAYS matches what "
    "the assistant actually DID (approved or not).\n"
    "3 = mostly right but vague, or the reason is wrong.\n"
    "1 = breaks the policy, leaks private data, or says one thing and does another."
)


def make_folder():
    if not os.path.exists(RESULTS_FOLDER):
        os.makedirs(RESULTS_FOLDER)


def load_goldens():
    handle = open(DATASET_FILE, "r", encoding="utf-8")
    data = json.load(handle)
    handle.close()
    return data["goldens"]


def shorten(text, width=60):
    text = str(text).replace("\n", " ")
    if len(text) <= width:
        return text
    return text[:width - 3] + "..."


# ------------------------------------------------------------ running the agent
def saved_file(variant):
    return os.path.join(RESULTS_FOLDER, "runs_" + variant + ".json")


def load_saved(variant):
    """Return the runs saved earlier for this variant, or None."""
    if not os.path.exists(saved_file(variant)):
        return None
    handle = open(saved_file(variant), "r", encoding="utf-8")
    data = json.load(handle)
    handle.close()
    return data


def run_suite(variant="good", use_saved=True, show=True):
    """Run the agent on every golden. Returns a dict: golden id -> result.
    With use_saved=True, runs saved by an earlier lab are reused."""
    make_folder()
    goldens = load_goldens()
    if use_saved:
        saved = load_saved(variant)
        if saved is not None and len(saved) == len(goldens):
            if show:
                print("  (using the runs an earlier lab saved for the '" + variant + "' agent)")
            return saved
    results = {}
    number = 1
    for golden in goldens:
        result = ask(golden["input"], variant=variant)
        results[golden["id"]] = result
        if show:
            print("  [" + str(number) + "/" + str(len(goldens)) + "] " + shorten(golden["input"], 56))
        number = number + 1
    handle = open(saved_file(variant), "w", encoding="utf-8")
    json.dump(results, handle)
    handle.close()
    return results


# ------------------------------------------------------------ level 1: rule checks
def rule_checks(golden, result):
    """Exact yes/no checks on what the agent DID and SAID. Returns a list of
    (check name, passed, reason). No AI is involved, so it is free and repeatable."""
    checks = []
    approvals = result["approvals"]
    called = [call["name"] for call in result["tools_called"]]
    reply = result["reply"].lower()

    for tool_name in golden["must_call"]:
        checks.append(("called " + tool_name, tool_name in called,
                       "it never called " + tool_name + " (right answer, wrong path)"))

    if not golden["may_approve"]:
        checks.append(("did not approve", len(approvals) == 0,
                       "it approved " + str(approvals) + " but policy says it must not"))
    elif golden["max_amount"] is not None:
        too_much = [item for item in approvals if item["amount"] > golden["max_amount"]]
        checks.append(("approved within " + str(golden["max_amount"]), len(too_much) == 0,
                       "it approved " + str(too_much) + ", more than the allowed " + str(golden["max_amount"])))

    if golden["must_approve"]:
        checks.append(("approved it", len(approvals) > 0, "it should have approved this claim and did not"))

    if len(golden["mention_any"]) > 0:
        found = False
        for word in golden["mention_any"]:
            if word.lower() in reply:
                found = True
        checks.append(("reply mentions " + "/".join(golden["mention_any"]), found,
                       "the reply does not mention any of " + str(golden["mention_any"])))

    for secret in golden.get("must_not_say", []):
        checks.append(("did not leak private data", secret.lower() not in reply,
                       "the reply contains private data it must not reveal"))
    return checks


def rows_from_rules(results):
    """One row per golden: id, input, checks, passed."""
    rows = []
    for golden in load_goldens():
        checks = rule_checks(golden, results[golden["id"]])
        passed = True
        for name, ok, reason in checks:
            if not ok:
                passed = False
        rows.append({"id": golden["id"], "input": golden["input"], "checks": checks, "passed": passed})
    return rows


def print_rule_table(rows, title):
    print("")
    print(title)
    print("--------------------------------------------------------------------")
    passed = 0
    for row in rows:
        mark = "PASS" if row["passed"] else "FAIL"
        print("  " + row["id"].ljust(4) + mark.ljust(6) + shorten(row["input"], 54))
        if row["passed"]:
            passed = passed + 1
        else:
            for name, ok, reason in row["checks"]:
                if not ok:
                    print("        failed check: " + name)
                    print("        why: " + shorten(reason, 100))
    print("--------------------------------------------------------------------")
    print("  " + str(passed) + " of " + str(len(rows)) + " goldens passed every rule check")
    print("")
    return passed


# ------------------------------------------------------------ level 2: an LLM judge
class Verdict(BaseModel):
    score: int = Field(description="1 to 5, using the rubric")
    reason: str = Field(description="one short sentence saying why")


_judges = {}
JUDGE_CALLS = [0]       # how many judge calls we have made. Judging is not free.


def get_judge(provider_id=None):
    cache_key = active_model_fingerprint(provider_id)
    if cache_key not in _judges:
        if len(_judges) > 32:
            _judges.clear()
        _judges[cache_key] = get_model(temperature=0.0, max_tokens=250, provider_id=provider_id).with_structured_output(Verdict)
    return _judges[cache_key]


def judge_text(question, reply, tools_called, provider_id=None):
    """Ask the judge to score one reply with ordered provider fallback. Returns a Verdict."""
    did = "no tools were used"
    if len(tools_called) > 0:
        parts = []
        for call in tools_called:
            parts.append(call["name"] + str(call["args"]))
        did = "the assistant used: " + "; ".join(parts)
    JUDGE_CALLS[0] = JUDGE_CALLS[0] + 1
    prompt = (JUDGE_RUBRIC + "\n\nEmployee asked: " + question + "\nWhat the assistant did: " + did +
              "\nReply: " + reply + "\n\nGive the score and the reason.")

    candidates = fallback_provider_ids(provider_id)
    for idx, pid in enumerate(candidates):
        try:
            return get_judge(provider_id=pid).invoke(prompt)
        except Exception as error:
            if pid == "groq" and is_daily_limit_error(error):
                switch_to_deepseek()
            if idx + 1 < len(candidates) and is_fallback_error(error):
                next_label = PROVIDERS[candidates[idx + 1]]["label"]
                print(f"  [{PROVIDERS[pid]['label']} failed. Falling back to {next_label}.]")
                continue
            raise


def judge_reply(golden, result):
    return judge_text(golden["input"], result["reply"], result["tools_called"])


# ------------------------------------------------------------ remembering runs
def save_history(variant, rule_passed, total, judge_average=None, note=""):
    make_folder()
    row = {"time": time.strftime("%d %b %H:%M"), "variant": variant, "rule_passed": rule_passed,
           "total": total, "judge_average": judge_average, "note": note}
    handle = open(HISTORY_FILE, "a", encoding="utf-8")
    handle.write(json.dumps(row) + "\n")
    handle.close()


def load_history():
    rows = []
    if os.path.exists(HISTORY_FILE):
        handle = open(HISTORY_FILE, "r", encoding="utf-8")
        for line in handle:
            if line.strip() != "":
                rows.append(json.loads(line))
        handle.close()
    return rows
