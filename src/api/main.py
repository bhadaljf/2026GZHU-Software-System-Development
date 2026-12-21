"""接口网关（6 号）。

职责：FastAPI 应用，只做参数校验与转发，不写投档逻辑，也不直连业务表。
端点与入参见 docs/09_接口清单.md 第 3 节；返回结构以 4 号 docs/04 为准。

模式：
- 默认真实模式：调用 4 号查询层并强制 ``mock=False``；库/模块未就绪返回 501/503，
  不静默回退假数据；
- ``API_MOCK=1``：返回 src/api/mocks.py 的假数据，供页面独立演示（含案例对比）。

启动阶段（lifespan）会在监听前预连接小数据集库与 15 万库：补齐表/索引、校验规模
并缓存 run -> 数据库映射；库内没有 run 时自动补建一条，已有 run 不会重复新建。
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from contextlib import asynccontextmanager
from html import escape as html_escape
from importlib import import_module
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.api import mocks

BASE = Path(__file__).resolve().parents[2]
INTERFACE = BASE / "interface"
SMALL_DB = Path(os.getenv("SIM_SMALL_DB") or (BASE / "data" / "app_small.db"))
LARGE_DB = Path(os.getenv("SIM_LARGE_DB") or (BASE / "data" / "app_large.db"))
OPERATOR = os.getenv("SIM_OPERATOR", "6号")

# 4 号查询层默认读 ZKS_DB；实际调用时都会显式传 conn，这里只作兜底。
os.environ["ZKS_DB"] = str(LARGE_DB)

# run_id -> 所在数据库；同一服务同时管理小数据集库与 15 万库。
_RUN_DB: dict[str, Path] = {}

# 真实模式下由 /execute 写入、/progress 读取；mock 模式不使用。
_PROGRESS: dict[str, dict] = {}

_SCALE_LABEL = {"small": "小数据集", "large": "15 万"}
_RUN_NAME = {"small": "小数据集", "large": "15 万大数据集"}
_RUN_STATUS = {"small": "运行小数据集", "large": "运行 15 万大数据集"}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """服务开始监听前预连接小数据集库与 15 万库。"""
    _preconnect_all()
    yield


app = FastAPI(title="广州中考录取模拟", lifespan=lifespan)
app.mount("/css", StaticFiles(directory=INTERFACE / "css"), name="css")
app.mount("/js", StaticFiles(directory=INTERFACE / "js"), name="js")


class RunRequest(BaseModel):
    year: int = 2026
    scale: str = "small"
    params: Optional[dict] = None


class ExecuteRequest(BaseModel):
    batches: list[int] = Field(default_factory=lambda: [1, 2, 3, 4])


def _need(module: str, name: str):
    """延迟导入真实模块；未就绪时返回 501，绝不回退 mock。"""
    try:
        mod = import_module(module)
    except ImportError as exc:
        raise HTTPException(status_code=501, detail=f"依赖未就绪: {module}") from exc
    fn = getattr(mod, name, None)
    if fn is None:
        raise HTTPException(status_code=501, detail=f"依赖未就绪: {module}.{name}")
    return fn


def _ensure_sql(conn: sqlite3.Connection, path: Path) -> None:
    """补齐 2 号 init_db 未执行的 DDL（run/log）。DDL 均为 IF NOT EXISTS。"""
    if path.exists():
        conn.executescript(path.read_text(encoding="utf-8"))
        conn.commit()


def _check_db_scale(conn: sqlite3.Connection, scale: str) -> None:
    """防止 small/large 运行误用同一个数据库，避免大库 ID 与小库主数据混写。"""
    try:
        count = conn.execute("SELECT COUNT(*) FROM student").fetchone()[0]
    except sqlite3.Error:
        return
    if scale == "large" and 0 < count < 100_000:
        raise HTTPException(
            status_code=409,
            detail=(
                "当前数据库是小数据集，不能执行 15 万模式。"
                "请使用 SIM_DB=data/app_large.db 启动 large 服务。"
            ),
        )
    if scale == "small" and count >= 100_000:
        raise HTTPException(
            status_code=409,
            detail=(
                "当前数据库是 15 万数据集，不能执行小数据集模式。"
                "请使用 SIM_DB=./test.db 启动 small 服务（8001）。"
            ),
        )


def _ensure_dataset(conn: sqlite3.Connection, dataset) -> None:
    """真实模式第一次执行前把主数据写入空库。

    create_run 只建 run 表，不会调用 write_dataset；如果直接写 admit_result，
    student/plan 的主数据还不存在，SQLite 外键会报 FOREIGN KEY constraint failed。
    """
    student_count = conn.execute("SELECT COUNT(*) FROM student").fetchone()[0]
    plan_count = conn.execute("SELECT COUNT(*) FROM plan").fetchone()[0]
    if student_count == 0 and plan_count == 0:
        write_dataset = _need("src.store", "write_dataset")
        issues = write_dataset(conn, dataset)
        errors = [issue for issue in issues if getattr(issue, "level", "error") == "error"]
        if errors:
            detail = "; ".join(
                f"{issue.table}:{issue.key} {issue.message}" for issue in errors
            )
            raise HTTPException(status_code=500, detail=f"主数据校验失败: {detail}")
        return
    if student_count == 0 or plan_count == 0:
        raise HTTPException(
            status_code=503,
            detail="数据库主数据不完整：student/plan 只有一侧有数据",
        )


def _check_batch(batch: int) -> int:
    if batch not in (1, 2, 3, 4):
        raise HTTPException(status_code=400, detail="批次必须是 1—4")
    return batch


def _check_batches(batches: list[int]) -> list[int]:
    if not batches:
        raise HTTPException(status_code=400, detail="batches 不能为空")
    bad = [b for b in batches if b not in (1, 2, 3, 4)]
    if bad:
        raise HTTPException(status_code=400, detail=f"批次必须是 1—4: {bad}")
    return sorted(set(batches))


def _db_for_scale(scale: str) -> Path:
    return SMALL_DB if scale == "small" else LARGE_DB


def _open_db_with_schema(scale: str) -> tuple[sqlite3.Connection, Path]:
    """打开（必要时初始化）指定规模的库，补齐 run/log/索引并校验规模。"""
    init_db = _need("src.store", "init_db")
    connect = _need("src.store", "connect")
    ensure_run = _need("src.run_meta", "ensure_schema")

    db_path = _db_for_scale(scale)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if not db_path.exists():
        init_db(str(db_path), str(BASE / "db" / "schema.sql"))
    conn = connect(str(db_path))
    try:
        ensure_run(conn)
        _ensure_sql(conn, BASE / "db" / "schema_log.sql")
        _ensure_sql(conn, BASE / "db" / "stage2_query_indexes.sql")
        _check_db_scale(conn, scale)
    except Exception:
        conn.close()
        raise
    return conn, db_path


def _run_db(run_id: str) -> Path | None:
    """按 run_id 找到它所在的库（小数据集库 / 15 万库）。"""
    if run_id in _RUN_DB:
        return _RUN_DB[run_id]
    for path in (SMALL_DB, LARGE_DB):
        if not path.exists():
            continue
        conn = None
        try:
            conn = sqlite3.connect(str(path))
            row = conn.execute(
                "SELECT 1 FROM run WHERE run_id = ?", (run_id,)
            ).fetchone()
        except sqlite3.Error:
            row = None
        finally:
            if conn is not None:
                conn.close()
        if row:
            _RUN_DB[run_id] = path
            return path
    return None


def _query_run(module: str, name: str, run_id: str, *args, **kwargs):
    """按 run_id 选库后调用 4 号查询函数；显式传 conn，避免依赖全局 ZKS_DB。"""
    db_path = _run_db(run_id)
    if db_path is None:
        raise HTTPException(status_code=404, detail=f"运行不存在: {run_id}")
    fn = _need(module, name)
    qconnect = _need("src.query", "connect")
    try:
        conn = qconnect(str(db_path))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=f"数据库未就绪: {exc}") from exc
    try:
        return fn(run_id, *args, conn=conn, mock=False, **kwargs)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=f"数据库未就绪: {exc}") from exc
    except sqlite3.Error as exc:
        raise HTTPException(status_code=503, detail=f"数据库查询失败: {exc}") from exc
    except NotImplementedError as exc:
        raise HTTPException(status_code=501, detail=f"依赖未实现: {module}.{name}") from exc
    finally:
        conn.close()


def _balances(run_id: str, batches: list[int], db_path: Path | None = None) -> list[dict]:
    """执行后用 4 号批次统计组装进度余额；失败时不影响主流程。"""
    try:
        db_path = db_path or _run_db(run_id)
        if db_path is None:
            return []
        fn = _need("src.query.stats", "get_batch_stats")
        qconnect = _need("src.query", "connect")
        conn = qconnect(str(db_path))
        try:
            out = []
            for batch in batches:
                stats = fn(run_id, batch, conn=conn, mock=False)
                out.append({
                    "batch": batch,
                    "quota": stats.get("quota_total"),
                    "admitted": stats.get("admitted_count"),
                    "carry_out": stats.get("carry_out_quota", 0),
                    "remaining": stats.get("remaining_quota"),
                })
            return out
        finally:
            conn.close()
    except Exception:
        return []


def _run_large_job(run_id: str, batches: list[int], rules: dict,
                   generate, validate, run_batches, write_results, connect,
                   db_path: Path) -> None:
    """后台执行 15 万：生成数据 -> 校验 -> 投档 -> 写结果。

    15 万数据按设计不落盘，页面不能再用 load_dataset；这里复用 2/3 号函数，
    在一个后台线程里完成，页面轮询 /progress 即可。
    """
    conn = None
    try:
        seed = int((rules.get("data") or {}).get("seed") or 20261119)
        dataset = generate("large", str(BASE / "data" / "large"), seed)
        errors = [item for item in validate(dataset) if item.level == "error"]
        if errors:
            raise RuntimeError(f"15 万数据校验失败：{len(errors)} 条 error")
        _PROGRESS[run_id] = {
            "stage": "running", "done": 0, "total": len(batches),
            "balances": [], "detail": "15 万数据已生成，投档中（约 2—3 分钟）",
        }

        conn = connect(str(db_path))
        _ensure_dataset(conn, dataset)
        conn.commit()

        completed = 0

        def on_batch(batch_no: int) -> None:
            nonlocal completed
            completed += 1
            _PROGRESS[run_id] = {
                "stage": "running", "done": completed, "total": len(batches),
                "balances": [],
                "detail": f"已完成第 {batch_no} 批，继续投档…",
            }

        out = run_batches(dataset, rules, run_id, batches, on_batch=on_batch)
        _PROGRESS[run_id] = {
            "stage": "running", "done": len(batches), "total": len(batches),
            "balances": [], "detail": "四批投档完成，正在写入录取结果…",
        }
        write_results(
            run_id,
            out.results,
            out.logs,
            carry_logs=getattr(out, "carry_logs", None),
            leftover=getattr(out, "leftover", None),
            conn=conn,
        )
        conn.commit()
        _PROGRESS[run_id] = {
            "stage": "done", "done": len(batches), "total": len(batches),
            "balances": _balances(run_id, batches, db_path),
        }
    except Exception as exc:  # 后台线程不能把异常抛给请求，写进进度供页面展示
        if conn is not None:
            try:
                conn.rollback()
            except Exception:
                pass
        _PROGRESS[run_id] = {
            "stage": "error", "done": 0, "total": len(batches),
            "balances": [], "detail": str(exc),
        }
    finally:
        if conn is not None:
            conn.close()


def _initial_runs() -> dict[str, dict]:
    """取每个规模最新 run，由服务端注入首页，页面打开即显示当前运行。"""
    try:
        rows = mocks.list_runs() if mocks.MOCK else list_runs(None)
    except Exception:
        return {}
    latest: dict[str, dict] = {}
    for row in rows or []:
        scale = (
            "large"
            if row.get("scale") == "large"
            or str(row.get("data_version", "")).startswith("large")
            else "small"
        )
        stamp = str(row.get("created_at") or "")
        cur = latest.get(scale)
        if cur is None or stamp > str(cur.get("created_at") or ""):
            latest[scale] = {
                "run_id": row.get("run_id"),
                "scale": scale,
                "operator": row.get("operator"),
                "created_at": stamp,
            }
    return latest


@app.get("/")
def index() -> HTMLResponse:
    page_html = (INTERFACE / "index.html").read_text(encoding="utf-8")
    initial = _initial_runs()
    default = initial.get("small") or initial.get("large")
    if default:
        status = _RUN_STATUS[default["scale"]]
        info = f"当前运行：{_RUN_NAME[default['scale']]}"
    else:
        status = "未运行"
        info = "未连接运行"
    initial_json = json.dumps(initial, ensure_ascii=False).replace("</", "<\\/")
    page_html = (
        page_html
        .replace("__INITIAL_STATUS__", html_escape(status))
        .replace("__INITIAL_INFO__", html_escape(info))
        .replace("__PRECONNECT_JSON__", initial_json)
    )
    return HTMLResponse(page_html, headers={"Cache-Control": "no-store"})


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "mode": "mock" if mocks.MOCK else "real"}


@app.get("/api/runs")
def list_runs(year: Optional[int] = Query(None, description="按年度过滤")) -> list[dict]:
    if mocks.MOCK:
        return mocks.list_runs()
    connect = _need("src.store", "connect")
    list_fn = _need("src.run_meta", "list_runs")
    out: list[dict] = []
    for path in (SMALL_DB, LARGE_DB):
        if not path.exists():
            continue
        conn = None
        try:
            conn = connect(str(path))
            rows = list_fn(conn, year)
        except sqlite3.Error:
            rows = []
        finally:
            if conn is not None:
                conn.close()
        for row in rows:
            item = dict(row)
            item["scale"] = "large" if str(item.get("data_version", "")).startswith("large") else "small"
            _RUN_DB[item["run_id"]] = path
            out.append(item)
    return sorted(out, key=lambda r: r.get("created_at") or "", reverse=True)


def _run_id_in_db(path: Path, run_id: str) -> bool:
    if not path.exists():
        return False
    conn = None
    try:
        conn = sqlite3.connect(str(path))
        row = conn.execute("SELECT 1 FROM run WHERE run_id = ?", (run_id,)).fetchone()
        return row is not None
    except sqlite3.Error:
        return False
    finally:
        if conn is not None:
            conn.close()


def _create_run_unique(conn, db_path: Path, create, year: int, rules: dict,
                       data_version: str, operator: str) -> str:
    """两个库的 run_id 都按日期递增，跨库去重，避免同一天 small/large 撞号。"""
    other = LARGE_DB if db_path == SMALL_DB else SMALL_DB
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


def _preconnect_one(scale: str) -> None:
    """预连接一个库：补齐结构、缓存已有 run；完全没有 run 时补建一条。"""
    db_path = _db_for_scale(scale)
    dataset_path = BASE / "data" / "small" / "dataset.json"
    if not db_path.exists() and scale == "small" and not dataset_path.exists():
        raise FileNotFoundError(f"small 数据集未就绪：缺少 {dataset_path}")

    conn, db_path = _open_db_with_schema(scale)
    try:
        list_fn = _need("src.run_meta", "list_runs")
        rows = list_fn(conn)
        for row in rows:
            _RUN_DB[row["run_id"]] = db_path
        if rows:
            run_id = rows[0]["run_id"]
            action = "连接"
        else:
            if scale == "small" and not dataset_path.exists():
                raise FileNotFoundError(f"small 数据集未就绪：缺少 {dataset_path}")
            load_rules = _need("src.config", "load_rules")
            create = _need("src.run_meta", "create_run")
            rules = load_rules()
            seed = (rules.get("data") or {}).get("seed")
            data_version = f"{scale}-v1" + (f"-seed{seed}" if seed is not None else "")
            run_id = _create_run_unique(
                conn, db_path, create, 2026, rules, data_version, OPERATOR
            )
            _RUN_DB[run_id] = db_path
            action = "自动补建"
    finally:
        conn.close()
    print(
        f"[preconnect] {scale}: {db_path.name} -> {run_id}"
        f"（{_SCALE_LABEL[scale]}，{action}）",
        flush=True,
    )


def _preconnect_all() -> None:
    """FastAPI 启动钩子：监听前预连接两个库；单个库失败不阻塞另一个。"""
    if mocks.MOCK:
        print("[preconnect] mock 模式，跳过数据库预连接", flush=True)
        return
    for scale in ("small", "large"):
        try:
            _preconnect_one(scale)
        except Exception as exc:
            print(f"[preconnect] {scale} 失败: {exc}", flush=True)


@app.post("/api/runs")
def create_run(req: RunRequest) -> dict:
    if req.scale not in ("small", "large"):
        raise HTTPException(status_code=400, detail="scale 只能是 small 或 large")

    if mocks.MOCK:
        return mocks.create_run(req.year, req.scale)

    dataset_path = BASE / "data" / req.scale / "dataset.json"
    # large 不落 JSON：由 2 号 build_large_db / generate("large") 生成并入库；
    # 这里只要求 small 有可读文件，large 在 execute 时按 seed 生成。
    if req.scale == "small" and not dataset_path.exists():
        raise HTTPException(
            status_code=409,
            detail=(
                f"{req.scale} 数据集未就绪：缺少 {dataset_path}。"
                "请先生成/拷贝对应数据后再刷新页面。"
            ),
        )

    create = _need("src.run_meta", "create_run")
    load_rules = _need("src.config", "load_rules")

    rules = req.params or load_rules()
    seed = (rules.get("data") or {}).get("seed")
    data_version = f"{req.scale}-v1" + (f"-seed{seed}" if seed is not None else "")

    conn, db_path = _open_db_with_schema(req.scale)
    try:
        run_id = _create_run_unique(
            conn, db_path, create, req.year, rules, data_version, OPERATOR
        )
    finally:
        conn.close()
    _RUN_DB[run_id] = db_path
    return {"run_id": run_id}


@app.post("/api/runs/{run_id}/execute")
def execute(run_id: str, req: ExecuteRequest) -> dict:
    batches = _check_batches(req.batches)

    if mocks.MOCK:
        return mocks.execute(run_id, batches)

    connect = _need("src.store", "connect")
    get_run = _need("src.run_meta", "get_run")
    load_dataset = _need("src.gen_data", "load_dataset")
    load_rules = _need("src.config", "load_rules")
    run_batches = _need("src.engine.runner", "run_batches")
    write_results = _need("src.store", "write_results")

    db_path = _run_db(run_id)
    if db_path is None:
        raise HTTPException(status_code=404, detail=f"运行不存在: {run_id}")
    conn = connect(str(db_path))
    try:
        try:
            run = get_run(conn, run_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=f"运行不存在: {run_id}") from exc

        scale = "large" if str(run.get("data_version", "")).startswith("large") else "small"
        _check_db_scale(conn, scale)
        rules = load_rules()
        if scale == "large":
            current = _PROGRESS.get(run_id)
            if current and current.get("stage") == "running":
                raise HTTPException(status_code=409, detail="该运行正在执行，请稍候")
            generate = _need("src.gen_data", "generate")
            validate = _need("src.validate", "validate")
            _PROGRESS[run_id] = {
                "stage": "running", "done": 0, "total": len(batches),
                "balances": [], "detail": "正在生成 15 万数据（约 15 秒），随后投档约 2—3 分钟",
            }
            threading.Thread(
                target=_run_large_job,
                args=(run_id, batches, rules, generate, validate,
                      run_batches, write_results, connect, db_path),
                daemon=True,
            ).start()
            return {"run_id": run_id, "progress": _PROGRESS[run_id]}
        try:
            dataset = load_dataset(str(BASE / "data" / scale))
        except FileNotFoundError:
            if scale != "large":
                raise HTTPException(
                    status_code=409,
                    detail="small 数据集未就绪：缺少 data/small/dataset.json",
                )
            # large 不落 JSON；用固定 seed 重新生成同一份 Dataset，
            # 与 scripts/build_large_db.py 装入数据库的数据保持一致。
            generate = _need("src.gen_data", "generate")
            seed = int((rules.get("data") or {}).get("seed", 20261119))
            dataset = generate("large", str(BASE / "data" / "large"), seed)
        except NotImplementedError as exc:
            raise HTTPException(
                status_code=501,
                detail="2 号 load_dataset 尚未实现（等 2 号 W2 合入）",
            ) from exc
        _ensure_dataset(conn, dataset)

        _PROGRESS[run_id] = {"stage": "running", "done": 0, "total": len(batches), "balances": []}
        try:
            out = run_batches(dataset, rules, run_id, batches)
            write_results(
                run_id,
                out.results,
                out.logs,
                carry_logs=getattr(out, "carry_logs", None),
                leftover=getattr(out, "leftover", None),
                conn=conn,
            )
            conn.commit()
        except NotImplementedError as exc:
            conn.rollback()
            _PROGRESS[run_id] = {
                "stage": "error", "done": 0, "total": len(batches),
                "balances": [], "detail": str(exc),
            }
            raise HTTPException(status_code=501, detail=f"投档结果写入未实现: {exc}") from exc
        except Exception as exc:
            conn.rollback()
            _PROGRESS[run_id] = {
                "stage": "error", "done": 0, "total": len(batches),
                "balances": [], "detail": str(exc),
            }
            raise
    finally:
        conn.close()

    progress = {
        "stage": "done",
        "done": len(batches),
        "total": len(batches),
        "balances": _balances(run_id, batches, db_path),
    }
    _PROGRESS[run_id] = progress
    return {"run_id": run_id, "progress": progress}


@app.get("/api/runs/{run_id}/progress")
def progress(run_id: str) -> dict:
    if mocks.MOCK:
        return mocks.progress(run_id)
    return _PROGRESS.get(
        run_id,
        {"stage": "idle", "done": 0, "total": 0, "balances": []},
    )


@app.get("/api/students/{sid}/result")
def student_result(sid: str, run_id: str = Query(..., description="运行编号")) -> dict:
    if mocks.MOCK:
        data = mocks.student_result(sid, run_id)
    else:
        data = _query_run("src.query.student", "get_student_result", run_id, sid)
    if not data.get("exists", True):
        raise HTTPException(status_code=404, detail=f"考生不存在或该运行无结果: {sid}")
    return data


@app.get("/api/cases/{case_id}")
def case_compare(
    case_id: str,
    student_id: str = Query(..., description="考生编号"),
) -> dict:
    """案例预设前后对照（C01/C02，对应 5 号 c04/c05 夹具），不写业务库。"""
    data = mocks.case_compare(case_id, student_id)
    if not data.get("exists", False):
        raise HTTPException(status_code=404, detail=f"案例不存在: {case_id}")
    return data


@app.get("/api/plans/{pid}/admissions")
def plan_admissions(
    pid: str,
    run_id: str = Query(..., description="运行编号"),
    page: int = Query(1, ge=1),
    size: int = Query(100, ge=1, le=500),
) -> dict:
    if mocks.MOCK:
        data = mocks.plan_admissions(pid, run_id, page, size)
    else:
        data = _query_run(
            "src.query.plan", "get_plan_admissions",
            run_id, pid, page=page, size=size,
        )
    if not data.get("exists", True):
        raise HTTPException(status_code=404, detail=f"计划不存在: {pid}")
    return data


@app.get("/api/stats/batch/{batch}")
def batch_stats(batch: int, run_id: str = Query(..., description="运行编号")) -> dict:
    _check_batch(batch)
    if mocks.MOCK:
        return mocks.batch_stats(batch, run_id)
    return _query_run("src.query.stats", "get_batch_stats", run_id, batch)


@app.get("/api/stats/school/{sid}")
def school_stats(sid: str, run_id: str = Query(..., description="运行编号")) -> dict:
    if mocks.MOCK:
        data = mocks.school_stats(sid, run_id)
    else:
        data = _query_run("src.query.stats", "get_school_stats", run_id, sid)
    if not data.get("exists", True):
        raise HTTPException(status_code=404, detail=f"学校不存在: {sid}")
    return data


@app.get("/api/stats/quota")
def quota_allocations(
    run_id: str = Query(..., description="运行编号"),
    school_id: Optional[str] = Query(None, description="按高中过滤"),
    junior_id: Optional[str] = Query(None, description="按初中过滤"),
) -> dict:
    if mocks.MOCK:
        return mocks.quota_allocations(run_id, school_id, junior_id)
    return _query_run(
        "src.query.stats", "get_quota_allocations",
        run_id, school_id=school_id, junior_id=junior_id,
    )


@app.get("/api/distribution/{batch}")
def distribution(batch: int, run_id: str = Query(..., description="运行编号")) -> dict:
    _check_batch(batch)
    if mocks.MOCK:
        return mocks.distribution(batch, run_id)
    return _query_run("src.query.stats", "get_score_distribution", run_id, batch)


@app.get("/api/reasons")
def reasons() -> list[dict]:
    if mocks.MOCK:
        return mocks.reasons()
    return _need("src.query.reasons", "all_reasons")()


def _export_response(fn, run_id: str, prefix: str):
    db_path = _run_db(run_id)
    if db_path is None:
        raise HTTPException(status_code=404, detail=f"运行不存在: {run_id}")
    out_dir = BASE / "export"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{prefix}_{run_id}.csv"
    qconnect = _need("src.query", "connect")
    try:
        conn = qconnect(str(db_path))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=f"数据库未就绪: {exc}") from exc
    try:
        path = fn(run_id, str(out_path), conn=conn, mock=False)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=f"数据库未就绪: {exc}") from exc
    except sqlite3.Error as exc:
        raise HTTPException(status_code=503, detail=f"数据库查询失败: {exc}") from exc
    finally:
        conn.close()
    return FileResponse(Path(path), media_type="text/csv", filename=Path(path).name)


@app.get("/api/export/admissions.csv")
def export_admissions(run_id: str = Query(..., description="运行编号")):
    if mocks.MOCK:
        return Response(
            content=mocks.admissions_csv(run_id),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="admit_{run_id}.csv"'},
        )
    return _export_response(
        _need("src.export.export_csv", "export_admissions"), run_id, "admit",
    )


@app.get("/api/export/stats.csv")
def export_stats(run_id: str = Query(..., description="运行编号")):
    if mocks.MOCK:
        return Response(
            content=mocks.stats_csv(run_id),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="stats_{run_id}.csv"'},
        )
    return _export_response(
        _need("src.export.export_csv", "export_stats"), run_id, "stats",
    )


print(f"[api] 模式：{'mock（假数据）' if mocks.MOCK else 'real（真实模块）'}")
