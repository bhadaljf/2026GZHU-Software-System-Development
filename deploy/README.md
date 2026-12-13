# 部署说明

负责人：6 号　状态：第三阶段收尾版（2026-12-13）

只保留 **15 万页面运行** 所需命令。Windows 用 Git Bash 或 PowerShell 均可。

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

## 2 生成 15 万数据并执行四批

约 3—4 分钟：

```bash
python -m scripts.run_large --db data/app_large.db
```

记下输出里的 `run_id`，例如 `RUN20261213-01`。

## 3 启动页面

```bash
SIM_DB=./data/app_large.db python -m uvicorn src.api.main:app --port 8002
```

PowerShell：

```powershell
$env:SIM_DB="./data/app_large.db"
python -m uvicorn src.api.main:app --port 8002
```

浏览器打开：

```text
http://127.0.0.1:8002
```

01 运行控制 → “已有运行”里选刚才的 `run_id`，即可查询。

## 4 在页面再跑一次 15 万

前提：`data/app_large.db` 已用第 2 步建好。

01 运行控制 → 数据规模固定“15 万” → 新建运行 → 完整运行，约 3—4 分钟。

## 5 停止

在运行 `uvicorn` 的终端按 `Ctrl + C`。

## 说明

- `mock` 与 `data/small` 仍保留在代码和测试目录中，仅供 5 号用例、2 号自测与页面排练使用；**最终演示只使用 15 万真实数据**。
- 启动 15 万页面时不要加 `--reload`，避免后台投档中途重启。
- 页面新建 15 万运行前，必须先建好 `data/app_large.db`；空库直接跑会查不到学生和计划。
- 页面没更新时按 `Ctrl + F5` 强刷。
