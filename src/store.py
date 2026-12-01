# src/store.py W1+W2+W3
# W1 2号成员：sqlite 连接、初始化、批量写入
# W2 新增：入库前 validate 校验、统计导入耗时、write_results 占位
# W3 新增：
#   - write_dataset 改 executemany 分批提交，15 万数据导入从逐行 execute 提速（W3-06）
#   - 分表计时，导入耗时写进 docs/02 第 6 节（W3-07）
#   - apply_sql 通用建索引入口，导入完成后统一建索引，避免边写边维护索引（W3-08）
import os  # 导入文件系统操作
import sqlite3  # 导入sqlite驱动
import time  # W2新增：统计导入耗时
from typing import Dict, List, Optional

from src.types import Dataset, Issue, RunOutput  # 导入自定义类型，W2增加RunOutput

# 分批写入的行数：单批太大内存高、太小事务开销大，1 万行是实测较稳的档位
INSERT_CHUNK = 10_000


def connect(db_path: str) -> sqlite3.Connection:
    """创建数据库连接，开启外键约束"""
    conn = sqlite3.connect(db_path)  # 打开数据库文件
    conn.execute("PRAGMA foreign_keys = ON;")  # 开启外键检查
    return conn  # 返回连接对象


def init_db(db_path: str, schema_path: str = "db/schema.sql") -> None:
    """
    初始化数据库,只加载主表schema(middle_school/high_school/student/plan/quota_plan/self_recruit_eligibility/volunteer）
    ⚠【W1警告】本函数会直接删除整个db文件!
    包含run/log运行结果的数据库严禁调用此函数,只用于全新初始化！
    run/log表由1号、3号脚本分别执行schema_run.sql、schema_log.sql
    建表顺序严格遵守契约:schema.sql → schema_run.sql → schema_log.sql
    """
    if os.path.exists(db_path):  # 判断库文件是否已经存在
        os.remove(db_path)  # 删除旧数据库文件
    conn = connect(db_path)  # 新建连接
    # 导入期间临时关掉磁盘同步，1M+ 行写入可以快一个数量级；库建成后恢复默认(W3-06)
    conn.execute("PRAGMA journal_mode = OFF;")
    conn.execute("PRAGMA synchronous = OFF;")
    with open(schema_path, "r", encoding="utf-8") as f:  # 打开schema脚本
        sql_text = f.read()  # 读取全部sql文本
    conn.executescript(sql_text)  # 执行建表脚本
    conn.commit()  # 提交事务
    conn.close()  # 关闭连接


def apply_sql(conn: sqlite3.Connection, sql_path: str) -> None:
    """执行一个 .sql 文件（建索引/建日志表通用），失败直接抛出，不静默跳过。"""
    with open(sql_path, "r", encoding="utf-8") as f:  # 打开脚本
        conn.executescript(f.read())  # 整段执行
    conn.commit()  # 提交


def _write_chunks(conn: sqlite3.Connection, sql: str, rows: List[tuple]) -> int:
    """按 INSERT_CHUNK 分批 executemany，返回实际写入行数。"""
    written = 0
    for start in range(0, len(rows), INSERT_CHUNK):  # 每 1 万行一批
        chunk = rows[start:start + INSERT_CHUNK]
        conn.executemany(sql, chunk)  # executemany 由 C 层循环，比 Python 逐行快得多
        written += len(chunk)
    return written


def _insert_many(conn: sqlite3.Connection, dataset: Dataset) -> Dict[str, float]:
    """
    内部函数：把内存 Dataset 写库。
    W3：改成"拼元组 + executemany"，并返回每张表的耗时，外层统一 commit。
    """
    timings: Dict[str, float] = {}  # 表名 -> 写入秒数，供 docs/02 记录

    def _load(name: str, sql: str, rows: List[tuple]) -> None:
        """写一张表并计时。"""
        t0 = time.perf_counter()
        _write_chunks(conn, sql, rows)
        timings[name] = time.perf_counter() - t0

    _load("middle_school",
          "INSERT INTO middle_school(school_id,name,district) VALUES (?,?,?)",
          [(m.school_id, m.name, m.district) for m in dataset.middle_schools])

    _load("high_school",
          "INSERT INTO high_school(school_id,name,type,recruit_batch) VALUES (?,?,?,?)",
          [(h.school_id, h.name, h.type, h.recruit_batch) for h in dataset.high_schools])

    _load("student",
          "INSERT INTO student(student_id,name,junior_school_id,score,tie_seq) VALUES (?,?,?,?,?)",
          [(s.student_id, s.name, s.junior_school_id, s.score, s.tie_seq) for s in dataset.students])

    _load("plan",
          "INSERT INTO plan(plan_id,year,high_school_id,batch,category,quota,control_line,remaining)"
          " VALUES (?,?,?,?,?,?,?,?)",
          [(p.plan_id, p.year, p.high_school_id, p.batch, p.category, p.quota,
            p.control_line, p.remaining) for p in dataset.plans])

    _load("quota_plan",
          "INSERT INTO quota_plan(plan_id,junior_school_id,quota) VALUES (?,?,?)",
          [(q.plan_id, q.junior_school_id, q.quota) for q in dataset.quota_plans])

    _load("self_recruit_eligibility",
          "INSERT INTO self_recruit_eligibility(student_id,high_school_id,status,rank) VALUES (?,?,?,?)",
          [(e.student_id, e.high_school_id, e.status, e.rank)
           for e in dataset.self_recruit_eligibilities])

    _load("volunteer",
          "INSERT INTO volunteer(year,student_id,batch,seq,plan_id) VALUES (?,?,?,?,?)",
          [(v.year, v.student_id, v.batch, v.seq, v.plan_id) for v in dataset.volunteers])

    return timings


def write_dataset(conn: sqlite3.Connection, dataset: Dataset) -> List[Issue]:
    """
    W2 升级：入库前执行 validate 内存校验；统计导入耗时；约束冲突回滚抛异常，不静默吞错误(R39)
    W3 变更：只有 level=="error" 的 Issue 才阻止写入；warn 只提示（如录取率偏离区间）
    :param conn: 已经打开的数据库连接(外部不要在这里open/close,便于多次复用)
    :param dataset: 待写入内存Dataset对象
    :return: 校验出来的 Issue 列表；含 error 时代表校验不通过，不写库
    """
    from src.validate import validate  # 延迟导入，避免循环import

    issues: List[Issue] = validate(dataset)  # W2：先做内存层全套静态校验
    errors = [i for i in issues if getattr(i, "level", "error") == "error"]  # W3：区分 error / warning
    if errors:
        # 内存校验发现硬错误，直接返回 issue，不触碰数据库
        return issues

    start_time = time.perf_counter()  # 记录导入开始时间，W2统计耗时
    try:
        _insert_many(conn, dataset)  # 调用批量插入（executemany 分批）
        conn.commit()  # 提交写入事务
        elapsed = time.perf_counter() - start_time
        print(f"[write_dataset]导入完成，耗时={elapsed:.3f}秒（volunteer={len(dataset.volunteers)} 行）")
    except sqlite3.IntegrityError as e:  # 捕获主键/唯一/外键冲突数据库层异常
        conn.rollback()  # 全部回滚，避免半写状态
        raise RuntimeError(f"数据集数据库完整性约束失败：{str(e)}") from e
    return issues


def write_results(conn: sqlite3.Connection, run_out: RunOutput):
    """
    W2占位函数:写入投档模拟运行输出RunOutput
    W3状态：归属仍未闭合（台账 T-10 阻塞项：2 号待 3 号给 RunOutput 落库口径）
    实际实现由3号主要负责,2号预留对外接口;
    run、admit_result、admit_log、carry_log属于schema_run.sql / schema_log.sql,本模块不建表
    """
    raise NotImplementedError(
        "write_results 投档结果写入,由3号实现;2号W3只保留接口签名,"
        "等3号确认 RunOutput 的 visit/admit_log 字段口径后合入(台账 T-10)"
    )