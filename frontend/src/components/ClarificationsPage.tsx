import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from '../api'
import type {
  BlockedPublishItem,
  ClarificationQuestion,
  ClarificationSettings,
  DeadlineReport,
  LoginUser,
  MessageKeyDto,
} from '../types'
import { formatTime, prettyJson } from './shared'

const LANGS = ['zh-CN', 'fr-FR']

function currentUser(): LoginUser | null {
  const raw = localStorage.getItem('i18n_user')
  return raw ? (JSON.parse(raw) as LoginUser) : null
}

function statusBadge(q: ClarificationQuestion) {
  const cls =
    q.status === 'resolved'
      ? 'approved'
      : q.status === 'obsolete'
        ? 'fallback'
        : q.status === 'awaiting_pm'
          ? 'draft'
          : 'submitted'
  return (
    <span className={`badge ${cls}`}>
      {q.status_label}
      {q.lock_active && <span className="badge stale" style={{ marginLeft: 6 }}>源文已锁</span>}
    </span>
  )
}

export default function ClarificationsPage() {
  const user = currentUser()
  const isPm = !!user?.roles.includes('pm')
  const isTranslator = !!user?.roles.includes('translator')

  const [settings, setSettings] = useState<ClarificationSettings | null>(null)
  const [questions, setQuestions] = useState<ClarificationQuestion[]>([])
  const [keys, setKeys] = useState<MessageKeyDto[]>([])
  const [report, setReport] = useState<DeadlineReport | null>(null)
  const [blocked, setBlocked] = useState<BlockedPublishItem[]>([])
  const [statusFilter, setStatusFilter] = useState('')
  const [langFilter, setLangFilter] = useState('')
  const [detail, setDetail] = useState<ClarificationQuestion | null>(null)
  const [showCreate, setShowCreate] = useState(false)
  const [error, setError] = useState('')
  const [info, setInfo] = useState('')

  const load = useCallback(async () => {
    const [qs, ks, st, rep, bl] = await Promise.all([
      api.listClarifications({
        status: statusFilter || undefined,
        language: langFilter || undefined,
      }),
      api.listKeys(),
      api.clarificationSettings(),
      api.deadlineReport(),
      api.blockedClarifications(langFilter || undefined),
    ])
    setQuestions(qs)
    setKeys(ks)
    setSettings(st)
    setReport(rep)
    setBlocked(bl)
  }, [statusFilter, langFilter])

  useEffect(() => {
    load().catch((e) => setError(e.message))
  }, [load])

  async function refreshDetail() {
    if (!detail) return
    const fresh = await api.getClarification(detail.id)
    setDetail(fresh)
  }

  async function switchProtocol(protocol: 'lock' | 'parallel') {
    setError('')
    if (
      !window.confirm(
        protocol === 'lock'
          ? '切到锁键协议：被未闭环澄清问题指向的键将暂锁源文，问题闭环或负责人撤销后解锁；其他键不受影响。确认？'
          : '切到并行协议：产品可继续编辑源文，问题与答复保引用原句；语义变化会作废旧答复，同义改动须举证并由译者重新接受。确认？',
      )
    )
      return
    try {
      await api.setProtocol(protocol)
      setInfo(`协作协议已切换为：${protocol === 'lock' ? '锁键' : '并行'}`)
      await load()
      await refreshDetail()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  async function changeDay(delta: number) {
    if (!settings) return
    try {
      const next = Math.max(0, settings.demo_day + delta)
      await api.setDemoDay(next)
      await load()
      await refreshDetail()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  async function runAction(fn: () => Promise<ClarificationQuestion>, okMsg: string) {
    setError('')
    try {
      const q = await fn()
      setInfo(okMsg)
      setDetail(q)
      await load()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const blockedCount = useMemo(
    () => new Set(blocked.map((b) => `${b.question_id}:${b.language}`)).size,
    [blocked],
  )

  return (
    <div>
      <div className="page-head">
        <h2>译者澄清工作台</h2>
        <span className="hint">
          群聊答复不自动通过任何语言 · 逐语言确认才解阻 · 审核人仍独立审查 · 关闭必须有明确处理
        </span>
      </div>

      {info && <div className="notice ok">{info}</div>}
      {error && <div className="notice err">{error}</div>}

      {/* 协议与可推进日历 */}
      <div className="panel">
        <div className="toolbar" style={{ marginBottom: 10 }}>
          <label>
            源文编辑协作协议
            <select
              value={settings?.protocol ?? 'parallel'}
              disabled={!isPm}
              onChange={(e) => switchProtocol(e.target.value as 'lock' | 'parallel')}
            >
              <option value="parallel">并行（产品可继续改源文，旧答复只解释旧句）</option>
              <option value="lock">锁键（被提问键暂锁源文，闭环后解锁）</option>
            </select>
          </label>
          <label>
            演示日历（可推进）
            <button className="btn small ghost" onClick={() => changeDay(-1)} disabled={(settings?.demo_day ?? 0) === 0}>
              −1 日
            </button>
            <span style={{ minWidth: 90, textAlign: 'center', fontWeight: 700 }}>
              第 {settings?.demo_day ?? 0} 日 / 期限第 {settings?.deadline_day ?? 4} 日
            </span>
            <button className="btn small ghost" onClick={() => changeDay(1)}>
              +1 日
            </button>
          </label>
          {report && (
            <span className={`badge ${report.can_claim_complete ? 'approved' : 'fallback'}`}>
              {report.verdict}
            </span>
          )}
          {isTranslator && (
            <button className="btn" onClick={() => { setShowCreate(true); setError('') }}>
              发起澄清问题
            </button>
          )}
        </div>
        <div className="muted" style={{ fontSize: 12, lineHeight: 1.7 }}>
          两种协议都保留产品改源、补问、撤题和译者确认入口，切换协议不等于禁止修改源文；
          锁键可由产品负责人写明原因撤销原问后解除，不允许失联问题无限阻住源文。
        </div>
      </div>

      {/* 受阻发布清单 */}
      <div className="panel">
        <h3>
          受阻发布清单（{blockedCount} 个键×语言）
          <span className="muted" style={{ fontSize: 12, fontWeight: 400, marginLeft: 8 }}>
            条目随问题实体状态存在，删评论/通知已读都不能让它消失
          </span>
        </h3>
        {blocked.length === 0 ? (
          <div className="muted">当前没有被澄清阻塞的稿件</div>
        ) : (
          <table>
            <thead>
              <tr>
                <th>问题</th>
                <th>消息键 / 语言</th>
                <th>提问原句 → 当前原句</th>
                <th>页面动作与疑点</th>
                <th>问题状态</th>
                <th>稿件状态</th>
                <th>有效答复</th>
              </tr>
            </thead>
            <tbody>
              {blocked.map((b) => (
                <tr key={`${b.question_id}-${b.language}`}>
                  <td>
                    <button className="btn small secondary" onClick={() => openDetail(b.question_id)}>
                      #{b.question_id}
                    </button>
                    <br />
                    <span className="muted">{b.raised_by} 提出 · 负责人 {b.pm_owner}</span>
                  </td>
                  <td className="mono">
                    {b.key}
                    <br />
                    <span className="badge ctx">{b.language}</span>
                  </td>
                  <td className="mono" style={{ maxWidth: 220 }}>
                    <div>提问所见：{prettyJson(b.quoted_source)}</div>
                    {b.question_revision !== b.current_revision && (
                      <div className="err-text">当前已到 v{b.current_revision}（提问基于 v{b.question_revision}）</div>
                    )}
                  </td>
                  <td style={{ maxWidth: 260 }}>
                    <b>{b.page_action}</b>
                    <br />
                    <span className="muted">{b.doubt}</span>
                  </td>
                  <td>
                    <span className="badge draft">{b.question_status_label}</span>
                  </td>
                  <td>{b.manuscript_status}</td>
                  <td>
                    {b.has_valid_answer ? (
                      <span className="badge submitted">有，待译者确认</span>
                    ) : (
                      <span className="badge fallback">无（旧答复只解释旧句）</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {/* 问题列表 */}
      <div className="panel">
        <div className="toolbar">
          <label>
            状态
            <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
              <option value="">全部</option>
              {Object.entries(settings?.status_labels ?? {}).map(([code, label]) => (
                <option key={code} value={code}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label>
            受影响语言
            <select value={langFilter} onChange={(e) => setLangFilter(e.target.value)}>
              <option value="">全部</option>
              {LANGS.map((l) => (
                <option key={l} value={l}>
                  {l}
                </option>
              ))}
            </select>
          </label>
        </div>
        <table>
          <thead>
            <tr>
              <th>#</th>
              <th>消息键 / 页面</th>
              <th>疑点与页面动作</th>
              <th>受影响语言</th>
              <th>提问原句 / 当前原句</th>
              <th>状态</th>
              <th>负责人 / 发起人</th>
              <th>日历</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            {questions.map((q) => (
              <tr key={q.id}>
                <td>{q.id}</td>
                <td className="mono">
                  {q.key}
                  <br />
                  <span className="badge ctx">{q.page_code}</span>
                  {q.reopen_count > 0 && (
                    <>
                      <br />
                      <span className="badge stale">重开 {q.reopen_count} 次</span>
                    </>
                  )}
                </td>
                <td style={{ maxWidth: 280 }}>
                  <b>{q.page_action}</b>
                  <br />
                  <span className="muted">{q.doubt}</span>
                </td>
                <td>
                  {q.languages.map((l) => (
                    <div key={l.language}>
                      <span className={`badge ${l.status === 'accepted' ? 'approved' : 'fallback'}`}>
                        {l.language}：{l.status === 'accepted' ? '已确认' : '阻塞'}
                      </span>
                    </div>
                  ))}
                </td>
                <td className="mono" style={{ maxWidth: 200 }}>
                  <div>问：{prettyJson(q.quoted_source)}</div>
                  {q.source_moved && (
                    <div className="err-text">现：{prettyJson(q.current_source)}</div>
                  )}
                </td>
                <td>{statusBadge(q)}</td>
                <td>
                  产品：{q.pm_owner}
                  <br />
                  <span className="muted">发起：{q.owner_username}</span>
                </td>
                <td>
                  第 {q.created_day} 日
                  {q.closed_day != null && <><br />第 {q.closed_day} 日关闭</>}
                </td>
                <td>
                  <button className="btn small secondary" onClick={() => openDetail(q.id)}>
                    办理
                  </button>
                </td>
              </tr>
            ))}
            {questions.length === 0 && (
              <tr>
                <td colSpan={9} className="muted">
                  没有匹配的澄清问题
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {showCreate && (
        <CreateQuestionModal
          keys={keys}
          onClose={() => setShowCreate(false)}
          onCreated={async (q) => {
            setShowCreate(false)
            setInfo(`澄清问题 #${q.id} 已创建：受影响语言将在澄清闭环前阻塞译稿保存/提交/审核`)
            await load()
            setDetail(q)
          }}
          onError={setError}
        />
      )}

      {detail && (
        <QuestionDetailModal
          q={detail}
          isPm={isPm}
          isTranslator={isTranslator}
          currentUsername={user?.username ?? ''}
          onClose={() => setDetail(null)}
          onAction={runAction}
          onChanged={load}
          onError={setError}
        />
      )}
    </div>
  )

  async function openDetail(id: number) {
    setError('')
    try {
      setDetail(await api.getClarification(id))
    } catch (e) {
      setError((e as Error).message)
    }
  }
}

// ---------- 发起问题弹窗 ----------

function CreateQuestionModal(props: {
  keys: MessageKeyDto[]
  onClose: () => void
  onCreated: (q: ClarificationQuestion) => void
  onError: (msg: string) => void
}) {
  const [keyId, setKeyId] = useState(props.keys[0]?.id ?? 0)
  const [languages, setLanguages] = useState<string[]>(['zh-CN'])
  const [pageAction, setPageAction] = useState('')
  const [doubt, setDoubt] = useState('')
  const [evidence, setEvidence] = useState('')
  const [needMore, setNeedMore] = useState(false)
  const [forceNew, setForceNew] = useState(false)
  const selectedKey = props.keys.find((k) => k.id === keyId)

  function toggleLang(lang: string) {
    setLanguages((prev) =>
      prev.includes(lang) ? prev.filter((l) => l !== lang) : [...prev, lang],
    )
  }

  async function submit() {
    props.onError('')
    if (languages.length === 0) {
      props.onError('至少选择一个被阻塞的语言')
      return
    }
    if (!pageAction.trim() || !doubt.trim()) {
      props.onError('必须写清页面动作与具体疑点，不能只发一句群聊答复')
      return
    }
    try {
      const q = await api.createClarification({
        key_id: keyId,
        languages,
        page_action: pageAction.trim(),
        doubt: doubt.trim(),
        evidence_text: evidence.trim(),
        need_more_context: needMore,
        force_new: forceNew,
      })
      props.onCreated(q)
    } catch (e) {
      props.onError((e as Error).message)
    }
  }

  return (
    <div className="modal-mask" onClick={props.onClose}>
      <div className="modal wide" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h3>发起译者澄清问题</h3>
          <button className="btn small ghost" onClick={props.onClose}>
            关闭
          </button>
        </div>
        <div className="notice info">
          问题必须指向消息键、所见原文、页面动作和具体疑点，并附本地截图说明或示意状态；
          群聊里的一句答复不会自动让任何语言审核通过。
        </div>
        <div className="grid2">
          <div>
            <div className="form-row">
              <label>消息键</label>
              <select value={keyId} onChange={(e) => setKeyId(Number(e.target.value))}>
                {props.keys.map((k) => (
                  <option key={k.id} value={k.id}>
                    {k.key}（{k.page_code} / v{k.current_revision}）
                  </option>
                ))}
              </select>
              {selectedKey && (
                <div className="raw-template" style={{ marginTop: 8 }}>
                  当前所见原文：{prettyJson(selectedKey.source_template)}
                </div>
              )}
            </div>
            <div className="form-row">
              <label>被阻塞的语言（问题发起人说明受阻语言，逐语言独立确认）</label>
              {LANGS.map((l) => (
                <label key={l} style={{ display: 'inline-flex', gap: 4, marginRight: 16, fontWeight: 400 }}>
                  <input type="checkbox" checked={languages.includes(l)} onChange={() => toggleLang(l)} />
                  {l}
                </label>
              ))}
            </div>
            <div className="form-row">
              <label>本地截图说明 / 示意状态（纯文本描述）</label>
              <textarea rows={3} value={evidence} onChange={(e) => setEvidence(e.target.value)}
                placeholder="如：本地截图 team-page.png，同一按钮在本人卡片与他人卡片都出现，无权限说明" />
            </div>
          </div>
          <div>
            <div className="form-row">
              <label>页面动作（在页面上做什么操作时看到该文案）</label>
              <input type="text" value={pageAction} onChange={(e) => setPageAction(e.target.value)}
                placeholder="如：团队成员卡片操作区的红色按钮，点击后触发 Remove access" />
            </div>
            <div className="form-row">
              <label>具体疑点（谁移除谁 / 动作主体 / 触发条件）</label>
              <textarea rows={4} value={doubt} onChange={(e) => setDoubt(e.target.value)}
                placeholder="如：没写清谁移除谁：是成员本人退出团队，还是管理员移除他人？" />
            </div>
            <div className="form-row">
              <label style={{ display: 'flex', gap: 6, fontWeight: 400 }}>
                <input type="checkbox" checked={needMore} onChange={(e) => setNeedMore(e.target.checked)} />
                上下文还不齐（先挂“待补上下文”，补证后再交产品）
              </label>
              <label style={{ display: 'flex', gap: 6, fontWeight: 400, marginTop: 6 }}>
                <input type="checkbox" checked={forceNew} onChange={(e) => setForceNew(e.target.checked)} />
                同键已有开放问题但这是不同疑点（强制另立新问，不合并）
              </label>
            </div>
          </div>
        </div>
        <div style={{ textAlign: 'right' }}>
          <button className="btn" onClick={submit}>
            提交问题
          </button>
        </div>
      </div>
    </div>
  )
}

// ---------- 问题办理弹窗 ----------

function QuestionDetailModal(props: {
  q: ClarificationQuestion
  isPm: boolean
  isTranslator: boolean
  currentUsername: string
  onClose: () => void
  onAction: (fn: () => Promise<ClarificationQuestion>, okMsg: string) => Promise<void>
  onChanged: () => Promise<void>
  onError: (msg: string) => void
}) {
  const { q } = props
  const [answer, setAnswer] = useState('')
  const [basisRevision, setBasisRevision] = useState<number | ''>('')
  const [evidence, setEvidence] = useState('')
  const [note, setNote] = useState('')
  const [transferTo, setTransferTo] = useState('pm2')
  const closed = q.status === 'resolved' || q.status === 'obsolete'

  return (
    <div className="modal-mask" onClick={props.onClose}>
      <div className="modal wide" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h3>
            澄清问题 #{q.id}：<span className="mono">{q.key}</span>
          </h3>
          <div>
            {statusBadge(q)}
            <button className="btn small ghost" style={{ marginLeft: 10 }} onClick={props.onClose}>
              关闭
            </button>
          </div>
        </div>

        {q.close_note && <div className="notice warn">关闭说明：{q.close_note}（第 {q.closed_day} 日）</div>}

        <div className="grid2">
          <div>
            <div className="form-row">
              <label>页面动作 / 具体疑点 / 截图示意</label>
              <div className="raw-template">
                <b>{q.page_action}</b>
                {'\n'}
                {q.doubt}
                {q.evidence_text && (
                  <>
                    {'\n\n'}截图/示意：{q.evidence_text}
                  </>
                )}
              </div>
            </div>
            <div className="form-row">
              <label>原句对照（提问所见 vs 当前版本）</label>
              <table>
                <tbody>
                  <tr>
                    <td style={{ width: 110 }}>提问原句 v{q.source_revision}</td>
                    <td className="mono">{prettyJson(q.quoted_source)}</td>
                  </tr>
                  <tr>
                    <td>当前原句 v{q.current_revision}</td>
                    <td className="mono">
                      {prettyJson(q.current_source)}
                      {q.source_moved && <span className="badge stale" style={{ marginLeft: 8 }}>源文已变化</span>}
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>

          <div>
            <div className="form-row">
              <label>受影响语言与逐语言接纳（不能批量、不自动过审）</label>
              <table>
                <thead>
                  <tr>
                    <th>语言</th>
                    <th>状态</th>
                    <th>确认依据</th>
                    <th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {q.languages.map((l) => (
                    <tr key={l.language}>
                      <td>{l.language}</td>
                      <td>
                        <span className={`badge ${l.status === 'accepted' ? 'approved' : 'fallback'}`}>
                          {l.status === 'accepted' ? '已确认' : '阻塞'}
                        </span>
                        {l.invalidate_note && (
                          <div className="err-text" style={{ maxWidth: 220 }}>
                            {l.invalidate_note}
                          </div>
                        )}
                      </td>
                      <td style={{ fontSize: 12 }}>
                        {l.accepted_answer_id != null ? (
                          <>
                            答复#{l.accepted_answer_id}
                            <br />
                            v{l.accepted_source_revision} / {l.accepted_by} / 第 {l.accepted_day} 日
                          </>
                        ) : (
                          <span className="muted">提出人 {l.raised_by}</span>
                        )}
                      </td>
                      <td>
                        {props.isTranslator && l.status === 'blocked' && !closed && (
                          <button
                            className="btn small"
                            disabled={q.valid_answer_id == null}
                            title={q.valid_answer_id == null ? '当前原文版本没有有效答复，须先由产品补答' : ''}
                            onClick={() =>
                              props.onAction(
                                () => api.acceptClarification(q.id, l.language),
                                `${l.language} 已逐语言确认：只解除本语言阻塞，审核仍由审核人独立执行`,
                              )
                            }
                          >
                            我确认理解
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>

        {/* 产品答复 */}
        <div className="form-row">
          <label>产品答复（讨论区答复不自动通过；每条都保引用原句与版本）</label>
          {q.answers.length === 0 && <div className="muted">暂无答复</div>}
          <table>
            <thead>
              <tr>
                <th>#</th>
                <th>答复内容</th>
                <th>面对的原句</th>
                <th>答复人/日</th>
                <th>有效性</th>
              </tr>
            </thead>
            <tbody>
              {q.answers.map((a) => (
                <tr key={a.id}>
                  <td>{a.seq}</td>
                  <td style={{ maxWidth: 320 }}>{a.content}</td>
                  <td className="mono" style={{ maxWidth: 200 }}>
                    v{a.source_revision}：{prettyJson(a.quoted_source)}
                  </td>
                  <td>
                    {a.pm_username}
                    <br />
                    第 {a.answer_day} 日
                  </td>
                  <td>
                    {a.superseded ? (
                      <span className="badge fallback" title={a.supersede_note}>
                        已失效
                      </span>
                    ) : q.valid_answer_id === a.id ? (
                      <span className="badge approved">当前有效</span>
                    ) : (
                      <span className="badge draft">仅解释旧句</span>
                    )}
                    {a.superseded && <div className="err-text" style={{ maxWidth: 180 }}>{a.supersede_note}</div>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {/* 操作区 */}
        {!closed && (
          <div className="grid2">
            <div className="panel" style={{ marginBottom: 0 }}>
              <h3>产品负责人（当前：{q.pm_owner}）</h3>
              {props.isPm && (
                <>
                  <div className="form-row">
                    <label>正式答复业务含义</label>
                    <textarea rows={3} value={answer} onChange={(e) => setAnswer(e.target.value)}
                      placeholder="说明动作主体、客体与触发条件，如：管理员移除其他成员的访问权" />
                    <label style={{ marginTop: 6, fontWeight: 400 }}>
                      仅解释旧版原句时填写 basis 版本（该答复不会解阻当前译稿）：
                      <input type="number" min={1} max={q.current_revision} style={{ width: 90, marginLeft: 8 }}
                        value={basisRevision}
                        onChange={(e) => setBasisRevision(e.target.value === '' ? '' : Number(e.target.value))} />
                    </label>
                    <button
                      className="btn small"
                      style={{ marginTop: 8 }}
                      onClick={() =>
                        props.onAction(
                          () =>
                            api.answerClarification(
                              q.id,
                              answer,
                              basisRevision === '' ? undefined : basisRevision,
                            ),
                          '答复已记录并保引用原句；译者仍须逐语言确认',
                        ).then(() => {
                          setAnswer('')
                          setBasisRevision('')
                        })
                      }
                    >
                      提交答复
                    </button>
                  </div>
                  <div className="form-row">
                    <label>交接负责人（换负责人后旧负责人的迟到答复无权处理）</label>
                    <div className="toolbar" style={{ marginBottom: 0 }}>
                      <select value={transferTo} onChange={(e) => setTransferTo(e.target.value)}>
                        <option value="pm">pm（PM 产品经理）</option>
                        <option value="pm2">pm2（PM 二号）</option>
                      </select>
                      <button className="btn small secondary"
                        onClick={() =>
                          props.onAction(
                            () => api.transferClarification(q.id, transferTo),
                            `负责人已交接给 ${transferTo}`,
                          )
                        }
                      >
                        交接
                      </button>
                    </div>
                  </div>
                  <div className="form-row">
                    <label>撤销原问（锁键协议下的解锁途径，必须写明原问失效原因）</label>
                    <div className="toolbar" style={{ marginBottom: 0 }}>
                      <input type="text" style={{ flex: 1 }} placeholder="如：原问依据的入口已下线，原问失效"
                        value={note} onChange={(e) => setNote(e.target.value)} />
                      <button className="btn small danger"
                        onClick={() =>
                          props.onAction(
                            () => api.invalidateClarification(q.id, note),
                            '原问已撤销并写明原因，锁键同步解除',
                          ).then(() => setNote(''))
                        }
                      >
                        撤销原问
                      </button>
                    </div>
                  </div>
                </>
              )}
              {!props.isPm && <div className="muted">仅产品负责人账号可操作</div>}
            </div>

            <div className="panel" style={{ marginBottom: 0 }}>
              <h3>译者（发起人：{q.owner_username}）</h3>
              {props.isTranslator && (
                <>
                  {q.status === 'open_context' && (
                    <div className="form-row">
                      <label>补充上下文 / 截图说明</label>
                      <textarea rows={2} value={evidence} onChange={(e) => setEvidence(e.target.value)} />
                      <button className="btn small secondary" style={{ marginTop: 6 }}
                        onClick={() =>
                          props.onAction(
                            () => api.addEvidence(q.id, evidence, true),
                            '补证已记录，问题移交产品答复',
                          ).then(() => setEvidence(''))
                        }
                      >
                        补证并移交产品
                      </button>
                    </div>
                  )}
                  <div className="form-row">
                    <label>撤回问题（仅发起人，必须写明原因）</label>
                    <textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)}
                      placeholder="如：进一步排查后确认与另一问题同一语境，不再单独立题" />
                    <button className="btn small danger" style={{ marginTop: 6 }}
                      disabled={q.owner_username !== props.currentUsername}
                      title={q.owner_username !== props.currentUsername ? '只有问题发起人可以撤题' : ''}
                      onClick={() =>
                        props.onAction(
                          () => api.withdrawClarification(q.id, note),
                          '问题已撤回（不再适用），阻塞解除；此后到达的答复将被拒绝',
                        ).then(() => setNote(''))
                      }
                    >
                      撤回问题
                    </button>
                  </div>
                  <div className="muted" style={{ fontSize: 12 }}>
                    每个语言行的“我确认理解”只解除该语言阻塞；确认记录写明依据的答复与原文版本，
                    审核人仍按主任务独立审查，确认不等于批准。
                  </div>
                </>
              )}
              {!props.isTranslator && <div className="muted">仅译者账号可操作</div>}
            </div>
          </div>
        )}

        {/* 时间线 */}
        <div className="form-row" style={{ marginTop: 14 }}>
          <label>办理时间线（审计留痕；评论数/点赞/通知均不充当解决依据）</label>
          <div className="code-block" style={{ maxHeight: 220 }}>
            {q.events
              .slice()
              .reverse()
              .map((e) => (
                <div key={e.id}>
                  [第 {e.day} 日] {formatTime(e.created_at)} {e.actor}（{e.actor_role}）{' '}
                  <b>{e.event_type}</b> {e.detail}
                </div>
              ))}
          </div>
        </div>
      </div>
    </div>
  )
}
