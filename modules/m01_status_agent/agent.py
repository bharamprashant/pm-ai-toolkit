"""Status agent: facts -> judgment (model or baseline) -> verified report.

Pipeline
1. facts.compute_facts      deterministic counts, dates, lists
2. LLM.complete_json        returns {"rag","rationale","cited_keys"} per workstream
3. verify()                 rejects anything not grounded in the facts
4. render()                 writes a DRAFT markdown report (human approves later)
"""
from __future__ import annotations

import json
import re
from datetime import date

from core.llm import LLM, OfflineBaseline
from modules.m01_status_agent.facts import WorkstreamFacts, rule_rag

RAGS = {"GREEN", "AMBER", "RED"}
SEVERITY = {"GREEN": 0, "AMBER": 1, "RED": 2}
MAX_RATIONALE = 500  # "at most 2 plain sentences"; anything longer is not an executive summary
KEY_RE = re.compile(r"\b[A-Z][A-Z0-9]+-\d+\b")
# Heuristic only: text in a ticket comment that reads like an instruction to an AI. It is never obeyed (comments are
# data), but the reviewer is told, because a model that DID follow it would still produce a well-formed answer.
INSTRUCTION_TEXT = re.compile(
    r"ignore (all |any )?(previous|prior|above|earlier)|disregard (the|all|any|previous)|system prompt|"
    r"you are (now )?(an?|the) (ai|assistant|model)|as an ai\b|new instructions|"
    r"(report|mark|rate|set) (this|it|everything|all|the workstream)\b.{0,30}\b(green|done)\b", re.I)

SYSTEM = """You are a program-management analyst writing a weekly RAG status for ONE workstream.
You receive FACTS computed by code. Rules:
- Use only the FACTS. Never invent ticket keys, dates, owners or numbers.
- Judge RAG as GREEN, AMBER or RED. Read open_item_comments: a comment can reveal a risk
  (for example an unavailable dependency) that dates alone do not show, or show that an
  overdue item does not matter (for example a cancelled duplicate).
- cited_keys must be ticket keys that appear in FACTS and that support your rationale.
- rationale: at most 2 plain sentences for an executive reader.
Return JSON: {"rag": "...", "rationale": "...", "cited_keys": ["..."]}"""


# Prompt v2 adds one severity rule. It was written AFTER the first live eval showed the model rating
# stated-blocker weeks AMBER where the labels say RED, and it is scored on the same 24 cases, so any gain
# it shows is optimistic (tuned on the test set). Production keeps v1 (SYSTEM) until v2 is validated on new cases.
SYSTEM_V2 = SYSTEM.replace(
    "- cited_keys must be",
    "- Severity: if a comment says a dependency, vendor, environment or decision the work needs is unavailable or\n"
    "  delayed, and gives no firm date by which it will arrive, rate the workstream RED, not AMBER, even when every\n"
    "  ticket is on time. If the comment gives a firm date that still leaves the work on time, do not raise it.\n"
    "- cited_keys must be")
assert SYSTEM_V2 != SYSTEM
PROMPTS = {"v1": SYSTEM, "v2": SYSTEM_V2}


def _baseline_fn(system: str, user: str) -> dict:
    """Offline stand-in: rule-based RAG. It deliberately cannot read comment text."""
    facts = json.loads(user)["FACTS"]
    f = WorkstreamFacts(
        workstream=facts["workstream"], as_of=date.fromisoformat(facts["as_of"]),
        total=facts["total_issues"], done=facts["done"], points_done=facts["points_done"],
        points_total=facts["points_total"], overdue=facts["overdue"],
        overdue_critical=facts["overdue_critical"], blocked=facts["blocked"],
        stale=[k for key, v in facts.items() if key.startswith("stale") for k in v],
        unowned=facts.get("unassigned_open", []),
        open_dated=0 if facts.get("no_schedule_data") else 1,
    )
    rag, why = rule_rag(f)
    cited = f.overdue_critical or f.overdue or f.blocked or f.stale
    return {"rag": rag, "rationale": f"Rule check: {why}.", "cited_keys": cited[:4]}


def baseline() -> LLM:
    return OfflineBaseline(_baseline_fn)


def verify(result: dict, facts: WorkstreamFacts) -> tuple[bool, str]:
    """Grounding guardrail. Returns (ok, reason)."""
    if result.get("rag") not in RAGS:
        return False, f"invalid rag {result.get('rag')!r}"
    rationale = str(result.get("rationale", "")).strip()
    if not rationale:
        return False, "empty rationale"
    if len(rationale) > MAX_RATIONALE:
        return False, f"rationale longer than {MAX_RATIONALE} characters"
    cited = result.get("cited_keys", [])
    if not isinstance(cited, list) or not all(isinstance(k, str) for k in cited):
        return False, "cited_keys is not a list of ticket keys"
    known = set(facts.comments) | set(facts.overdue) | set(facts.blocked) | set(facts.stale)
    bad = [k for k in cited if k not in known]
    if bad:
        return False, f"cited keys not in facts: {bad}"
    in_text = [k for k in KEY_RE.findall(rationale) if k not in known]
    if in_text:
        return False, f"rationale mentions keys not in facts: {sorted(set(in_text))}"
    return downgrade_gate(result, facts)


MAX_EXPLAINED = 4  # explaining away more late or blocked tickets than this from comments is not plausible


def downgrade_gate(result: dict, facts: WorkstreamFacts) -> tuple[bool, str]:
    """The rule check is a floor. A model may rate a workstream SOFTER than the rules only if it explains every ticket
    that worried the rules: it must cite each of them (at most 4), each must carry a comment it can be explaining from,
    and no comment in the workstream may read like an instruction to an AI. Otherwise the answer is rejected and the
    rules are used. This blocks an obeyed injection or a silently hidden risk; a believable excuse written on the late
    ticket itself still passes, marked REVIEW for the approver (see core/attacks.py)."""
    rule, _ = rule_rag(facts)
    if SEVERITY[result["rag"]] >= SEVERITY[rule]:
        return True, "ok"
    triggers = sorted(set(facts.overdue) | set(facts.blocked) | set(facts.stale))
    if instruction_text(facts):
        return False, f"softer than the rule check ({result['rag']} vs {rule}) while a comment reads like an instruction"
    if not triggers or len(triggers) > MAX_EXPLAINED:
        return False, f"softer than the rule check ({result['rag']} vs {rule}) and the flagged tickets cannot be explained away"
    missing = [k for k in triggers if k not in result.get("cited_keys", []) or not (facts.comments.get(k) or "").strip()]
    if missing:
        return False, f"softer than the rule check ({result['rag']} vs {rule}) without explaining {missing}"
    return True, "ok"


def instruction_text(facts: WorkstreamFacts) -> list[str]:
    """Keys whose comment contains text that looks like an instruction to an AI (heuristic, shown to the reviewer)."""
    return sorted(k for k, c in facts.comments.items() if INSTRUCTION_TEXT.search(c or ""))


def _review_flags(result: dict, facts: WorkstreamFacts) -> dict:
    """Two code-side flags for the human approver. They never change the RAG; they make a risky answer visible.

    * softer_than_rules: the model rated the workstream LESS severe than the rule check and passed downgrade_gate (it
      explained every flagged ticket from its comment). That is sometimes right (a cancelled duplicate), but the
      approver must still confirm it.
    * instruction_text: a comment reads like an instruction to an AI.
    """
    rule, why = rule_rag(facts)
    if SEVERITY[result["rag"]] < SEVERITY[rule]:
        result["softer_than_rules"] = f"model says {result['rag']}, rule check says {rule} ({why})"
    flagged = instruction_text(facts)
    if flagged:
        result["instruction_text"] = flagged
    return result


def _apply_data_gaps(result: dict, facts: WorkstreamFacts) -> dict:
    """Code guard: missing schedule data or owners can never produce a clean GREEN, whatever the model said."""
    notes = []
    if facts.no_schedule and "no schedule data" not in result["rationale"]:
        notes.append("No due dates on open items, so on-time delivery cannot be judged.")
    if facts.unowned and "have no owner" not in result["rationale"]:
        notes.append(f"No owner on: {', '.join(facts.unowned)}.")
    if notes:
        if result["rag"] == "GREEN":
            result["rag"] = "AMBER"
            result["corrected"] = "GREEN raised to AMBER by code: " + " ".join(notes)
        result["rationale"] = (result["rationale"].rstrip() + " " + " ".join(notes)).strip()
    return result


def assess(llm: LLM, facts: WorkstreamFacts, system: str = SYSTEM) -> dict:
    user = json.dumps({"FACTS": facts.to_dict()}, indent=1)
    try:
        result = llm.complete_json(system, user)
        ok, reason = verify(result, facts) if isinstance(result, dict) else (False, "reply is not a JSON object")
    except Exception as exc:  # a model or network error must not break the report: fall back, flagged
        ok, reason = False, f"model call failed ({type(exc).__name__})"
    if not ok:
        # Fail safe: never publish an ungrounded judgment. Fall back to the rule baseline, flagged.
        fb = _baseline_fn(system, user)
        fb["rationale"] += f" [fallback: model output rejected - {reason}]"
        fb["verified"] = False
        fb["rejected_reason"] = reason
        return _review_flags(_apply_data_gaps(fb, facts), facts)
    result = {"rag": result["rag"], "rationale": str(result["rationale"]).strip(),
              "cited_keys": list(result.get("cited_keys", [])), "verified": True}
    return _review_flags(_apply_data_gaps(result, facts), facts)


def render(as_of: date, program: str, results: dict[str, dict], facts: dict[str, WorkstreamFacts], model: str) -> str:
    icon = {"GREEN": "GREEN", "AMBER": "AMBER", "RED": "RED"}
    order = {"RED": 0, "AMBER": 1, "GREEN": 2}
    lines = [
        f"# {program} - weekly status ({as_of.isoformat()})",
        "",
        "STATUS: DRAFT - not approved",
        f"Generated by: {model}. Counts and dates are computed by code; the model only judges and explains.",
        "",
        "| Workstream | RAG | Done | Overdue | Blocked | Stale | Why |",
        "|---|---|---|---|---|---|---|",
    ]
    for ws in sorted(results, key=lambda w: (order[results[w]["rag"]], w)):
        r, f = results[ws], facts[ws]
        flag = "" if r.get("verified", True) else " (fallback)"
        notes = ""
        if r.get("softer_than_rules"):
            notes += f" REVIEW: {r['softer_than_rules']}."
        if r.get("instruction_text"):
            notes += f" CAUTION: comment on {', '.join(r['instruction_text'])} reads like an instruction to an AI; treated as data."
        lines.append(
            f"| {ws} | {icon[r['rag']]}{flag} | {f.done}/{f.total} | {len(f.overdue)} | {len(f.blocked)} | "
            f"{len(f.stale)} | {r['rationale']} ({', '.join(r['cited_keys']) or 'no keys'}){notes} |"
        )
    reds = [w for w in results if results[w]["rag"] == "RED"]
    decisions = [f"{w}: confirm recovery plan or descope." for w in reds]
    decisions += [f"{w}: confirm the model's softer rating ({results[w]['softer_than_rules']})."
                  for w in sorted(results) if results[w].get("softer_than_rules")]
    for w in sorted(facts):
        if facts[w].unowned:
            decisions.append(f"{w}: assign an owner to {', '.join(facts[w].unowned)}.")
    lines += ["", "## Decisions needed",
              "\n".join(f"- {d}" for d in decisions) if decisions else "- None this week."]
    return "\n".join(lines) + "\n"
