"""两档虚构数据生成(2 号)。
数据规模取 config/rules.toml 的 data 段:小数据集供对账,15 万规模数据供演示。
同一 seed 与同一配置重复生成结果一致(R8)。

W3 修订(W3-01 ~ W3-05,见 docs/11_W3缺陷修复记录.md):
- W3-01 同分序号改为"同分内序号",消除 (score,tie_seq) 空间不足导致的死循环;
- W3-02 计划总量按录取率 56%—60% 反推,不再按单校区间瞎拍;
- W3-03 名额分配子计划合计严格等于 quota,不再超额或漏分;
- W3-04 志愿按"冲→稳→保"排序并引入档内随机,避免全体志愿趋同;
- W3-05 统招计划控制线统一为全市最低控制线 L;自招按提示"高于 L"另设。
"""
import bisect  # W3-04：按分数在"计划基准分"数组里二分定位冲/稳/保区间
import json
import os
import random  # 导入随机数模块，用来生成随机考生、志愿、名额
import tomllib  # 导入toml解析库，读取rules.toml配置
import dataclasses
from pathlib import Path  # W3：按文件位置定位配置，避免依赖 cwd
from typing import Dict, List, Sequence, Tuple  # 导入类型提示，方便静态检查

from src.types import (Dataset, HighSchool, MiddleSchool, Plan, QuotaPlan,  # 导入全部数据类
                       SelfRecruitEligibility, Student, Volunteer)

# 项目根目录：src/gen_data.py 的上两级，用来拼 config/rules.toml 的绝对路径
ROOT = Path(__file__).resolve().parents[1]
RULES_PATH = ROOT / "config" / "rules.toml"

# 各批次志愿上限（R7：一批 1、二批 3、三批 6、四批 6）
BATCH_MAX_SEQ = {1: 1, 2: 3, 3: 6, 4: 6}

# 计划覆盖率（计划总量 / 考生数）。注意它与"实际录取率"不是一回事：
# 计划只决定理论上限，实际录取率由 3 号引擎跑完后统计（部分计划因志愿不足或分数不够空着）。
# 实测：覆盖率取 60% 时，15 万数据集计划总额 90000/150000，落在分工书的 56%—60% 区间内；
# 取 62% 会越过上沿，validate 会按 W3-12 报 warn。实际录取率待 3 号引擎跑完回填（见 docs/11 第 2.2 节）。

TARGET_ADMIT_RATIO = 0.60


def _load_rules() -> dict:
    """读取 config/rules.toml；用绝对路径，保证在任何 cwd 下都可复现(R8)。"""
    with open(RULES_PATH, "rb") as f:  # 二进制打开 toml，tomllib 要求 rb
        return tomllib.load(f)


def _largest_remainder(total: int, weights: Sequence[float], minimum_each: int = 1) -> List[int]:
    """
    最大余数法把 total 精确拆成 len(weights) 份，且每份 >= minimum_each。
    W3-03：名额分配到校必须"合计严格等于 quota"，不能用独立 randint 累加。
    :param total: 待拆分的总额（如名额分配计划的 quota）
    :param weights: 各校权重（此处用随机数制造差异）
    :param minimum_each: 每份下限，至少 1，保证每所被选中的初中真有名额
    :return: 长度等于 len(weights) 的整数列表，sum(result) == total
    """
    k = len(weights)  # 被分配的学校数
    if k == 0:
        return []
    if total < k * minimum_each:  # 总额连保底都不够，只能每校给最小值
        raise ValueError(f"总额 {total} 不足以给 {k} 所学校各 {minimum_each} 个名额")
    rest = total - k * minimum_each  # 扣掉保底后剩余的可分配额度
    w_sum = sum(weights) or 1.0  # 权重和，防止除零
    exact = [rest * w / w_sum for w in weights]  # 按权重计算的精确份额（可能带小数）
    floors = [int(x) for x in exact]  # 先向下取整
    remainder = rest - sum(floors)  # 取整后还差多少，用最大余数补齐
    order = sorted(range(k), key=lambda i: exact[i] - floors[i], reverse=True)  # 余数从大到小
    for i in order[:remainder]:  # 前 remainder 个学校各 +1，保证总和精确
        floors[i] += 1
    return [f + minimum_each for f in floors]  # 加回保底值


def generate(scale: str, out_dir: str, seed: int) -> Dataset:
    """
    生成模拟数据集,seed保证可复现 R8
    :param scale: "small"小数据集 / "large"15万规模
    :param out_dir: 输出目录(small用来序列化落盘,large不落地)
    :param seed: 随机种子,固定seed保证每次生成结果完全一致
    :return: Dataset内存数据集对象,包含学校、考生、计划、志愿等全部数据
    """
    rng = random.Random(seed)  # 实例化随机对象，绑定种子，全局复用这个rng保证一致性
    year = 2026  # 模拟招生年度，固定
    # W3：large 的数据口径变了(分数同分序号、计划总量、名额分配)，版本号升 v2，便于 run 快照区分
    data_version = f"{scale}-v2-seed{seed}" if scale == "large" else f"{scale}-v1-seed{seed}"

    if scale == "small":
        # ========== small 小数据集【W1完整实现，用于对账推演；W3 未改动，保证对账基线不变】==========
        mid_schools = [  # 初始化2所初中，用于小样本对账测试
            MiddleSchool(school_id="M01", name="初中A", district="A区"),
            MiddleSchool(school_id="M02", name="初中B", district="B区"),
        ]

        high_schools = [  # 初始化4所高中，H01/H02=3批次；H03/H04=4批次
            HighSchool(school_id="H01", name="示范高中1", type="demo", recruit_batch=3),
            HighSchool(school_id="H02", name="示范高中2", type="demo", recruit_batch=3),
            HighSchool(school_id="H03", name="普高3", type="normal", recruit_batch=4),
            HighSchool(school_id="H04", name="普高4", type="normal", recruit_batch=4),
        ]

        students: List[Student] = []  # 考生空列表，存放生成的考生对象
        used_score_tie = set()  # 记录已经占用(score,tie_seq)，保证同分序号全局唯一
        for idx in range(16):  # 循环生成16个考生，small固定16人
            sid = f"S{idx:02d}"  # 生成考生编号，S00~S15
            name = f"考生{idx}"  # 生成考生姓名
            j_sid = rng.choice(["M01", "M02"])  # 随机分配所属初中
            while True:  # 循环直到找到不重复的分数+同分序号
                score = rng.randint(450, 740)  # 随机分数区间450‑740
                tie_seq = rng.randint(1, 200)  # 随机同分序号，用来区分同分考生
                if (score, tie_seq) not in used_score_tie:  # 判断这个组合没有被占用
                    used_score_tie.add((score, tie_seq))  # 加入占用集合标记
                    break  # 跳出while循环，拿到合法唯一的(分数,同分序号)
            students.append(Student(
                student_id=sid,
                name=name,
                junior_school_id=j_sid,
                score=score,
                tie_seq=tie_seq
            ))  # 组装考生对象，加入考生列表

        plans = [  # W1手动预切分计划；自动切分逻辑在large分支实现
            Plan(plan_id="P01", year=year, high_school_id="H01", batch=1, category="self_recruit", quota=4, control_line=500, remaining=4),
            Plan(plan_id="P02", year=year, high_school_id="H01", batch=2, category="quota", quota=10, control_line=492, remaining=10),
            Plan(plan_id="P03", year=year, high_school_id="H01", batch=3, category="unified", quota=16, control_line=492, remaining=16),
            Plan(plan_id="P04", year=year, high_school_id="H02", batch=1, category="self_recruit", quota=2, control_line=520, remaining=2),
            Plan(plan_id="P05", year=year, high_school_id="H02", batch=2, category="quota", quota=8, control_line=492, remaining=8),
            Plan(plan_id="P06", year=year, high_school_id="H02", batch=3, category="unified", quota=12, control_line=492, remaining=12),
            Plan(plan_id="P07", year=year, high_school_id="H03", batch=4, category="unified", quota=20, control_line=492, remaining=20),
            Plan(plan_id="P08", year=year, high_school_id="H04", batch=4, category="unified", quota=18, control_line=492, remaining=18),
        ]

        quota_plans = [  # 名额分配子计划，绑定plan_id和初中，指标到校
            QuotaPlan(plan_id="P02", junior_school_id="M01", quota=6),
            QuotaPlan(plan_id="P02", junior_school_id="M02", quota=4),
            QuotaPlan(plan_id="P05", junior_school_id="M01", quota=5),
            QuotaPlan(plan_id="P05", junior_school_id="M02", quota=3),
        ]

        self_recruit: List[SelfRecruitEligibility] = []  # 自招资格空列表，存放获得自招资格考生
        rank_h01 = 1  # H01自招rank起始值，自招排名从1开始
        rank_h02 = 1  # H02自招rank起始值
        for s in students[:6]:  # 取前6位考生，随机发放H01自招资格
            if rng.random() > 0.4:  # 随机概率0.6发放资格
                self_recruit.append(SelfRecruitEligibility(student_id=s.student_id, high_school_id="H01", status="ok", rank=rank_h01))
                rank_h01 += 1  # rank自增，保证该高中内排名唯一
        for s in students[8:14]:  # 取部分考生给H02自招资格
            if rng.random() > 0.5:  # 随机概率0.5发放资格
                self_recruit.append(SelfRecruitEligibility(student_id=s.student_id, high_school_id="H02", status="ok", rank=rank_h02))
                rank_h02 += 1  # rank自增，保证该高中内排名唯一

        volunteers: List[Volunteer] = []  # 志愿空列表，存放所有考生志愿记录
        batch_plan_map = {  # 批次‑可选计划映射：每个批次可以选哪些plan
            1: ["P01", "P04"],
            2: ["P02", "P05"],
            3: ["P03", "P06"],
            4: ["P07", "P08"],
        }
        batch_max = BATCH_MAX_SEQ  # 各批次志愿最大上限，和规则文档对齐R7
        for st in students:  # 遍历每个考生，生成该考生全部批次志愿
            for b in [1, 2, 3, 4]:  # 循环4个招生批次
                max_seq = batch_max[b]  # 取出本批次最多能填几条志愿
                avail_plans = batch_plan_map[b]  # 取出该批次可选计划id列表
                pick_cnt = rng.randint(0, max_seq)  # 随机选多少条志愿，允许0条（不填）
                chosen = rng.sample(avail_plans, k=min(pick_cnt, len(avail_plans)))  # 不重复抽样志愿
                for idx, pid in enumerate(chosen):  # 遍历选中计划，生成志愿记录
                    seq = idx + 1  # 志愿序号从1开始
                    volunteers.append(Volunteer(
                        year=year,
                        student_id=st.student_id,
                        batch=b,
                        seq=seq,
                        plan_id=pid
                    ))

        ds = Dataset(  # 组装完整Dataset对象，打包所有维度数据
            middle_schools=mid_schools,
            high_schools=high_schools,
            students=students,
            plans=plans,
            quota_plans=quota_plans,
            self_recruit_eligibilities=self_recruit,
            volunteers=volunteers,
            data_version=data_version,
            seed=seed
        )
        return ds

    elif scale == "large":
        # ========== 15 万规模生成器【W2 实现，W3 修 W3-01~W3-05】==========
        # 口径：3 批高中：总计划 → 自招(≤10%) → 指标到校(50%) → 余额统招；4 批高中只设统招(R5/R6)
        cfg = _load_rules()  # 读配置（绝对路径，任何 cwd 都一致）
        data_cfg = cfg["data"]  # data 段：考生数、初中数、高中数
        total_stu = int(data_cfg["students"])  # 总考生数 150000
        n_mid = int(data_cfg["middle_schools"])  # 初中数 500
        n_high = int(data_cfg["high_schools"])  # 公办高中数 150
        control_line = int(cfg["control_line"])  # 全市最低控制线 L=492
        plan_ratio = cfg["plan_ratio"]
        self_recruit_cap = float(plan_ratio["self_recruit_cap"])  # 自招上限 0.10
        quota_ratio = float(plan_ratio["quota_ratio"])  # 名额分配 0.50

        # ---- 初中：一次生成，全体批次共用 ----
        mid_schools: List[MiddleSchool] = [
            MiddleSchool(  # 每所初中：编号 M0000~M0499、名称、片区(0~7 循环)
                school_id=f"M{i:04d}",
                name=f"初中_{i:04d}",
                district=f"片区{i % 8}",
            )
            for i in range(n_mid)
        ]

        # ---- 考生分数：先一次性生成，既给考生用，也给高中定基准分用(W3-04d) ----
        # 原来基准分在 520~700 均匀随机，而考生是正态(550,90)，两头对不上：
        # 高分段学校名额远多于高分考生，第四批一度空出 17% 的计划。
        # 改为"按容量分位点取分"：某校基准分 = 全体考生按分降序排到它名额区间中位的那个分数。
        scores_all: List[int] = [max(350, min(740, int(rng.normalvariate(mu=550, sigma=90))))
                                 for _ in range(total_stu)]
        scores_desc = sorted(scores_all, reverse=True)  # 降序排列，按名次取分位

        # ---- 高中：先定接收批次，再按目标覆盖率反推每校总计划(W3-02) ----
        # 目标总计划 = 考生数 × 覆盖率，再按随机权重分摊到 150 所高中并精确对齐总和
        target_total_plan = int(round(total_stu * TARGET_ADMIT_RATIO))  # 150000×0.60 = 90000
        school_weights = [rng.uniform(0.8, 1.2) for _ in range(n_high)]  # 各校权重，制造规模差异
        school_totals = _largest_remainder(target_total_plan, school_weights, minimum_each=120)  # 每校总计划

        high_schools: List[HighSchool] = []
        plans: List[Plan] = []
        batch_pool: Dict[int, List[Tuple[int, str]]] = {1: [], 2: [], 3: [], 4: []}  # 批次 -> [(基准分, plan_id)]
        pid2plan: Dict[str, Plan] = {}  # plan_id -> Plan，避免自招里线性查找(W3 性能)
        pid_seq = 0  # 计划编号自增
        cum_seats = 0  # 已累计的名额数，用来把"容量区间"映射成"分数分位"

        def _new_plan(high_id: str, batch: int, category: str, quota: int,
                      line: int) -> Plan:
            """建一条计划并登记到 plans / batch_pool / pid2plan，返回该计划。"""
            nonlocal pid_seq
            pid = f"P{pid_seq:05d}"  # 计划编号 P00000 起
            pid_seq += 1
            p = Plan(plan_id=pid, year=year, high_school_id=high_id, batch=batch,
                     category=category, quota=quota, control_line=line,
                     remaining=quota)  # remaining 初始等于 quota，投档时由引擎实时扣减(R29)
            plans.append(p)
            pid2plan[pid] = p
            return p

        for sid in range(n_high):
            # 40% 高中在第三批接收统招，其余在第四批；recruit_batch 只允许 3/4(R6)
            recruit_batch = 3 if rng.random() < 0.40 else 4
            hs = HighSchool(school_id=f"H{sid:03d}", name=f"高中_{sid:03d}",
                            type="公办", recruit_batch=recruit_batch)
            high_schools.append(hs)

            total_quota = school_totals[sid]  # 本校总计划(来自按覆盖率反推的分配)
            # 基准分：取本校名额区间在全体考生分数分布上的中位分；只作志愿排序参考线，不作录取控制线(W3-05)
            seat_mid = min(cum_seats + total_quota // 2, len(scores_desc) - 1)  # 名额区间中位对应的名次
            base_score = scores_desc[seat_mid] + rng.randint(-5, 5)  # 小抖动，制造同档学校差异
            cum_seats += total_quota  # 累计名额，推进到下一所学校的分数区间

            if recruit_batch == 4:
                # 第四批高中：只在第四批设统招计划，不生成 1、2 批计划(R6)
                p = _new_plan(hs.school_id, 4, "unified", total_quota, control_line)
                batch_pool[4].append((base_score, p.plan_id))
            else:
                # 第三批高中：一份总计划切三份——自招(≤10%)、名额分配(50%)、统招(余额)(R5)
                sr_quota = int(total_quota * self_recruit_cap)  # 自招，向下取整保证不超 10%
                quota_quota = int(total_quota * quota_ratio)  # 名额分配，总计划 50%
                uni_quota = total_quota - sr_quota - quota_quota  # 余额统招
                if sr_quota > 0:  # 自招控制线按提示"必须高于全市最低控制线"，此处取 L+30
                    p = _new_plan(hs.school_id, 1, "self_recruit", sr_quota, control_line + 30)
                    batch_pool[1].append((base_score, p.plan_id))
                if quota_quota > 0:
                    p = _new_plan(hs.school_id, 2, "quota", quota_quota, control_line)
                    batch_pool[2].append((base_score, p.plan_id))
                if uni_quota > 0:  # 统招计划控制线统一为 L，不自造校线(W3-05)
                    p = _new_plan(hs.school_id, 3, "unified", uni_quota, control_line)
                    batch_pool[3].append((base_score, p.plan_id))

        # ---- 名额分配子计划：合计严格等于该 plan 的 quota(W3-03) ----
        quota_plans: List[QuotaPlan] = []
        for p in [x for x in plans if x.category == "quota"]:  # 只有名额分配计划才有子计划(R22)
            # 被分配到的初中数：约为 quota 的 1/3~1/2，至少 30 所、至多 500 所，且不超过 quota
            low_k = max(30, p.quota // 3)
            high_k = min(n_mid, p.quota, max(low_k, p.quota // 2))
            k = rng.randint(low_k, high_k)
            picked = rng.sample(mid_schools, k=k)  # 随机选 k 所初中
            shares = _largest_remainder(p.quota, [rng.uniform(0.5, 1.5) for _ in range(k)], minimum_each=1)
            for m, q in zip(picked, shares):  # 每所初中一条子计划，合计 == p.quota
                quota_plans.append(QuotaPlan(plan_id=p.plan_id, junior_school_id=m.school_id, quota=q))

        # ---- 志愿候选池：按基准分升序排好，供二分定位冲/稳/保(W3-04) ----
        pool_scores: Dict[int, List[int]] = {b: [s for s, _ in sorted(batch_pool[b])] for b in batch_pool}
        pool_pids: Dict[int, List[str]] = {b: [pid for _, pid in sorted(batch_pool[b])] for b in batch_pool}

        # ---- 第一批：自招资格名单 ----
        # 只有第三批高中才有自招计划；资格随机发放 10%，rank 按高中校内递增且唯一(R21)
        sr_pids = [pid for _, pid in sorted(batch_pool[1])]
        sr_rank: Dict[str, int] = {}  # 高中 -> 下一个可用 rank

        # ---- 考生 + 资格 + 志愿 ----
        students: List[Student] = []
        self_recruit: List[SelfRecruitEligibility] = []
        volunteers: List[Volunteer] = []
        score_seq: Dict[int, int] = {}  # 分数 -> 该分数已出现的同分序号计数(W3-01)

        for idx in range(total_stu):
            sid_str = f"S{idx:08d}"  # 考生编号 S00000000 ~ S00149999
            # 分数：直接用预生成的正态分数（基准分分位与之一致，保证容量与生源对得上）
            score = scores_all[idx]
            # W3-01：同分序号改为"该分数内第几个"，1..N 递增，天然唯一，不会再撞库也不会死循环
            score_seq[score] = score_seq.get(score, 0) + 1
            tie_seq = score_seq[score]
            j_sid = rng.choice(mid_schools).school_id  # 随机分配一所初中
            stu = Student(student_id=sid_str, name=f"考生{idx}", junior_school_id=j_sid,
                          score=score, tie_seq=tie_seq)
            students.append(stu)

            # 自招资格：10% 概率拿到某所第三批高中的资格；总分需达自招计划控制线(R20)
            sr_target_pid: str | None = None  # W3-04b：本生实际填报的自招计划（有资格才填）
            if sr_pids and rng.random() < 0.10:
                sr_pid = rng.choice(sr_pids)
                sr_plan = pid2plan[sr_pid]  # 直接查字典，O(1)
                if score >= sr_plan.control_line:
                    hid = sr_plan.high_school_id
                    sr_rank[hid] = sr_rank.get(hid, 0) + 1  # 校内排名从 1 开始递增(R21)
                    self_recruit.append(SelfRecruitEligibility(
                        student_id=sid_str, high_school_id=hid, status="ok", rank=sr_rank[hid]))
                    # 拿到资格的人 85% 会真的去填这所学校的自招志愿：
                    # 原来志愿按分数窗口随机挑，与资格校完全对不上（实测 75091 条里只命中 63 条），
                    # 自招计划 3391 个全部空转流到第三批，批次结构失真。
                    if rng.random() < 0.85:
                        sr_target_pid = sr_pid

            # 志愿：按"冲→稳→保"分区挑计划，档内随机(W3-04)
            # W3-04c：3% 考生视为放弃填报（一条志愿都不填），其余每个批次至少填 1 条；
            #          否则"每批 0~6 条随机"会有大量考生整批空白，第四批计划填不满。
            give_up = rng.random() < 0.03  # 本生是否放弃填报
            for b in (1, 2, 3, 4):
                pids = pool_pids[b]
                if not pids:  # 该批没有计划就不生成志愿
                    continue
                max_seq = BATCH_MAX_SEQ[b]
                if b == 1:
                    # 第一批只有自招：只有拿到资格并决定填报的人才填，志愿只能报资格校
                    if give_up or sr_target_pid is None:
                        continue
                    volunteers.append(Volunteer(year=year, student_id=sid_str, batch=1,
                                                seq=1, plan_id=sr_target_pid))
                    continue
                if give_up:  # 放弃填报的人不生成后续批次志愿
                    continue
                scores = pool_scores[b]
                pos = bisect.bisect_left(scores, score)  # 第一个基准分 >= 考生分的下标
                # 冲：基准分高于自己的学校，取最近的若干所(更远的"够不着"，排在更前)
                rush = list(range(pos, min(pos + 12, len(pids))))
                # 稳：基准分略低于自己，分数刚好够
                steady = list(range(max(0, pos - 6), pos))
                # 保：基准分明显低于自己，兜底；位次太靠前(低分考生)时兜底池改取最低分的若干所
                safe = list(range(max(0, pos - 18), max(0, pos - 6)))
                if not safe:  # 低分考生没有更低的学校可保底，就报全区基准分最低的几所
                    safe = list(range(0, min(12, len(pids))))

                def _pick(window: List[int], n: int) -> List[int]:
                    """从一个窗口里随机取至多 n 个下标，模拟同一档内考生的偏好差异。"""
                    if not window or n <= 0:
                        return []
                    take = min(n, len(window))
                    return rng.sample(window, take)

                ordered: List[int] = []  # 志愿优先顺序：先冲，再稳，最后保
                # 冲多给 2 个名额、稳 2 个、保 2 个，最终由 pick_cnt 截断
                ordered += _pick(rush, 2)
                ordered += _pick(steady, 2)
                ordered += _pick(safe, 2)
                # 低分考生的兜底池(safe)会和稳/冲窗口重叠，按出现顺序去重，避免同批次重复填同一计划
                _seen_idx = set()
                ordered = [i for i in ordered if not (i in _seen_idx or _seen_idx.add(i))]
                if not ordered:  # 兜底：窗口全空时至少报基准分最低的一所，避免整批空白
                    ordered = [0]
                pick_cnt = rng.randint(1, max_seq)  # 本批填几条志愿，至少 1 条
                for seq_idx, pos_idx in enumerate(ordered[:pick_cnt]):
                    volunteers.append(Volunteer(year=year, student_id=sid_str, batch=b,
                                                seq=seq_idx + 1, plan_id=pids[pos_idx]))

        return Dataset(
            middle_schools=mid_schools,
            high_schools=high_schools,
            students=students,
            plans=plans,
            quota_plans=quota_plans,
            self_recruit_eligibilities=self_recruit,
            volunteers=volunteers,
            data_version=data_version,
            seed=seed,
        )

    else:
        raise ValueError(f"不支持的scale参数:{scale},允许small/large")


def save_dataset(ds: Dataset, out_dir: str):
    """
    把Dataset序列化为json,保存到out_dir,配套load_dataset
    仅small数据集使用;large不落地文件
    :param ds: 内存里的Dataset对象
    :param out_dir: 输出文件夹，不存在则自动创建
    """
    os.makedirs(out_dir, exist_ok=True)
    raw = dataclasses.asdict(ds)
    out_path = os.path.join(out_dir, "dataset.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(raw, f, ensure_ascii=False, indent=2)


def load_dataset(out_dir: str) -> Dataset:
    """
    从out_dir加载序列化后的Dataset数据集
    契约接口:gen_data对外标准接口
    适用:small数据集(对账用,支持落盘加载)
    large数据集:业务上不落地静态文件，不使用该入口
    """
    json_path = os.path.join(out_dir, "dataset.json")
    if not os.path.exists(json_path):
        raise FileNotFoundError(f"找不到数据集文件：{json_path}")
    with open(json_path, "r", encoding="utf-8") as f:
        raw = json.load(f)

    # json 反序列化只得到 dict；这里必须把每个嵌套集合重新实例化为 dataclass，
    # 否则 validate() 等按属性访问的代码会报
    # "'dict' object has no attribute 'school_id'"。
    return Dataset(
        middle_schools=[MiddleSchool(**row) for row in raw["middle_schools"]],
        high_schools=[HighSchool(**row) for row in raw["high_schools"]],
        students=[Student(**row) for row in raw["students"]],
        plans=[Plan(**row) for row in raw["plans"]],
        quota_plans=[QuotaPlan(**row) for row in raw["quota_plans"]],
        self_recruit_eligibilities=[
            SelfRecruitEligibility(**row)
            for row in raw["self_recruit_eligibilities"]
        ],
        volunteers=[Volunteer(**row) for row in raw["volunteers"]],
        data_version=str(raw.get("data_version", "")),
        seed=raw.get("seed"),
    )
