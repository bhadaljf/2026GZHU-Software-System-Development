# c06 异常输入：validate() 拦截坏数据

> **规则依据**：任务书 §四.2、§五；U09；R9。
> **测试对象**：2 号 `src/validate.py:validate(dataset)`。
> **执行方式**：`python test/auto/test_validate.py`
> **说明**：本 case 不跑投档引擎，只构造坏数据集并检查 `Issue`。

## 1. 基线数据

使用 `data/small/dataset.json` 的真实 MHP 数据：

- 2 所初中、4 所高中、16 名考生、8 条计划；
- `validate(base)` 应为 0 个 error。

## 2. 坏数据清单与预期

| 编号 | 坏数据构造 | 预期 `Issue` |
|---|---|---|
| E01 | 在 `students` 末尾追加一名 `student_id=S00` 的重复考生 | `student` 表，消息包含“重复考生” |
| E02 | 把一条志愿的 `plan_id` 改成不存在的 `P99` | `volunteer` 表，消息包含“plan_id不存在” |
| E03 | 把 S00 的 `score` 改成 `-1` | `student` 表，消息包含“非法分数” |
| E04 | 把 S01 的 `score/tie_seq` 改成与 S00 相同 | `student` 表，消息包含“重复tie_seq” |
| E05 | 追加与已有志愿相同的 `(year,student_id,batch,seq)` | `volunteer` 表，消息包含“重复志愿记录” |
| E06 | 把 S01 在 H01 的自招 rank 改成与 S00 相同的 1 | `self_recruit_eligibility` 表，消息包含“重复考核rank” |
| E07 | 把 P01 的 `quota` 改成 `-1` | `plan` 表，消息包含“计划名额非法” |
| E08 | 把 P02 的 M01 子计划改成 `999`，使子计划合计超过 P02 主计划 `quota=10` | `quota_plan` 表，消息包含“名额分配子计划合计” |

## 3. 已知遗留缺陷

### GAP-01：已修复

2026-12-12 复核最新 `src/validate.py`：W3-09 已加入 `quota_plan` 合计校验。把 P02/M01 子计划改为 `999` 后，`validate()` 返回 1 个 error：

```text
quota_plan: P02 名额分配子计划合计...≠计划名额10
```

E08 已作为必过测试加入 `test_validate.py`。

### GAP-02：重复 plan_id 仍未拦截

复制一条 P01 计划记录后，`validate()` 仍返回 0 个 error。当前只构建了 `plan_ids` 集合，没有产生重复主键 Issue。该缺口保留为遗留缺陷，建议 2 号补校验。

## 4. 结论

- E01—E08 应成功返回 `Issue`，`test_validate.py` 全部 PASS；
- GAP-01 已修复；GAP-02 仍遗留；
- 本 case 不产生录取结果、余额或统计，不需要 `expected.json`。
