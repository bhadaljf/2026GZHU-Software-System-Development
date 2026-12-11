# 部署说明

负责人：6 号　状态：第三阶段收尾版（2026-12-11）
适用：Windows / macOS / Linux，单机演示。

## 1 环境要求

- Python 3.11 及以上（`tomllib` 需要 3.11；开发环境为 3.12）。
- 依赖：`fastapi`、`uvicorn`（测试另需 `pytest`）。
- 数据库：SQLite，Python 标准库自带。
- 浏览器：Chrome / Edge 最新版。

## 2 依赖安装

```bash
python -m venv .venv

# Windows PowerShell
.venv\Scripts\Activate.ps1

# macOS / Linux
source .venv/bin/activate

pip install fastapi uvicorn
pip install pytest        # 运行 test/auto 时需要
```

## 3 启动

### 3.1 mock 模式（无数据库，页面完整演示）

```powershell
# Windows PowerShell
$env:API_MOCK="1"; python -m uvicorn src.api.main:app --reload --port 8000
```

```bash
# Git Bash / macOS / Linux
API_MOCK=1 python -m uvicorn src.api.main:app --reload --port 8000
```

浏览器打开 `http://127.0.0.1:8000`。mock 固定运行编号 `RUN20261121-01` / `RUN20261121-02`，案例对比页直接用这两个。

### 3.2 真实模式

```bash
python -m uvicorn src.api.main:app --reload --port 8000
```

- 数据库默认 `data/app.db`；可用 `SIM_DB` 或 `ZKS_DB` 指定其他路径（网关会让 4 号查询层指向同一个库）。
- 数据库不存在时，“新建运行”会建库：`db/schema.sql`（主表）→ `db/schema_run.sql`（run）→ `db/schema_log.sql`（结果/日志/结转）。2 号 `store.init_db` 目前只执行主表，网关在 `src/api/main.py` 中补执行后两份 DDL；2 号修正 `init_db` 后可去掉这段兼容代码。
- 真实模式不回退假数据：库未就绪返回 503，模块未就绪返回 501。
- dev 已合入 2 号 `load_dataset`/`write_results` 与 3 号引擎，按第 4 节装载小数据集后，可在页面完成“新建运行 → 执行四批 → 查询/导出”整条链路。

## 4 数据装载

目标：把 2 号 `Dataset` 写进 `data/app.db`，供 4 号查询。

- 小数据集：2 号 `src.gen_data.generate("small", out_dir, seed)` 返回 `Dataset`，再 `src.store.write_dataset(conn, dataset)` 入库；`src.gen_data.save_dataset` / `load_dataset` 支持 `data/small/dataset.json` 序列化。
- 当前 dev 可用 2 号自测脚本一键生成 small 库：

  ```bash
  python test_w2.py
  ```

  该脚本写入 `./test.db` 并生成 `data/small/dataset.json`。随后用该库启动真实模式：

  ```bash
  # Git Bash / macOS / Linux
  SIM_DB=./test.db python -m uvicorn src.api.main:app --reload --port 8000
  ```

  ```powershell
  # Windows PowerShell
  $env:SIM_DB="./test.db"; python -m uvicorn src.api.main:app --reload --port 8000
  ```

- 15 万数据：2 号 large 生成与一键建库脚本 `scripts/build_large_db.py` 已合入 dev，按以下命令重建（不写入 Git）：

  ```bash
  python -m scripts.build_large_db --db data/app_large.db
  ```

  如果要在页面上验收 15 万录取结果，再执行：

  ```bash
  python -m scripts.run_large --db data/app_large.db
  ```

  该脚本会生成数据、建库、创建 run、执行四批并写入结果，输出 `run_id`；实测 15 万考生、123 万志愿，总耗时约 199 秒，录取 87132 人、日志 1230526 条。15 万计划名单 50/100 条分页约 3—6 ms，批次统计约 64 ms，学校统计约 8 ms。

  也可以在页面新建 15 万运行后点“完整运行”：API 会在后台生成数据并投档，约 2—3 分钟，页面轮询进度；不想等时用上面的脚本预生成，再在“已有运行”下拉里选择。

  4 号 `scripts/make_stress_db.py` 只造压测合成库，字段与业务数据不同，不能用于对账或演示。
- `data/app.db` 的正式装载目前可先用 `test_w2.py` 生成的 `./test.db` 代替；2 号提供正式命令后本节再更新。

## 5 导出

- 录取明细：`export/admit_{run_id}.csv`；
- 统计汇总：`export/stats_{run_id}.csv`；
- 4 号同时生成同名 `*_口径说明.md`，写明 run_id、列含义、空值规则。
- 编码 UTF-8 with BOM，Excel 直接打开不乱码；空值写“无”，不写 0。

## 6 已实现的接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | `{ok, mode}` |
| GET | `/api/runs` | 历史运行列表（页面“已有运行”下拉） |
| POST | `/api/runs` | 新建运行；真实模式首次建库 |
| POST | `/api/runs/{run_id}/execute` | 执行批次；真实模式已可写入结果 |
| GET | `/api/runs/{run_id}/progress` | 进度与余额 |
| GET | `/api/students/{sid}/result` | 考生结果；`exists:false` → 404 |
| GET | `/api/cases/{case_id}` | 案例预设前后对照（c04/c05/mock-s01，演示夹具） |
| GET | `/api/plans/{pid}/admissions` | 计划名单；分页 |
| GET | `/api/stats/batch/{batch}` | 批次统计 + `plans[]` |
| GET | `/api/stats/school/{sid}` | 学校总体/分批/分类/计划 |
| GET | `/api/stats/quota` | 第二批高中—初中名额使用；可按 `school_id`/`junior_id` 过滤 |
| GET | `/api/distribution/{batch}` | 分数分布 + 参考线 |
| GET | `/api/reasons` | 原因码 |
| GET | `/api/export/admissions.csv` | 录取明细 CSV |
| GET | `/api/export/stats.csv` | 统计汇总 CSV（第二阶段新增，待契约登记） |

## 7 已知限制

- 真实投档写入已合入 dev，小数据集可完整跑通；正式 `data/app.db` 的装载命令待 2 号提供。
- 15 万库可用 `python -m scripts.build_large_db --db data/app_large.db` 一键重建；重建会覆盖旧库文件，执行前确认路径。
- 4 号统计已优先读 `plan_summary`，无汇总表时回退在线聚合；15 万响应时间待建库后复测。
- 结转流水只有计划级 `carry_in/quota_total`，完整 `carry_log` 展示待补端点。
- 按初中 / 高中—批次查名单、基础数据管理界面、两例滑档案例仍需后续补齐（见 `docs/10`）。
- SQLite 单文件、单机演示，无鉴权、无并发写入。
- 15 万数据与演示视频不入库，按文档重新生成或拷贝。
