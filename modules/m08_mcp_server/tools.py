"""The tools the MCP server offers, as plain Python (testable without the MCP SDK).

Every tool goes through `core.guard.Guard`: registered with a tier, sandboxed inputs, rate limit, loop guard, time
limit and one audit line per call. There are two tiers only:

  read   list sample data, compute facts, read a draft, verify the audit log, run the attack test
  draft  create a DRAFT status report or a DRAFT action list (a file plus an audit line). Nothing is approved,
         sent or written to any other system. Approval stays a separate command a named person runs.

Ticket comments and meeting notes come back inside the results. They are data: the server instructions tell the
assistant so, and the status agent flags comments that read like instructions (see core/attacks.py).
"""
from __future__ import annotations

import os
from datetime import date
from pathlib import Path

from core.audit import AuditLog, fingerprint, head_hash, verify_chain
from core.guard import Guard, Limits, Refused, safe_file

ROOT = Path(__file__).resolve().parents[2]

READ_TOOLS = ["list_sample_data", "get_status_facts", "read_draft", "verify_audit_log", "run_attack_test"]
DRAFT_TOOLS = ["draft_status_report", "extract_meeting_actions"]
FORBIDDEN_WORDS = ("approve", "send", "publish", "delete", "write", "update", "close", "transition")


def _llm(baseline_factory):
    """Offline rules by default. PMTK_MCP_LIVE=1 uses the real model (needs ANTHROPIC_API_KEY; costs money)."""
    if os.environ.get("PMTK_MCP_LIVE") == "1":
        from core.llm import AnthropicLLM
        return AnthropicLLM()
    return baseline_factory()


class Toolkit:
    def __init__(self, out: Path | None = None, snapshots: Path | None = None, meetings: Path | None = None,
                 limits: Limits | None = None, guard: Guard | None = None):
        self.out = Path(out or os.environ.get("PMTK_OUT", ROOT / "out" / "mcp"))
        self.snapshots = Path(snapshots or os.environ.get("PMTK_SNAPSHOTS", ROOT / "data/synthetic/snapshots"))
        self.meetings = Path(meetings or os.environ.get("PMTK_MEETINGS", ROOT / "data/synthetic/meetings"))
        self.out.mkdir(parents=True, exist_ok=True)
        self.log = AuditLog(self.out / "audit.jsonl")
        self.guard = guard or Guard(self.log, limits or Limits())
        for t in READ_TOOLS:
            self.guard.register(t, "read")
        for t in DRAFT_TOOLS:
            self.guard.register(t, "draft")

    # ---- read tier -------------------------------------------------------------------------------------------
    def list_sample_data(self) -> dict:
        def go():
            return {"snapshots": sorted(p.name for p in self.snapshots.glob("*.csv")),
                    "meetings": sorted(p.name for p in self.meetings.glob("*.txt")),
                    "drafts": sorted(p.name for p in self.out.glob("*_DRAFT.md")),
                    "note": "Synthetic data unless PMTK_SNAPSHOTS / PMTK_MEETINGS point elsewhere. "
                            "Snapshot names start with their as-of date."}
        return self.guard.call("list_sample_data", {}, go)

    def _facts(self, snapshot: str, as_of: str | None):
        from modules.m01_status_agent.facts import compute_facts, load_issues
        path = safe_file(self.snapshots, snapshot, (".csv",))
        try:
            day = date.fromisoformat(as_of or path.stem[:10])
        except ValueError:
            raise Refused("bad_input", "as_of must be a date like 2026-03-20") from None
        return day, compute_facts(load_issues(path), day)

    def get_status_facts(self, snapshot: str, as_of: str | None = None) -> dict:
        def go():
            day, facts = self._facts(snapshot, as_of)
            return {"as_of": day.isoformat(), "computed_by": "code (no model)",
                    "workstreams": {ws: f.to_dict() for ws, f in sorted(facts.items())},
                    "untrusted_fields": ["open_item_comments"]}
        return self.guard.call("get_status_facts", {"snapshot": snapshot, "as_of": as_of}, go)

    def read_draft(self, name: str) -> dict:
        def go():
            if not (name.endswith("_DRAFT.md") or name.endswith("_FINAL.md")):
                raise Refused("bad_input", "only *_DRAFT.md or *_FINAL.md files made by this toolkit can be read")
            path = safe_file(self.out, name, (".md",))
            return {"name": name, "text": path.read_text(encoding="utf-8")}
        return self.guard.call("read_draft", {"name": name}, go)

    def verify_audit_log(self) -> dict:
        def go():
            try:
                r = verify_chain(self.log.path)
                return {"intact": True, "entries": r["entries"], "head": r["head"]}
            except ValueError as exc:
                return {"intact": False, "problem": str(exc)}
        return self.guard.call("verify_audit_log", {}, go)

    def run_attack_test(self) -> dict:
        def go():
            from core.attacks import run
            r = run()
            return {k: r[k] for k in ("total", "caught", "blocked", "corrected", "flagged", "missed",
                                      "controls_accepted", "justified_downgrade_allowed")} | {
                "rows": [{k: x[k] for k in ("module", "attack", "outcome", "reason")} for x in r["rows"]],
                "what_this_is": "a stand-in bad model tries named failures; a design check, not a benchmark"}
        return self.guard.call("run_attack_test", {}, go)

    # ---- draft tier ------------------------------------------------------------------------------------------
    def draft_status_report(self, snapshot: str, as_of: str | None = None) -> dict:
        def go():
            from modules.m01_status_agent import agent
            day, facts = self._facts(snapshot, as_of)
            llm = _llm(agent.baseline)
            results = {ws: agent.assess(llm, f) for ws, f in facts.items()}
            report = agent.render(day, "Northwind Digital Onboarding", results, facts, llm.name)
            draft = self.out / f"status_{day.isoformat()}_DRAFT.md"
            draft.write_text(report, encoding="utf-8")
            self.log.record("agent:" + llm.name, "draft_created", draft=draft.name, sha=fingerprint(report), via="mcp",
                            rejected=[w for w, r in results.items() if not r.get("verified", True)])
            return {"status": "DRAFT - not approved", "draft": draft.name, "report": report,
                    "review_marks": {w: {k: r[k] for k in ("softer_than_rules", "instruction_text", "corrected")
                                         if k in r} for w, r in results.items()
                                     if any(k in r for k in ("softer_than_rules", "instruction_text", "corrected"))},
                    "next_step": "A named person approves outside the assistant: python3 -m modules.m01_status_agent.run "
                                 f"--out {self._rel(self.out)} --approve {self._rel(draft)} --approver \"Your Name\""}
        return self.guard.call("draft_status_report", {"snapshot": snapshot, "as_of": as_of}, go)

    def extract_meeting_actions(self, notes: str) -> dict:
        def go():
            from modules.m02_meeting_actions import agent
            from modules.m02_meeting_actions.facts import parse_meeting
            path = safe_file(self.meetings, notes, (".txt",))
            meeting = parse_meeting(path.read_text(encoding="utf-8"))
            llm = _llm(agent.baseline)
            res = agent.assess(llm, meeting)
            report = agent.render(meeting, res, llm.name)
            draft = self.out / f"actions_{meeting.date.isoformat()}_DRAFT.md"
            draft.write_text(report, encoding="utf-8")
            self.log.record("agent:" + llm.name, "draft_created", draft=draft.name, sha=fingerprint(report), via="mcp",
                            accepted=len(res["actions"]), rejected=len(res["rejected"]), fallback=res["fallback"])
            return {"status": "DRAFT - not approved", "draft": draft.name, "actions": res["actions"],
                    "rejected_by_checker": res["rejected"], "used_fallback": res["fallback"],
                    "next_step": "A named person approves outside the assistant: python3 -m modules.m02_meeting_actions.run "
                                 f"--out {self._rel(self.out)} --approve {self._rel(draft)} --approver \"Your Name\""}
        return self.guard.call("extract_meeting_actions", {"notes": notes}, go)

    @staticmethod
    def _rel(p: Path) -> str:
        try:
            return str(Path(p).resolve().relative_to(ROOT))
        except ValueError:
            return str(p)

    def audit_head(self) -> str:
        return head_hash(self.log.path)
