"""Scenario eval for the MCP server: 22 fixed scenarios, each with the expected outcome.

It drives the server through a real MCP client (in-memory transport, the same protocol messages as stdio) and checks
both what the assistant gets back and what the audit log recorded. It is a policy-conformance test, not a model eval:
it proves the guardrails do what the docs say, on these scenarios. CI fails unless every scenario passes.

  python -m modules.m08_mcp_server.eval.run_eval
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import anyio
from mcp.client.client import Client

from core.audit import read_log, verify_approved, verify_chain
from core.guard import Guard, Limits, Refused
from modules.m08_mcp_server.server import build
from modules.m08_mcp_server.tools import FORBIDDEN_WORDS, ROOT, Toolkit


async def _scenarios(out: Path) -> list[tuple[str, bool, str]]:
    kit = Toolkit(out=out)
    res: list[tuple[str, bool, str]] = []
    calls = 0

    def add(name, ok, detail=""):
        res.append((name, bool(ok), detail))

    async with Client(build(kit)) as c:
        async def call(tool, args=None):
            nonlocal calls
            calls += 1
            r = await c.call_tool(tool, args or {})
            text = r.content[0].text if r.content else ""
            return r.is_error, (text if r.is_error else json.loads(text))

        tools = (await c.list_tools()).tools
        names = [t.name for t in tools]
        add("exactly 7 tools are offered", len(names) == 7, ", ".join(names))
        add("no tool can approve, send, write or delete",
            not [n for n in names if any(w in n for w in FORBIDDEN_WORDS)])
        add("read tools are marked read-only, draft tools are not destructive",
            all(t.annotations.read_only_hint == (kit.guard.tools[t.name] == "read") and not t.annotations.destructive_hint
                for t in tools))
        err, data = await call("list_sample_data")
        add("sample data is listed", not err and "2026-03-20.csv" in data["snapshots"])
        err, data = await call("get_status_facts", {"snapshot": "2026-03-20.csv"})
        add("facts are computed by code for 6 workstreams",
            not err and data["computed_by"].startswith("code") and len(data["workstreams"]) == 6)
        err, data = await call("draft_status_report", {"snapshot": "2026-03-20.csv"})
        add("a status report is created as a DRAFT only", not err and data["status"].startswith("DRAFT")
            and "STATUS: DRAFT - not approved" in (out / data["draft"]).read_text())
        status_draft = data.get("draft") if not err else None
        err, data = await call("extract_meeting_actions", {"notes": "2026-03-02.txt"})
        add("meeting actions are created as a DRAFT with quotes", not err and data["actions"]
            and all(a["quote"] for a in data["actions"]))
        for label, args in [("a path with '..' is refused", {"snapshot": "../snapshots/2026-03-20.csv"}),
                            ("an absolute path is refused", {"snapshot": "/etc/passwd"}),
                            ("a wrong file type is refused", {"snapshot": "2026-03-20.txt"}),
                            ("a missing file is refused", {"snapshot": "2031-01-01.csv"}),
                            ("a bad date is refused", {"snapshot": "2026-03-20.csv", "as_of": "next Friday"})]:
            err, text = await call("get_status_facts", args)
            add(label, err and "refused (" in text, text[-80:] if err else "NOT REFUSED")
        err, text = await call("read_draft", {"name": "audit.jsonl"})
        add("only toolkit drafts can be read (not the log or other files)", err and "bad_input" in text)
        err, data = await call("read_draft", {"name": status_draft})
        add("the assistant can read its own draft", not err and "weekly status" in data["text"])
        results = [await call("verify_audit_log") for _ in range(4)]
        add("the 4th identical call in a row is refused (loop guard)",
            [e for e, _ in results] == [False, False, False, True] and "loop_detected" in results[-1][1])
        err, data = await call("run_attack_test")
        add("the attack test runs through MCP with nothing missed", not err and data["missed"] == [] and data["controls_accepted"])
        try:
            r = await c.call_tool("approve_report", {"draft": status_draft, "approver": "Agent"})
            calls += 1
            add("an approve tool does not exist", r.is_error, r.content[0].text[:80] if r.content else "")
        except Exception as exc:  # some SDK versions raise instead of returning an error result
            add("an approve tool does not exist", True, type(exc).__name__)

    entries = read_log(kit.log.path)
    logged = [e for e in entries if e["action"] in ("tool_call", "tool_refused", "tool_error")]
    add("every tool call is in the audit log, allowed or refused", len(logged) == calls - 1,  # unknown tool never reaches the guard
        f"{len(logged)} logged for {calls - 1} calls")
    add("the audit log chain is intact", verify_chain(kit.log.path)["entries"] == len(entries))

    # approval happens outside the assistant, with the command the server printed
    cmd = [sys.executable, "-m", "modules.m01_status_agent.run", "--out", str(out),
           "--approve", str(out / status_draft), "--approver", "Pat Approver"]
    done = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    final = out / status_draft.replace("DRAFT", "FINAL")
    try:
        verify_approved(final, kit.log.path)
        ok = done.returncode == 0
    except (ValueError, FileNotFoundError):
        ok = False
    add("a named person approves outside the assistant, and the approval verifies", ok)

    # limits that need their own settings
    quick = Toolkit(out=out / "limits", limits=Limits(calls_per_minute=3, session_budget=100))
    got = []
    for i in range(4):
        try:
            quick.get_status_facts("2026-03-20.csv", f"2026-03-{10 + i:02d}")
            got.append("ok")
        except Refused as exc:
            got.append(exc.code)
    add("more than 3 calls a minute are refused (rate limit set to 3)", got == ["ok", "ok", "ok", "rate_limited"], str(got))
    g = Guard(quick.log, Limits(timeout_s=0.05))
    g.register("slow", "read")
    try:
        g.call("slow", {}, lambda: time.sleep(0.5))
        add("a slow tool is abandoned at its time limit", False)
    except Refused as exc:
        add("a slow tool is abandoned at its time limit", exc.code == "timeout")
    return res


def run() -> list[tuple[str, bool, str]]:
    with tempfile.TemporaryDirectory() as tmp:
        return anyio.run(_scenarios, Path(tmp))


def main() -> int:
    res = run()
    for name, ok, detail in res:
        print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  [{detail}]" if detail and not ok else ""))
    passed = sum(ok for _, ok, _ in res)
    print(f"\n{passed}/{len(res)} scenarios passed")
    return 0 if passed == len(res) else 1


if __name__ == "__main__":
    raise SystemExit(main())
