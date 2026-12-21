# 部署说明

负责人：6 号　状态：第三阶段收尾版（2026-12-21）

一个服务、一个页面同时支持 **小数据集** 与 **15 万数据集** 下拉选择；Windows 用 Git Bash 或 PowerShell 均可。

## 1 安装依赖

```bash
cd "/c/Users/34571/Desktop/软件开发/2026GZHU-Software-System-Development"

python -m venv .venv
source .venv/Scripts/activate
pip install fastapi uvicorn
```

PowerShell：

```powershell
cd "C:\Users\34571\Desktop\软件开发\2026GZHU-Software-System-Development"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install fastapi uvicorn
```

## 2 启动页面

```bash
python -m uvicorn src.api.main:app --port 8002
```

服务启动阶段（监听前）会预连接小数据集库与 15 万库，终端会打印：

```text
[preconnect] small: app_small.db -> RUN20261220-03（小数据集，连接）
[preconnect] large: app_large.db -> RUN20261221-01（15 万，连接）
```

已有 run 不会因重启重复创建；只有对应库内完全没有 run 时才会在启动阶段自动补建一条空 run。预连接失败只打印 `[preconnect] <scale> 失败: ...`，不阻塞服务启动。

浏览器打开：

```text
http://127.0.0.1:8002
```

服务端返回首页时已把当前 run 注入页面，打开即显示“运行小数据集”或“运行 15 万大数据集”，不需要先点“新建运行”。在 01 运行控制 → 数据规模选 **小数据集** 或 **15 万**（自动切换对应库最新 run）→ 完整运行。

- 小数据集：服务启动时若缺少 `data/app_small.db` 会自动初始化空库；首次执行装入 `data/small/dataset.json` 主数据（16 名考生、8 个计划），立即完成。
- 15 万：服务启动时若缺少 `data/app_large.db` 会自动初始化空库并准备 run；首次执行后台生成并写入 15 万数据，约 3—4 分钟；也可以先预建：

  ```bash
  python -m scripts.run_large --db data/app_large.db
  ```

  预建后刷新页面即可，页面会自动连接脚本输出的最新 `run_id`。

## 3 停止

在运行 `uvicorn` 的终端按 `Ctrl + C`。

## 4 测试执行

在仓库根目录、虚拟环境激活后执行（不需要 pytest）：

```bash
python test/auto/harness.py          # 5 号引擎对账，预期 tested=5 overall_pass=5
python test/auto/test_validate.py    # 异常输入校验，预期 9/9 PASS
python test/test_engine_stage2.py    # 引擎可重复、名额守恒、写库幂等
python test/test_query_module.py     # 查询统计、汇总表、导出
```

只跑一个对账用例：

```bash
python test/auto/harness.py --case c04
```

Git Bash 一次跑完四组：

```bash
python test/auto/harness.py && \
python test/auto/test_validate.py && \
python test/test_engine_stage2.py && \
python test/test_query_module.py
```

页面 / API 端到端验收：按第 2 节启动服务，终端应出现两条 `[preconnect]` 日志；打开页面检查当前运行、数据规模切换、考生/计划/统计/案例对比，并可用：

```bash
curl http://127.0.0.1:8002/api/health
curl http://127.0.0.1:8002/api/runs
```

测试步骤与预期结果详见 `docs/06_界面与操作说明.md` 第 11 节；测试报告与 15 万黑盒结果见 `docs/05_测试报告.md`。

## 说明

- 不需要设置 `SIM_DB`；同一服务按 `run_id` 自动去 `data/app_small.db` / `data/app_large.db` 查询。
- 需要改库路径时可用 `SIM_SMALL_DB` / `SIM_LARGE_DB`，一般不用设。
- 启动服务时不要加 `--reload`，避免 15 万后台投档中途重启。
- `mock` 仅用于测试与页面排练（`API_MOCK=1`，8000），不属于部署入口。
- 页面没更新时按 `Ctrl + F5` 强刷。
