"""数据模型：用户、消息键（含历史版本）、语境、译稿、审核结论、预填建议、事件日志、发布批次。"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(128))
    # 虚构平台，密码仅作演示，不做真实鉴权强度承诺。
    password: Mapped[str] = mapped_column(String(128))
    role: Mapped[str] = mapped_column(String(16))  # pm / translator / reviewer
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Page(Base):
    """虚构产品页面（文件页 / 促销页）。"""

    __tablename__ = "pages"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(128))
    context_tag: Mapped[str] = mapped_column(String(64))
    description: Mapped[str] = mapped_column(Text, default="")


class MessageKey(Base):
    """消息键。键在项目内唯一；原文改字不换键，历史版本保留在 KeyRevision。"""

    __tablename__ = "message_keys"
    __table_args__ = (UniqueConstraint("key", name="uq_message_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(128), index=True)
    page_id: Mapped[int] = mapped_column(ForeignKey("pages.id"))
    # 当前语境标签；键移到新语境后旧批次仍保留快照里的旧标签。
    context_tag: Mapped[str] = mapped_column(String(64), index=True)
    description: Mapped[str] = mapped_column(Text, default="")
    sample_data: Mapped[str] = mapped_column(Text, default="{}")  # JSON 字符串
    current_revision: Mapped[int] = mapped_column(Integer, default=1)
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    page: Mapped[Page] = relationship()
    revisions: Mapped[list["KeyRevision"]] = relationship(
        back_populates="message_key", cascade="all, delete-orphan"
    )
    translations: Mapped[list["Translation"]] = relationship(
        back_populates="message_key", cascade="all, delete-orphan"
    )
    clarification_questions: Mapped[list["ClarificationQuestion"]] = relationship(
        back_populates="message_key"
    )


class KeyRevision(Base):
    """原文版本快照。每次原文/语境变化新增一行，译稿与发布批次引用具体版本号。"""

    __tablename__ = "key_revisions"
    __table_args__ = (
        UniqueConstraint("key_id", "revision", name="uq_key_revision"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    key_id: Mapped[int] = mapped_column(ForeignKey("message_keys.id"), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    source_template: Mapped[str] = mapped_column(Text)  # 规范 JSON
    context_tag: Mapped[str] = mapped_column(String(64))
    page_id: Mapped[int] = mapped_column(ForeignKey("pages.id"))
    change_note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    message_key: Mapped[MessageKey] = relationship(back_populates="revisions")


class Translation(Base):
    """某键某目标语言的译稿与审核状态。

    状态机：empty -> draft -> submitted -> approved；退回回到 draft；
    源文版本变化时若曾批准则回到 submitted（重开审核），草稿保持 draft 并标记过期。
    """

    __tablename__ = "translations"
    __table_args__ = (
        UniqueConstraint("key_id", "language", name="uq_translation_key_language"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    key_id: Mapped[int] = mapped_column(ForeignKey("message_keys.id"), index=True)
    language: Mapped[str] = mapped_column(String(16), index=True)
    target_template: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="empty", index=True)
    source_revision: Mapped[int] = mapped_column(Integer, default=1)
    suggested: Mapped[bool] = mapped_column(Boolean, default=False)  # 当前译文是否来自预填建议
    last_translator: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_reviewer: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    message_key: Mapped[MessageKey] = relationship(back_populates="translations")


class ReviewRecord(Base):
    """审核结论流水：批准/退回都留痕，可追到具体原文版本与发布批次之外的历史。"""

    __tablename__ = "review_records"

    id: Mapped[int] = mapped_column(primary_key=True)
    translation_id: Mapped[int] = mapped_column(ForeignKey("translations.id"), index=True)
    key_id: Mapped[int] = mapped_column(ForeignKey("message_keys.id"), index=True)
    language: Mapped[str] = mapped_column(String(16))
    action: Mapped[str] = mapped_column(String(16))  # approved / rejected
    source_revision: Mapped[int] = mapped_column(Integer)
    target_template: Mapped[str] = mapped_column(Text)
    reviewer: Mapped[str] = mapped_column(String(64))
    comment: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class PrefillSuggestion(Base):
    """预填建议记录（建议永不自动通过，只生成待审 draft）。"""

    __tablename__ = "prefill_suggestions"

    id: Mapped[int] = mapped_column(primary_key=True)
    target_key_id: Mapped[int] = mapped_column(ForeignKey("message_keys.id"), index=True)
    source_key_id: Mapped[int] = mapped_column(ForeignKey("message_keys.id"))
    language: Mapped[str] = mapped_column(String(16), index=True)
    strategy: Mapped[str] = mapped_column(String(32))  # cross_context / context_bound
    target_template: Mapped[str] = mapped_column(Text)
    applied: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class EventLog(Base):
    """平台操作审计日志。"""

    __tablename__ = "event_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    actor: Mapped[str] = mapped_column(String(64), index=True)
    action: Mapped[str] = mapped_column(String(64), index=True)
    target: Mapped[str] = mapped_column(String(256), default="")
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class ReleaseBatch(Base):
    """发布批次：按目标语言冻结快照，未审稿不得进包，缺译按固定规则回退原文并标识。"""

    __tablename__ = "release_batches"

    id: Mapped[int] = mapped_column(primary_key=True)
    batch_no: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    language: Mapped[str] = mapped_column(String(16), index=True)
    status: Mapped[str] = mapped_column(String(16), default="published")  # published
    total_keys: Mapped[int] = mapped_column(Integer, default=0)
    translated_count: Mapped[int] = mapped_column(Integer, default=0)
    fallback_count: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    items: Mapped[list["ReleaseItem"]] = relationship(
        back_populates="batch", cascade="all, delete-orphan"
    )


class ReleaseItem(Base):
    """批次内逐键快照：当时原文、语境、译文、版本号、是否回退，保证新旧原文不混入同一批次。"""

    __tablename__ = "release_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("release_batches.id"), index=True)
    key_id: Mapped[int] = mapped_column(ForeignKey("message_keys.id"))
    key: Mapped[str] = mapped_column(String(128))
    page_code: Mapped[str] = mapped_column(String(64))
    context_tag: Mapped[str] = mapped_column(String(64))
    source_revision: Mapped[int] = mapped_column(Integer)
    source_template: Mapped[str] = mapped_column(Text)
    target_template: Mapped[str] = mapped_column(Text)
    is_fallback: Mapped[bool] = mapped_column(Boolean, default=False)
    reviewer: Mapped[str | None] = mapped_column(String(64), nullable=True)

    batch: Mapped[ReleaseBatch] = relationship(back_populates="items")


# ---------- 译者澄清办理 ----------


class PlatformSetting(Base):
    """平台级单值配置：源文编辑协作协议（lock/parallel）、演示日历当前日。"""

    __tablename__ = "platform_settings"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    value: Mapped[str] = mapped_column(Text)


class ClarificationQuestion(Base):
    """译者澄清问题。每个问题指向消息键、所见原文快照、页面动作与具体疑点。

    - 多人就同一键、同一原文版本提问时合并为一个问题，各自保留受影响语言（见 ClarificationLanguage）。
    - 群聊式答复只落到 ClarificationAnswer 与时间线，绝不自动改变译稿审核状态。
    - quoted_source 固定提问时所见原句；并行协议下源文继续修改，问题与答复始终保引用原句。
    """

    __tablename__ = "clarification_questions"

    id: Mapped[int] = mapped_column(primary_key=True)
    key_id: Mapped[int] = mapped_column(ForeignKey("message_keys.id"), index=True)
    key_name: Mapped[str] = mapped_column(String(128), index=True)
    # 提问时该键的原文版本与原句快照（规范 JSON）。
    source_revision: Mapped[int] = mapped_column(Integer)
    quoted_source: Mapped[str] = mapped_column(Text)
    # 提问时所见的页面与页面动作（一个键两处页面含义冲突时分别记录）。
    page_code: Mapped[str] = mapped_column(String(64))
    page_action: Mapped[str] = mapped_column(Text)
    doubt: Mapped[str] = mapped_column(Text)
    # 本地截图说明 / 示意状态（纯文本描述，演示环境不做文件上传）。
    evidence_text: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(32), default="awaiting_pm", index=True)
    # 问题发起人（首个提问者）；后续同问译者作为受影响语言的提出人各自留痕。
    owner_username: Mapped[str] = mapped_column(String(64), index=True)
    # 当前产品负责人（可交接，换负责人后旧负责人的迟到答复不再有权关闭问题）。
    pm_owner: Mapped[str] = mapped_column(String(64), index=True)
    created_day: Mapped[int] = mapped_column(Integer)
    closed_day: Mapped[int | None] = mapped_column(Integer, nullable=True)
    close_note: Mapped[str] = mapped_column(Text, default="")
    # 关闭后源文再变：问题重新打开（resolved -> awaiting_translator），旧确认按语言失效。
    reopen_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    message_key: Mapped[MessageKey] = relationship()
    languages: Mapped[list["ClarificationLanguage"]] = relationship(
        back_populates="question", cascade="all, delete-orphan"
    )
    answers: Mapped[list["ClarificationAnswer"]] = relationship(
        back_populates="question", cascade="all, delete-orphan"
    )
    events: Mapped[list["ClarificationEvent"]] = relationship(
        back_populates="question", cascade="all, delete-orphan",
        order_by="ClarificationEvent.id",
    )


class ClarificationLanguage(Base):
    """问题在每个受影响语言上的独立接纳记录：另一语言可引用同一答复但必须自己确认，不能批量变已审。"""

    __tablename__ = "clarification_languages"
    __table_args__ = (
        UniqueConstraint("question_id", "language", name="uq_clarification_question_language"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("clarification_questions.id"), index=True)
    language: Mapped[str] = mapped_column(String(16), index=True)
    status: Mapped[str] = mapped_column(String(16), default="blocked")  # blocked / accepted
    raised_by: Mapped[str] = mapped_column(String(64))
    # 确认时依据的答复与当时原文版本：稿件必须能解释用的是哪条答复。
    accepted_answer_id: Mapped[int | None] = mapped_column(
        ForeignKey("clarification_answers.id"), nullable=True
    )
    accepted_source_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    accepted_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    accepted_day: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # 源文变化导致旧确认失效时的说明（确认后源文再变）。
    invalidate_note: Mapped[str] = mapped_column(Text, default="")

    question: Mapped[ClarificationQuestion] = relationship(back_populates="languages")


class ClarificationAnswer(Base):
    """产品负责人对问题的正式业务含义答复（讨论区里的群聊答复不自动通过任何语言）。"""

    __tablename__ = "clarification_answers"

    id: Mapped[int] = mapped_column(primary_key=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("clarification_questions.id"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    pm_username: Mapped[str] = mapped_column(String(64), index=True)
    content: Mapped[str] = mapped_column(Text)
    # 答复面对的原句版本与快照；并行协议下源文再改后，旧答复只解释旧句。
    source_revision: Mapped[int] = mapped_column(Integer)
    quoted_source: Mapped[str] = mapped_column(Text)
    answer_day: Mapped[int] = mapped_column(Integer)
    # 源文动作主体/条件变化后旧答复被标记失效，须补问后取得新答复才能解阻。
    superseded: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    supersede_note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    question: Mapped[ClarificationQuestion] = relationship(back_populates="answers")


class ClarificationEvent(Base):
    """澄清时间线：提问/补证/答复/接纳/撤题/撤销/换负责人/源文变更/解锁等全部留痕。

    这些记录只用于审计与回溯，不用评论数、点赞或收到通知充当问题解决依据。
    """

    __tablename__ = "clarification_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("clarification_questions.id"), index=True)
    day: Mapped[int] = mapped_column(Integer)
    actor: Mapped[str] = mapped_column(String(64), index=True)
    actor_role: Mapped[str] = mapped_column(String(32))
    event_type: Mapped[str] = mapped_column(String(48), index=True)
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    question: Mapped[ClarificationQuestion] = relationship(back_populates="events")
