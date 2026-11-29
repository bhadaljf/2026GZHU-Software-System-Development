"""5 号对账 harness：读取 test/cases/*/expected.json，调用 3 号引擎并逐字段对比。

不写数据库、不 commit、不 push。第一轮只跑 test/cases 下已经有人工预期的核心用例。
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.config import load_rules
from src.engine.runner import run_all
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

CASES_DIR = ROOT / "test" / "cases"
CASE_ORDER = ["c02", "c03", "c04", "c05", "c08", "c10"]

# 与 test/cases/README.md 一致的固定数据；每个 case 只启用自己的志愿。
MIDDLE_SCHOOLS = [
    {"school_id": "J1", "name": "初中一", "district": "A区"},
    {"school_id": "J2", "name": "初中二", "district": "B区"},
]
HIGH_SCHOOLS = [
    {"school_id": "A", "name": "A高中", "type": "demo", "recruit_batch": 3},
    {"school_id": "B", "name": "B高中", "type": "demo", "recruit_batch": 3},
    {"school_id": "C", "name": "C高中", "type": "normal", "recruit_batch": 4},
    {"school_id": "D", "name": "D高中", "type": "normal", "recruit_batch": 3},
]
STUDENTS = [
    {"student_id": "S01", "name": "陈一帆", "junior_school_id": "J1", "score": 720, "tie_seq": 1},
    {"student_id": "S02", "name": "李若彤", "junior_school_id": "J1", "score": 719, "tie_seq": 2},
    {"student_id": "S03", "name": "王梓涵", "junior_school_id": "J2", "score": 710, "tie_seq": 3},
    {"student_id": "S04", "name": "张浩然", "junior_school_id": "J1", "score": 700, "tie_seq": 4},
    {"student_id": "S05", "name": "刘思远", "junior_school_id": "J2", "score": 700, "tie_seq": 5},
    {"student_id": "S06", "name": "陈雨桐", "junior_school_id": "J1", "score": 699, "tie_seq": 6},
    {"student_id": "S07", "name": "黄子轩", "junior_school_id": "J2", "score": 690, "tie_seq": 7},
    {"student_id": "S08", "name": "周芷晴", "junior_school_id": "J1", "score": 681, "tie_seq": 8},
    {"student_id": "S09", "name": "吴俊杰", "junior_school_id": "J2", "score": 680, "tie_seq": 9},
    {"student_id": "S10", "name": "徐嘉怡", "junior_school_id": "J1", "score": 679, "tie_seq": 10},
    {"student_id": "S11", "name": "孙铭泽", "junior_school_id": "J2", "score": 670, "tie_seq": 11},
    {"student_id": "S12", "name": "马晓彤", "junior_school_id": "J1", "score": 660, "tie_seq": 12},
    {"student_id": "S13", "name": "朱柏宇", "junior_school_id": "J2", "score": 690, "tie_seq": 13},
    {"student_id": "S14", "name": "胡欣妍", "junior_school_id": "J1", "score": 640, "tie_seq": 14},
    {"student_id": "S15", "name": "郭子豪", "junior_school_id": "J2", "score": 659, "tie_seq": 15},
    {"student_id": "S16", "name": "何佳宁", "junior_school_id": "J1", "score": 600, "tie_seq": 16},
    {"student_id": "S17", "name": "高远", "junior_school_id": "J2", "score": 599, "tie_seq": 17},
    {"student_id": "S18", "name": "林诗雅", "junior_school_id": "J1", "score": 710, "tie_seq": 18},
    {"student_id": "S19", "name": "罗一鸣", "junior_school_id": "J2", "score": 700, "tie_seq": 19},
    {"student_id": "S20", "name": "梁楚乔", "junior_school_id": "J1", "score": 680, "tie_seq": 20},
]
PLANS = [
    {"plan_id": "A-Z1", "high_school_id": "A", "batch": 1, "category": "self_recruit", "quota": 1, "control_line": 680},
    {"plan_id": "A-Q-J1", "high_school_id": "A", "batch": 2, "category": "quota", "quota": 3, "control_line": 600},
    {"plan_id": "A-Q-J2", "high_school_id": "A", "batch": 2, "category": "quota", "quota": 2, "control_line": 600},
    {"plan_id": "A-T", "high_school_id": "A", "batch": 3, "category": "unified", "quota": 4, "control_line": 600},
    {"plan_id": "B-Z1", "high_school_id": "B", "batch": 1, "category": "self_recruit", "quota": 1, "control_line": 660},
    {"plan_id": "B-Q-J1", "high_school_id": "B", "batch": 2, "category": "quota", "quota": 2, "control_line": 600},
    {"plan_id": "B-Q-J2", "high_school_id": "B", "batch": 2, "category": "quota", "quota": 3, "control_line": 600},
    {"plan_id": "B-T", "high_school_id": "B", "batch": 3, "category": "unified", "quota": 4, "control_line": 600},
    {"plan_id": "C-T", "high_school_id": "C", "batch": 4, "category": "unified", "quota": 1, "control_line": 600},
    {"plan_id": "D-T", "high_school_id": "D", "batch": 3, "category": "unified", "quota": 1, "control_line": 600},
]
QUOTA_PLANS = [
    {"plan_id": "A-Q-J1", "junior_school_id": "J1", "quota": 3},
    {"plan_id": "A-Q-J2", "junior_school_id": "J2", "quota": 2},
    {"plan_id": "B-Q-J1", "junior_school_id": "J1", "quota": 2},
    {"plan_id": "B-Q-J2", "junior_school_id": "J2", "quota": 3},
]

# (student_id, batch, seq, plan_id)
VOLUNTEERS: dict[str, list[tuple[str, int, int, str]]] = {
    "c02": [
        ("S01", 2, 1, "B-Q-J1"),
        ("S02", 2, 1, "B-Q-J1"),
        ("S18", 2, 1, "B-Q-J1"),
        ("S18", 2, 2, "A-Q-J1"),
        ("S04", 2, 1, "A-Q-J1"),
        ("S06", 2, 1, "A-Q-J1"),
        ("S20", 2, 1, "A-Q-J1"),
    ],
    "c03": [
        ("S04", 2, 1, "A-Q-J2"),
        ("S05", 2, 1, "A-Q-J2"),
        ("S07", 2, 1, "A-Q-J2"),
        ("S19", 2, 1, "A-Q-J2"),
    ],
    "c04": [
        ("S01", 3, 2, "D-T"),
        ("S02", 3, 1, "D-T"),
        ("S02", 3, 2, "A-T"),
        ("S09", 4, 2, "C-T"),
        ("S10", 4, 1, "C-T"),
        ("S16", 3, 2, "B-T"),
        ("S17", 3, 1, "B-T"),
    ],
    "c05": [
        ("S10", 1, 1, "A-Z1"),
        ("S18", 1, 1, "A-Z1"),
        ("S03", 1, 1, "A-Z1"),
        ("S04", 1, 1, "A-Z1"),
        ("S20", 1, 1, "B-Z1"),
        ("S11", 1, 1, "B-Z1"),
        ("S15", 1, 1, "B-Z1"),
        ("S07", 1, 1, "B-Z1"),
    ],
    "c08": [
        ("S04", 2, 1, "A-Q-J1"),
        ("S12", 2, 1, "B-Q-J1"),
        ("S13", 3, 1, "A-T"),
    ],
    "c10": [
        ("S01", 3, 1, "D-T"),
        ("S04", 3, 1, "A-T"),
        ("S08", 3, 1, "A-T"),
        ("S18", 3, 1, "D-T"),
        ("S18", 3, 2, "A-T"),
    ],
}

# c05 的资格表；不在列表中的考生没有资格记录。
ELIGIBILITY: dict[str, list[tuple[str, str, str, int]]] = {
    "c05": [
        ("S10", "A", "ok", 1),
        ("S18", "A", "ok", 2),
        ("S03", "A", "ok", 3),
        ("S15", "B", "ok", 1),
        ("S20", "B", "ok", 2),
        ("S11", "B", "ok", 3),
    ],
}


@dataclass
class Diff:
    kind: str
    path: str
    expected: Any
    actual: Any
    note: str = ""


@dataclass
class CaseResult:
    case_id: str
    ok: bool
    data_ok: bool
    diffs: list[Diff] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error: str | None = None
    admissions: int = 0
    balances: int = 0
    stats: int = 0


def build_dataset(case_id: str) -> Dataset:
    plans = [
        Plan(year=2026, remaining=int(row["quota"]), **row)
        for row in PLANS
    ]
    students = [Student(**row) for row in STUDENTS]
    volunteers = [
        Volunteer(year=2026, student_id=sid, batch=batch, seq=seq, plan_id=plan_id)
        for sid, batch, seq, plan_id in VOLUNTEERS[case_id]
    ]
    eligibility = [
        SelfRecruitEligibility(student_id=sid, high_school_id=hs, status=status, rank=rank)
        for sid, hs, status, rank in ELIGIBILITY.get(case_id, [])
    ]
    return Dataset(
        middle_schools=[MiddleSchool(**row) for row in MIDDLE_SCHOOLS],
        high_schools=[HighSchool(**row) for row in HIGH_SCHOOLS],
        students=students,
        plans=plans,
        quota_plans=[QuotaPlan(**row) for row in QUOTA_PLANS],
        self_recruit_eligibilities=eligibility,
        volunteers=volunteers,
        data_version=f"small-{case_id}",
        seed=20261119,
    )


def rules_for(expected: dict) -> dict:
    rules = load_rules()
    rules["control_line"] = int(expected["params"]["L"])
    rules["gradient"] = {
        "first_line": int(expected["params"]["G1"]),
        "delta": int(expected["params"]["delta"]),
    }
    return rules


def _normalise_admissions(rows: list[dict], scope: str) -> list[dict]:
    """把 admissions 统一成可比较形状。

    docs/00 §2.3 的 admit_order 是“该计划内”的顺序；第 1 阶段 expected.json
    里用的是全局顺序。默认把它规范化为计划内顺序，避免把契约口径差异误报
    成引擎排序错误；调用 --order-scope global 可关闭规范化。
    """
    ordered = sorted(
        rows,
        key=lambda row: (str(row["plan_id"]), int(row["admit_order"]), str(row["student_id"])),
    )
    counter: Counter[str] = Counter()
    out: list[dict] = []
    for row in ordered:
        plan_id = str(row["plan_id"])
        counter[plan_id] += 1
        out.append(
            {
                "student_id": str(row["student_id"]),
                "plan_id": plan_id,
                "batch": int(row["batch"]),
                "vol_seq": int(row.get("vol_seq", row.get("volunteer_no"))),
                "admit_order": counter[plan_id] if scope == "per_plan" else int(row["admit_order"]),
            }
        )
    return sorted(out, key=lambda row: (row["plan_id"], row["admit_order"], row["student_id"]))


def _actual_admissions(output: Any, scope: str) -> list[dict]:
    rows = [
        {
            "student_id": str(item["student_id"]),
            "plan_id": str(item["plan_id"]),
            "batch": int(item["batch"]),
            "vol_seq": int(item["volunteer_no"]),
            "admit_order": int(item["admit_order"]),
        }
        for item in output.results
    ]
    return _normalise_admissions(rows, scope)


def _compare_dict_rows(
    diffs: list[Diff],
    *,
    label: str,
    expected_rows: list[dict],
    actual_rows: list[dict],
    keys: list[str],
) -> None:
    expected_by_key = {str(row[keys[0]]): row for row in expected_rows}
    actual_by_key = {str(row[keys[0]]): row for row in actual_rows}
    if len(expected_rows) != len(actual_rows):
        diffs.append(Diff("DATA", f"{label}.count", len(expected_rows), len(actual_rows)))
    for key in sorted(set(expected_by_key) | set(actual_by_key)):
        exp = expected_by_key.get(key)
        act = actual_by_key.get(key)
        if exp is None:
            diffs.append(Diff("DATA", f"{label}[{key}]", None, act, "实际多出该计划"))
            continue
        if act is None:
            diffs.append(Diff("DATA", f"{label}[{key}]", exp, None, "实际缺少该计划"))
            continue
        for field in keys[1:]:
            if exp.get(field) != act.get(field):
                diffs.append(
                    Diff("DATA", f"{label}[{key}].{field}", exp.get(field), act.get(field))
                )


def _actual_balances(output: Any, expected: dict) -> list[dict]:
    initial = {row["plan_id"]: int(row["quota"]) for row in PLANS}
    carry_in: dict[str, int] = defaultdict(int)
    for log in output.carry_logs:
        carry_in[str(log["to_plan_id"])] += int(log["amount"])
    admitted: Counter[str] = Counter(str(item["plan_id"]) for item in output.results)
    rows = []
    for plan_id in [row["plan_id"] for row in expected["expected_balances"]]:
        begin = initial[plan_id]
        received = carry_in.get(plan_id, 0)
        took = admitted.get(plan_id, 0)
        remaining = int(output.leftover.get(plan_id, 0))
        rows.append(
            {
                "plan_id": plan_id,
                "initial": begin,
                "carry_in": received,
                "carry_out": begin + received - took - remaining,
                "admitted": took,
                "remaining": remaining,
            }
        )
    return rows


def _actual_stats(output: Any, expected: dict) -> list[dict]:
    by_plan: dict[str, list[dict]] = defaultdict(list)
    for item in output.results:
        by_plan[str(item["plan_id"])].append(item)
    rows = []
    for expected_row in expected["expected_stats"]:
        plan_id = expected_row["plan_id"]
        items = by_plan.get(plan_id, [])
        if not items:
            rows.append(
                {
                    "plan_id": plan_id,
                    "min_score": "无",
                    "last_student": "无",
                    "last_score": "无",
                    "last_vol_seq": None,
                }
            )
            continue
        last = max(items, key=lambda item: (int(item["admit_order"]), str(item["student_id"])))
        rows.append(
            {
                "plan_id": plan_id,
                "min_score": min(int(item["score"]) for item in items),
                "last_student": str(last["student_id"]),
                "last_score": int(last["score"]),
                "last_vol_seq": int(last["volunteer_no"]),
            }
        )
    return rows


REASON_MAP = {
    "PLAN_FULL": "R02",
    "RANK_BEYOND_QUOTA": "R02",
    "BELOW_L": "R01",
    "BELOW_PLAN_CONTROL": "R01",
    "NOT_IN_QUALIFICATION": "R03",
    "QUOTA_SCOPE_MISMATCH": "R05",
    "PRIOR_BATCH_ADMITTED": "R04",
}


def _actual_reasons(output: Any) -> dict[str, set[str]]:
    reasons: dict[str, set[str]] = defaultdict(set)
    for log in output.logs:
        if log.get("action") == "skip" and log.get("student_id"):
            reasons[str(log["student_id"])].add(str(log.get("reason_code")))
    return reasons


def run_case(case_id: str, order_scope: str = "per_plan") -> CaseResult:
    expected_path = CASES_DIR / case_id / "expected.json"
    if not expected_path.is_file():
        return CaseResult(case_id, False, False, error=f"缺少 {expected_path}")
    expected = json.loads(expected_path.read_text(encoding="utf-8"))
    dataset = build_dataset(case_id)
    issues = [issue for issue in validate(dataset) if issue.level == "error"]
    if issues:
        return CaseResult(case_id, False, False, error="数据集校验失败: " + "; ".join(i.message for i in issues))
    output = run_all(dataset, rules_for(expected), run_id=f"TEST-{case_id}")

    diffs: list[Diff] = []
    warnings: list[str] = []

    expected_admissions = _normalise_admissions(expected["expected_admissions"], order_scope)
    actual_admissions = _actual_admissions(output, order_scope)
    if len(expected_admissions) != len(actual_admissions):
        diffs.append(Diff("DATA", "admissions.count", len(expected_admissions), len(actual_admissions)))
    for index, (exp, act) in enumerate(zip(expected_admissions, actual_admissions)):
        for field in ("student_id", "plan_id", "batch", "vol_seq", "admit_order"):
            if exp[field] != act[field]:
                diffs.append(Diff("DATA", f"admissions[{index}].{field}", exp[field], act[field]))

    expected_balances = expected["expected_balances"]
    actual_balances = _actual_balances(output, expected)
    _compare_dict_rows(
        diffs,
        label="balances",
        expected_rows=expected_balances,
        actual_rows=actual_balances,
        keys=["plan_id", "initial", "carry_in", "carry_out", "admitted", "remaining"],
    )

    expected_stats = expected["expected_stats"]
    actual_stats = _actual_stats(output, expected)
    _compare_dict_rows(
        diffs,
        label="stats",
        expected_rows=expected_stats,
        actual_rows=actual_stats,
        keys=["plan_id", "min_score", "last_student", "last_score", "last_vol_seq"],
    )

    actual_reasons = _actual_reasons(output)
    for reason in expected["expected_reasons"]:
        sid = reason["student_id"]
        wanted = REASON_MAP.get(reason["reason_code"], reason["reason_code"])
        if wanted not in actual_reasons.get(sid, set()):
            diffs.append(
                Diff(
                    "DATA",
                    f"reasons[{sid}]",
                    f"{reason['reason_code']}->{wanted}",
                    sorted(actual_reasons.get(sid, set())),
                )
            )

    # 契约检查：docs/00 §1/§2.3 要求每个 (run_id, to_plan_id) 只有一条 carry_log，
    # 任务书 §三.4 也只允许“结转一次”。引擎当前拆成第一批、第二批两条日志。
    target_counts = Counter(str(log["to_plan_id"]) for log in output.carry_logs)
    if case_id == "c08":
        for target in ("A-T", "B-T"):
            if target_counts.get(target, 0) != 1:
                diffs.append(
                    Diff(
                        "CONTRACT",
                        f"carry_logs[{target}].count",
                        1,
                        target_counts.get(target, 0),
                        "docs/00 §1/§2.3 + 任务书 §三.4：每个目标计划只应有一条结转日志",
                    )
                )

    # 预期字段口径提示：每个计划内的 admit_order 必须是 1..n；
    # 若出现 2/3/4 这类全局编号，说明 expected.json 还没有按契约修正。
    orders_by_plan: dict[str, list[int]] = defaultdict(list)
    for row in expected["expected_admissions"]:
        orders_by_plan[str(row["plan_id"])].append(int(row["admit_order"]))
    bad_plans = {
        plan_id: sorted(orders)
        for plan_id, orders in orders_by_plan.items()
        if sorted(orders) != list(range(1, len(orders) + 1))
    }
    if order_scope == "per_plan" and bad_plans:
        warnings.append(
            "expected.admit_order 仍有计划使用全局编号；"
            f"违反计划内 1..n 的计划={bad_plans}。"
        )

    data_diffs = [d for d in diffs if d.kind == "DATA"]
    return CaseResult(
        case_id=case_id,
        ok=not diffs,
        data_ok=not data_diffs,
        diffs=diffs,
        warnings=warnings,
        admissions=len(actual_admissions),
        balances=len(actual_balances),
        stats=len(actual_stats),
    )


def _print_diff(item: Diff) -> None:
    print(f"  [{item.kind}] {item.path}: expected={item.expected!r} actual={item.actual!r}")
    if item.note:
        print(f"        {item.note}")


def print_result(result: CaseResult) -> None:
    if result.error:
        print(f"=== {result.case_id} ERROR ===")
        print(f"  {result.error}")
        return
    status = "PASS" if result.ok else "FAIL"
    print(f"=== {result.case_id} {status} ===")
    print(
        f"  admissions={result.admissions} balances={result.balances} stats={result.stats} "
        f"data={'PASS' if result.data_ok else 'FAIL'}"
    )
    for warning in result.warnings:
        print(f"  [NOTE] {warning}")
    for item in result.diffs:
        _print_diff(item)


def main() -> int:
    parser = argparse.ArgumentParser(description="对账 test/cases/*/expected.json 与 3 号引擎")
    parser.add_argument("--case", action="append", choices=CASE_ORDER, help="只跑指定 case，可重复")
    parser.add_argument(
        "--order-scope",
        choices=["per_plan", "global"],
        default="per_plan",
        help="admit_order 比较口径；默认 per_plan（docs/00 §2.3）",
    )
    args = parser.parse_args()
    selected = args.case or CASE_ORDER
    small_files = [
        path
        for path in (ROOT / "data" / "small").glob("*")
        if path.is_file() and path.name != ".gitkeep"
    ]
    print(f"DATA_SOURCE embedded-fixture; data/small_files={len(small_files)}")
    print()
    results = [run_case(case_id, args.order_scope) for case_id in selected]
    for result in results:
        print_result(result)
        print()

    data_passed = sum(1 for result in results if not result.error and result.data_ok)
    overall_passed = sum(1 for result in results if result.ok)
    failed = len(results) - overall_passed
    print("SUMMARY")
    print(f"  tested={len(results)} overall_pass={overall_passed} overall_fail={failed}")
    print(f"  data_pass={data_passed} data_fail={len(results) - data_passed}")
    for result in results:
        if not result.ok and not result.error:
            print(f"  failed_case={result.case_id}")
        elif result.error:
            print(f"  error_case={result.case_id}: {result.error}")
    return 0 if overall_passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
