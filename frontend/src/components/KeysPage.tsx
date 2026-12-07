import { useCallback, useEffect, useState } from 'react'
import { api } from '../api'
import type { MessageKeyDto } from '../types'
import { formatTime, prettyJson, tryParseJson } from './shared'

const EMPTY_FORM = {
  key: '',
  page_code: 'file',
  context_tag: 'file-page',
  description: '',
  sample_data: '{}',
  source_template: '"Save"',
  change_kind: 'semantic',
  equivalence_proof: '',
}

export default function KeysPage() {
  const [keys, setKeys] = useState<MessageKeyDto[]>([])
  const [pageFilter, setPageFilter] = useState('')
  const [includeDeleted, setIncludeDeleted] = useState(false)
  const [showForm, setShowForm] = useState(false)
  const [editing, setEditing] = useState<MessageKeyDto | null>(null)
  const [form, setForm] = useState(EMPTY_FORM)
  const [error, setError] = useState('')
  const [info, setInfo] = useState('')
  const [historyOf, setHistoryOf] = useState<MessageKeyDto | null>(null)
  const [history, setHistory] = useState<Awaited<ReturnType<typeof api.keyHistory>> | null>(null)

  const load = useCallback(async () => {
    setKeys(await api.listKeys(pageFilter || undefined, includeDeleted))
  }, [pageFilter, includeDeleted])

  useEffect(() => {
    load().catch((e) => setError(e.message))
  }, [load])

  function openCreate() {
    setEditing(null)
    setForm(EMPTY_FORM)
    setError('')
    setShowForm(true)
  }

  function openEdit(k: MessageKeyDto) {
    setEditing(k)
    setForm({
      key: k.key,
      page_code: k.page_code,
      context_tag: k.context_tag,
      description: k.description,
      sample_data: prettyJson(k.sample_data),
      source_template: prettyJson(k.source_template),
      change_kind: 'semantic',
      equivalence_proof: '',
    })
    setError('')
    setShowForm(true)
  }

  async function submitForm() {
    setError('')
    const sourceParsed = tryParseJson(form.source_template)
    if (!sourceParsed.ok) {
      setError(`原文模板不是合法 JSON：${sourceParsed.error}`)
      return
    }
    const sampleParsed = tryParseJson(form.sample_data || '{}')
    if (!sampleParsed.ok) {
      setError(`示例数据不是合法 JSON：${sampleParsed.error}`)
      return
    }
    try {
      if (editing) {
        await api.updateKey(editing.id, {
          description: form.description,
          sample_data: sampleParsed.value,
          source_template: sourceParsed.value,
          context_tag: form.context_tag,
          page_code: form.page_code,
          change_kind: form.change_kind,
          equivalence_proof: form.change_kind === 'equivalent' ? form.equivalence_proof : undefined,
        })
        setInfo(`键 ${editing.key} 已生成新版本，受影响的已审译稿将重开审核；相关澄清问题按变化性质处理`)
      } else {
        await api.createKey({
          key: form.key.trim(),
          page_code: form.page_code,
          context_tag: form.context_tag.trim(),
          description: form.description,
          sample_data: sampleParsed.value,
          source_template: sourceParsed.value,
        })
        setInfo(`键 ${form.key} 创建成功`)
      }
      setShowForm(false)
      await load()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  async function remove(k: MessageKeyDto) {
    if (!window.confirm(`软删除键 ${k.key}？历史发布引用与审核流水都会保留。`)) return
    try {
      await api.deleteKey(k.id)
      setInfo(`键 ${k.key} 已软删除`)
      await load()
    } catch (e) {
      setError((e as Error).message)
    }
  }

  async function openHistory(k: MessageKeyDto) {
    setHistoryOf(k)
    setHistory(await api.keyHistory(k.id))
  }

  return (
    <div>
      <div className="page-head">
        <h2>产品键编辑（PM）</h2>
        <span className="hint">键项目内唯一 · 原文改字不换键 · 删键保留历史发布引用</span>
      </div>

      {info && <div className="notice ok">{info}</div>}
      {error && <div className="notice err">{error}</div>}

      <div className="panel">
        <div className="toolbar">
          <label>
            页面
            <select value={pageFilter} onChange={(e) => setPageFilter(e.target.value)}>
              <option value="">全部</option>
              <option value="file">文件工作台</option>
              <option value="promo">促销活动页</option>
              <option value="team">团队成员管理页</option>
              <option value="org">组织安全中心</option>
            </select>
          </label>
          <label>
            <input
              type="checkbox"
              checked={includeDeleted}
              onChange={(e) => setIncludeDeleted(e.target.checked)}
            />
            显示已软删除
          </label>
          <button className="btn" onClick={openCreate}>
            录入新消息键
          </button>
        </div>
        <table>
          <thead>
            <tr>
              <th>消息键</th>
              <th>页面</th>
              <th>语境标签</th>
              <th>当前原文（JSON）</th>
              <th>版本</th>
              <th>状态</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            {keys.map((k) => (
              <tr key={k.id}>
                <td className="mono">{k.key}</td>
                <td>{k.page_name}</td>
                <td>
                  <span className="badge ctx">{k.context_tag}</span>
                </td>
                <td className="mono" style={{ maxWidth: 260 }}>
                  {prettyJson(k.source_template)}
                </td>
                <td>v{k.current_revision}</td>
                <td>
                  {k.is_deleted ? <span className="badge fallback">已删除</span> : <span className="badge approved">在用</span>}
                  {k.clarification_locked && (
                    <>
                      <br />
                      <span className="badge stale">澄清锁键·禁改源文</span>
                    </>
                  )}
                  {!k.clarification_locked && k.clarification_open_count > 0 && (
                    <>
                      <br />
                      <span className="badge draft">开放澄清 {k.clarification_open_count}</span>
                    </>
                  )}
                </td>
                <td style={{ whiteSpace: 'nowrap' }}>
                  <button className="btn small secondary" onClick={() => openEdit(k)} disabled={k.is_deleted}>
                    改原文/语境
                  </button>{' '}
                  <button className="btn small ghost" onClick={() => openHistory(k)}>
                    历史
                  </button>{' '}
                  <button className="btn small danger" onClick={() => remove(k)} disabled={k.is_deleted}>
                    删除
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {showForm && (
        <div className="modal-mask" onClick={() => setShowForm(false)}>
          <div className="modal wide" onClick={(e) => e.stopPropagation()}>
            <div className="modal-head">
              <h3>{editing ? `改原文/语境：${editing.key}（保存即生成新版本）` : '录入新消息键'}</h3>
              <button className="btn small ghost" onClick={() => setShowForm(false)}>
                关闭
              </button>
            </div>
            {editing && (
              <div className="notice warn">
                改原文或迁移语境会新增版本；该键已批准译稿自动重开审核，旧语言包仍保留当时文本，新旧原文不会混入同一发布批次。
              </div>
            )}
            <div className="grid2">
              <div>
                <div className="form-row">
                  <label>消息键（项目内唯一）</label>
                  <input
                    value={form.key}
                    disabled={!!editing}
                    onChange={(e) => setForm({ ...form, key: e.target.value })}
                    placeholder="如 file.save.01"
                  />
                </div>
                <div className="form-row">
                  <label>所属页面</label>
                  <select
                    value={form.page_code}
                    onChange={(e) =>
                      setForm({
                        ...form,
                        page_code: e.target.value,
                        context_tag: `${e.target.value}-page`,
                      })
                    }
                  >
                    <option value="file">文件工作台（file-page）</option>
                    <option value="promo">促销活动页（promo-page）</option>
                    <option value="team">团队成员管理页（team-page）</option>
                    <option value="org">组织安全中心（org-page）</option>
                  </select>
                </div>
                <div className="form-row">
                  <label>语境标签</label>
                  <input
                    value={form.context_tag}
                    onChange={(e) => setForm({ ...form, context_tag: e.target.value })}
                  />
                </div>
                <div className="form-row">
                  <label>页面语境说明</label>
                  <input
                    value={form.description}
                    onChange={(e) => setForm({ ...form, description: e.target.value })}
                  />
                </div>
                <div className="form-row">
                  <label>示例数据（JSON，渲染/审核预览用）</label>
                  <textarea
                    rows={4}
                    value={form.sample_data}
                    onChange={(e) => setForm({ ...form, sample_data: e.target.value })}
                  />
                </div>
              </div>
              <div>
                <div className="form-row">
                  <label>原文模板（JSON：字符串 或 countVar/one/other 对象）</label>
                  <textarea
                    rows={10}
                    value={form.source_template}
                    onChange={(e) => setForm({ ...form, source_template: e.target.value })}
                  />
                  <div className="muted" style={{ fontSize: 12, marginTop: 6 }}>
                    普通消息写 "Hello, {'{name}'}"；复数写 {'{'}"countVar":"count","one":"…","other":"…"{'}'}。
                    花括号只表示具名占位符，未闭合/非法变量名会被程序拒绝，不支持转义。
                  </div>
                </div>
                {editing && (
                  <div className="form-row">
                    <label>源文变化性质（影响关联澄清问题的答复有效性）</label>
                    <select
                      value={form.change_kind}
                      onChange={(e) => setForm({ ...form, change_kind: e.target.value })}
                    >
                      <option value="semantic">
                        semantic 语义变化（动作主体/条件/占位符改变，旧答复作废须补问）
                      </option>
                      <option value="equivalent">
                        equivalent 同义/标点改动（须举证含义不变，译者重新接受）
                      </option>
                    </select>
                    {form.change_kind === 'equivalent' && (
                      <textarea
                        rows={2}
                        style={{ marginTop: 8 }}
                        placeholder="必须填写同义证明：如仅句末补句号，占位符/动作主体/客体/条件全部不变"
                        value={form.equivalence_proof}
                        onChange={(e) => setForm({ ...form, equivalence_proof: e.target.value })}
                      />
                    )}
                    <div className="muted" style={{ fontSize: 12, marginTop: 6 }}>
                      锁键协议下，被开放澄清问题锁定的键此处保存会被拒绝；只有元信息（描述/示例数据）可改。
                    </div>
                  </div>
                )}
              </div>
            </div>
            {error && <div className="err-text">{error}</div>}
            <div style={{ marginTop: 12, textAlign: 'right' }}>
              <button className="btn" onClick={submitForm}>
                {editing ? '保存为新版本' : '创建'}
              </button>
            </div>
          </div>
        </div>
      )}

      {historyOf && history && (
        <div className="modal-mask" onClick={() => setHistoryOf(null)}>
          <div className="modal wide" onClick={(e) => e.stopPropagation()}>
            <div className="modal-head">
              <h3>版本与审核历史：{historyOf.key}</h3>
              <button className="btn small ghost" onClick={() => setHistoryOf(null)}>
                关闭
              </button>
            </div>
            <h3>原文版本</h3>
            <table>
              <thead>
                <tr>
                  <th>版本</th>
                  <th>语境</th>
                  <th>原文模板</th>
                  <th>变更说明</th>
                  <th>时间</th>
                </tr>
              </thead>
              <tbody>
                {history.revisions.map((r) => (
                  <tr key={r.revision}>
                    <td>v{r.revision}</td>
                    <td>{r.context_tag}</td>
                    <td className="mono">{prettyJson(r.source_template)}</td>
                    <td>{r.change_note}</td>
                    <td>{formatTime(r.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <h3 style={{ marginTop: 18 }}>审核结论流水</h3>
            {history.review_records.length === 0 ? (
              <div className="muted">暂无审核记录</div>
            ) : (
              <table>
                <thead>
                  <tr>
                    <th>结论</th>
                    <th>语言</th>
                    <th>基于版本</th>
                    <th>译稿</th>
                    <th>审核人</th>
                    <th>意见</th>
                    <th>时间</th>
                  </tr>
                </thead>
                <tbody>
                  {history.review_records.map((r, i) => (
                    <tr key={i}>
                      <td>
                        <span className={`badge ${r.action === 'approved' ? 'approved' : 'fallback'}`}>
                          {r.action === 'approved' ? '批准' : '退回'}
                        </span>
                      </td>
                      <td>{r.language}</td>
                      <td>v{r.source_revision}</td>
                      <td className="mono">{prettyJson(r.target_template)}</td>
                      <td>{r.reviewer}</td>
                      <td>{r.comment || '—'}</td>
                      <td>{formatTime(r.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
