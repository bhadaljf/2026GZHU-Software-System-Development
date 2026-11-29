# src/store.py W1
# W1 2号成员；sqlite连接、初始化、批量写入
import sqlite3 #导入sqlite驱动
import os #导入文件系统操作
from typing import List #类型提示
from src.types import Dataset, Issue #导入自定义类型


DEFAULT_DB_PATH = "data/app.db"

try:  # 4 号第二阶段汇总表尚未合入时自动降级为在线聚合
    from src.query.perf import summary_delete_sql, summary_insert_sql
except ImportError:  # pragma: no cover - 取决于 4 号 PR 的合并状态
    summary_delete_sql = None
    summary_insert_sql = None


def connect(db_path: str) -> sqlite3.Connection:
    """创建数据库连接，开启外键约束"""
    conn = sqlite3.connect(db_path) #打开数据库文件
    conn.execute("PRAGMA foreign_keys = ON;") #开启外键检查
    return conn #返回连接对象


def init_db(db_path: str, schema_path: str = "db/schema.sql") -> None:
    """初始化数据库,只加载主表schema
    ⚠【W1警告】本函数会直接删除整个db文件!
    包含run/log运行结果的数据库严禁调用此函数,只用于全新初始化！
    run/log表由1号、3号脚本分别执行schema_run.sql、schema_log.sql
    """
    if os.path.exists(db_path): #判断库文件是否已经存在
        os.remove(db_path) #删除旧数据库文件
    conn = connect(db_path) #新建连接
    with open(schema_path, "r", encoding="utf-8") as f: #打开schema脚本
        sql_text = f.read() #读取全部sql文本
    conn.executescript(sql_text) #执行建表脚本
    conn.commit() #提交事务
    conn.close() #关闭连接


def _insert_many(conn: sqlite3.Connection, dataset: Dataset):
    """内部函数,批量insert写入内存Dataset"""
    for m in dataset.middle_schools: #循环插入初中
        conn.execute("INSERT INTO middle_school(school_id,name,district) VALUES(?,?,?)",
                     (m.school_id, m.name, m.district))
    for h in dataset.high_schools: #循环插入高中
        conn.execute("INSERT INTO high_school(school_id,name,type,recruit_batch) VALUES(?,?,?,?)",
                     (h.school_id, h.name, h.type, h.recruit_batch))
    for s in dataset.students: #循环插入考生
        conn.execute("INSERT INTO student(student_id,name,junior_school_id,score,tie_seq) VALUES(?,?,?,?,?)",
                     (s.student_id, s.name, s.junior_school_id, s.score, s.tie_seq))
    for p in dataset.plans: #循环插入招生计划
        conn.execute("INSERT INTO plan(plan_id,year,high_school_id,batch,category,quota,control_line,remaining) VALUES(?,?,?,?,?,?,?,?)",
                     (p.plan_id, p.year, p.high_school_id, p.batch, p.category, p.quota, p.control_line, p.remaining))
    for q in dataset.quota_plans: #循环插入名额分配子计划
        conn.execute("INSERT INTO quota_plan(plan_id,junior_school_id,quota) VALUES(?,?,?)",
                     (q.plan_id, q.junior_school_id, q.quota))
    for e in dataset.self_recruit_eligibilities: #循环插入自招资格
        conn.execute("INSERT INTO self_recruit_eligibility(student_id,high_school_id,status,rank) VALUES(?,?,?,?)",
                     (e.student_id, e.high_school_id, e.status, e.rank))
    for v in dataset.volunteers: #循环插入志愿
        conn.execute("INSERT INTO volunteer(year,student_id,batch,seq,plan_id) VALUES(?,?,?,?,?)",
                     (v.year, v.student_id, v.batch, v.seq, v.plan_id))


def write_dataset(conn: sqlite3.Connection, dataset: Dataset) -> List[Issue]:
    """批量写入数据集；约束冲突抛异常，不静默吞错误 R39"""
    issues: List[Issue] = [] #预留错误列表
    try: #捕获数据库完整性异常
        _insert_many(conn, dataset) #调用批量插入
        conn.commit() #提交写入事务
    except sqlite3.IntegrityError as e: #捕获主键/唯一/外键冲突
        conn.rollback() #全部回滚，避免半写状态
        raise RuntimeError(f"数据集完整性约束失败：{str(e)}") from e #包装异常向上抛出
    return issues #返回问题列表


def write_results(
    run_id,
    results,
    logs,
    carry_logs=None,
    leftover=None,
    db_path=None,
    conn=None,
):
    """幂等写入一轮投档结果，并回填余额、刷新可用的统计汇总表。

    ``results``、``logs``、``carry_logs`` 与 ``leftover`` 分别对应
    ``src.engine.runner.RunOutput`` 的同名属性。保留前三个位置参数，以兼容
    ``docs/09_接口清单.md`` 已冻结的调用形式。

    已有连接由调用方负责提交、回滚和关闭；未传连接时，本函数独立控制事务。
    """
    own_conn = conn is None
    if own_conn:
        conn = connect(db_path or DEFAULT_DB_PATH)

    cur = conn.cursor()
    stats = {
        "run_id": run_id,
        "admit_result": 0,
        "admit_log": 0,
        "carry_log": 0,
        "remaining_updated": 0,
        "remaining_source": "missing",
        "summary_refreshed": False,
    }
    try:
        # 同 run 重跑先清理旧产物，保证结果、流水和汇总不叠加（R26、R38）。
        cur.execute("DELETE FROM admit_log WHERE run_id = ?", (run_id,))
        cur.execute("DELETE FROM admit_result WHERE run_id = ?", (run_id,))
        cur.execute("DELETE FROM carry_log WHERE run_id = ?", (run_id,))

        result_rows = [
            (
                row.get("result_id"),
                run_id,
                row["student_id"],
                row["plan_id"],
                int(row["batch"]),
                int(row["score"]),
                int(row["tie_seq"]),
                int(row["volunteer_no"]),
                int(row["admit_order"]),
            )
            for row in (results or [])
        ]
        cur.executemany(
            "INSERT INTO admit_result "
            "(result_id, run_id, student_id, plan_id, batch, score, tie_seq, "
            "volunteer_no, admit_order) VALUES (?,?,?,?,?,?,?,?,?)",
            result_rows,
        )
        stats["admit_result"] = len(result_rows)

        log_rows = [
            (
                row.get("log_id"),
                run_id,
                int(row["batch"]),
                int(row["band"]),
                row.get("volunteer_no"),
                row.get("plan_id"),
                row.get("student_id"),
                row["action"],
                row.get("reason_code"),
                row.get("balance_before"),
                row.get("balance_after"),
                row.get("note"),
            )
            for row in (logs or [])
        ]
        cur.executemany(
            "INSERT INTO admit_log "
            "(log_id, run_id, batch, band, volunteer_no, plan_id, student_id, "
            "action, reason_code, balance_before, balance_after, note) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            log_rows,
        )
        stats["admit_log"] = len(log_rows)

        carry_rows = [
            (
                row.get("carry_id"),
                run_id,
                int(row["from_batch"]),
                row["to_plan_id"],
                row["high_school_id"],
                int(row["amount"]),
                row.get("source_note"),
            )
            for row in (carry_logs or [])
        ]
        if carry_rows:
            cur.executemany(
                "INSERT INTO carry_log "
                "(carry_id, run_id, from_batch, to_plan_id, high_school_id, "
                "amount, source_note) VALUES (?,?,?,?,?,?,?)",
                carry_rows,
            )
        stats["carry_log"] = len(carry_rows)

        # 不能用 quota - COUNT(*) 反算：第一、二批转出后余额必须为 0。
        if leftover is not None:
            balance_rows = [(int(amount), plan_id) for plan_id, amount in leftover.items()]
            cur.executemany(
                "UPDATE plan SET remaining = ? WHERE plan_id = ?",
                balance_rows,
            )
            stats["remaining_updated"] = len(balance_rows)
            stats["remaining_source"] = "leftover"

        if summary_delete_sql and summary_insert_sql:
            run_row = cur.execute(
                "SELECT year FROM run WHERE run_id = ?", (run_id,)
            ).fetchone()
            year = run_row[0] if run_row else None
            if year is not None:
                try:
                    cur.execute(summary_delete_sql(), {"run_id": run_id})
                    cur.execute(
                        summary_insert_sql(),
                        {"run_id": run_id, "year": year},
                    )
                    stats["summary_refreshed"] = True
                except sqlite3.OperationalError as exc:
                    if "no such table" not in str(exc).lower():
                        raise

        if own_conn:
            conn.commit()
    except Exception:
        if own_conn:
            conn.rollback()
        raise
    finally:
        if own_conn:
            conn.close()

    return stats
