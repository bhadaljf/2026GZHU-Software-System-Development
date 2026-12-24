小数据 全量数据表
========================================
run_id: RUN20261224-02
data_version: small-seed_small
encoding: UTF-8 with BOM
source: current dev ef69a7c, seed=20261119

表文件与行数：
  run.csv         1 行  运行快照
  middle_school.csv         2 行  初中
  high_school.csv         4 行  高中
  student.csv        16 行  考生
  plan.csv         8 行  招生计划
  quota_plan.csv         4 行  名额到校
  self_recruit_eligibility.csv         4 行  自主招生资格
  volunteer.csv         8 行  志愿
  admit_result.csv         4 行  录取结果
  admit_log.csv         8 行  投档日志
  carry_log.csv         3 行  结转日志
  plan_summary.csv         8 行  计划汇总

合计数据行: 70

说明：
1. 本目录为小数据全量表；Excel 工作簿《小数据_模拟数据与录取结果.xlsx》包含全部小数据及结果。
2. 录取结果由 3 号引擎产生，2 号负责数据生成/导入；投档日志、结转日志同样来自本次运行。
3. 未录取考生逐人清单见上级目录的 小数据_未录取考生.csv（12 人）。
4. CSV 第一行为字段名。
