"""Guardrails for any agent-facing tool surface (used by the MCP server, module 08).

The MCP protocol says how an assistant calls a tool. It does not decide what the assistant may do. That is this
file's job, and it is enforced in code, outside the model:

  * a tool registry with a permission tier per tool: "read" (looks only) or "draft" (writes a DRAFT file that a
    named person must approve outside the assistant). There is no "approve", "send" or "write to Jira" tier, so
    no such tool can be registered (`register` refuses unknown tiers)
  * input sandboxing: file arguments are plain names checked against a fixed folder and allowed extensions
  * a rate limit (calls per minute, sliding window)
  * a loop guard: the same tool with the same arguments more than N times in a row is refused, and so is a session
    that goes over its total call budget (a runaway agent stops instead of spending)
  * a time limit per call
  * one audit line per call, allowed or refused, in the same hash-chained log as the rest of the toolkit (it stores
    a fingerprint of the arguments, not the arguments)

Limits, stated plainly: the time limit stops waiting but cannot kill a stuck Python thread; the rate limit and
loop guard live in memory and reset when the server restarts; the server runs as you, so file-system permissions
are yours.
"""
from __future__ import annotations

import json
import re
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from core.audit import AuditLog, fingerprint

TIERS = {"read", "draft"}
SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}$")


class Refused(Exception):
    """A guard said no. `code` is stable (for tests and dashboards); the message is for the person."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass
class Limits:
    calls_per_minute: int = 30
    session_budget: int = 200
    max_identical_in_a_row: int = 3
    timeout_s: float = 20.0


@dataclass
class Guard:
    audit: AuditLog
    limits: Limits = field(default_factory=Limits)
    clock: Callable[[], float] = time.monotonic
    actor: str = "mcp-client"
    _tools: dict[str, str] = field(default_factory=dict)
    _recent: deque = field(default_factory=deque)
    _last: tuple[str, str] | None = None
    _repeat: int = 0
    _total: int = 0
    _pool: ThreadPoolExecutor = field(default_factory=lambda: ThreadPoolExecutor(max_workers=4))

    def register(self, name: str, tier: str) -> None:
        if tier not in TIERS:
            raise ValueError(f"tier {tier!r} is not allowed; allowed: {sorted(TIERS)}")
        self._tools[name] = tier

    @property
    def tools(self) -> dict[str, str]:
        return dict(self._tools)

    def _check(self, name: str, args_fp: str) -> None:
        if name not in self._tools:
            raise Refused("unknown_tool", f"tool {name!r} is not registered")
        now = self.clock()
        while self._recent and now - self._recent[0] >= 60:
            self._recent.popleft()
        if len(self._recent) >= self.limits.calls_per_minute:
            raise Refused("rate_limited", f"more than {self.limits.calls_per_minute} calls a minute; wait and retry")
        if self._total >= self.limits.session_budget:
            raise Refused("budget_exhausted", f"session call budget of {self.limits.session_budget} is used up; "
                                              "restart the server deliberately if more is needed")
        same = self._last == (name, args_fp)
        if same and self._repeat >= self.limits.max_identical_in_a_row:
            raise Refused("loop_detected", f"{name} was called with the same arguments "
                                           f"{self.limits.max_identical_in_a_row} times in a row; the answer will not change")

    def call(self, name: str, args: dict[str, Any], fn: Callable[[], Any]) -> Any:
        args_fp = fingerprint(json.dumps(args, sort_keys=True, default=str))
        start = self.clock()
        try:
            self._check(name, args_fp)
        except Refused as exc:
            self.audit.record(self.actor, "tool_refused", tool=name, args_sha=args_fp, code=exc.code)
            raise
        same = self._last == (name, args_fp)
        self._repeat = self._repeat + 1 if same else 1
        self._last = (name, args_fp)
        self._recent.append(start)
        self._total += 1
        future = self._pool.submit(fn)
        try:
            result = future.result(timeout=self.limits.timeout_s)
        except FutureTimeout:
            self.audit.record(self.actor, "tool_refused", tool=name, args_sha=args_fp, code="timeout")
            raise Refused("timeout", f"{name} took longer than {self.limits.timeout_s:g} s and was abandoned") from None
        except Refused as exc:
            self.audit.record(self.actor, "tool_refused", tool=name, args_sha=args_fp, code=exc.code)
            raise
        except Exception as exc:
            self.audit.record(self.actor, "tool_error", tool=name, args_sha=args_fp, error=type(exc).__name__)
            raise Refused("tool_error", f"{name} failed: {exc}") from None
        ms = int((self.clock() - start) * 1000)
        self.audit.record(self.actor, "tool_call", tool=name, tier=self._tools[name], args_sha=args_fp, ms=ms)
        return result


def safe_file(folder: Path, name: str, suffixes: tuple[str, ...]) -> Path:
    """Resolve a plain file name inside `folder`. Paths, '..', hidden files and other extensions are refused."""
    if not isinstance(name, str) or not SAFE_NAME.match(name) or ".." in name:
        raise Refused("bad_input", "give a plain file name from list_sample_data (no folders or '..')")
    if not name.endswith(suffixes):
        raise Refused("bad_input", f"file must end with {' or '.join(suffixes)}")
    path = (folder / name).resolve()
    if path.parent != folder.resolve() or not path.is_file():
        raise Refused("not_found", f"{name} is not in the allowed folder")
    return path
