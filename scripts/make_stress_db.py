"""造一个指定规模的合成库，只用于响应时间压测（docs/04 第 5.3 节）。

不是业务数据：投档逻辑只是“按分数高低 + 志愿顺序依次占位”，用来把
admit_result / admit_log / volunteer 的行数堆到真实规模，看三类查询的耗时。

用法（在仓库根目录执行，需要 db/schema.sql 含真实 DDL，即 dev 分支）：
    python scripts/make_stress_db.py                        # 15 万考生，默认
    python scripts/make_stress_db.py --students 50000 --out data/stress_5w.db
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

YEAR = 2026
RUN_ID = "RUN-STRESS-01"
DDL_FILES = ("db/schema.sql", "db/schema_run.sql", "db/schema_log.sql")


def _check_schema() -> None:
    text = Path("db/schema.sql").read_text(encoding="utf-8")
    if "CREATE TABLE" not in text.upper():
        raise SystemExit(
            "db/schema.sql 里没有建表语句（当前分支可能只拿到 2 号的占位文件）。\n"
            "压测要在已合并 dev 的分支上跑：git checkout dev 或先把 dev 合并进来。")


def _batched(rows, size=20000):
    for i in range(0, len(rows), size):
        yield rows[i:i + size]


def build(out: Path, students: int) -> dict:
    if out.exists():
        out.unlink()
    conn = sqlite3.connect(str(out))
    conn.execute("PRAGMA journal_mode = OFF")
    conn.execute("PRAGMA synchronous = OFF")
    cur = conn.cursor()
    for f in DDL_FILES:
        conn.executescript(Path(f).read_text(encoding="utf-8"))
    conn.commit()

    t0 = time.perf_counter()
    n_middle, n_high = 200, 60
    cur.executemany("INSERT INTO middle_school VALUES (?,?,?)",
                    [(f"M{i:03d}", f"M{i:03d}初中", "HZ") for i in range(n_middle)])
    cur.executemany("INSERT INTO high_school VALUES (?,?,?,?)",
                    [(f"H{i:02d}", f"H{i:02d}高中", "示范", 3 if i % 2 else 4)
                     for i in range(n_high)])

    # 每校第 3 批、第 4 批各一个统招计划：60 校 × 2 批 × 900 人 = 10.8 万计划数
    plans, capacity = [], {}
    for i in range(n_high):
        for batch in (3, 4):
            pid = f"P{i:02d}{batch}"
            quota = 900
            plans.append((pid, YEAR, f"H{i:02d}", batch, "unified", quota, 492, quota))
            capacity[pid] = quota
    cur.executemany("INSERT INTO plan VALUES (?,?,?,?,?,?,?,?)", plans)

    cur.execute("INSERT INTO run VALUES (?,?,?,?,?,?)",
                (RUN_ID, YEAR, '{"control_line": 492}', f"stress-{students}", "4",
                 "2026-11-28T10:00:00+08:00"))

    # 考生：score 492—750，tie_seq 递增，保证 (score, tie_seq) 唯一（库里有 UNIQUE 索引）
    stu_rows, score_of = [], {}
    for i in range(students):
        sid = f"S{i:06d}"
        score = 492 + i % 259
        tie = 1 + i // 259
        stu_rows.append((sid, f"考生{i}", f"M{i % n_middle:03d}", score, tie))
        score_of[sid] = (score, tie)
    for chunk in _batched(stu_rows):
        cur.executemany("INSERT INTO student VALUES (?,?,?,?,?)", chunk)
    conn.commit()
    print(f"考生 {students} 人，建表与主数据 {time.perf_counter() - t0:.1f}s")

    # 志愿：每人第 3 批 2 个 + 第 4 批 1 个
    plan3 = sorted(p for p in capacity if p.endswith("3"))
    plan4 = sorted(p for p in capacity if p.endswith("4"))
    vols = []
    for i in range(students):
        sid = f"S{i:06d}"
        vols.append((YEAR, sid, 3, 1, plan3[i % len(plan3)]))
        vols.append((YEAR, sid, 3, 2, plan3[(i + 7) % len(plan3)]))
        vols.append((YEAR, sid, 4, 1, plan4[i % len(plan4)]))
    for chunk in _batched(vols):
        cur.executemany("INSERT INTO volunteer VALUES (?,?,?,?,?)", chunk)
    conn.commit()
    print(f"志愿 {len(vols)} 条，累计 {time.perf_counter() - t0:.1f}s")

    # 按分数从高到低、志愿序号从小到大占位：模拟投档的形状，保证
    # (run_id, student_id) 与 (run_id, plan_id, admit_order) 都唯一
    order = sorted(score_of, key=lambda s: (-score_of[s][0], score_of[s][1]))
    vol_of = {}
    for year, sid, batch, seq, pid in vols:
        vol_of.setdefault(sid, []).append((batch, seq, pid))
    for v in vol_of.values():
        v.sort()

    results, logs = [], []
    for sid in order:
        admitted = None
        for batch, seq, pid in vol_of[sid]:
            if admitted is not None:
                logs.append((f"{RUN_ID}-L{len(logs) + 1:08d}", RUN_ID, batch, 0, seq, pid,
                             sid, "skip", "R04", None, None))
                continue
            if capacity[pid] > 0:
                capacity[pid] -= 1
                order_no = 900 - capacity[pid]
                results.append((f"{RUN_ID}-{batch}-{pid}-{order_no}", RUN_ID, sid, pid, batch,
                                score_of[sid][0], score_of[sid][1], seq, order_no))
                logs.append((f"{RUN_ID}-L{len(logs) + 1:08d}", RUN_ID, batch, 0, seq, pid,
                             sid, "admit", None, capacity[pid] + 1, capacity[pid]))
                admitted = pid
            else:
                logs.append((f"{RUN_ID}-L{len(logs) + 1:08d}", RUN_ID, batch, 0, seq, pid,
                             sid, "skip", "R02", 0, 0))

    for chunk in _batched(results):
        cur.executemany("INSERT INTO admit_result VALUES (?,?,?,?,?,?,?,?,?)", chunk)
    for chunk in _batched(logs):
        cur.executemany("INSERT INTO admit_log VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                        [tuple(list(r) + [None]) for r in chunk])
    conn.commit()

    # remaining 回填成录完后的余额（真实库由引擎维护）
    cur.executemany("UPDATE plan SET remaining = ? WHERE plan_id = ?",
                    [(capacity[p], p) for p in capacity])
    # 结转：第一批/第二批没有计划，这里只造几条第三批→第四批的花名册
    carries = []
    for i, pid in enumerate(plan3[:20]):
        target = plan4[i % len(plan4)]
        carries.append((f"{RUN_ID}-C{i + 1:04d}", RUN_ID, 1, target, f"H{i % n_high:02d}",
                        i + 1, f"{pid}:{i + 1}", "2026-11-28T10:00:00+08:00"))
    cur.executemany("INSERT INTO carry_log VALUES (?,?,?,?,?,?,?,?)", carries)
    conn.commit()

    stat = {
        "students": students,
        "volunteers": len(vols),
        "results": len(results),
        "logs": len(logs),
        "plans": len(plans),
        "carries": len(carries),
        "size_mb": round(out.stat().st_size / 1024 / 1024, 1),
        "seconds": round(time.perf_counter() - t0, 1),
    }
    conn.close()
    return stat


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="合成规模库，仅用于响应时间压测")
    ap.add_argument("--out", default="data/stress.db")
    ap.add_argument("--students", type=int, default=150000)
    args = ap.parse_args(argv)
    _check_schema()
    stat = build(Path(args.out), args.students)
    print(f"库：{Path(args.out).resolve()}")
    print(f"run_id：{RUN_ID}")
    print("、".join(f"{k}={v}" for k, v in stat.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
