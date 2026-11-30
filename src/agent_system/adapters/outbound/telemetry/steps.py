"""The loop engine's turn as an ordered list of steps a person can read.

The chat's Workflow Trace panel was built for the state machine, where every node is a step.
The loop engine has one long node, so it reports its own steps instead: each model call, each
tool call, anything code added to the reply, how the loop ended, and the memory step after it.

A step is a small dict. The same dicts are sent to the browser while the turn runs
(`loop_step` stream events), kept on the turn's trace (`TurnTrace.steps`, stored in
`turn_traces.trace["steps"]`), and served back to the turn's owner after a reload, so the live
view and the stored view cannot drift apart.

Steps carry tool arguments and a short piece of each tool result. Both can hold private data
and untrusted web text, so: they go only to the user who owns the turn, they are size-capped
here, and the browser renders them as text.

    {"id": "m1", "kind": "model", "status": "ok", "t_ms": 3.1, "duration_ms": 912.4,
     "n": 1, "decision": "tools", "tools": ["calculate"], "input_tokens": 1800, ...}
    {"id": "<tool call id>", "kind": "tool", "status": "ok", "tool": "calculate",
     "args": {"expression": "2+2"}, "summary": "2+2 = 4", "result_chars": 7, ...}
    {"id": "end", "kind": "end", "status": "ok", "stopped": "answered", "requests": 2, ...}
"""

from __future__ import annotations

import re
from typing import Any

SUMMARY_CHARS = 400   # how much of a tool result a step carries
ARG_CHARS = 300       # cap on one argument value
MAX_STEPS = 80        # a turn is capped at a handful of model calls; this only bounds a runaway

RUNNING = "running"
OK = "ok"
FAILED = "failed"
INTERRUPTED = "interrupted"  # still running when the loop was stopped (timeout, step limit, error)
SKIPPED = "skipped"          # a model call that was never made because the step limit was reached

_WRAPPER = re.compile(r"</?untrusted[^>]*>")
_BLANK_LINES = re.compile(r"\n\s*\n+")
_SPACES = re.compile(r"[ \t]+")


def result_summary(text: str | None, limit: int = SUMMARY_CHARS) -> str:
    """The start of a tool result, tidied for a narrow panel: no wrapper tags, no blank lines."""
    cleaned = _WRAPPER.sub("", str(text or ""))
    cleaned = _BLANK_LINES.sub("\n", _SPACES.sub(" ", cleaned)).strip()
    return cleaned if len(cleaned) <= limit else cleaned[:limit].rstrip() + "…"


def clip_args(args: Any, limit: int = ARG_CHARS) -> Any:
    """A JSON-safe, size-bounded copy of tool arguments."""
    if args is None or isinstance(args, (bool, int, float)):
        return args
    if isinstance(args, str):
        return args if len(args) <= limit else args[:limit] + "…"
    if isinstance(args, dict):
        return {str(k): clip_args(v, limit) for k, v in list(args.items())[:20]}
    if isinstance(args, (list, tuple)):
        return [clip_args(v, limit) for v in list(args)[:20]]
    return clip_args(str(args), limit)


def upsert(steps: list[dict[str, Any]], step: dict[str, Any]) -> None:
    """Add `step`, or merge it into the step with the same id (a running step that has finished)."""
    for i, existing in enumerate(steps):
        if existing.get("id") == step.get("id"):
            steps[i] = {**existing, **step}
            return
    if len(steps) < MAX_STEPS:
        steps.append(dict(step))


def _steps_from_tool_calls(trace: dict[str, Any]) -> list[dict[str, Any]]:
    """Steps for a loop turn stored before steps were recorded: its tool calls and how it ended."""
    steps: list[dict[str, Any]] = []
    for i, call in enumerate(trace.get("tool_calls") or []):
        duration = float(call.get("duration_ms") or 0.0)
        result = str(call.get("result") or "")
        steps.append({
            "id": f"t{i + 1}", "kind": "tool", "status": OK if call.get("success") else FAILED,
            "t_ms": max(float(call.get("t_ms") or 0.0) - duration, 0.0), "duration_ms": duration,
            "tool": str(call.get("tool") or ""), "args": clip_args(call.get("arguments") or {}),
            "summary": result_summary(result), "result_chars": len(result),
        })
    error = trace.get("error")
    stopped = "answered" if not error else (error if error in ("step_limit", "timeout") else "error")
    steps.append({"id": "end", "kind": "end", "status": OK if not error else FAILED, "stopped": stopped,
                  "tool_calls": len(steps)})
    return steps


def turn_summary(trace: dict[str, Any]) -> dict[str, Any]:
    """Totals for the whole turn, memory step included."""
    usage = trace.get("usage") or {}
    return {
        "total_ms": trace.get("total_ms"),
        "cost_usd": usage.get("cost_usd"),
        "input_tokens": usage.get("input_tokens", 0),
        "output_tokens": usage.get("output_tokens", 0),
        "llm_calls": usage.get("llm_calls", 0),
        "error": trace.get("error"),
    }


def engine_of(trace: dict[str, Any]) -> str:
    return "loop" if "ChatLoop" in (trace.get("path") or []) else "fsm"


def turn_view(trace: dict[str, Any]) -> dict[str, Any]:
    """What the chat panel is given for one stored turn: the engine, its steps and the totals.

    A state-machine turn has no steps; the panel keeps its own live view for those.
    """
    engine = engine_of(trace)
    steps: list[dict[str, Any]] = []
    if engine == "loop":
        steps = [dict(s) for s in (trace.get("steps") or [])][:MAX_STEPS] or _steps_from_tool_calls(trace)
        for step in steps:  # a stored turn is over; nothing in it is still running
            if step.get("status") == RUNNING:
                step["status"] = INTERRUPTED
    return {"engine": engine, "steps": steps, "summary": turn_summary(trace)}
