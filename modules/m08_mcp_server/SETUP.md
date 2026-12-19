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
1. `cd pm-ai-toolkit` and run `python3 -m pip install "mcp>=2.3,<3"`.
   Expected: the install finishes; `python3 -c "import mcp"` prints nothing.
2. Run the scenario eval: `python3 -m modules.m08_mcp_server.eval.run_eval`.
   Expected: `22/22 scenarios passed`. (The SDK also prints `Tool '...' failed` lines for the scenarios that are
   meant to be refused. That is expected.)
3. Find the full path of your Python and of the repo: `which python3` and `pwd`.
4. Add the server to your client.
   **Claude Desktop:** open its MCP config file (Settings, Developer, Edit Config) and add:
   ```json
   {"mcpServers": {"pm-ai-toolkit": {
       "command": "/full/path/to/python3",
       "args": ["-m", "modules.m08_mcp_server.server"],
       "env": {"PYTHONPATH": "/full/path/to/pm-ai-toolkit"}}}}
   ```
   Restart Claude Desktop. Expected: "pm-ai-toolkit" appears in the tools menu with 7 tools.
   **Other MCP clients:** the command is `python3 -m modules.m08_mcp_server.server` with `PYTHONPATH` set to the repo
   folder; the transport is stdio.
5. In a new chat ask: "Using pm-ai-toolkit, list the sample data, then draft the status report for 2026-03-20.csv and
   show me any REVIEW marks." Expected: a draft appears in `out/mcp/` and the assistant shows the approval command.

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
| `refused (bad_input)` | Give a plain file name from `list_sample_data`, not a path |

## 11. Status of this guide
- Steps 1, 2, 5 (through the scenario eval) and 9: **run** on 19 Dec 2026 in a Linux workspace, Python 3.13, `mcp` 2.3.0.
- Starting the server as a separate process and an MCP handshake over stdio: **run** (automated test).
- Step 4 (Claude Desktop or another client on a real machine): **not yet run**. The config shape follows the client's
  documented format but has not been tested here.
- `PMTK_MCP_LIVE=1`: **not run** (no key in the build workspace).
