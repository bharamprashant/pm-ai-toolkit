# Agent contract: module 08, MCP server

| Item | Definition |
|---|---|
| Purpose | Let an AI assistant use the toolkit's agents as tools, to look at program data and prepare drafts |
| Owner | The person who runs the server on their machine (it runs with their file permissions) |
| Inputs | Plain file names from the snapshot and meeting folders; optional as-of date |
| Allowed | List data; compute facts; create DRAFT status reports and DRAFT action lists; read drafts this toolkit made; verify the audit log; run the attack test |
| Not allowed | Approve, send, publish, delete; write to Jira or any system of record; read files outside the two data folders and the drafts folder; register any tool tier other than read or draft (refused in code) |
| Human decisions | Approving a draft (a separate command with a named approver); acting on any REVIEW or CAUTION mark; sending anything |
| Stop conditions | Rate limit (30 a minute), loop guard (same call 4 times in a row), session budget (200 calls), time limit (20 s), bad input; each returns `refused (<code>)` and is logged |
| Data handling | Offline by default: nothing leaves the machine except what the assistant itself sends to its provider. Tool results contain ticket comments and meeting text, so anything in the data folders can reach the assistant's provider. With `PMTK_MCP_LIVE=1`, facts and comments also go to the Anthropic API |
| Logging | One hash-chained line per call in `out/mcp/audit.jsonl`: tool, tier, argument fingerprint, outcome, milliseconds. Drafts are logged with a content fingerprint and `via: mcp` |
| Failure modes known | Limits reset on restart; the time limit cannot kill a stuck thread; no authentication (single local user); the assistant may summarise a draft and drop a REVIEW mark, so the approver reads the draft file itself |
| Review cadence | Re-run `python3 -m modules.m08_mcp_server.eval.run_eval` and `python3 -m core.attacks` after any change to the tools, guard or agents |
