#!/usr/bin/env python
"""P2：把 var/sessions/*.json 的 Free Mode 会话迁入 PostgreSQL 并逐字段对账。

用法（在仓库根目录、项目 venv 内）：
    python scripts/migrate_sessions_to_pg.py --dry-run
    python scripts/migrate_sessions_to_pg.py
    python scripts/migrate_sessions_to_pg.py --dsn postgresql+psycopg2://... --json

行为：
  * 自动执行 migrations/011_p2_research_archive.sql（幂等，可重复跑）。
  * 只扫描 sessions 目录顶层的 *.json；_test_fixtures/ 里的单测 mock 永不导入。
  * 每份快照再经 validate_snapshot() 复核，可疑 mock 直接跳过并打印原因。
  * 真实导入在单事务内完成，随后立刻做 JSON ↔ PG 对账；
    任何不一致都会抛错并回滚，绝不留下「看起来成功」的脏数据。
  * 不生成任何假行情、假票、假收益；DB 不可用 / schema 缺失时明确报错。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from backend.app.config import get_settings  # noqa: E402
from backend.app.storage import session_pg, session_store  # noqa: E402

SCHEMA_FILE = _REPO_ROOT / "migrations" / "011_p2_research_archive.sql"
CHILD_TABLES = (
    "agent_analysis", "debate_messages", "votes", "evidence_packages",
)


def build_engine(dsn: str) -> Engine:
    return create_engine(
        dsn, pool_pre_ping=True, connect_args={"connect_timeout": 5}
    )


def apply_schema(engine: Engine) -> None:
    sql = SCHEMA_FILE.read_text(encoding="utf-8")
    with engine.begin() as conn:
        conn.execute(text(sql))


def table_counts(engine: Engine) -> dict[str, int]:
    with engine.connect() as conn:
        return {
            table: int(conn.execute(text(f"SELECT count(*) FROM {table}")).scalar() or 0)
            for table in (
                "data_snapshots", "agents", "research_sessions", *CHILD_TABLES,
            )
        }


def discover(directory: Path) -> tuple[list[Path], list[Path]]:
    """返回 (候选文件, 被显式排除的 fixture 文件)。"""
    candidates = sorted(directory.glob("*.json"))
    fixtures = sorted((directory / "_test_fixtures").glob("*.json"))
    return candidates, fixtures


def main() -> int:
    parser = argparse.ArgumentParser(
        description="P2: migrate Free Mode session archives into PostgreSQL"
    )
    parser.add_argument(
        "--dsn", default=None,
        help="SQLAlchemy URL；默认读 .env 的 DATABASE_URL / POSTGRES_*",
    )
    parser.add_argument(
        "--sessions-dir", default=None,
        help="会话存档目录；默认 var/sessions/（也可用 FREE_SESSION_DIR）",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="只校验与预览，不执行任何写入",
    )
    parser.add_argument(
        "--json", action="store_true", help="以 JSON 输出机器可读报告",
    )
    args = parser.parse_args()

    dsn = args.dsn or get_settings().sqlalchemy_url
    directory = (
        Path(args.sessions_dir)
        if args.sessions_dir
        else session_store.sessions_dir()
    )
    candidates, fixtures = discover(directory)

    report: dict[str, Any] = {
        "mode": "dry-run" if args.dry_run else "apply",
        "sessions_dir": str(directory),
        "schema": str(SCHEMA_FILE),
        "candidates": [p.name for p in candidates],
        "excluded_fixtures": [p.name for p in fixtures],
        "imported": [],
        "skipped": [],
        "errors": [],
    }

    engine: Engine | None = None
    if not args.dry_run:
        try:
            engine = build_engine(dsn)
            apply_schema(engine)
            report["schema_applied"] = True
        except Exception as exc:  # noqa: BLE001 - 连接失败必须如实呈现
            report["errors"].append(f"数据库不可用 / schema 执行失败：{type(exc).__name__}: {exc}")
            _emit(report, args.json)
            return 2

    for path in candidates:
        try:
            snapshot = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            report["skipped"].append({"file": path.name, "reason": f"文件损坏：{exc}"})
            continue

        problems = session_pg.validate_snapshot(snapshot)
        if problems:
            report["skipped"].append({"file": path.name, "reasons": problems})
            continue

        key = str(snapshot["session_id"])
        if args.dry_run:
            status, source, final = session_pg.resolve_status(snapshot)
            report["imported"].append({
                "file": path.name,
                "dry_run": True,
                "session_key": key,
                "would_write": {
                    "status": status, "source_status": source,
                    "final_decision": final,
                    "records": len(snapshot.get("records") or []),
                    "votes": len(snapshot.get("votes") or []),
                },
            })
            continue

        assert engine is not None
        try:
            with engine.begin() as conn:
                imported = session_pg.import_snapshot(conn, snapshot)
                verification = session_pg.verify_against_snapshot(conn, key, snapshot)
                if not verification["ok"]:
                    # 抛错让 engine.begin() 回滚整个事务，不留半截数据
                    raise RuntimeError(
                        "JSON↔PG 对账失败：" + "；".join(verification["mismatches"])
                    )
            report["imported"].append({
                "file": path.name,
                **imported.as_dict(),
                "verification": verification,
            })
        except Exception as exc:  # noqa: BLE001
            report["errors"].append(
                {"file": path.name, "error": f"{type(exc).__name__}: {exc}"}
            )

    if engine is not None:
        try:
            report["table_counts"] = table_counts(engine)
        except Exception as exc:  # noqa: BLE001
            report["errors"].append(f"统计表行数失败：{type(exc).__name__}: {exc}")
        engine.dispose()

    _emit(report, args.json)
    return 1 if report["errors"] else 0


def _emit(report: dict[str, Any], as_json: bool) -> None:
    if as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
        return
    print(f"=== P2 会话迁移（{report['mode']}）===")
    print(f"存档目录 : {report['sessions_dir']}")
    print(f"Schema   : {report['schema']}")
    print(f"候选文件 : {len(report['candidates'])}  {report['candidates']}")
    print(f"排除夹具 : {len(report['excluded_fixtures'])}  {report['excluded_fixtures']}")
    if report.get("schema_applied"):
        print("Schema   : 011 已执行（幂等）")
    print()
    for item in report["imported"]:
        if item.get("dry_run"):
            print(f"[DRY] {item['session_key']}: {item['would_write']}")
            continue
        counts = item["counts"]
        print(f"[OK ] {item['session_key']}  uuid={item['session_uuid']}")
        print(f"       status={item['decision_status']} (source={item['source_status']}) "
              f"final={item['final_decision']}")
        print(f"       approval_version={item['approval_version']} "
              f"proposal_hash={item['proposal_hash']}")
        print(f"       agents={counts['agents']} analysis={counts['agent_analysis']} "
              f"debate={counts['debate_messages']} votes={counts['votes']} "
              f"evidence={counts['evidence_packages']}")
        print(f"       tokens in/out={item['tokens']['input']}/{item['tokens']['output']}")
        print(f"       对账: {'PASS' if item['verification']['ok'] else 'FAIL'} "
              f"{item['verification']['summary']['original_votes']}")
        for warning in item["warnings"]:
            print(f"       ⚠ {warning}")
    for item in report["skipped"]:
        reasons = item.get("reasons") or [item.get("reason")]
        print(f"[SKIP] {item['file']}: {'; '.join(str(r) for r in reasons)}")
    for item in report["errors"]:
        print(f"[ERR ] {item}")
    if report.get("table_counts"):
        print("\n表行数:", report["table_counts"])
    print(f"\n结果: 导入 {len(report['imported'])} / 跳过 {len(report['skipped'])} "
          f"/ 错误 {len(report['errors'])}")


if __name__ == "__main__":
    raise SystemExit(main())
