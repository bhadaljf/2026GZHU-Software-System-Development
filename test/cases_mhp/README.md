# MHP 真实小数据用例集

本目录的用例以 `db/seed_small.sql`（2 号人工基准数据）为准：

- 初中：M01、M02
- 高中：H01、H02（第三批），H03、H04（第四批）
- 考生：S00—S15，共 16 人
- 计划：P01—P08，共 8 条
- `data/small/dataset.json` 由 `test/auto/sql_to_json.py` 从该 SQL 生成

## 用例

| 编号 | 场景 | 计划/名额 | 核心断言 |
|---|---|---|---|
| c01 | 梯度优先 | P02 的 M02 子名额 4 | T2 第 2 志愿 S01 先于 T5 第 1 志愿 S05 |
| c02 | 名额分配隔离 | P05 的 M01 5 + M02 3 | M02 的 S11(600) 不能挤占 M01 的 S06(530) |
| c03 | 名额结转 | P01/P02 → P03，P04/P05 → P06 | P03 转入 11、P06 转入 7，第三批在结转后录取 |

## 志愿覆盖说明

`seed_small.sql` 只录入了 8 条“典型志愿”，不足以覆盖上述三个场景。三个 case 均只覆盖**志愿表**；学生分数、学校、计划、名额子计划、自招资格仍取 `data/small/dataset.json` 的真实数据，没有改动分数或计划名额。

覆盖关系写在 `test/auto/harness.py` 的 `CASE_VOLUNTEERS` 中。

## 预期口径

- `admit_order`：计划内从 1 连续编号（`docs/00_契约.md` §2.3）。
- 无人录取：`min_score`、`last_student`、`last_score` 为 `"无"`，`last_vol_seq` 为 `null`。
- 结转：P01/P02 汇总到 P03，P04/P05 汇总到 P06；第三、四批余缺不互转。
