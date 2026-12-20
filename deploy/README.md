# 部署说明

负责人：6 号　状态：第三阶段收尾版（2026-12-20）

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

浏览器打开：

```text
http://127.0.0.1:8002
```

01 运行控制 → 数据规模选 **小数据集** 或 **15 万** → 新建运行 → 完整运行。

- 小数据集：首次执行自动从 `data/small/dataset.json` 建 `data/app_small.db`（16 名考生、8 个计划），立即完成。
- 15 万：首次执行后台生成并写入 `data/app_large.db`，约 3—4 分钟；也可以先预建：

  ```bash
  python -m scripts.run_large --db data/app_large.db
  ```

  预建后可在“已有运行”里直接选脚本输出的 `run_id`。

## 3 停止

在运行 `uvicorn` 的终端按 `Ctrl + C`。

## 说明

- 不需要设置 `SIM_DB`；同一服务按 `run_id` 自动去 `data/app_small.db` / `data/app_large.db` 查询。
- 需要改库路径时可用 `SIM_SMALL_DB` / `SIM_LARGE_DB`，一般不用设。
- 启动服务时不要加 `--reload`，避免 15 万后台投档中途重启。
- `mock` 仅用于测试与页面排练（`API_MOCK=1`，8000），不属于部署入口。
- 页面没更新时按 `Ctrl + F5` 强刷。
