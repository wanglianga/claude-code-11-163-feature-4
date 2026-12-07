"""译者澄清办理：提问、产品答复、逐语言确认、撤题/失效与源文编辑协作协议。

核心原则（程序强制，不靠群聊评论或通知充当解决）：
1. 每个问题指向消息键、提问时所见原句快照、页面动作与具体疑点，并附截图说明/示意状态。
2. 多人就同一键同一原文版本提问合并为一个问题，但各自受影响语言独立留痕、独立确认。
3. 产品负责人答复业务含义；译者必须逐语言确认“自己理解了”才能继续译稿，确认永不批量、
   永不自动通过审核，审核人仍按主任务独立审查。
4. 问题状态：待补上下文 / 待产品答复 / 待译者确认 / 已解决 / 不再适用；关闭必须有明确处理。
5. 源文编辑协作协议二选一：
   - lock 锁键：被提问且未闭环的键暂锁源文，负责人可撤销问题解锁，其他键的正常编辑不受阻；
   - parallel 并行：产品继续编辑，问题与答复保引用原句；语义变化使旧答复失效须补问，
     同义/标点改动须产品举证含义不变并由译者重新接受。
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import (
    CHANGE_EQUIVALENT,
    CHANGE_SEMANTIC,
    DEMO_DEADLINE_DAY,
    LANG_ACCEPTED,
    LANG_BLOCKED,
    LANGUAGES,
    PROTO_LOCK,
    PROTO_PARALLEL,
    Q_AWAIT_PM,
    Q_AWAIT_TR,
    Q_CLOSED_STATUSES,
    Q_OBSOLETE,
    Q_OPEN_CONTEXT,
    Q_OPEN_STATUSES,
    Q_RESOLVED,
    SOURCE_PROTOCOLS,
)
from .models import (
    ClarificationAnswer,
    ClarificationEvent,
    ClarificationLanguage,
    ClarificationQuestion,
    EventLog,
    KeyRevision,
    MessageKey,
    PlatformSetting,
    User,
)

QUESTION_STATUS_LABELS = {
    Q_OPEN_CONTEXT: "待补上下文",
    Q_AWAIT_PM: "待产品答复",
    Q_AWAIT_TR: "待译者确认",
    Q_RESOLVED: "已解决",
    Q_OBSOLETE: "不再适用",
}


class ClarificationError(Exception):
    def __init__(self, status_code: int, message: str):
        self.status_code = status_code
        self.message = message
        super().__init__(message)


# ---------- 平台设置与演示日历 ----------

def _get_setting(db: Session, key: str, default: str) -> str:
    row = db.scalar(select(PlatformSetting).where(PlatformSetting.key == key))
    return row.value if row else default


def _set_setting(db: Session, key: str, value: str) -> None:
    row = db.scalar(select(PlatformSetting).where(PlatformSetting.key == key))
    if row:
        row.value = value
    else:
        db.add(PlatformSetting(key=key, value=value))


def get_protocol(db: Session) -> str:
    proto = _get_setting(db, "source_protocol", PROTO_PARALLEL)
    return proto if proto in SOURCE_PROTOCOLS else PROTO_PARALLEL


def set_protocol(db: Session, actor: str, protocol: str) -> str:
    if protocol not in SOURCE_PROTOCOLS:
        raise ClarificationError(422, "协议只能是 lock（锁键）或 parallel（并行）")
    old = get_protocol(db)
    _set_setting(db, "source_protocol", protocol)
    db.add(EventLog(actor=actor, action="clarification.protocol", target=protocol,
                    detail=f"协议切换 {old} -> {protocol}；两种协议都保留产品改源、补问、撤题与译者确认入口"))
    db.commit()
    return protocol


def get_demo_day(db: Session) -> int:
    try:
        return int(_get_setting(db, "demo_day", "0"))
    except ValueError:
        return 0


def set_demo_day(db: Session, actor: str, day: int) -> int:
    if not isinstance(day, int) or day < 0 or day > 60:
        raise ClarificationError(422, "演示日历日期必须是 0~60 的整数")
    old = get_demo_day(db)
    _set_setting(db, "demo_day", str(day))
    db.add(EventLog(actor=actor, action="clarification.calendar", target=f"day={day}",
                    detail=f"演示日历 {old} -> {day}；交付期限第 {DEMO_DEADLINE_DAY} 日"))
    db.commit()
    return day


# ---------- 工具 ----------

def _has_role(user: User, role: str) -> bool:
    return role in (user.role or "").split(",")


def _require_role(user: User, role: str, what: str) -> None:
    if not _has_role(user, role):
        raise ClarificationError(403, f"只有{ '产品负责人' if role == 'pm' else '译者' }可以{what}")


def _get_key(db: Session, key_id: int) -> MessageKey:
    mk = db.get(MessageKey, key_id)
    if not mk or mk.is_deleted:
        raise ClarificationError(404, "消息键不存在或已删除")
    return mk


def _current_revision_row(db: Session, mk: MessageKey) -> KeyRevision:
    rev = db.scalar(select(KeyRevision).where(
        KeyRevision.key_id == mk.id, KeyRevision.revision == mk.current_revision))
    if not rev:  # 理论上不会发生：键至少有一个版本
        raise ClarificationError(500, f"键 {mk.key} 缺少当前版本快照")
    return rev


def _default_pm(db: Session) -> str:
    pm = db.scalar(select(User).where(User.is_active == True, User.role.like("%pm%"))  # noqa: E712
                   .order_by(User.username))
    if not pm:
        raise ClarificationError(409, "平台没有可用的产品负责人账号")
    return pm.username


def _add_event(db: Session, q: ClarificationQuestion, user: User, event_type: str,
               detail: str = "") -> ClarificationEvent:
    ev = ClarificationEvent(
        question_id=q.id, day=get_demo_day(db), actor=user.username,
        actor_role=user.role, event_type=event_type, detail=detail,
    )
    db.add(ev)
    db.add(EventLog(actor=user.username, action=f"clarification.{event_type}",
                    target=q.key_name, detail=detail))
    return ev


def _refresh_status(q: ClarificationQuestion) -> None:
    """所有受影响语言都完成当前版本确认后才能标记已解决；任一语言仍阻塞则回到待译者确认。"""
    if q.status in Q_CLOSED_STATUSES:
        return
    if q.languages and all(lang.status == LANG_ACCEPTED for lang in q.languages):
        q.status = Q_RESOLVED
    elif any(a and not a.superseded for a in q.answers):
        q.status = Q_AWAIT_TR
    else:
        q.status = Q_AWAIT_PM


# ---------- 提问与补证 ----------

def open_question(db: Session, user: User, payload: dict[str, Any]) -> ClarificationQuestion:
    _require_role(user, "translator", "发起澄清问题")
    mk = _get_key(db, payload["key_id"])
    languages = payload.get("languages") or []
    if not languages or any(l not in LANGUAGES for l in languages):
        raise ClarificationError(422, f"受影响语言不能为空且必须属于 {list(LANGUAGES)}")
    page_action = (payload.get("page_action") or "").strip()
    doubt = (payload.get("doubt") or "").strip()
    if not page_action or not doubt:
        raise ClarificationError(422, "问题必须写清页面动作与具体疑点，不能只发一句群聊答复")
    evidence = (payload.get("evidence_text") or "").strip()

    rev = _current_revision_row(db, mk)
    # 合并：同一键、同一当前原文版本、仍未关闭的问题默认归并为一个（多人同问），各自保留受影响语言；
    # 译者声明 force_new（同键但页面动作/疑点不同，如一个键两处页面含义冲突）时另立新问。
    existing = None if payload.get("force_new") else db.scalar(
        select(ClarificationQuestion).where(
            ClarificationQuestion.key_id == mk.id,
            ClarificationQuestion.source_revision == mk.current_revision,
            ClarificationQuestion.status.in_(Q_OPEN_STATUSES),
        ))
    if existing:
        joined: list[str] = []
        for lang in dict.fromkeys(languages):
            row = next((l for l in existing.languages if l.language == lang), None)
            if row is None:
                db.add(ClarificationLanguage(
                    question_id=existing.id, language=lang, status=LANG_BLOCKED,
                    raised_by=user.username,
                    invalidate_note="后加入的同问语言，须独立确认",
                ))
                joined.append(lang)
            else:
                # 同语言又有人问：不覆盖原提出人与接纳状态，只在时间线保留回声。
                joined.append(f"{lang}(同问回声)")
        _add_event(db, existing, user, "question.joined",
                   f"多人同问合并：{user.username} 受影响语言 {joined}；原问题 #{existing.id} 保留")
        db.commit()
        db.refresh(existing)
        return existing

    q = ClarificationQuestion(
        key_id=mk.id, key_name=mk.key,
        source_revision=mk.current_revision, quoted_source=rev.source_template,
        page_code=payload.get("page_code") or mk.page.code,
        page_action=page_action, doubt=doubt, evidence_text=evidence,
        status=Q_OPEN_CONTEXT if payload.get("need_more_context") else Q_AWAIT_PM,
        owner_username=user.username, pm_owner=_default_pm(db),
        created_day=get_demo_day(db),
    )
    db.add(q)
    db.flush()
    for lang in dict.fromkeys(languages):
        db.add(ClarificationLanguage(
            question_id=q.id, language=lang, status=LANG_BLOCKED, raised_by=user.username))
    _add_event(db, q, user, "question.created",
               f"键={mk.key} 版本=v{mk.current_revision} 页面={q.page_code} "
               f"动作={page_action} 语言={list(dict.fromkeys(languages))} 疑点={doubt}"
               + (f" 截图/示意={evidence}" if evidence else ""))
    db.commit()
    db.refresh(q)
    return q


def add_evidence(db: Session, user: User, question_id: int, text: str, ready: bool) -> ClarificationQuestion:
    _require_role(user, "translator", "补充上下文证据")
    q = db.get(ClarificationQuestion, question_id)
    if not q:
        raise ClarificationError(404, "澄清问题不存在")
    if q.status in Q_CLOSED_STATUSES:
        raise ClarificationError(409, f"问题已关闭（{QUESTION_STATUS_LABELS[q.status]}），不能再补证")
    text = (text or "").strip()
    if not text:
        raise ClarificationError(422, "补证内容不能为空（本地截图说明或示意状态）")
    _add_event(db, q, user, "question.evidence", text)
    if ready and q.status == Q_OPEN_CONTEXT:
        q.status = Q_AWAIT_PM
        _add_event(db, q, user, "question.ready_for_pm", "上下文已补齐，移交产品负责人答复")
    db.commit()
    db.refresh(q)
    return q


# ---------- 产品答复与负责人交接 ----------

def answer_question(db: Session, user: User, question_id: int, content: str,
                    basis_revision: int | None = None) -> ClarificationAnswer:
    _require_role(user, "pm", "答复澄清问题")
    q = db.get(ClarificationQuestion, question_id)
    if not q:
        raise ClarificationError(404, "澄清问题不存在")
    if q.status in Q_CLOSED_STATUSES:
        # 撤题/失效后的迟到答复不能悄悄改变问题状态。
        raise ClarificationError(
            409, f"问题已于第 {q.closed_day} 日关闭（{QUESTION_STATUS_LABELS[q.status]}）："
                 f"迟到答复不会被采纳，如需解释请先由译者重新提问")
    if q.pm_owner != user.username:
        raise ClarificationError(403, f"该问题当前负责人是 {q.pm_owner}，请先完成负责人交接再答复")
    content = (content or "").strip()
    if not content:
        raise ClarificationError(422, "答复必须说明业务含义，不能是空消息或点赞")
    mk = _get_key(db, q.key_id)
    cur_rev = _current_revision_row(db, mk)
    if basis_revision is None:
        basis_revision = mk.current_revision
    basis = db.scalar(select(KeyRevision).where(
        KeyRevision.key_id == mk.id, KeyRevision.revision == basis_revision))
    if not basis:
        raise ClarificationError(422, f"键 {mk.key} 不存在第 {basis_revision} 版原句")
    seq = max((a.seq for a in q.answers), default=0) + 1
    ans = ClarificationAnswer(
        question_id=q.id, seq=seq, pm_username=user.username, content=content,
        source_revision=basis.revision, quoted_source=basis.source_template,
        answer_day=get_demo_day(db),
    )
    db.add(ans)
    if basis.revision == mk.current_revision:
        q.status = Q_AWAIT_TR
        basis_note = f"答复#{seq} 面对当前 v{mk.current_revision} 原句 {cur_rev.source_template}"
    else:
        # 旧句答复不自动推进状态：当前版本仍待产品针对现句补答。
        basis_note = (f"答复#{seq} 明确只解释旧版 v{basis.revision} 原句 {basis.source_template}，"
                      f"当前为 v{mk.current_revision}：该答复不得使当前译稿解阻")
    _add_event(db, q, user, "question.answered", basis_note + f"：{content}")
    db.commit()
    db.refresh(ans)
    return ans


def transfer_owner(db: Session, user: User, question_id: int, new_pm_username: str) -> ClarificationQuestion:
    _require_role(user, "pm", "交接澄清问题负责人")
    q = db.get(ClarificationQuestion, question_id)
    if not q:
        raise ClarificationError(404, "澄清问题不存在")
    target = db.scalar(select(User).where(
        User.username == new_pm_username, User.is_active == True))  # noqa: E712
    if not target or "pm" not in (target.role or "").split(","):
        raise ClarificationError(422, f"{new_pm_username} 不是在职产品经理账号")
    if q.pm_owner == target.username:
        raise ClarificationError(409, f"{target.username} 已经是该问题负责人")
    old = q.pm_owner
    q.pm_owner = target.username
    _add_event(db, q, user, "question.transferred",
               f"产品负责人交接：{old} -> {target.username}；交接前负责人的迟到答复无权再处理本问题")
    db.commit()
    db.refresh(q)
    return q


# ---------- 译者逐语言确认 ----------

def _equivalent_chain(events: list[ClarificationEvent], start_rev: int, current_rev: int) -> bool:
    """检查从 start_rev 到 current_rev 是否只经过“含义不变”的同义改动（无语义断层）。"""
    edges: list[tuple[int, int]] = []
    for ev in events:
        if ev.event_type != "source.equivalent_changed":
            continue
        try:
            data = json.loads(ev.detail)
            edges.append((int(data["from_rev"]), int(data["to_rev"])))
        except (json.JSONDecodeError, KeyError, ValueError):
            continue
    pos = start_rev
    for from_rev, to_rev in sorted(edges, key=lambda e: e[1]):
        if from_rev == pos:
            pos = to_rev
    return pos == current_rev


def valid_answer_for_current(db: Session, q: ClarificationQuestion) -> ClarificationAnswer | None:
    """返回对当前原文版本仍然有效的最新答复；语义变化会作废旧答复，同义改动须有证明链。"""
    mk = _get_key(db, q.key_id)
    live = [a for a in q.answers if not a.superseded]
    if not live:
        return None
    latest = max(live, key=lambda a: a.seq)
    if latest.source_revision == mk.current_revision:
        return latest
    if _equivalent_chain(q.events, latest.source_revision, mk.current_revision):
        return latest
    return None


def accept_language(db: Session, user: User, question_id: int, language: str) -> ClarificationLanguage:
    _require_role(user, "translator", "确认澄清理解")
    q = db.get(ClarificationQuestion, question_id)
    if not q:
        raise ClarificationError(404, "澄清问题不存在")
    if language not in LANGUAGES:
        raise ClarificationError(422, f"不支持的语言 {language}")
    row = next((l for l in q.languages if l.language == language), None)
    if row is None:
        raise ClarificationError(409, f"语言 {language} 不在该问题的受影响清单内，不能代为确认")
    if q.status in Q_CLOSED_STATUSES:
        raise ClarificationError(409, "问题已关闭，接纳记录冻结；源文再变会重新打开问题")
    ans = valid_answer_for_current(db, q)
    if ans is None:
        raise ClarificationError(
            409, "当前原文版本没有有效答复：旧答复只解释旧句，请要求产品针对现句补答后再确认")
    mk = _get_key(db, q.key_id)
    row.status = LANG_ACCEPTED
    row.accepted_answer_id = ans.id
    row.accepted_source_revision = mk.current_revision
    row.accepted_by = user.username
    row.accepted_day = get_demo_day(db)
    row.invalidate_note = ""
    _add_event(db, q, user, "language.accepted",
               f"{language} 译者 {user.username} 确认理解答复#{ans.seq}（基于 v{mk.current_revision}）；"
               "该确认只解除本语言阻塞，不影响其他语言，也不自动通过审核")
    _refresh_status(q)
    if q.status == Q_RESOLVED:
        q.closed_day = get_demo_day(db)
        q.close_note = f"全部 {len(q.languages)} 个受影响语言均已逐语言确认（无批量操作）"
        _add_event(db, q, user, "question.resolved", q.close_note)
    db.commit()
    db.refresh(row)
    return row


# ---------- 撤题与负责人撤销 ----------

def withdraw_question(db: Session, user: User, question_id: int, note: str) -> ClarificationQuestion:
    _require_role(user, "translator", "撤回澄清问题")
    q = db.get(ClarificationQuestion, question_id)
    if not q:
        raise ClarificationError(404, "澄清问题不存在")
    if q.status in Q_CLOSED_STATUSES:
        raise ClarificationError(409, "问题已经关闭，不能重复撤回")
    if q.owner_username != user.username:
        raise ClarificationError(403, f"只有问题发起人 {q.owner_username} 可以撤题")
    note = (note or "").strip()
    if not note:
        raise ClarificationError(422, "撤题必须写明原因；关闭问题不能没有明确处理")
    q.status = Q_OBSOLETE
    q.closed_day = get_demo_day(db)
    q.close_note = f"发起人撤题：{note}"
    for lang in q.languages:
        lang.invalidate_note = "问题已撤回，阻塞解除"
    _add_event(db, q, user, "question.withdrawn", q.close_note + "；若源文仍被锁定即同步解锁")
    db.commit()
    db.refresh(q)
    return q


def invalidate_question(db: Session, user: User, question_id: int, note: str) -> ClarificationQuestion:
    """产品负责人撤销原问（锁键协议的唯一解锁途径之一），必须写明原问失效原因。"""
    _require_role(user, "pm", "撤销澄清问题")
    q = db.get(ClarificationQuestion, question_id)
    if not q:
        raise ClarificationError(404, "澄清问题不存在")
    if q.status in Q_CLOSED_STATUSES:
        raise ClarificationError(409, "问题已经关闭")
    if q.pm_owner != user.username:
        raise ClarificationError(403, f"只有当前负责人 {q.pm_owner} 可以撤销原问")
    note = (note or "").strip()
    if not note:
        raise ClarificationError(422, "撤销必须写明原问为何失效，不允许失联问题无限阻住源文")
    q.status = Q_OBSOLETE
    q.closed_day = get_demo_day(db)
    q.close_note = f"负责人撤销原问：{note}"
    for lang in q.languages:
        lang.invalidate_note = f"原问失效：{note}"
    _add_event(db, q, user, "question.invalidated", q.close_note + "；锁键同步解除，其他键编辑本就不受影响")
    db.commit()
    db.refresh(q)
    return q


# ---------- 源文编辑协作协议 ----------

def assert_source_editable(db: Session, mk: MessageKey) -> None:
    """锁键协议：存在未闭环问题的键禁止源文/语境改动（元信息编辑不受限）。"""
    if get_protocol(db) != PROTO_LOCK:
        return
    open_q = db.scalar(select(ClarificationQuestion).where(
        ClarificationQuestion.key_id == mk.id,
        ClarificationQuestion.status.in_(Q_OPEN_STATUSES),
    ))
    if open_q:
        raise ClarificationError(
            409,
            f"锁键协议：键 {mk.key} 被澄清问题 #{open_q.id}（{QUESTION_STATUS_LABELS[open_q.status]}）锁定，"
            "需等问题闭环（译者逐语言确认解决，或负责人写明原因撤销原问）后才能改源文；"
            "可切换并行协议继续编辑，其他消息键的正常编辑不受影响",
        )


def handle_source_change(db: Session, actor: User, mk: MessageKey, old_rev: int,
                         new_rev: int, kind: str, proof: str | None,
                         context_or_page_changed: bool) -> None:
    """源文产生新版本后处理全部相关澄清问题（在新 KeyRevision 已写入后调用）。

    semantic   动作主体/条件等语义变化：旧答复全部作废、语言确认全部失效、问题回到待产品答复；
    equivalent 同义/标点改动：产品须给证明，答复含义连续但译者仍要按新版本重新接受。
    """
    if context_or_page_changed:
        kind = CHANGE_SEMANTIC  # 语境/页面迁移天然改变含义，不允许走同义证明。
    if kind not in (CHANGE_SEMANTIC, CHANGE_EQUIVALENT):
        raise ClarificationError(422, "change_kind 只能是 semantic（语义变化）或 equivalent（同义改动）")
    if kind == CHANGE_EQUIVALENT and not (proof or "").strip():
        raise ClarificationError(
            422, "声称同义/标点改动必须附明确证明（equivalence_proof），不能武断把所有改字等同语义不变")

    questions = list(db.scalars(select(ClarificationQuestion).where(
        ClarificationQuestion.key_id == mk.id)))
    if not questions:
        return
    rev = _current_revision_row(db, mk)
    for q in questions:
        q.source_revision = new_rev  # 适用版本前移；quoted_source 保留提问时原句不动。
        if kind == CHANGE_SEMANTIC:
            for ans in q.answers:
                if not ans.superseded:
                    ans.superseded = True
                    ans.supersede_note = f"v{new_rev} 源文动作主体/条件变化，旧答复只解释 v{ans.source_revision} 旧句"
            detail = json.dumps(
                {"from_rev": old_rev, "to_rev": new_rev, "kind": CHANGE_SEMANTIC,
                 "new_source": json.loads(rev.source_template)}, ensure_ascii=False)
            _add_event(db, q, actor, "source.semantic_changed", detail)
            if q.status == Q_OBSOLETE:
                # 已撤题/失效的原问不复活、不改其关闭备注；新疑点需要译者重新提问。
                _add_event(db, q, actor, "question.keep_obsolete",
                           f"源文 v{new_rev} 语义变化，但原问已失效关闭，历史答复标记作废，不自动重开")
                continue
            for lang in q.languages:
                if lang.status == LANG_ACCEPTED:
                    lang.invalidate_note = f"v{new_rev} 语义变化，第 {lang.accepted_day} 日的确认失效，须重新确认"
                lang.status = LANG_BLOCKED
                lang.accepted_answer_id = None
                lang.accepted_source_revision = None
                lang.accepted_by = None
                lang.accepted_day = None
            q.reopen_count += 1 if q.status == Q_RESOLVED else 0
            q.closed_day = None
            q.close_note = ""
            q.status = Q_AWAIT_PM
            if q.reopen_count:
                _add_event(db, q, actor, "question.reopened",
                           f"确认后源文再变（v{old_rev}->v{new_rev}），已解决问题重开，旧确认逐语言失效")
        else:
            detail = json.dumps(
                {"from_rev": old_rev, "to_rev": new_rev, "kind": CHANGE_EQUIVALENT,
                 "proof": proof.strip(), "new_source": json.loads(rev.source_template)},
                ensure_ascii=False)
            _add_event(db, q, actor, "source.equivalent_changed", detail)
            if q.status == Q_OBSOLETE:
                # 撤题/失效问题不复活；证明链只服务于仍在跟踪的问题。
                continue
            # 含义不变但句子版本变了：旧答复经同义证明链仍有效，但译者仍须对新版本重新接受。
            for lang in q.languages:
                if lang.status == LANG_ACCEPTED:
                    lang.status = LANG_BLOCKED
                    lang.invalidate_note = (
                        f"v{new_rev} 为同义改动，产品证明：{proof.strip()}；请译者重新接受后再继续")
                    lang.accepted_answer_id = None
                    lang.accepted_source_revision = None
                    lang.accepted_by = None
                    lang.accepted_day = None
            if q.status == Q_RESOLVED:
                q.reopen_count += 1
                q.closed_day = None
                q.close_note = ""
                q.status = Q_AWAIT_TR
                _add_event(db, q, actor, "question.reopened_equivalent",
                           f"同义改动 v{old_rev}->v{new_rev}：答复仍有效，问题重开待译者重新接受")
            else:
                _refresh_status(q)


# ---------- 阻塞判定与受阻发布清单 ----------

def get_active_block(db: Session, key_id: int, language: str) -> ClarificationQuestion | None:
    """该键该语言是否存在“仍阻塞”的开放问题（语言行尚未对当前版本确认）。"""
    rows = db.scalars(select(ClarificationQuestion).where(
        ClarificationQuestion.key_id == key_id,
        ClarificationQuestion.status.in_(Q_OPEN_STATUSES),
    ))
    for q in rows:
        lang = next((l for l in q.languages if l.language == language), None)
        if lang and lang.status == LANG_BLOCKED:
            return q
    return None


def blocked_publish_list(db: Session, language: str | None = None) -> list[dict[str, Any]]:
    """受阻发布清单：开放问题 × 阻塞语言，附稿件状态与所依据答复，删评论不会让条目消失。"""
    stmt = select(ClarificationQuestion).where(
        ClarificationQuestion.status.in_(Q_OPEN_STATUSES)).order_by(ClarificationQuestion.id)
    out: list[dict[str, Any]] = []
    for q in db.scalars(stmt):
        mk = db.get(MessageKey, q.key_id)
        for lang in q.languages:
            if language and lang.language != language:
                continue
            if lang.status != LANG_BLOCKED:
                continue
            tr = next((t for t in mk.translations if t.language == lang.language), None)
            out.append({
                "question_id": q.id,
                "key": q.key_name,
                "language": lang.language,
                "question_status": q.status,
                "question_status_label": QUESTION_STATUS_LABELS[q.status],
                "quoted_source": json.loads(q.quoted_source),
                "current_revision": mk.current_revision,
                "question_revision": q.source_revision,
                "page_code": q.page_code,
                "page_action": q.page_action,
                "doubt": q.doubt,
                "raised_by": lang.raised_by,
                "pm_owner": q.pm_owner,
                "created_day": q.created_day,
                "manuscript_status": tr.status if tr else "missing",
                "has_valid_answer": valid_answer_for_current(db, q) is not None,
            })
    return out


def deadline_report(db: Session) -> dict[str, Any]:
    """对照第 4 日交付期限的可推进日历报告：未补齐则明确延期，不虚报翻译完成。"""
    day = get_demo_day(db)
    blocked = blocked_publish_list(db)
    waiting: dict[str, int] = {}
    for item in blocked:
        waiting[item["question_status_label"]] = waiting.get(item["question_status_label"], 0) + 1
    return {
        "today_day": day,
        "deadline_day": DEMO_DEADLINE_DAY,
        "deadline_hit": day >= DEMO_DEADLINE_DAY,
        "blocked_total": len(blocked),
        "by_question_status": waiting,
        "can_claim_complete": len(blocked) == 0,
        "verdict": ("全部阻塞已解除，可按主流程送审/发布"
                    if not blocked else
                    f"仍有 {len(blocked)} 个键×语言被澄清阻塞"
                    + ("，已到/超过交付期限，必须如实申报延期，不得虚报翻译完成"
                       if day >= DEMO_DEADLINE_DAY else "，须在期限前取得有效澄清并逐语言确认")),
    }


# ---------- 序列化 ----------

def _translation_state(db: Session, q: ClarificationQuestion) -> dict[str, dict[str, Any]]:
    mk = db.get(MessageKey, q.key_id)
    state: dict[str, dict[str, Any]] = {}
    for tr in mk.translations:
        state[tr.language] = {
            "status": tr.status,
            "source_revision": tr.source_revision,
            "stale": tr.source_revision != mk.current_revision,
        }
    return state


def serialize_question(db: Session, q: ClarificationQuestion) -> dict[str, Any]:
    mk = db.get(MessageKey, q.key_id)
    valid_ans = valid_answer_for_current(db, q) if q.status not in Q_CLOSED_STATUSES else None
    return {
        "id": q.id,
        "key_id": q.key_id,
        "key": q.key_name,
        "page_code": q.page_code,
        "page_action": q.page_action,
        "doubt": q.doubt,
        "evidence_text": q.evidence_text,
        "status": q.status,
        "status_label": QUESTION_STATUS_LABELS[q.status],
        "owner_username": q.owner_username,
        "pm_owner": q.pm_owner,
        "source_revision": q.source_revision,
        "current_revision": mk.current_revision,
        "source_moved": q.source_revision != mk.current_revision or q.reopen_count > 0,
        "quoted_source": json.loads(q.quoted_source),
        "current_source": json.loads(_current_revision_row(db, mk).source_template),
        "lock_active": get_protocol(db) == PROTO_LOCK and q.status in Q_OPEN_STATUSES,
        "protocol": get_protocol(db),
        "created_day": q.created_day,
        "closed_day": q.closed_day,
        "close_note": q.close_note,
        "reopen_count": q.reopen_count,
        "languages": [
            {
                "language": l.language,
                "status": l.status,
                "raised_by": l.raised_by,
                "accepted_answer_id": l.accepted_answer_id,
                "accepted_source_revision": l.accepted_source_revision,
                "accepted_by": l.accepted_by,
                "accepted_day": l.accepted_day,
                "invalidate_note": l.invalidate_note,
            }
            for l in sorted(q.languages, key=lambda x: x.language)
        ],
        "answers": [
            {
                "id": a.id,
                "seq": a.seq,
                "pm_username": a.pm_username,
                "content": a.content,
                "source_revision": a.source_revision,
                "quoted_source": json.loads(a.quoted_source),
                "answer_day": a.answer_day,
                "superseded": a.superseded,
                "supersede_note": a.supersede_note,
            }
            for a in sorted(q.answers, key=lambda x: x.seq)
        ],
        "valid_answer_id": valid_ans.id if valid_ans else None,
        "translations": _translation_state(db, q),
        "events": [
            {
                "id": e.id, "day": e.day, "actor": e.actor, "actor_role": e.actor_role,
                "event_type": e.event_type, "detail": e.detail,
                "created_at": e.created_at.isoformat(),
            }
            for e in q.events
        ],
    }


def list_questions(db: Session, status: str | None = None, key_id: int | None = None,
                   language: str | None = None) -> list[dict[str, Any]]:
    stmt = select(ClarificationQuestion).order_by(ClarificationQuestion.id.desc())
    if status:
        if status not in Q_OPEN_STATUSES + Q_CLOSED_STATUSES:
            raise ClarificationError(422, "未知问题状态")
        stmt = stmt.where(ClarificationQuestion.status == status)
    if key_id:
        stmt = stmt.where(ClarificationQuestion.key_id == key_id)
    rows = list(db.scalars(stmt))
    if language:
        rows = [q for q in rows if any(l.language == language for l in q.languages)]
    return [serialize_question(db, q) for q in rows]


def get_question(db: Session, question_id: int) -> dict[str, Any]:
    q = db.get(ClarificationQuestion, question_id)
    if not q:
        raise ClarificationError(404, "澄清问题不存在")
    return serialize_question(db, q)
