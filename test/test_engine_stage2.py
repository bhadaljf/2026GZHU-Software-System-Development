"""3 号第二阶段回归测试。

覆盖投档唯一性、结转与余额守恒，以及 write_results 同 run 幂等落库。
正式小数据与 5 号人工预期的对账由 test/auto/harness.py 承担。
"""

from __future__ import annotations

import sqlite3
import unittest
from pathlib import Path

from src.engine import run_all
from src.store import write_dataset, write_results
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


RULES = {
    "control_line": 600,
    "gradient": {"first_line": 720, "delta": 40},
    "batch_volunteer_limit": {
        "batch1": 1,
        "batch2": 3,
        "batch3": 6,
        "batch4": 6,
    },
}


def make_dataset() -> Dataset:
    return Dataset(
        middle_schools=[
            MiddleSchool("J1", "初中1", "D"),
            MiddleSchool("J2", "初中2", "D"),
        ],
        high_schools=[
            HighSchool("H1", "高中1", "公办", 3),
            HighSchool("H2", "高中2", "公办", 4),
        ],
        students=[
            Student("S1", "甲", "J1", 720, 1),
            Student("S2", "乙", "J1", 690, 1),
            Student("S3", "丙", "J2", 680, 1),
            Student("S4", "丁", "J1", 670, 1),
            Student("S5", "戊", "J2", 660, 1),
        ],
        plans=[
            Plan("P1", 2026, "H1", 1, "self_recruit", 2, 600, 2),
            Plan("P2", 2026, "H1", 2, "quota", 3, 600, 3),
            Plan("P3", 2026, "H1", 3, "unified", 1, 600, 1),
            Plan("P4", 2026, "H2", 4, "unified", 1, 600, 1),
        ],
        quota_plans=[
            QuotaPlan("P2", "J1", 2),
            QuotaPlan("P2", "J2", 1),
        ],
        self_recruit_eligibilities=[
            SelfRecruitEligibility("S1", "H1", "ok", 1),
        ],
        volunteers=[
            Volunteer(2026, "S1", 1, 1, "P1"),
            Volunteer(2026, "S1", 3, 1, "P3"),
            Volunteer(2026, "S2", 2, 1, "P2"),
            Volunteer(2026, "S3", 2, 1, "P2"),
            Volunteer(2026, "S4", 3, 1, "P3"),
            Volunteer(2026, "S5", 4, 1, "P4"),
        ],
        data_version="stage2-fixture",
        seed=20261129,
    )


class EngineStage2Test(unittest.TestCase):
    def test_run_all_is_repeatable_and_conserves_quota(self) -> None:
        dataset = make_dataset()
        first = run_all(dataset, RULES, "RUN-STAGE2")
        second = run_all(dataset, RULES, "RUN-STAGE2")

        self.assertEqual(first.results, second.results)
        self.assertEqual(first.logs, second.logs)
        self.assertEqual(first.carry_logs, second.carry_logs)
        self.assertEqual(first.leftover, second.leftover)
        self.assertEqual(5, len(first.results))
        self.assertEqual(5, len({row["student_id"] for row in first.results}))
        self.assertEqual({"P1": 0, "P2": 0, "P3": 2, "P4": 0}, first.leftover)
        self.assertEqual(
            sum(plan.quota for plan in dataset.plans),
            len(first.results) + sum(first.leftover.values()),
        )

    def test_write_results_is_idempotent(self) -> None:
        conn = sqlite3.connect(":memory:")
        conn.execute("PRAGMA foreign_keys = ON")
        for path in ("db/schema.sql", "db/schema_run.sql", "db/schema_log.sql"):
            conn.executescript(Path(path).read_text(encoding="utf-8"))
        conn.execute(
            "INSERT INTO run "
            "(run_id, year, params_json, data_version, operator, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                "RUN-STAGE2",
                2026,
                "{}",
                "stage2-fixture",
                "3号",
                "2026-11-29T22:00:00",
            ),
        )

        dataset = make_dataset()
        self.assertEqual([], write_dataset(conn, dataset))
        output = run_all(dataset, RULES, "RUN-STAGE2")
        kwargs = {
            "carry_logs": output.carry_logs,
            "leftover": output.leftover,
            "conn": conn,
        }
        first = write_results("RUN-STAGE2", output.results, output.logs, **kwargs)
        second = write_results("RUN-STAGE2", output.results, output.logs, **kwargs)

        self.assertEqual(first, second)
        self.assertEqual(
            5,
            conn.execute(
                "SELECT COUNT(*) FROM admit_result WHERE run_id = ?",
                ("RUN-STAGE2",),
            ).fetchone()[0],
        )
        self.assertEqual(
            2,
            conn.execute(
                "SELECT COUNT(*) FROM carry_log WHERE run_id = ?",
                ("RUN-STAGE2",),
            ).fetchone()[0],
        )
        self.assertEqual(
            output.leftover,
            dict(conn.execute("SELECT plan_id, remaining FROM plan")),
        )
        conn.close()


if __name__ == "__main__":
    unittest.main()

