"""
tracing - A flight recorder for an agent, in about 60 lines

A TRACE is the list of steps an agent took on one request: every call to the
model, every tool it used, with the arguments, the time and the tokens.

LangChain lets us listen to those steps. We give the agent a Tracer, and the
Tracer writes each step down. No account and no extra service is needed.
(LangSmith is a hosted version of the same idea; see the note in 07_regression_and_tracing.py.)

    tracer = Tracer()
    agent.invoke(..., config={"callbacks": [tracer]})
    print_trace(tracer.steps)

You do not run this file. The labs import it.
"""

import time

from langchain_core.callbacks import BaseCallbackHandler


class Tracer(BaseCallbackHandler):
    def __init__(self):
        self.steps = []
        self._started = {}
        self._tool_info = {}

    # ---- the model is called
    def on_chat_model_start(self, serialized, messages, *, run_id, **kwargs):
        self._started[run_id] = time.time()

    def on_llm_end(self, response, *, run_id, **kwargs):
        ms = int((time.time() - self._started.pop(run_id, time.time())) * 1000)
        tokens_in = 0
        tokens_out = 0
        wants = []
        try:
            message = response.generations[0][0].message
            usage = message.usage_metadata or {}
            tokens_in = usage.get("input_tokens", 0)
            tokens_out = usage.get("output_tokens", 0)
            for call in message.tool_calls:
                wants.append(call["name"])
        except Exception:
            pass
        self.steps.append({"kind": "model", "ms": ms, "tokens_in": tokens_in,
                           "tokens_out": tokens_out, "asked_for": wants})

    # ---- a tool is used
    def on_tool_start(self, serialized, input_str, *, run_id, **kwargs):
        self._started[run_id] = time.time()
        name = kwargs.get("name") or (serialized or {}).get("name", "tool")
        args = kwargs.get("inputs") or input_str
        self._tool_info[run_id] = (name, args)

    def on_tool_end(self, output, *, run_id, **kwargs):
        ms = int((time.time() - self._started.pop(run_id, time.time())) * 1000)
        name, args = self._tool_info.pop(run_id, ("tool", ""))
        text = getattr(output, "content", output)
        self.steps.append({"kind": "tool", "name": name, "args": args,
                           "result": str(text)[:160], "ms": ms})

    def on_tool_error(self, error, *, run_id, **kwargs):
        name, args = self._tool_info.pop(run_id, ("tool", ""))
        self.steps.append({"kind": "tool", "name": name, "args": args,
                           "result": "ERROR: " + str(error)[:120], "ms": 0})


def trace_totals(steps):
    """Add up the model calls, tool calls, tokens and time of one trace."""
    totals = {"model_calls": 0, "tool_calls": 0, "tokens": 0, "ms": 0}
    for step in steps:
        totals["ms"] = totals["ms"] + step.get("ms", 0)
        if step["kind"] == "model":
            totals["model_calls"] = totals["model_calls"] + 1
            totals["tokens"] = totals["tokens"] + step["tokens_in"] + step["tokens_out"]
        else:
            totals["tool_calls"] = totals["tool_calls"] + 1
    return totals


def print_trace(steps, indent="  "):
    """Print one trace, one line per step."""
    number = 1
    for step in steps:
        if step["kind"] == "model":
            if len(step["asked_for"]) > 0:
                what = "asked for: " + ", ".join(step["asked_for"])
            else:
                what = "wrote the final reply"
            line = ("model  " + what + "   (" + str(step["tokens_in"]) + " tokens in, "
                    + str(step["tokens_out"]) + " out, " + str(step["ms"]) + " ms)")
        else:
            args = step["args"]
            if isinstance(args, dict):
                args = ", ".join([key + "=" + str(value) for key, value in args.items()])
            line = "tool   " + step["name"] + "(" + str(args) + ")  ->  " + step["result"][:70]
        print(indent + str(number) + ". " + line)
        number = number + 1
    totals = trace_totals(steps)
    print(indent + "TOTAL: " + str(totals["model_calls"]) + " model calls, "
          + str(totals["tool_calls"]) + " tool calls, " + str(totals["tokens"]) + " tokens, "
          + str(totals["ms"]) + " ms")
