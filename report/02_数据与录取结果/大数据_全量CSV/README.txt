大数据 全量数据表
========================================
run_id: RUN20261224-01
data_version: large-v1-seed20261119
encoding: UTF-8 with BOM
source: current dev ef69a7c, seed=20261119

表文件与数据行数：
  run.csv         1 行  运行快照
  middle_school.csv       500 行  初中
  high_school.csv       150 行  高中
  student.csv    150000 行  考生
  plan.csv       246 行  招生计划
  quota_plan.csv      5890 行  名额到校
  self_recruit_eligibility.csv      9271 行  自主招生资格
  volunteer.csv   1230526 行  志愿
  admit_result.csv     87132 行  录取结果
  admit_log_part1.csv   650000 行  投档日志（第 1 部分）
  admit_log_part2.csv   580526 行  投档日志（第 2 部分）
  carry_log.csv        29 行  结转日志
  plan_summary.csv       246 行  计划汇总

合计数据行: 2714517
投档日志合计: 650000 + 580526 = 1230526 行

说明：
1. 本目录为大数据全量表；Excel 工作簿《大数据_模拟数据与录取结果_汇总与抽样.xlsx》展示汇总、全量小表及抽样明细。
2. 录取结果由 3 号引擎产生，2 号负责数据生成/导入；投档日志、结转日志同样来自本次运行。
3. 投档日志共 1,230,526 行，因 GitHub 单文件 100 MB 限制，拆分为 admit_log_part1.csv 和 admit_log_part2.csv；两个文件都保留表头，数据行合计仍为 1,230,526。
4. 全部录取名单可按 batch 字段过滤 admit_result.csv。
5. 未录取考生全量 62,868 人见上级目录的 大数据_未录取考生_全量.csv。
6. CSV 第一行为字段名。
