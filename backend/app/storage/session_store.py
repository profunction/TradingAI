"""Free Mode 会话落盘（临时方案，非最终架构）。

存在的问题：`_SESSIONS` 是进程内存字典，后端一重启所有研究会话就消失，历史会话无法
回溯 —— 这与「证据必须可审计」直接冲突。本机 PostgreSQL（5433）当前未运行，
所以先用最朴素的方式兜住：把 `_RunState.snapshot()` 写成
`var/sessions/<session_id>.json`，进程启动时读回。

**这是过渡方案，不是目标设计。** 正规做法是把 records / votes / proposal_hash /
dissent 落成关系表（按 session_id + stage + agent_id 建索引），支持按时间、Agent、
阶段检索与跨会话对比，见 docs/DATA_MODEL.md。落盘只做原样回放，不做任何聚合或
推断，避免「读回来和跑出来不一样」。

写入用「临时文件 + 原子替换」，防止进程中断留下半个 JSON。
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

# 仓库根目录：backend/app/storage/session_store.py → 上溯三级
_REPO_ROOT = Path(__file__).resolve().parents[3]


def sessions_dir() -> Path:
    """会话存档目录；可用 FREE_SESSION_DIR 覆盖（测试用）。"""
    configured = os.environ.get("FREE_SESSION_DIR")
    if not configured and os.environ.get("PYTEST_CURRENT_TEST"):
        # 二次防护：即使 conftest 的 fixture 未来被改动，也不允许单测的 mock 会话
        # 悄悄落进生产目录。fail fast 比事后清理可靠。
        raise RuntimeError(
            "pytest 运行期间未设置 FREE_SESSION_DIR；拒绝写入生产存档目录 "
            "var/sessions/，避免 mock 会话污染审计数据（见 tests/conftest.py）"
        )
    target = Path(configured) if configured else _REPO_ROOT / "var" / "sessions"
    target.mkdir(parents=True, exist_ok=True)
    return target


def save(snapshot: Mapping[str, Any]) -> Path:
    """把一份会话快照原子写入磁盘，返回文件路径。"""
    session_id = str(snapshot.get("session_id") or "").strip()
    if not session_id:
        raise ValueError("快照缺少 session_id，拒绝写入")
    # session_id 会拼进文件名，只允许安全字符，防目录穿越
    if not all(char.isalnum() or char in "-_" for char in session_id):
        raise ValueError(f"非法 session_id：{session_id}")

    directory = sessions_dir()
    payload = json.dumps(dict(snapshot), ensure_ascii=False, indent=1)
    handle = tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=directory,
        prefix=f".{session_id}.",
        suffix=".tmp",
        delete=False,
    )
    try:
        with handle as stream:
            stream.write(payload)
        os.replace(handle.name, directory / f"{session_id}.json")
    except Exception:
        Path(handle.name).unlink(missing_ok=True)
        raise
    return directory / f"{session_id}.json"


def load_all() -> list[dict[str, Any]]:
    """读回全部存档；单个文件损坏时跳过，不阻断服务启动。"""
    loaded: list[dict[str, Any]] = []
    for path in sorted(sessions_dir().glob("*.json")):
        try:
            with path.open(encoding="utf-8") as stream:
                data = json.load(stream)
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict) and data.get("session_id"):
            loaded.append(data)
    return loaded


def load_one(session_id: str) -> dict[str, Any] | None:
    path = sessions_dir() / f"{session_id}.json"
    try:
        with path.open(encoding="utf-8") as stream:
            data = json.load(stream)
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None
