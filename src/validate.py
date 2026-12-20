# src/validate.py
"""导入校验(2号)。
拦截：重复考生、非法分数、重复志愿、无效计划、同分序号重复、计划超额。
报错须给出定位信息（表、行、主键），不吞异常。

W3 增补（见 docs/11_W3缺陷修复记录.md）：
- W3-09 名额分配子计划合计必须等于 plan.quota（计划超额/漏分都拦）；
- W3-10 志愿的 batch 必须与所报计划的 batch 一致（错批志愿属于无效计划）；
- W3-11 同一考生同批次重复填同一计划要拦（按 plan 去重，不只按 seq）；
- W3-12 计划总量对应的录取率偏离 56%—60% 时给 warn，不阻止入库。
- W3-13 重复 plan_id 必须拦截（期末验收 GAP-02，见 docs/05_测试报告.md）。
"""
from collections import defaultdict
from typing import Dict, List
from src.types import Dataset, Issue

# 计划总量对应的目标录取率区间（分工书：56%—60%）
ADMIT_RATIO_RANGE = (0.56, 0.60)


def validate(dataset: Dataset) -> List[Issue]:
    """内存数据集全套静态校验，返回错误列表 R39"""
    issues: List[Issue] = []  # 初始化错误收集列表

    mid_school_ids = {m.school_id for m in dataset.middle_schools}   # 收集全部初中ID集合，用于外键校验
    high_school_ids = {h.school_id for h in dataset.high_schools}   # 收集全部高中ID集合
    student_ids = {s.student_id for s in dataset.students}           # 收集全部考生ID集合
    plan_ids = {p.plan_id for p in dataset.plans}                   # 收集全部计划ID集合

    # ========== 1.重复考生校验：student_id主键唯一 ==========
    if len(student_ids) != len(dataset.students):
        seen = set()
        for s in dataset.students:
            if s.student_id in seen:
                issues.append(Issue(
                    level="error", table="student", key=s.student_id,
                    message=f"重复考生student_id={s.student_id}"
                ))
            seen.add(s.student_id)

    # ========== 2.高中表校验：recruit_batch只能是3、4 规则R6 ==========
    for hs in dataset.high_schools:  # 遍历全部高中做校验
        if hs.recruit_batch not in (3, 4):  # 判断接收批次非法 R6
            issues.append(Issue(  # 追加错误
                level="error", table="high_school", key=hs.school_id,
                message=f"recruit_batch={hs.recruit_batch}, 只能为3或4(R6)"
            ))

    # 构建高中ID → recruit_batch映射，给计划校验使用
    high_recruit_map: Dict[str, int] = {h.school_id: h.recruit_batch for h in dataset.high_schools}

    # ==========3.计划表校验 R6/R10 ==========
    # W3-13：plan_id 是主键，内存数据集也不能容忍重复，否则入库时主键冲突
    # 或后续 Engine 按 plan_id 建映射时会静默覆盖。与重复考生采用同一处理方式。
    if len(plan_ids) != len(dataset.plans):
        seen_plan_ids = set()
        for p in dataset.plans:
            if p.plan_id in seen_plan_ids:
                issues.append(Issue(
                    level="error", table="plan", key=p.plan_id,
                    message=f"重复计划plan_id={p.plan_id}"
                ))
            seen_plan_ids.add(p.plan_id)

    for p in dataset.plans:  # 遍历全部招生计划
        rt = high_recruit_map.get(p.high_school_id)  # 取出该高中的统招接收批次
        if rt == 4 and p.batch in (1, 2):  # 4批高中禁止生成1/2批次计划 R6
            issues.append(Issue(
                level="error", table="plan", key=p.plan_id,
                message=f"该高中recruit_batch=4,禁止batch={p.batch}计划(R6)"
            ))
        if p.control_line < 492:  # 计划控制线小于全局最低控制线L=492 R10
            issues.append(Issue(
                level="error", table="plan", key=p.plan_id,
                message=f"计划控制线{p.control_line},不得小于L=492(R10)"
            ))
        if p.quota < 0 or p.remaining < 0:  # 计划名额、剩余名额不能为负数
            issues.append(Issue(
                level="error", table="plan", key=p.plan_id,
                message=f"计划名额非法,quota={p.quota}, remaining={p.remaining}"
            ))

    # ==========4.考生分数合法性校验 R39 ==========
    for st in dataset.students:  # 遍历考生校验分数
        if not (0 <= st.score <= 750):  # 分数越界判断 R39
            issues.append(Issue(
                level="error", table="student", key=st.student_id,
                message=f"非法分数score={st.score}(R39)"
            ))

    # ==========5. （score,tie_seq）全局唯一校验 R39 ==========
    seen_score_tie = set()  # 集合存储已经出现过的(分数,同分序号)
    for st in dataset.students:  # 遍历考生检查同分序号重复
        key = (st.score, st.tie_seq)  # 组装联合key
        if key in seen_score_tie:  # 检测重复 R39
            issues.append(Issue(
                level="error", table="student", key=st.student_id,
                message=f"同总分{st.score}下重复tie_seq={st.tie_seq}(R39)"
            ))
        seen_score_tie.add(key)  # 加入已看见集合

    # ==========6.自招资格：同一高中rank必须唯一 R21 ==========
    seen_high_rank = set()  # 存储(高中id,rank)联合集合
    for e in dataset.self_recruit_eligibilities:  # 遍历自招资格
        k = (e.high_school_id, e.rank)  # 组装联合key
        if k in seen_high_rank:  # 同高中rank重复 R21
            issues.append(Issue(
                level="error", table="self_recruit_eligibility", key=f"{e.student_id},{e.high_school_id}",
                message=f"同一高中{e.high_school_id}重复考核rank={e.rank}(R21)"
            ))
        seen_high_rank.add(k)  # 加入集合

    # ==========7.志愿校验：批次上限、志愿主键唯一性 R7 + W3-10/W3-11 ==========
    batch_max_seq = {1: 1, 2: 3, 3: 6, 4: 6}  # 各批次志愿最大上限 R7
    plan_batch_of: Dict[str, int] = {p.plan_id: p.batch for p in dataset.plans}  # 计划->批次，查错批志愿
    seen_volunteer_key = set()  # 用于检测重复志愿（year,student_id,batch,seq）
    seen_stu_plan = set()  # W3-11：同一考生同批次重复填同一计划
    for v in dataset.volunteers:  # 遍历志愿
        limit = batch_max_seq.get(v.batch, 0)  # 取出该批次最大序号
        if v.seq > limit:  # 志愿序号超限 R7
            issues.append(Issue(
                level="error", table="volunteer", key=f"{v.year},{v.student_id},{v.batch},{v.seq}",
                message=f"批次{v.batch}志愿序号{v.seq}超过上限{limit}(R7)"
            ))
        # 重复志愿校验（契约：year+student_id+batch+seq唯一）
        vk = (v.year, v.student_id, v.batch, v.seq)
        if vk in seen_volunteer_key:
            issues.append(Issue(
                level="error", table="volunteer", key=f"{v.year},{v.student_id},{v.batch},{v.seq}",
                message=f"重复志愿记录(year,student_id,batch,seq)"
            ))
        seen_volunteer_key.add(vk)

        # W3-10：志愿所在批次必须与被报计划的批次一致，否则属于"无效计划"志愿 R39
        plan_b = plan_batch_of.get(v.plan_id)
        if plan_b is not None and plan_b != v.batch:
            issues.append(Issue(
                level="error", table="volunteer",
                key=f"{v.year},{v.student_id},{v.batch},{v.seq}",
                message=f"志愿批次{v.batch}与计划{v.plan_id}所属批次{plan_b}不一致(R39)"
            ))

        # W3-11：同一考生同批次把同一计划填两遍，等于白占一个志愿位
        spk = (v.year, v.student_id, v.batch, v.plan_id)
        if spk in seen_stu_plan:
            issues.append(Issue(
                level="error", table="volunteer",
                key=f"{v.year},{v.student_id},{v.batch},{v.seq}",
                message=f"同一考生同批次重复填报计划{v.plan_id}"
            ))
        seen_stu_plan.add(spk)

    # ==========7.5 W3-09 名额分配子计划合计必须等于 plan.quota ==========
    quota_sum: Dict[str, int] = defaultdict(int)  # plan_id -> 到校子计划合计
    for qp in dataset.quota_plans:  # 累加各计划的到校名额
        quota_sum[qp.plan_id] += qp.quota
    for p in dataset.plans:
        if p.category != "quota":  # 非名额分配计划不该有到校子计划
            if quota_sum.get(p.plan_id):
                issues.append(Issue(
                    level="error", table="quota_plan", key=p.plan_id,
                    message=f"非名额分配计划{p.plan_id}却存在到校子计划"
                ))
            continue
        got = quota_sum.get(p.plan_id, 0)  # 实际分到各初中的合计
        if got != p.quota:  # 超额或漏分都不行（R22/R27 的对账基础）
            issues.append(Issue(
                level="error", table="quota_plan", key=p.plan_id,
                message=f"名额分配子计划合计{got}≠计划名额{p.quota}"
            ))

    # ==========7.6 W3-12 计划总量对应录取率（warning，不阻止入库）==========
    # 只对 large 档生效：56%—60% 是 large 生成器的设计目标（W3-02 按 60% 反推总量）；
    # small 是 W1 手工切分的对账基线（16 考生 / 90 名额 = 562.5%），本就不该用该区间衡量。
    scale = (getattr(dataset, "data_version", "") or "").split("-")[0].lower()
    if scale == "large" and dataset.students:
        total_plan = sum(p.quota for p in dataset.plans)  # 全批次计划合计，一个名额对应一个录取
        ratio = total_plan / len(dataset.students)  # 计划覆盖率≈理论上限录取率
        low, high = ADMIT_RATIO_RANGE
        if not (low <= ratio <= high):
            issues.append(Issue(
                level="warn", table="plan", key="TOTAL",
                message=(f"计划总量{total_plan}对{len(dataset.students)}名考生的覆盖率为"
                         f"{ratio:.2%}，偏离录取率区间{low:.0%}—{high:.0%}")
            ))

    # ==========8.外键完整性校验 ==========
    for s in dataset.students:  # 考生外键检查：junior_school_id必须存在于初中表
        if s.junior_school_id not in mid_school_ids:
            issues.append(Issue(
                level="error", table="student", key=s.student_id,
                message=f"不存在的初中id {s.junior_school_id}"
            ))

    for p in dataset.plans:  # 计划外键检查：high_school_id必须存在高中表
        if p.high_school_id not in high_school_ids:
            issues.append(Issue(
                level="error", table="plan", key=p.plan_id,
                message=f"不存在的高中id {p.high_school_id}"
            ))

    for qp in dataset.quota_plans:  # 名额分配子计划外键校验
        if qp.plan_id not in plan_ids:
            issues.append(Issue(
                level="error", table="quota_plan", key=f"{qp.plan_id},{qp.junior_school_id}",
                message=f"plan_id不存在 {qp.plan_id}"
            ))
        if qp.junior_school_id not in mid_school_ids:
            issues.append(Issue(
                level="error", table="quota_plan", key=f"{qp.plan_id},{qp.junior_school_id}",
                message=f"junior_school_id不存在 {qp.junior_school_id}"
            ))

    for v in dataset.volunteers:  # 志愿外键校验：student_id、plan_id必须存在
        if v.student_id not in student_ids:
            issues.append(Issue(
                level="error", table="volunteer", key=f"{v.year},{v.student_id},{v.batch},{v.seq}",
                message=f"student_id不存在 {v.student_id}"
            ))
        if v.plan_id not in plan_ids:
            issues.append(Issue(
                level="error", table="volunteer", key=f"{v.year},{v.student_id},{v.batch},{v.seq}",
                message=f"plan_id不存在 {v.plan_id}"
            ))

    return issues  # 返回全部校验结果