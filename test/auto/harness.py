"""5 号对账 harness：用 2 号 load_dataset("data/small") 的真实数据，调用 3 号引擎并逐字段对比。

不写数据库、不 commit、不 push。数据或契约不满足时返回 ERROR/FAIL，不静默回退到内置数据。
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.config import load_rules
from src.engine.runner import run_all
from src.gen_data import load_dataset
from src.types import Dataset, Plan, SelfRecruitEligibility, Student, Volunteer
from src.validate import validate

CASES_DIR = ROOT / "test" / "cases_mhp"
DATA_DIR = ROOT / "data" / "small"
CASE_ORDER = ["c01", "c02", "c03", "c04", "c05"]

# 测试专用扩展：c04 增加 4 名 M02 考生；c05 增加 18 名高分竞争者。
CASE_EXTRA_STUDENTS: dict[str, list[tuple[str, str, int, int]]] = {
    "c04": [
        ("T01", "M02", 640, 101),
        ("T02", "M02", 635, 102),
        ("T03", "M02", 630, 103),
        ("T04", "M02", 625, 104),
    ],
    "c05": [
        ("T01", "M01", 650, 201),
        ("T02", "M01", 640, 202),
        ("T03", "M02", 640, 203),
        ("T04", "M02", 635, 204),
        ("T05", "M02", 630, 205),
        ("T06", "M02", 625, 206),
        ("T07", "M01", 660, 207),
        ("T08", "M01", 650, 208),
        ("T09", "M01", 640, 209),
        ("T10", "M01", 630, 210),
        ("T11", "M01", 620, 211),
        ("T12", "M02", 650, 212),
        ("T13", "M02", 640, 213),
        ("T14", "M02", 630, 214),
        ("T15", "M01", 660, 215),
        ("T16", "M02", 670, 216),
        ("T17", "M01", 680, 217),
        ("T18", "M02", 690, 218),
    ],
}

# c05 的容量变体：只缩小第三、四批统招计划；其余计划保持 2 号原名额。
CASE_PLAN_QUOTAS: dict[str, dict[str, int]] = {
    "c05": {"P03": 1, "P06": 1, "P07": 1, "P08": 1},
}

CASE_ELIGIBILITY: dict[str, list[tuple[str, str, int]]] = {
    "c05": [("T01", "H01", 3), ("T02", "H01", 4)],
}

# 2 号 seed_small.sql 只录入了 8 条“典型志愿”，不足以覆盖 3 个核心场景。
# 用例只覆盖志愿表；学生分数、学校、计划、名额子计划、资格仍来自真实数据。
CASE_VOLUNTEERS: dict[str, list[tuple[str, int, int, str]]] = {
    "c01": [
        ("S05", 2, 1, "P02"),
        ("S01", 2, 2, "P02"),
        ("S09", 2, 1, "P02"),
        ("S03", 2, 1, "P02"),
        ("S11", 2, 1, "P02"),
    ],
    "c02": [
        ("S08", 2, 1, "P05"),
        ("S10", 2, 1, "P05"),
        ("S04", 2, 1, "P05"),
        ("S12", 2, 1, "P05"),
        ("S06", 2, 1, "P05"),
        ("S01", 2, 1, "P05"),
        ("S09", 2, 1, "P05"),
        ("S03", 2, 1, "P05"),
        ("S11", 2, 1, "P05"),
        ("S05", 2, 1, "P05"),
    ],
    "c03": [
        ("S00", 1, 1, "P01"),
        ("S01", 1, 1, "P01"),
        ("S08", 1, 1, "P04"),
        ("S09", 1, 1, "P04"),
        ("S02", 2, 1, "P02"),
        ("S03", 2, 1, "P05"),
        ("S10", 3, 1, "P03"),
        ("S11", 3, 1, "P06"),
    ],
    "c04": [
        ("S01", 2, 1, "P05"),
        ("S09", 2, 1, "P05"),
        ("S11", 2, 1, "P05"),
        ("S03", 2, 1, "P02"),
        ("S03", 2, 2, "P05"),
        ("T01", 2, 1, "P02"),
        ("T02", 2, 1, "P02"),
        ("T03", 2, 1, "P02"),
        ("T04", 2, 1, "P02"),
    ],
    "c05": [
        ("S00", 1, 1, "P01"),
        ("S01", 1, 1, "P01"),
        ("T01", 1, 1, "P01"),
        ("T02", 1, 1, "P01"),
        ("S08", 1, 1, "P04"),
        ("S09", 1, 1, "P04"),
        ("S02", 2, 1, "P02"),
        ("S10", 2, 1, "P02"),
        ("S04", 2, 1, "P02"),
        ("S12", 2, 1, "P02"),
        ("S06", 2, 1, "P02"),
        ("S14", 2, 1, "P02"),
        ("T03", 2, 1, "P02"),
        ("T04", 2, 1, "P02"),
        ("T05", 2, 1, "P02"),
        ("T06", 2, 1, "P02"),
        ("T07", 2, 1, "P05"),
        ("T08", 2, 1, "P05"),
        ("T09", 2, 1, "P05"),
        ("T10", 2, 1, "P05"),
        ("T11", 2, 1, "P05"),
        ("T12", 2, 1, "P05"),
        ("T13", 2, 1, "P05"),
        ("T14", 2, 1, "P05"),
        ("T15", 3, 1, "P03"),
        ("T16", 3, 1, "P06"),
        ("T17", 4, 1, "P07"),
        ("T18", 4, 1, "P08"),
        ("S03", 1, 1, "P01"),
        ("S03", 2, 1, "P05"),
        ("S03", 2, 2, "P02"),
        ("S03", 3, 1, "P03"),
        ("S03", 3, 2, "P06"),
        ("S03", 4, 1, "P07"),
        ("S03", 4, 2, "P08"),
    ],
}


def apply_case_volunteers(dataset: Dataset, case_id: str) -> Dataset:
    students = list(dataset.students)
    for sid, junior, score, tie_seq in CASE_EXTRA_STUDENTS.get(case_id, []):
        students.append(
            Student(
                student_id=sid,
                name=sid,
                junior_school_id=junior,
                score=score,
                tie_seq=tie_seq,
            )
        )

    quotas = CASE_PLAN_QUOTAS.get(case_id, {})
    plans: list[Plan] = []
    for plan in dataset.plans:
        if plan.plan_id in quotas:
            plans.append(replace(plan, quota=quotas[plan.plan_id], remaining=quotas[plan.plan_id]))
        else:
            plans.append(plan)

    eligibility = list(dataset.self_recruit_eligibilities)
    for sid, high_school_id, rank in CASE_ELIGIBILITY.get(case_id, []):
        eligibility.append(
            SelfRecruitEligibility(
                student_id=sid,
                high_school_id=high_school_id,
                status="ok",
                rank=rank,
            )
        )

    volunteers = [
        Volunteer(year=2026, student_id=sid, batch=batch, seq=seq, plan_id=plan_id)
        for sid, batch, seq, plan_id in CASE_VOLUNTEERS[case_id]
    ]
    return Dataset(
        middle_schools=dataset.middle_schools,
        high_schools=dataset.high_schools,
        students=students,
        plans=plans,
        quota_plans=dataset.quota_plans,
        self_recruit_eligibilities=eligibility,
        volunteers=volunteers,
        data_version=f"{dataset.data_version}-{case_id}",
        seed=dataset.seed,
    )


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


def get(row: Any, name: str, default: Any = None) -> Any:
    if isinstance(row, dict):
        return row.get(name, default)
    return getattr(row, name, default)


def rules_for(expected: dict) -> dict:
    rules = load_rules()
    rules["control_line"] = int(expected["params"]["L"])
    rules["gradient"] = {
        "first_line": int(expected["params"]["G1"]),
        "delta": int(expected["params"]["delta"]),
    }
    return rules


def load_real_dataset() -> Dataset:
    """正式入口：只走 2 号的 load_dataset，不保留 embedded fixture 回退。"""
    return load_dataset(str(DATA_DIR))


def check_dataset_matches(dataset: Dataset, expected: dict) -> str | None:
    """在跑引擎前检查计划/考生主键，避免用错数据集跑出一堆误导性 diff。"""
    expected_plans = {row["plan_id"] for row in expected["expected_balances"]}
    available_plans = {str(get(plan, "plan_id")) for plan in dataset.plans}
    missing_plans = sorted(expected_plans - available_plans)
    if missing_plans:
        return (
            "数据集计划 ID 不匹配：expected 需要 "
            f"{sorted(expected_plans)}，data/small 只有 {sorted(available_plans)}；"
            f"缺少 {missing_plans}"
        )

    expected_students = {
        row["student_id"] for row in expected["expected_admissions"]
    } | {row["student_id"] for row in expected["expected_reasons"]}
    available_students = {str(get(student, "student_id")) for student in dataset.students}
    missing_students = sorted(expected_students - available_students)
    if missing_students:
        return (
            "数据集考生 ID 不匹配：expected 需要 "
            f"{sorted(expected_students)}，data/small 缺少 {missing_students}"
        )
    return None


def _normalise_admissions(rows: list[dict], scope: str) -> list[dict]:
    """按 docs/00 §2.3 把 admit_order 规范化为计划内 1..n。"""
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
        for field_name in keys[1:]:
            if exp.get(field_name) != act.get(field_name):
                diffs.append(
                    Diff("DATA", f"{label}[{key}].{field_name}", exp.get(field_name), act.get(field_name))
                )


def _actual_balances(output: Any, expected: dict, dataset: Dataset) -> list[dict]:
    plans = {str(get(plan, "plan_id")): plan for plan in dataset.plans}
    initial = {plan_id: int(get(plan, "quota", 0)) for plan_id, plan in plans.items()}
    carry_in: dict[str, int] = defaultdict(int)
    for log in output.carry_logs:
        carry_in[str(log["to_plan_id"])] += int(log["amount"])
    admitted: Counter[str] = Counter(str(item["plan_id"]) for item in output.results)
    rows = []
    for plan_id in [row["plan_id"] for row in expected["expected_balances"]]:
        if plan_id not in initial:
            rows.append(
                {
                    "plan_id": plan_id,
                    "initial": None,
                    "carry_in": None,
                    "carry_out": None,
                    "admitted": None,
                    "remaining": None,
                }
            )
            continue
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


def find_expected(case_id: str) -> Path | None:
    """兼容 dev 当前的 test/cases/cases/cNN 和 81450a9 修正后的 test/cases/cNN。"""
    direct = CASES_DIR / case_id / "expected.json"
    if direct.is_file():
        return direct
    matches = sorted(CASES_DIR.glob(f"**/{case_id}/expected.json"))
    return matches[0] if matches else None


def run_case(case_id: str, order_scope: str = "per_plan") -> CaseResult:
    expected_path = find_expected(case_id)
    if expected_path is None:
        return CaseResult(
            case_id,
            False,
            False,
            error=f"缺少 test/cases/**/{case_id}/expected.json",
        )
    expected = json.loads(expected_path.read_text(encoding="utf-8"))

    try:
        dataset = load_real_dataset()
    except Exception as exc:  # noqa: BLE001 - 需要把数据层的真实错误原样报给测试人员
        return CaseResult(
            case_id,
            False,
            False,
            error=f"load_dataset('{DATA_DIR}') 失败：{type(exc).__name__}: {exc}",
        )

    if case_id not in CASE_VOLUNTEERS:
        return CaseResult(case_id, False, False, error=f"没有 {case_id} 的志愿覆盖数据")
    dataset = apply_case_volunteers(dataset, case_id)

    mismatch = check_dataset_matches(dataset, expected)
    if mismatch:
        return CaseResult(case_id, False, False, error=mismatch)

    try:
        issues = [issue for issue in validate(dataset) if issue.level == "error"]
    except Exception as exc:  # noqa: BLE001 - 2号数据可能是 dict 反序列化，必须报出真实类型错误
        return CaseResult(
            case_id,
            False,
            False,
            error=f"validate(dataset) 失败：{type(exc).__name__}: {exc}",
        )
    if issues:
        return CaseResult(
            case_id,
            False,
            False,
            error="数据集校验失败: " + "; ".join(issue.message for issue in issues),
        )

    try:
        output = run_all(dataset, rules_for(expected), run_id=f"TEST-{case_id}")
    except Exception as exc:  # noqa: BLE001 - 引擎输入不兼容时保留类型与消息
        return CaseResult(
            case_id,
            False,
            False,
            error=f"run_all 失败：{type(exc).__name__}: {exc}",
        )
    diffs: list[Diff] = []
    warnings: list[str] = []

    expected_admissions = _normalise_admissions(expected["expected_admissions"], order_scope)
    actual_admissions = _actual_admissions(output, order_scope)
    if len(expected_admissions) != len(actual_admissions):
        diffs.append(Diff("DATA", "admissions.count", len(expected_admissions), len(actual_admissions)))
    for index, (exp, act) in enumerate(zip(expected_admissions, actual_admissions)):
        for field_name in ("student_id", "plan_id", "batch", "vol_seq", "admit_order"):
            if exp[field_name] != act[field_name]:
                diffs.append(Diff("DATA", f"admissions[{index}].{field_name}", exp[field_name], act[field_name]))

    _compare_dict_rows(
        diffs,
        label="balances",
        expected_rows=expected["expected_balances"],
        actual_rows=_actual_balances(output, expected, dataset),
        keys=["plan_id", "initial", "carry_in", "carry_out", "admitted", "remaining"],
    )
    _compare_dict_rows(
        diffs,
        label="stats",
        expected_rows=expected["expected_stats"],
        actual_rows=_actual_stats(output, expected),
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

    # 契约检查：每个 (run_id, to_plan_id) 只应有一条 carry_log。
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
                        "docs/00 §1 + 任务书 §三.4：每个目标计划只应有一条结转日志",
                    )
                )

    orders_by_plan: dict[str, list[int]] = defaultdict(list)
    for row in expected["expected_admissions"]:
        orders_by_plan[str(row["plan_id"])].append(int(row["admit_order"]))
    bad_plans = {
        plan_id: sorted(orders)
        for plan_id, orders in orders_by_plan.items()
        if sorted(orders) != list(range(1, len(orders) + 1))
    }
    if order_scope == "per_plan" and bad_plans:
        warnings.append(f"expected.admit_order 仍有计划使用全局编号：{bad_plans}")

    data_diffs = [diff for diff in diffs if diff.kind == "DATA"]
    return CaseResult(
        case_id=case_id,
        ok=not diffs,
        data_ok=not data_diffs,
        diffs=diffs,
        warnings=warnings,
        admissions=len(actual_admissions),
        balances=len(expected["expected_balances"]),
        stats=len(expected["expected_stats"]),
    )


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
    for diff in result.diffs:
        print(f"  [{diff.kind}] {diff.path}: expected={diff.expected!r} actual={diff.actual!r}")
        if diff.note:
            print(f"        {diff.note}")


def main() -> int:
    parser = argparse.ArgumentParser(description="用 data/small 真实数据对账 test/cases/*/expected.json")
    parser.add_argument("--case", action="append", choices=CASE_ORDER, help="只跑指定 case，可重复")
    parser.add_argument(
        "--order-scope",
        choices=["per_plan", "global"],
        default="per_plan",
        help="admit_order 比较口径；默认 per_plan（docs/00 §2.3）",
    )
    args = parser.parse_args()
    selected = args.case or CASE_ORDER

    files = [path for path in DATA_DIR.glob("*") if path.is_file() and path.name != ".gitkeep"]
    print(f"DATA_SOURCE load_dataset({DATA_DIR}); data/small_files={len(files)}")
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
        if result.error:
            print(f"  error_case={result.case_id}: {result.error}")
        elif not result.ok:
            print(f"  failed_case={result.case_id}")
    return 0 if overall_passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
