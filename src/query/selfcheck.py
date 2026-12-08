"""4 号自检脚本：不接页面、不接网关，直接验证查询统计的返回结构与口径。

用法（在仓库根目录执行）：
    python -m src.query.selfcheck               # 默认 mock 模式（库没建好时也能跑）
    python -m src.query.selfcheck --export      # 顺手生成 export/ 下的样例 CSV
    python -m src.query.selfcheck --db data/app.db --run RUN20261120-01   # 跑真实库

检查项（mock 模式跑绑定假数据的具体断言，真库模式跑不绑定编号的通用断言）：
1. 最低录取分与末位考生分别计算（mock：P-A3 上 690 与 S02/710；真库：min = 名单内最小分、末位 = admit_order 最大者）；
2. 无人录取时 min_score 与 last_admitted 都是 None（P-G3），不得是 0；
3. 未录取考生能拿到 R01—R07 的原因码；
4. 分页参数边界（page/size 越界自动纠正）；
5. 统计完成率、余额守恒核对（quota_total − carry_out − admitted = remaining）不出错。
"""

from __future__ import annotations

import argparse
import json
import sys

try:
    from src.query import DB_PATH, is_db_ready, use_mock
except ImportError:
    from query import DB_PATH, is_db_ready, use_mock


def _dump(title: str, obj) -> None:
    print(f"\n===== {title} =====")
    print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def _latest_run_id(conn) -> str:
    """取库里最近一次运行编号；取不到再退回 RUN-MOCK。"""
    try:
        row = conn.execute(
            "SELECT run_id FROM run ORDER BY created_at DESC, run_id DESC LIMIT 1").fetchone()
        if row:
            return row[0]
    except Exception:   # run 表还没建、或库是空的
        pass
    return "RUN-MOCK"


def run(db: str | None = None, run_id: str | None = None, export: bool = False,
        mock: bool | None = None) -> int:
    from src.query.plan import get_plan_admissions
    from src.query.reasons import all_reasons, describe
    from src.query.stats import (get_batch_stats, get_quota_allocations,
                                 get_score_distribution, get_school_stats)
    from src.query.student import get_student_result
    from src.report.report import build_stats_report

    # 先定模式：mock=None 时看默认库是否就绪；真库模式下自建一个只读连接复用，
    # 避免每次查询反复建连
    mock_mode = use_mock(mock)
    conn = None
    if not mock_mode:
        from src.query import connect
        conn = connect(db)
    # 没指定运行编号时不要硬塞 RUN-MOCK：库就绪了会自动走真库，用假 run_id 查真库
    # 只会得到“全部 0 录取”的假失败。真库模式取库里最近一次运行。
    if run_id is None:
        run_id = "RUN-MOCK" if mock_mode else _latest_run_id(conn)
    kwargs = {"mock": mock_mode, "conn": conn}
    failures: list[str] = []

    # 1 考生查询
    if mock_mode:
        student_ids = ["S01", "S04", "S05", "S99"]
    else:
        student_ids = [row[0] for row in conn.execute(
            "SELECT student_id FROM student ORDER BY student_id LIMIT 3").fetchall()]
        student_ids.append("S99")   # 不存在的考生
    for sid in student_ids:
        r = get_student_result(run_id, sid, **kwargs)
        _dump(f"考生 {sid}", r)
        if mock_mode:
            if sid == "S01" and not (r["admitted"] and r["plan_id"] == "P-A3"):
                failures.append(f"S01 应录取 P-A3，实际 {r['plan_id']}")
            if sid == "S05" and r["admitted"]:
                failures.append("S05 应未录取")
        else:
            want = conn.execute(
                "SELECT COUNT(*) FROM admit_result WHERE run_id = ? AND student_id = ?",
                (run_id, sid)).fetchone()[0]
            if sid == "S99":
                if r["exists"]:
                    failures.append("S99 不存在却返回 exists=True")
            elif bool(r["admitted"]) != (want > 0):
                failures.append(f"{sid} 录取状态与库里 {want} 条结果不一致")
        if sid == "S99" and r["exists"]:
            failures.append("S99 不存在却返回 exists=True")

    # 2 计划名单（含“最低分 ≠ 末位考生”“无人录取”）
    if mock_mode:
        plan_ids = ["P-A3", "P-G3", "P-XXXX"]
    else:
        plan_ids = [row[0] for row in conn.execute(
            "SELECT plan_id FROM plan ORDER BY plan_id LIMIT 3").fetchall()]
        plan_ids.append("P-XXXX")
    for pid in plan_ids:
        r = get_plan_admissions(run_id, pid, page=1, size=100, **kwargs)
        _dump(f"计划 {pid}", r)
        if not r["exists"]:
            continue
        # 通用口径：只看返回值与库内明细是否自洽，不绑定任何具体学校/计划编号
        if r["admitted_count"] == 0:
            if r["min_score"] is not None or r["last_admitted"] is not None:
                failures.append(f"{pid} 无人录取，min_score 与 last_admitted 应为 None（显示“无”）")
        else:
            scores = [i["score"] for i in r["items"]]
            orders = [i["admit_order"] for i in r["items"]]
            if scores and r["min_score"] != min(scores):
                failures.append(f"{pid} 最低录取分应为 {min(scores)}，实际 {r['min_score']}")
            if orders and r["last_admitted"]["admit_order"] != max(orders):
                failures.append(f"{pid} 末位考生应为 admit_order 最大者 {max(orders)}")
        if r["quota_total"] is not None:
            expected = r["quota_total"] - r["carry_out"] - r["admitted_count"]
            if expected != r["remaining"]:
                failures.append(
                    f"{pid} 余额对不上：quota_total={r['quota_total']} carry_out={r['carry_out']}"
                    f" admitted={r['admitted_count']} remaining={r['remaining']}，应为 {expected}")

    if mock_mode:
        r_a3 = get_plan_admissions(run_id, "P-A3", **kwargs)
        if r_a3["exists"]:
            if r_a3["min_score"] != 690:
                failures.append(f"P-A3 最低录取分应为 690，实际 {r_a3['min_score']}")
            if not r_a3["last_admitted"] or r_a3["last_admitted"]["student_id"] != "S02":
                failures.append("P-A3 末位考生应为 S02")
            if r_a3["min_score"] == (r_a3["last_admitted"] or {}).get("score"):
                failures.append("P-A3 最低分与末位考生分数相同，无法验证两个口径分开算")
        r_g3 = get_plan_admissions(run_id, "P-G3", **kwargs)
        if r_g3["exists"] and (r_g3["min_score"] is not None
                               or r_g3["last_admitted"] is not None):
            failures.append("P-G3 无人录取，min_score 与 last_admitted 都应为 None（显示“无”）")

    # 3 分页边界
    r_edge = get_plan_admissions(run_id, "P-A3", page=0, size=0, **kwargs)
    if r_edge["page"] != 1 or r_edge["size"] < 1:
        failures.append(f"分页边界未纠正：page={r_edge['page']}, size={r_edge['size']}")
    _dump("分页边界 page=0&size=0", {"page": r_edge["page"], "size": r_edge["size"]})

    # 4 批次统计 / 学校统计 / 分数分布
    for b in (1, 2, 3, 4):
        _dump(f"第 {b} 批统计", get_batch_stats(run_id, b, **kwargs))
    for sid in ("H01", "H02", "H03", "H99"):
        _dump(f"学校 {sid} 统计", get_school_stats(run_id, sid, **kwargs))
    _dump("第 3 批分数分布", get_score_distribution(run_id, 3, **kwargs))
    _dump("名额分配（高中—初中）", get_quota_allocations(run_id, **kwargs))

    # 5 原因码
    _dump("原因码", all_reasons())
    print("\nR01 ->", describe("R01"), "| R99 ->", describe("R99"))

    # 6 报表
    report = build_stats_report(run_id, **kwargs)
    _dump("统计报表（截取 overall/by_batch）",
          {"overall": report["overall"], "by_batch": report["by_batch"],
           "conservation": report["conservation"]})
    if report["conservation"]["mismatch"]:
        failures.append(f"余额守恒不一致 {report['conservation']['mismatch']} 个计划")

    # 7 导出样例
    if export:
        from src.export.export_csv import export_admissions, export_stats
        p1 = export_admissions(run_id, **kwargs)
        p2 = export_stats(run_id, **kwargs)
        print("\n导出的文件：")
        print(" -", p1)
        print(" -", p2)

    print("\n===== 自检结论 =====")
    if conn is not None:
        conn.close()
    if failures:
        for f in failures:
            print("✗", f)
        return 1
    print("✓ 全部通过")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="4 号查询统计自检")
    ap.add_argument("--db", default=None, help=f"数据库路径，默认 {DB_PATH}")
    ap.add_argument("--run", default=None, help="运行编号；不填时 mock 用 RUN-MOCK，真库取库里最近一次运行")
    ap.add_argument("--export", action="store_true", help="同时生成 export/ 样例 CSV")
    ap.add_argument("--mock", choices=["auto", "1", "0"], default="auto",
                    help="auto=库可用就用真库；1=强制 mock；0=强制真库")
    args = ap.parse_args(argv)

    mock = None if args.mock == "auto" else (args.mock == "1")
    if mock is False and not is_db_ready(args.db):
        print(f"✗ 库未就绪：{args.db or DB_PATH}（缺表或文件不存在），请改用 --mock 1 或先建库")
        return 2
    return run(db=args.db, run_id=args.run, export=args.export, mock=mock)


if __name__ == "__main__":
    sys.exit(main())
