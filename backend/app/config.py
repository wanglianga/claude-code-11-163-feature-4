"""平台固定配置。"""

from __future__ import annotations

LANGUAGES = {
    "zh-CN": "简体中文",
    "fr-FR": "Français",
}

# 译稿状态机
ST_EMPTY = "empty"
ST_DRAFT = "draft"
ST_SUBMITTED = "submitted"
ST_APPROVED = "approved"

PREFILL_STRATEGIES = {
    "cross_context": "跨语境预填（同原文+同语言即可，可能把短词含义带错页面）",
    "context_bound": "语境限定预填（还要求语境标签相同，错义建议少但跨页同译需手录）",
}

# ---------- 译者澄清办理 ----------

# 问题状态机：
# open_context       待补上下文（发起人补证中，产品尚未答复）
# awaiting_pm        待产品答复
# awaiting_translator 待译者确认（产品已答复，逐语言接纳中）
# resolved           已解决（全部受影响语言都已对当前原文版本完成确认）
# obsolete           不再适用（撤题 / 负责人撤销原问，须写明原因）
Q_OPEN_CONTEXT = "open_context"
Q_AWAIT_PM = "awaiting_pm"
Q_AWAIT_TR = "awaiting_translator"
Q_RESOLVED = "resolved"
Q_OBSOLETE = "obsolete"

Q_STATUSES = (Q_OPEN_CONTEXT, Q_AWAIT_PM, Q_AWAIT_TR, Q_RESOLVED, Q_OBSOLETE)
Q_OPEN_STATUSES = (Q_OPEN_CONTEXT, Q_AWAIT_PM, Q_AWAIT_TR)
Q_CLOSED_STATUSES = (Q_RESOLVED, Q_OBSOLETE)

# 问题×语言的接纳状态
LANG_BLOCKED = "blocked"    # 该语言被问题阻塞，尚未取得对当前原文有效的澄清
LANG_ACCEPTED = "accepted"  # 译者已逐语言确认理解（永不批量、永不自动通过审核）

# 源文编辑协作协议（二选一，可由产品负责人切换，两种入口都保留）
PROTO_LOCK = "lock"          # 锁键：被提问键暂锁源文，问题闭环后才能改
PROTO_PARALLEL = "parallel"  # 并行：产品可继续改源文，旧答复只解释旧句，须重新确认

SOURCE_PROTOCOLS = (PROTO_LOCK, PROTO_PARALLEL)

# 源文变更性质（产品改键时必须对有澄清历史的键显式声明，不能武断等同语义变化）
CHANGE_SEMANTIC = "semantic"      # 动作主体/条件等语义变化：旧答复失效，须重新答复
CHANGE_EQUIVALENT = "equivalent"  # 同义/标点改动：产品举证含义不变，译者接受后才继续

# 演示日历：本批题目固定第 0 日提问、第 4 日交付
DEMO_DEADLINE_DAY = 4
