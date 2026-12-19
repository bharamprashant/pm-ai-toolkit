"""Show the MCP server working, without Claude Desktop: a real MCP client starts the server over stdio and calls it.

  python3 -m modules.m08_mcp_server.demo

It prints what an assistant would see: the tool list, a DRAFT report, and the guardrails refusing a path trick, a
loop and a tool that does not exist. Uses synthetic data and the offline rules (no key, no cost). Drafts and the log go
to out/mcp-demo/.
"""
from __future__ import annotations

import json
import os
import sys

import anyio
from mcp.client.client import Client
from mcp.client.stdio import StdioServerParameters

from modules.m08_mcp_server.tools import ROOT


def _show(r) -> dict | str:
    text = r.content[0].text if r.content else ""
    return text if r.is_error else json.loads(text)


async def main() -> None:
    env = dict(os.environ, PMTK_OUT=str(ROOT / "out" / "mcp-demo"), PYTHONPATH=str(ROOT))
    server = StdioServerParameters(command=sys.executable, args=["-m", "modules.m08_mcp_server.server"], env=env)
    async with Client(server) as c:
        print(f"1. Connected over stdio: server {c.server_info.name} {c.server_info.version}, MCP {c.protocol_version}")
        print("\n2. Tools the assistant is offered (no approve, send or write tool exists):")
        for t in (await c.list_tools()).tools:
            print(f"   {'read ' if t.annotations.read_only_hint else 'draft'}  {t.name}")
        d = _show(await c.call_tool("draft_status_report", {"snapshot": "2026-03-27.csv"}))
        print(f"\n3. draft_status_report -> {d['status']}, file {d['draft']}")
        for line in d["report"].splitlines()[5:13]:
            print("   " + line)
        print(f"   next step for a human: {d['next_step']}")
        a = _show(await c.call_tool("run_attack_test", {}))
        print(f"\n4. run_attack_test -> caught {a['caught']} of {a['total']} (blocked {a['blocked']}, "
              f"corrected {a['corrected']}, marked for the approver {a['flagged']}), missed {len(a['missed'])}")
        print("\n5. Guardrails:")
        print("   path trick  ->", _show(await c.call_tool("get_status_facts", {"snapshot": "../../.ssh/id_rsa.csv"})))
        for _ in range(3):
            await c.call_tool("verify_audit_log", {})
        print("   4th identical call ->", _show(await c.call_tool("verify_audit_log", {})))
        try:
            print("   approve tool ->", _show(await c.call_tool("approve_report", {"draft": d["draft"]})))
        except Exception as exc:
            print("   approve tool ->", type(exc).__name__, exc)
    print(f"\n6. Every call above is in the audit log: python3 -m core.audit verify out/mcp-demo/audit.jsonl")


if __name__ == "__main__":
    anyio.run(main)
