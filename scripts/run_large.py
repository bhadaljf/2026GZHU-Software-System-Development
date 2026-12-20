"""15 万规模建库并执行投档（6 号验收脚本）。

`scripts/build_large_db.py` 只生成数据、建库、建索引，不执行投档；
API 的 `/execute` 对 large 又需要 `data/large/dataset.json`，而 large 数据集
按设计不落盘。本脚本把已有接口串起来，一条命令得到“有录取结果”的 15 万库：

    1. generate("large")          生成 Dataset（内存）
    2. validate                   入库前校验
    3. init_db + schema_run/log   建库
    4. write_dataset              写主数据
    5. stage2_query_indexes.sql   建索引与 plan_summary
    6. run_meta.create_run        创建 run 快照
    7. engine.run_batches         执行指定批次
    8. store.write_results        写结果、回填余额、刷新汇总表

用法：
    python -m scripts.run_large --db data/app_large.db
    python -m scripts.run_large --db data/app_large.db --seed 20261119 --batches 1,2,3,4
    python -m scripts.run_large --db data/app_large.db --keep-db
    python -m scripts.run_large --db data/smoke.db --scale small

注意：
- 默认会删除并重建 `--db`；`--keep-db` 复用已建好的库，只补 run 与投档结果。
- 这是验收/演示脚本，不实现投档规则，只调用 1/2/3 号的既有接口。
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.config import load_rules  # noqa: E402
from src.engine.runner import run_batches  # noqa: E402
from src.gen_data import generate  # noqa: E402
from src.run_meta import create_run  # noqa: E402
from src.store import (  # noqa: E402
    apply_sql,
    connect,
    init_db,
    write_dataset,
    write_results,
)
from src.validate import validate  # noqa: E402


def _parse_batches(text: str) -> list[int]:
    try:
        batches = [int(item.strip()) for item in text.split(",") if item.strip()]
    except ValueError as exc:
        raise argparse.ArgumentTypeError("batches 需形如 1,2,3,4") from exc
    if not batches:
        raise argparse.ArgumentTypeError("batches 不能为空")
    if any(item not in (1, 2, 3, 4) for item in batches):
        raise argparse.ArgumentTypeError("批次只能是 1、2、3、4")
    if len(set(batches)) != len(batches):
        raise argparse.ArgumentTypeError("批次不能重复")
    if batches != sorted(batches):
        raise argparse.ArgumentTypeError("批次必须按 1 -> 4 顺序传入")
    return batches


def _build_db(db: Path, dataset) -> None:
    """全新建库：主表 -> run/log -> 主数据 -> 索引与 plan_summary。"""
    if db.exists():
        db.unlink()
    db.parent.mkdir(parents=True, exist_ok=True)

    init_db(str(db))
    conn = connect(str(db))
    try:
        apply_sql(conn, str(ROOT / "db" / "schema_run.sql"))
        apply_sql(conn, str(ROOT / "db" / "schema_log.sql"))
        issues = write_dataset(conn, dataset)
        errors = [i for i in issues if i.level == "error"]
        if errors:
            for item in errors[:10]:
                print(f"  [error] {item.table} {item.key}: {item.message}")
            raise RuntimeError(f"数据入库校验失败：{len(errors)} 条 error")
        apply_sql(conn, str(ROOT / "db" / "stage2_query_indexes.sql"))
    finally:
        conn.close()


def _run_id_in_db(path: Path, run_id: str) -> bool:
    if not path.exists():
        return False
    conn = None
    try:
        conn = connect(str(path))
        return conn.execute(
            "SELECT 1 FROM run WHERE run_id = ?", (run_id,)
        ).fetchone() is not None
    except Exception:
        return False
    finally:
        if conn is not None:
            conn.close()


def _create_run_unique(conn, db: Path, create, year: int, rules: dict,
                       data_version: str, operator: str) -> str:
    """与 API 一致：避免同一天小数据集与 15 万运行编号撞号。"""
    other = Path(os.getenv("SIM_SMALL_DB") or (ROOT / "data" / "app_small.db"))
    if other.resolve() == db.resolve():
        return create(conn, year, rules, data_version, operator)
    collided: list[str] = []
    while True:
        run_id = create(conn, year, rules, data_version, operator)
        if not _run_id_in_db(other, run_id):
            break
        collided.append(run_id)
    for rid in collided:
        conn.execute("DELETE FROM run WHERE run_id = ?", (rid,))
    if collided:
        conn.commit()
    return run_id


def _execute(db: Path, dataset, rules: dict, batches: list[int], scale: str,
             seed: int, operator: str) -> tuple[str, dict]:
    conn = connect(str(db))
    try:
        apply_sql(conn, str(ROOT / "db" / "schema_run.sql"))
        apply_sql(conn, str(ROOT / "db" / "schema_log.sql"))

        run_id = _create_run_unique(
            conn,
            db,
            create_run,
            int(rules.get("year", 2026)),
            rules,
            f"{scale}-v1-seed{seed}",
            operator,
        )
        print(f"创建运行：{run_id}")

        started = time.perf_counter()
        out = run_batches(dataset, rules, run_id, batches)
        print(f"投档完成：批次 {batches}，耗时 {time.perf_counter() - started:.2f}s")

        stats = write_results(
            run_id,
            out.results,
            out.logs,
            carry_logs=getattr(out, "carry_logs", None),
            leftover=getattr(out, "leftover", None),
            conn=conn,
        )
        conn.commit()
        print(f"结果写入：录取 {stats['admit_result']} 条、日志 {stats['admit_log']} 条、"
              f"结转 {stats['carry_log']} 条；汇总表刷新={stats['summary_refreshed']}")
        return run_id, stats
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="15 万规模建库并执行投档")
    parser.add_argument("--db", default=str(ROOT / "data" / "app_large.db"),
                        help="目标 SQLite 文件（默认 data/app_large.db）")
    parser.add_argument("--scale", choices=("small", "large"), default="large",
                        help="数据规模；small 仅用于本脚本冒烟")
    parser.add_argument("--seed", type=int, default=20261119, help="随机种子")
    parser.add_argument("--batches", type=_parse_batches, default=[1, 2, 3, 4],
                        help="执行的批次，默认 1,2,3,4")
    parser.add_argument("--operator", default="6号", help="运行快照里的执行人")
    parser.add_argument("--keep-db", action="store_true",
                        help="复用已有库，不重新生成/写入主数据")
    args = parser.parse_args(argv)

    db = Path(args.db)
    if args.keep_db and not db.exists():
        parser.error(f"--keep-db 指定的库不存在：{db}")

    rules = load_rules()
    started = time.perf_counter()

    if not args.keep_db:
        dataset = generate(args.scale, str(ROOT / "data" / args.scale), args.seed)
        print(f"[1/5] 生成 {len(dataset.students)} 名考生、{len(dataset.plans)} 条计划、"
              f"{len(dataset.volunteers)} 条志愿")

        issues = validate(dataset)
        errors = [i for i in issues if i.level == "error"]
        print(f"[2/5] 校验完成：error={len(errors)}，warn={len(issues) - len(errors)}")
        if errors:
            for item in errors[:10]:
                print(f"  [error] {item.table} {item.key}: {item.message}")
            return 1

        print(f"[3/5] 建库：{db}")
        _build_db(db, dataset)
    else:
        # 复用库时仍需要数据集来跑引擎；large 不落盘，只能重新生成。
        dataset = generate(args.scale, str(ROOT / "data" / args.scale), args.seed)
        print(f"[1/4] 复用库：{db}；重新生成 {len(dataset.students)} 名考生用于投档")

    if args.keep_db:
        issues = validate(dataset)
        errors = [i for i in issues if i.level == "error"]
        print(f"[2/4] 校验完成：error={len(errors)}，warn={len(issues) - len(errors)}")
        if errors:
            for item in errors[:10]:
                print(f"  [error] {item.table} {item.key}: {item.message}")
            return 1

    run_id, stats = _execute(db, dataset, rules, args.batches, args.scale, args.seed,
                             args.operator)

    print(f"\n完成：db={db}")
    print(f"      run_id={run_id}")
    print(f"      总耗时 {time.perf_counter() - started:.2f}s")
    print("页面验收：启动单服务后，在 01 运行控制 → 已有运行 里选择该 run_id")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
