# 部署说明

负责人：6 号　状态：第三阶段收尾版（2026-12-13）

只保留页面运行所需命令。Windows 用 Git Bash 或 PowerShell 均可。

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

## 2 运行 15 万（推荐）

先建 15 万库并执行四批，约 3—4 分钟：

```bash
python -m scripts.run_large --db data/app_large.db
```

记下输出里的 `run_id`，例如 `RUN20261213-01`。然后启动页面：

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

也可以在页面新建 15 万运行后点“完整运行”，约 3—4 分钟；前提是 `data/app_large.db` 已用上面的脚本建好。

## 3 运行小数据集

```bash
python test_w2.py
SIM_DB=./test.db python -m uvicorn src.api.main:app --port 8001
```

打开 `http://127.0.0.1:8001`。

## 4 运行 mock（不需要数据库）

```bash
API_MOCK=1 python -m uvicorn src.api.main:app --port 8000
```

打开 `http://127.0.0.1:8000`。

## 5 停止

在运行 `uvicorn` 的终端按 `Ctrl + C`。

## 注意

- 启动 15 万页面时不要加 `--reload`，避免后台投档中途重启。
- 页面新建 15 万运行前，先用 `scripts.run_large` 建好 `data/app_large.db`；空库直接跑会查不到学生和计划。
- 页面没更新时按 `Ctrl + F5` 强刷。
