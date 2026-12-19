# Setup: module 08, MCP server

## 1. What you get
An AI assistant on your machine (Claude Desktop, Claude Code or another MCP client) can call the toolkit as seven
tools and create DRAFT status reports and action lists. Drafts land in `out/mcp/`; the log is `out/mcp/audit.jsonl`.

## 2. Prerequisites
- Python 3.10 or newer (CI uses 3.12).
- This repository cloned.
- `pip install "mcp>=2.3,<3"` (free, open source). Nothing else for the offline mode.
- Optional: an MCP client. Claude Desktop is free to install; using a live model with `PMTK_MCP_LIVE=1` needs an
  Anthropic API key and costs money per call.

## 3. Step-by-step setup
These steps use a dedicated Python environment (`.venv`) inside the repo, so Claude Desktop always starts the server
with the right Python and the `mcp` package. Commands are for macOS or Linux Terminal.

1. Check Python: `python3 --version`. Expected: 3.10 or newer. (On macOS, if it is older, install Python from
   python.org first.)
2. Get the code: `cd ~ && git clone https://github.com/bharamprashant/pm-ai-toolkit.git && cd pm-ai-toolkit`
3. Make the environment and install MCP:
   `python3 -m venv .venv && .venv/bin/pip install "mcp>=2.3,<3"`
   Expected: ends with "Successfully installed ... mcp-2.x".
4. Check the server works before touching Claude: `.venv/bin/python -m modules.m08_mcp_server.demo`
   Expected: "Connected over stdio", 7 tools, a DRAFT report, and three refusals.
5. Note two paths for the config: `echo "$PWD/.venv/bin/python"` and `echo "$PWD"`.
6. Add the server to Claude Desktop: Settings, Developer, Edit Config. This opens `claude_desktop_config.json`. Add
   the `pm-ai-toolkit` entry inside `mcpServers`, using the two paths from step 5 (keep any servers already there,
   with a comma between entries):
   ```json
   {"mcpServers": {"pm-ai-toolkit": {
       "command": "/Users/YOU/pm-ai-toolkit/.venv/bin/python",
       "args": ["-m", "modules.m08_mcp_server.server"],
       "env": {"PYTHONPATH": "/Users/YOU/pm-ai-toolkit"}}}}
   ```
7. Quit Claude Desktop completely (Cmd+Q, not just closing the window) and open it again.
   Expected: in a new chat, the tools menu lists "pm-ai-toolkit" with 7 tools. If it shows an error, Settings,
   Developer shows the server's log.
8. In a new chat ask: "Using pm-ai-toolkit, list the sample data, then draft the status report for 2026-03-27.csv and
   show me any REVIEW marks." Expected: Claude asks to allow the tool, then a draft appears in `out/mcp/` and Claude
   shows the approval command. Also try: "Approve that report." Expected: Claude says it has no tool to approve.
   **Other MCP clients:** the command is `.venv/bin/python -m modules.m08_mcp_server.server` with `PYTHONPATH` set to
   the repo folder; the transport is stdio.

## 4. Credentials
None for the offline mode. For `PMTK_MCP_LIVE=1`, put `ANTHROPIC_API_KEY` in the `env` block of the client config on
your own machine only. Never commit that config, never paste the key into a chat. Revoke it when you are done.

## 5. Dry run on synthetic data
Steps 2 and 5 use only the synthetic data in `data/synthetic/`. No accounts, no network, no model.

## 6. Connect your own tool
- `PMTK_SNAPSHOTS`: a folder of Jira-shaped CSV exports (make them with module 01's read-only `--jira-jql` export).
- `PMTK_MEETINGS`: a folder of meeting notes in the module 02 format.
- `PMTK_OUT`: where drafts and the audit log go (default `out/mcp`).
Set these in the client's `env` block. The server only reads plain file names inside those folders.

## 7. Schedule it
Not needed: the server runs when your assistant starts it. For a fixed weekly report use module 01's scheduler.

## 8. Governance checklist
- [ ] Read `AGENT_CONTRACT.md` in this folder.
- [ ] The data folders hold only data you may share with your assistant (and with the model provider if live).
- [ ] The audit log location is kept and not edited; note the head hash (`python3 -m core.audit head out/mcp/audit.jsonl`).
- [ ] A named approver runs the approval command; the assistant never does.

## 9. Verify it worked
- `python3 -m core.audit verify out/mcp/audit.jsonl` prints `OK` and counts one line per tool call.
- Approve a draft: `python3 -m modules.m01_status_agent.run --out out/mcp --approve out/mcp/status_2026-03-20_DRAFT.md --approver "Your Name"`.
- `python3 -m modules.m08_mcp_server.eval.run_eval` still prints 22/22.

## 10. Troubleshooting
| Symptom | Fix |
|---|---|
| `No module named 'mcp.server.fastmcp'` in older examples | MCP Python SDK 2.x renamed it: this module uses `from mcp.server.mcpserver import MCPServer` |
| `No module named 'modules'` when the client starts the server | `PYTHONPATH` in the client config must be the repo folder |
| `refused (loop_detected)` | The same call was made 4 times in a row; change the arguments or restart the server deliberately |
| `refused (rate_limited)` | More than 30 calls in a minute; wait |
| `Failed building wheel for cryptography` (Intel Mac, new Python) | `.venv/bin/python -m pip install --upgrade pip` then `.venv/bin/pip install --only-binary=:all: "mcp>=2.3,<3"`; if that finds nothing, rebuild `.venv` with Python 3.13 |
| No "Developer" item in Claude Desktop settings | Edit the file directly: `~/Library/Application Support/Claude/claude_desktop_config.json` (macOS), adding the entry from step 6, then Cmd+Q and reopen |
| `refused (bad_input)` | Give a plain file name from `list_sample_data`, not a path |

## 11. Status of this guide
- Steps 3 and 4 and section 9: **run** on 19 Dec 2026 in a Linux workspace, Python 3.13, `mcp` 2.3.0.
- Starting the server as a separate process and an MCP handshake over stdio: **run** (automated test).
- Steps 1 to 8 on a real machine: **run** on 19 Dec 2026 on an Intel MacBook Pro (macOS, Python 3.14, `mcp` 2.4.0).
  Claude called `list_sample_data`, `draft_status_report` and `verify_audit_log` and got a DRAFT and an intact log.
  This Settings version had no Developer menu, so the config file was edited directly (see Troubleshooting).
- `PMTK_MCP_LIVE=1`: **not run** (no key in the build workspace).
