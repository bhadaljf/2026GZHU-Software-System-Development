"""把 db/seed_small.sql 的固定小数据转成 data/small/dataset.json。

用法：
    python test/auto/sql_to_json.py
    python test/auto/sql_to_json.py --sql db/seed_small.sql --out data/small/dataset.json

脚本不依赖 3 号引擎；只用 SQLite 执行 schema.sql + seed_small.sql，再把查询结果
组装成 src/types.py 中 Dataset 的 JSON 形状。生成后会立即用 validate() 自检。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.types import (
    Dataset,
    HighSchool,
    MiddleSchool,
    Plan,
    QuotaPlan,
    SelfRecruitEligibility,
    Student,
    Volunteer,
)
from src.validate import validate


def query_rows(conn: sqlite3.Connection, sql: str) -> list[dict[str, Any]]:
    conn.row_factory = sqlite3.Row
    return [dict(row) for row in conn.execute(sql).fetchall()]


def build_raw(schema_path: Path, seed_path: Path) -> dict[str, Any]:
    schema = schema_path.read_text(encoding="utf-8")
    seed = seed_path.read_text(encoding="utf-8")

    conn = sqlite3.connect(":memory:")
    try:
        conn.executescript(schema)
        conn.executescript(seed)
        raw = {
            "middle_schools": query_rows(
                conn,
                "SELECT school_id, name, district FROM middle_school ORDER BY school_id",
            ),
            "high_schools": query_rows(
                conn,
                "SELECT school_id, name, type, recruit_batch FROM high_school ORDER BY school_id",
            ),
            "students": query_rows(
                conn,
                "SELECT student_id, name, junior_school_id, score, tie_seq "
                "FROM student ORDER BY student_id",
            ),
            "plans": query_rows(
                conn,
                "SELECT plan_id, year, high_school_id, batch, category, quota, "
                "control_line, remaining FROM plan ORDER BY plan_id",
            ),
            "quota_plans": query_rows(
                conn,
                "SELECT plan_id, junior_school_id, quota FROM quota_plan "
                "ORDER BY plan_id, junior_school_id",
            ),
            "self_recruit_eligibilities": query_rows(
                conn,
                "SELECT student_id, high_school_id, status, rank "
                "FROM self_recruit_eligibility ORDER BY high_school_id, rank",
            ),
            "volunteers": query_rows(
                conn,
                "SELECT year, student_id, batch, seq, plan_id FROM volunteer "
                "ORDER BY year, student_id, batch, seq",
            ),
            "data_version": "small-seed_small",
            "seed": 20261119,
        }
    finally:
        conn.close()

    # 结构化类型检查：失败时直接抛异常，避免把坏 JSON 写到磁盘。
    dataset = Dataset(
        middle_schools=[MiddleSchool(**row) for row in raw["middle_schools"]],
        high_schools=[HighSchool(**row) for row in raw["high_schools"]],
        students=[Student(**row) for row in raw["students"]],
        plans=[Plan(**row) for row in raw["plans"]],
        quota_plans=[QuotaPlan(**row) for row in raw["quota_plans"]],
        self_recruit_eligibilities=[
            SelfRecruitEligibility(**row)
            for row in raw["self_recruit_eligibilities"]
        ],
        volunteers=[Volunteer(**row) for row in raw["volunteers"]],
        data_version=raw["data_version"],
        seed=raw["seed"],
    )
    issues = [issue for issue in validate(dataset) if issue.level == "error"]
    if issues:
        detail = "; ".join(
            f"{issue.table}:{issue.key} {issue.message}" for issue in issues
        )
        raise ValueError(f"seed_small.sql 生成的数据未通过 validate：{detail}")
    return raw


def write_json(raw: dict[str, Any], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(raw, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="seed_small.sql -> data/small/dataset.json")
    parser.add_argument("--sql", default=str(ROOT / "db" / "seed_small.sql"))
    parser.add_argument("--schema", default=str(ROOT / "db" / "schema.sql"))
    parser.add_argument("--out", default=str(ROOT / "data" / "small" / "dataset.json"))
    args = parser.parse_args()

    sql_path = Path(args.sql)
    schema_path = Path(args.schema)
    out_path = Path(args.out)
    if not sql_path.is_file():
        raise FileNotFoundError(f"找不到 SQL：{sql_path}")
    if not schema_path.is_file():
        raise FileNotFoundError(f"找不到 schema：{schema_path}")

    raw = build_raw(schema_path, sql_path)
    write_json(raw, out_path)

    print(f"wrote {out_path}")
    print(
        "counts: "
        f"middle_schools={len(raw['middle_schools'])} "
        f"high_schools={len(raw['high_schools'])} "
        f"students={len(raw['students'])} "
        f"plans={len(raw['plans'])} "
        f"quota_plans={len(raw['quota_plans'])} "
        f"eligibility={len(raw['self_recruit_eligibilities'])} "
        f"volunteers={len(raw['volunteers'])}"
    )
    print(
        "ids: "
        f"middle={[row['school_id'] for row in raw['middle_schools']]} "
        f"high={[row['school_id'] for row in raw['high_schools']]} "
        f"students={[row['student_id'] for row in raw['students']]} "
        f"plans={[row['plan_id'] for row in raw['plans']]}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
