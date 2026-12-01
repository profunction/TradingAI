"""pytest 全局隔离：防止测试把 mock 会话写进生产存档目录。

2026-11-30 实测发现 `var/sessions/` 里混进了 7 个单测产生的 mock 会话
（`model_id: mock-a0`、`summary: isolated:a0`、整场耗时 2ms、5 票全 APPROVE）。
原因是 `tests/conftest.py` 原本为空，`session_store.sessions_dir()` 回落到
仓库内的 `var/sessions/`，于是 FakeAgent 跑完的快照被当成真实会话落盘。

修复：每个测试自动获得独立的 `FREE_SESSION_DIR`（tmp_path），并且全局把
`PYTEST_CURRENT_TEST` 存在这一事实暴露给 session_store 做二次防护。
"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def isolate_session_archive(tmp_path, monkeypatch):
    """每个用例一个独立存档目录，测试之间也互不污染。"""
    target = tmp_path / "sessions"
    target.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("FREE_SESSION_DIR", str(target))
    yield target
