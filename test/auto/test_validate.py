"""c06 异常输入验证：不跑引擎，直接验证 2 号 validate() 的 Issue 拦截。

用法：
    python test/auto/test_validate.py
"""
from __future__ import annotations

import copy
import sys
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.gen_data import load_dataset
from src.types import Dataset, Plan, Student, Volunteer
from src.validate import validate

DATA_DIR = ROOT / "data" / "small"


def check(name: str, mutate: Callable[[Dataset], None], table: str, text: str) -> bool:
    dataset = copy.deepcopy(load_dataset(str(DATA_DIR)))
    mutate(dataset)
    issues = [issue for issue in validate(dataset) if issue.level == "error"]
    hit = any(issue.table == table and text in issue.message for issue in issues)
    print(f"[{'PASS' if hit else 'FAIL'}] {name}: issues={len(issues)}")
    if not hit:
        for issue in issues:
            print(f"       {issue.table}:{issue.key} {issue.message}")
    return hit


def main() -> int:
    results: list[bool] = []

    def duplicate_student(ds: Dataset) -> None:
        ds.students.append(copy.deepcopy(ds.students[0]))

    def bad_plan(ds: Dataset) -> None:
        ds.volunteers[0].plan_id = "P99"

    def bad_score(ds: Dataset) -> None:
        ds.students[0].score = -1

    def duplicate_tie(ds: Dataset) -> None:
        ds.students[1].score = ds.students[0].score
        ds.students[1].tie_seq = ds.students[0].tie_seq

    def duplicate_volunteer(ds: Dataset) -> None:
        ds.volunteers.append(copy.deepcopy(ds.volunteers[0]))

    def duplicate_rank(ds: Dataset) -> None:
        for item in ds.self_recruit_eligibilities:
            if item.high_school_id == "H01" and item.student_id == "S01":
                item.rank = 1
                return
        raise AssertionError("找不到 H01/S01 资格记录")

    def negative_quota(ds: Dataset) -> None:
        next(plan for plan in ds.plans if plan.plan_id == "P01").quota = -1

    def over_quota(ds: Dataset) -> None:
        ds.quota_plans[0].quota = 999

    results.append(check("E01 重复考生", duplicate_student, "student", "重复考生"))
    results.append(check("E02 不存在的计划", bad_plan, "volunteer", "plan_id不存在"))
    results.append(check("E03 负数分数", bad_score, "student", "非法分数"))
    results.append(check("E04 重复同分序号", duplicate_tie, "student", "重复tie_seq"))
    results.append(check("E05 重复志愿", duplicate_volunteer, "volunteer", "重复志愿记录"))
    results.append(check("E06 重复自招排名", duplicate_rank, "self_recruit_eligibility", "重复考核rank"))
    results.append(check("E07 负数计划名额", negative_quota, "plan", "计划名额非法"))
    results.append(check("E08 子计划超额", over_quota, "quota_plan", "名额分配子计划合计"))

    # GAP-01 已由 W3-09 修复；这里用独立断言保留回归。
    ds = copy.deepcopy(load_dataset(str(DATA_DIR)))
    ds.quota_plans[0].quota = 999
    gap1_issues = [issue for issue in validate(ds) if issue.level == "error"]
    gap1_fixed = len(gap1_issues) > 0
    print(f"[{'PASS' if gap1_fixed else 'FAIL'}] GAP-01 子计划超额已修复: issues={len(gap1_issues)}")
    results.append(gap1_fixed)

    # GAP-02 尚未修复，只报告，不伪装成 PASS。
    ds = copy.deepcopy(load_dataset(str(DATA_DIR)))
    ds.plans.append(copy.deepcopy(ds.plans[0]))
    dup_plan_issues = [issue for issue in validate(ds) if issue.level == "error"]
    print(f"[GAP] GAP-02 重复计划主键未拦截: issues={len(dup_plan_issues)}")

    passed = sum(1 for item in results if item)
    print(f"\nSUMMARY validate_test={passed}/{len(results)} PASS; known_gaps=1")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
