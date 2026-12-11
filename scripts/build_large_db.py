"""15 万规模数据集一键生成并装库（2 号 W3）。

用途：给 6 号部署说明、4 号性能测试、演示录屏提供"一条命令就有的 15 万库"。

用法：
    python3 -m scripts.build_large_db --db data/app_large.db
    python3 -m scripts.build_large_db --db data/app_large.db --seed 20261119 --no-index

流程（顺序不可调换）：
    1) init_db           建主表（db/schema.sql）
    2) schema_run.sql    建 run 表（1 号）
    3) schema_log.sql    建结果/日志/结转表（3 号）
    4) generate("large") 生成 15 万数据（内存）
    5) validate          入库前静态校验，有 error 直接终止
    6) write_dataset     分批 executemany 写入
    7)     7) stage2_query_indexes.sql  引擎·查询索引 + plan_summary（2 号，文件内 9 条索引）
    8) stage2_query_indexes.sql 查询统计索引与 plan_summary（4 号）
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # 项目根目录
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.gen_data import generate  # noqa: E402  生成器
from src.store import apply_sql, connect, init_db, write_dataset  # noqa: E402  入库工具
from src.validate import validate  # noqa: E402  静态校验


def main() -> int:
    parser = argparse.ArgumentParser(description="生成 15 万规模数据并装库")
    parser.add_argument("--db", default=str(ROOT / "data" / "app_large.db"),
                        help="目标 SQLite 文件（会被覆盖）")
    parser.add_argument("--seed", type=int, default=20261119, help="随机种子（R8 可复现）")
    parser.add_argument("--no-index", action="store_true", help="只装数据、不建索引（用于对比耗时）")
    args = parser.parse_args()

    db = args.db
    if os.path.exists(db):
        os.remove(db)  # 这是一个"重建"脚本，先清掉旧文件，避免脏数据叠加(R38)

    t0 = time.perf_counter()
    ds = generate("large", str(ROOT / "data" / "large"), args.seed)  # 生成器不落盘，直接给内存对象
    print(f"[1/4] 生成 {len(ds.students)} 名考生、{len(ds.plans)} 条计划、"
          f"{len(ds.volunteers)} 条志愿，耗时 {time.perf_counter() - t0:.2f}s")

    t1 = time.perf_counter()
    issues = validate(ds)  # 入库前校验，异常数据必须拦住(R39)
    errors = [i for i in issues if i.level == "error"]
    print(f"[2/4] 校验完成，耗时 {time.perf_counter() - t1:.2f}s，error={len(errors)}、warn={len(issues) - len(errors)}")
    if errors:
        for i in errors[:10]:  # 只打前 10 条，避免刷屏
            print(f"      {i.table} {i.key}: {i.message}")
        print("校验未通过，终止装库")
        return 1

    init_db(db)  # 建主表
    conn = connect(db)
    apply_sql(conn, str(ROOT / "db" / "schema_run.sql"))  # 1 号 run 表
    apply_sql(conn, str(ROOT / "db" / "schema_log.sql"))  # 3 号结果/日志/结转表

    t2 = time.perf_counter()
    write_dataset(conn, ds)  # 分批 executemany 写入
    print(f"[3/4] 装库完成，耗时 {time.perf_counter() - t2:.2f}s")

    if not args.no_index:
        t3 = time.perf_counter()
        apply_sql(conn, str(ROOT / "db" / "stage2_query_indexes.sql"))  
        print(f"[4/4]建索引完成，耗时 {time.perf_counter() - t3:.2f}s")

    size_mb = os.path.getsize(db) / 1024 / 1024
    print(f"完成：{db}({size_mb:.0f} MB),总耗时 {time.perf_counter() - t0:.1f}s")
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())