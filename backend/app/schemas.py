"""请求/响应模式。模板字段统一接收“已 JSON 解析”的 Python 对象（字符串或对象）。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class LoginIn(BaseModel):
    username: str
    password: str


class UserOut(BaseModel):
    id: int
    username: str
    display_name: str
    role: str


class KeyCreateIn(BaseModel):
    key: str
    page_code: str
    context_tag: str
    description: str = ""
    sample_data: dict[str, Any] = Field(default_factory=dict)
    source_template: Any  # JSON 字符串或复数对象


class KeyUpdateIn(BaseModel):
    description: str | None = None
    sample_data: dict[str, Any] | None = None
    source_template: Any | None = None
    context_tag: str | None = None
    page_code: str | None = None
    # 澄清协作：有澄清历史的键改源文时必须声明变化性质；equivalent 须附证明。
    change_kind: str | None = None  # semantic / equivalent
    equivalence_proof: str | None = None


class KeyOut(BaseModel):
    id: int
    key: str
    page_code: str
    page_name: str
    context_tag: str
    description: str
    sample_data: dict[str, Any]
    source_template: Any
    current_revision: int
    is_deleted: bool


class TranslationIn(BaseModel):
    target_template: Any


class TranslationOut(BaseModel):
    id: int
    key_id: int
    key: str
    page_code: str
    context_tag: str
    language: str
    target_template: Any | None
    status: str
    source_revision: int
    current_revision: int
    stale: bool
    suggested: bool
    last_translator: str | None
    last_reviewer: str | None
    source_template: Any
    sample_data: dict[str, Any]


class ReviewIn(BaseModel):
    comment: str = ""


class PrefillIn(BaseModel):
    language: str
    strategy: str  # cross_context / context_bound


class PrefillResult(BaseModel):
    strategy: str
    suggested: int
    skipped_already_filled: int
    suggestions: list[dict[str, Any]]


class RenderIn(BaseModel):
    template: Any
    variables: dict[str, Any] = Field(default_factory=dict)


class ReleaseCreateIn(BaseModel):
    language: str


class ReleaseItemOut(BaseModel):
    key: str
    page_code: str
    context_tag: str
    source_revision: int
    source_template: Any
    target_template: Any
    is_fallback: bool
    reviewer: str | None


class ReleaseOut(BaseModel):
    id: int
    batch_no: str
    language: str
    total_keys: int
    translated_count: int
    fallback_count: int
    created_by: str
    created_at: str
    items: list[ReleaseItemOut]


class EventOut(BaseModel):
    id: int
    actor: str
    action: str
    target: str
    detail: str
    created_at: str


# ---------- 译者澄清办理 ----------

class QuestionCreateIn(BaseModel):
    key_id: int
    languages: list[str]
    page_action: str
    doubt: str
    evidence_text: str = ""
    page_code: str | None = None
    need_more_context: bool = False
    # 同键存在开放问题时，默认多人同问合并；疑点不同可置 true 另立新问。
    force_new: bool = False


class EvidenceIn(BaseModel):
    text: str
    ready: bool = False


class AnswerIn(BaseModel):
    content: str
    # 可选：明确声明答复基于哪个旧版原句（如专家只按旧截图解释旧句）。
    # 该答复不会解阻当前版本，除非经过同义证明链确认含义连续。
    basis_revision: int | None = None


class TransferIn(BaseModel):
    new_pm_username: str


class AcceptIn(BaseModel):
    language: str


class NoteIn(BaseModel):
    note: str


class ProtocolIn(BaseModel):
    protocol: str  # lock / parallel


class DemoDayIn(BaseModel):
    day: int
