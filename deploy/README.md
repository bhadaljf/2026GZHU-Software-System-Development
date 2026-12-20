# 部署说明

负责人：6 号　状态：第三阶段收尾版（2026-12-20）

页面演示支持 **小数据集** 与 **15 万数据集**。Windows 用 Git Bash 或 PowerShell 均可。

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

## 2 运行小数据集

生成小数据集库（16 名考生、8 个计划）：

```bash
python test_w2.py
```

启动页面：

```bash
SIM_DB=./test.db python -m uvicorn src.api.main:app --port 8001
```

PowerShell：

```powershell
$env:SIM_DB="./test.db"
python -m uvicorn src.api.main:app --port 8001
```

浏览器打开：

```text
http://127.0.0.1:8001
```

01 运行控制 → 数据规模选 **小数据集** → 新建运行 → 完整运行。

## 3 运行 15 万数据集

先建 15 万库并执行四批，约 3—4 分钟：

```bash
python -m scripts.run_large --db data/app_large.db
```

记下输出里的 `run_id`，例如 `RUN20261220-01`。然后启动页面：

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

01 运行控制 → 数据规模选 **15 万** → “已有运行”里选脚本输出的 `run_id`；
也可以新建运行后点“完整运行”，约 3—4 分钟。

## 4 停止

在运行 `uvicorn` 的终端按 `Ctrl + C`。

## 说明

- 小数据集服务用 `test.db`（8001），15 万服务用 `data/app_large.db`（8002），两个库不要混用；混用会返回 409。
- 页面新建运行前，先确认数据规模与当前服务对应的库一致。
- 启动服务时不要加 `--reload`，避免后台投档中途重启。
- `mock` 仅用于测试与页面排练，不属于部署入口；最终演示使用小数据集和 15 万真实模式。
- 页面没更新时按 `Ctrl + F5` 强刷。
