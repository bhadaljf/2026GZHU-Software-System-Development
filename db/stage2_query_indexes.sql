-- ============================================================
-- A. 5 条查询索引
-- 只补 db/schema_log.sql 里还没有的；已有的 idx_admit_result_run_plan、
-- idx_admit_result_run_batch、idx_admit_log_run_student、idx_admit_log_run_plan_reason、
-- idx_carry_log_run_target 不要重复建。

CREATE INDEX IF NOT EXISTS idx_admit_result_run_student
    ON admit_result (run_id, student_id);

CREATE INDEX IF NOT EXISTS idx_admit_result_run_batch_student
    ON admit_result (run_id, batch, student_id);

CREATE INDEX IF NOT EXISTS idx_volunteer_batch_student
    ON volunteer (batch, student_id);

CREATE INDEX IF NOT EXISTS idx_volunteer_student_year
    ON volunteer (student_id, year, batch, seq);

CREATE INDEX IF NOT EXISTS idx_plan_school_batch
    ON plan (high_school_id, batch, plan_id);

-- ============================================================
-- B. W3新增：投档引擎核心索引（移除不存在的quota_plan索引）
CREATE INDEX IF NOT EXISTS idx_volunteer_plan_batch_seq
    ON volunteer (plan_id, batch, seq);

CREATE INDEX IF NOT EXISTS idx_student_junior_score
    ON student (junior_school_id, score DESC);

CREATE INDEX IF NOT EXISTS idx_student_score_desc_tie
    ON student (score DESC, tie_seq);

CREATE INDEX IF NOT EXISTS idx_plan_batch_id
    ON plan (batch, plan_id);


-- ============================================================
-- C. 统计汇总表
-- 一行 = 一个 (run_id, plan_id)。4 号统计优先读它，读不到就回退在线聚合（慢）。
-- 不要加外键：run 表由 1 号另一份 DDL 建，加外键会让建表顺序变成硬依赖。

CREATE TABLE IF NOT EXISTS plan_summary (
    run_id            TEXT    NOT NULL,
    plan_id           TEXT    NOT NULL,
    batch             INTEGER NOT NULL,
    category          TEXT,
    school_id         TEXT,
    school_name       TEXT,
    quota             INTEGER NOT NULL DEFAULT 0,
    carry_in          INTEGER NOT NULL DEFAULT 0,
    quota_total       INTEGER NOT NULL DEFAULT 0,
    admitted_count    INTEGER NOT NULL DEFAULT 0,
    remaining         INTEGER NOT NULL DEFAULT 0,
    min_score         INTEGER,
    max_score         INTEGER,
    last_student_id   TEXT,
    last_score        INTEGER,
    last_tie_seq      INTEGER,
    last_volunteer_no INTEGER,
    last_admit_order  INTEGER,
    PRIMARY KEY (run_id, plan_id)
);
