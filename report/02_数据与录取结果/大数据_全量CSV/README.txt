大数据 全量数据表
========================================
run_id: RUN20261224-01
data_version: large-v1-seed20261119
encoding: UTF-8 with BOM
source: current dev ef69a7c, seed=20261119

表文件与行数：
  run.csv         1 行  运行快照
  middle_school.csv       500 行  初中
  high_school.csv       150 行  高中
  student.csv    150000 行  考生
  plan.csv       246 行  招生计划
  quota_plan.csv      5890 行  名额到校
  self_recruit_eligibility.csv      9271 行  自主招生资格
  volunteer.csv   1230526 行  志愿
  admit_result.csv     87132 行  录取结果
  carry_log.csv        29 行  结转日志
  plan_summary.csv       246 行  计划汇总

合计行数: 2714517

说明：
1. 以上为本次运行的全量表；Word 报告和 Excel 汇总工作簿只展示汇总和抽样。
2. 录取结果由 3 号引擎产生，2 号负责数据生成/导入；投档日志、结转日志同样来自本次运行。
3. CSV 第一行为字段名。