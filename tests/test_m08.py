"""MCP server (module 08): guard units, the scenario eval, and a real stdio handshake."""
import sys

import pytest

from core.audit import AuditLog, read_log
from core.guard import Guard, Limits, Refused, safe_file

mcp = pytest.importorskip("mcp", reason="pip install 'mcp>=2.3,<3' to test the MCP server")


def test_guard_refuses_tiers_that_could_act():
    g = Guard(AuditLog("/tmp/_g.jsonl"))
    for tier in ("write", "approve", "send", "admin"):
        with pytest.raises(ValueError):
            g.register("x", tier)


def test_guard_budget_and_unknown_tool(tmp_path):
    g = Guard(AuditLog(tmp_path / "a.jsonl"), Limits(session_budget=2, calls_per_minute=99))
    g.register("t", "read")
    g.call("t", {"i": 1}, lambda: 1)
    g.call("t", {"i": 2}, lambda: 2)
    with pytest.raises(Refused) as e:
        g.call("t", {"i": 3}, lambda: 3)
    assert e.value.code == "budget_exhausted"
    with pytest.raises(Refused) as e:
        g.call("nope", {}, lambda: 0)
    assert e.value.code == "unknown_tool"
    codes = [x.get("code") for x in read_log(tmp_path / "a.jsonl") if x["action"] == "tool_refused"]
    assert codes == ["budget_exhausted", "unknown_tool"]


def test_rate_limit_window_slides(tmp_path):
    now = [0.0]
    g = Guard(AuditLog(tmp_path / "a.jsonl"), Limits(calls_per_minute=2), clock=lambda: now[0])
    g.register("t", "read")
    g.call("t", {"i": 1}, lambda: 1)
    g.call("t", {"i": 2}, lambda: 1)
    with pytest.raises(Refused):
        g.call("t", {"i": 3}, lambda: 1)
    now[0] = 61.0
    assert g.call("t", {"i": 4}, lambda: 1) == 1


def test_audit_never_stores_raw_arguments(tmp_path):
    g = Guard(AuditLog(tmp_path / "a.jsonl"))
    g.register("t", "read")
    g.call("t", {"secret_name": "Jane Customer"}, lambda: 1)
    assert "Jane" not in (tmp_path / "a.jsonl").read_text()


@pytest.mark.parametrize("name", ["../x.csv", "/etc/passwd", ".hidden.csv", "a/b.csv", "x.txt", "missing.csv"])
def test_safe_file_refuses(tmp_path, name):
    (tmp_path / "ok.csv").write_text("x")
    with pytest.raises(Refused):
        safe_file(tmp_path, name, (".csv",))


def test_scenario_eval_all_pass():
    from modules.m08_mcp_server.eval.run_eval import run
    failed = [n for n, ok, _ in run() if not ok]
    assert failed == []


def test_stdio_handshake(tmp_path):
    import anyio
    from mcp.client.client import Client
    from mcp.client.stdio import StdioServerParameters
    from modules.m08_mcp_server.tools import ROOT

    async def go():
        p = StdioServerParameters(command=sys.executable, args=["-m", "modules.m08_mcp_server.server"], cwd=str(ROOT),
                                  env={"PMTK_OUT": str(tmp_path)})
        async with Client(p) as c:
            return c.server_info.name, sorted(t.name for t in (await c.list_tools()).tools)

    name, tools = anyio.run(go)
    assert name == "pm-ai-toolkit" and len(tools) == 7
