# Module 08: pm-ai-toolkit as an MCP server

**In one line:** any AI assistant that speaks MCP (Claude Desktop, Claude Code, other MCP clients) can use the
toolkit's agents as tools, and can only look and draft, never approve, send or write.

## What MCP is, in plain words

MCP (Model Context Protocol) is an open standard plug between AI assistants and systems. One MCP server in front of a
system means any compatible assistant can use it, without a custom integration for each assistant. The protocol says
*how* a tool is called. It does not decide *what the assistant may do*. That part is this module's job, and it is done
in code, outside the model.

## The tools

| Tool | Tier | What it does |
|---|---|---|
| `list_sample_data` | read | Lists the ticket snapshots, meeting notes and drafts the server can use |
| `get_status_facts` | read | Counts per workstream computed by code (no model): done, overdue, blocked, stale, unowned, comments |
| `draft_status_report` | draft | Runs module 01 and writes a `*_DRAFT.md`; returns the approval command for a named person |
| `extract_meeting_actions` | draft | Runs module 02 and writes a `*_DRAFT.md`; every action quotes the notes |
| `read_draft` | read | Reads a draft or final file this toolkit made (nothing else) |
| `verify_audit_log` | read | Checks the hash-chained log for edited or removed lines |
| `run_attack_test` | read | Runs the attack test (a deliberately bad stand-in model) and returns what was blocked or marked |

There is **no** approve, send, publish or Jira-write tool. `core/guard.py` only accepts the tiers `read` and `draft`, so
such a tool cannot be registered by mistake, and a test checks the tool names.

## Guardrails (all in `core/guard.py`, all tested)

| Control | Default | Why |
|---|---|---|
| Least privilege by tier | read and draft only | An assistant can prepare work; a person decides |
| Input sandbox | plain file names from two fixed folders; `.csv` / `.txt` / drafts only | No path tricks (`..`, absolute paths, hidden files) |
| Rate limit | 30 calls a minute | A chatty or looping client cannot hammer the machine |
| Loop guard | the same call more than 3 times in a row is refused | A stuck agent stops instead of repeating itself |
| Session budget | 200 calls, then refuse | Hard stop on runaway use |
| Time limit | 20 s per call | A hung call returns an error instead of hanging the assistant |
| Audit | one hash-chained line per call, allowed or refused, with an argument fingerprint (not the arguments) and milliseconds | Who did what is reconstructable; names typed into a tool are not stored in the log |
| Data, not instructions | server instructions say so; module 01 marks instruction-like comments `CAUTION` and softer-than-rules ratings `REVIEW` | Ticket and meeting text can carry planted instructions |
| Drafts only | every draft says `STATUS: DRAFT - not approved` and returns the approval command | Approval needs a named human, outside the assistant |

Offline rules are used by default (no key, no cost). `PMTK_MCP_LIVE=1` switches the draft tools to the real model.

## Measured

- `python3 -m modules.m08_mcp_server.eval.run_eval`: **22/22 scenarios pass** through a real MCP client (in-memory
  transport, same protocol messages as stdio). It checks the tool list, annotations, drafts, five kinds of bad input,
  the loop guard, rate limit, time limit, that an approve tool does not exist, that every call is logged, that the log
  chain is intact, and that a person can approve the MCP-made draft with the normal command.
- `tests/test_m08.py` also starts the server as a separate process and completes an MCP handshake over stdio
  (protocol version 2026-07-28, Python SDK `mcp` 2.3).

**Connected from Claude on a real machine** on 19 Dec 2026 (Intel MacBook Pro): Claude listed the data, created a
DRAFT report and verified the audit log through the server. Steps in [SETUP.md](SETUP.md).

## Known limits

- The server runs with your file permissions. Run it from a folder that holds only what it should see.
- Rate limit, loop guard and budget live in memory and reset when the server restarts.
- The time limit stops waiting; it cannot kill a stuck Python thread.
- There is no authentication: it is a local server for one person (stdio). A shared or remote server would need OAuth
  and per-user roles; that is idea 10 in the backlog.
- The audit log is tamper-evident, not tamper-proof (see `docs/AI_GOVERNANCE.md` section 4.2).
