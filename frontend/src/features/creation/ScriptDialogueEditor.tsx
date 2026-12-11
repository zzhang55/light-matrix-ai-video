import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type SyntheticEvent,
} from 'react'
import type {
  CreationDialogueEdit,
  CreationDialogueSegment,
  CreationScriptEditState,
  CreationSegmentRewriteRequest,
  CreationSegmentRewriteResponse,
  CreationRewriteDirection,
  CreationRewriteHistoryMessage,
  CreationWholeRewriteProposal,
  CreationWholeRewriteRequest,
  CreationWholeRewriteResponse,
} from './types'

const DRAFT_STORAGE_NAMESPACE = 'light-matrix:v2:script-content-draft:v02'

interface StoredDialogueDraft {
  version: 2
  runId: string
  candidateId: string
  sourceHash: string
  segments: CreationDialogueEdit[]
  visualBrief: string
  updatedAt: string
}

interface SelectedPassage {
  targetKind: 'dialogue'
  segmentId: string
  segmentText: string
  start: number
  end: number
  text: string
}

interface RewriteSuggestion {
  target: SelectedPassage
  instruction: string
  replacement: string
}

interface LocalScriptDraft {
  segments: CreationDialogueEdit[]
  visualBrief: string
}

function draftStorageKey(
  runId: string,
  candidateId: string,
  sourceHash: string,
) {
  return [
    DRAFT_STORAGE_NAMESPACE,
    encodeURIComponent(runId),
    encodeURIComponent(candidateId),
    encodeURIComponent(sourceHash),
  ].join(':')
}

function dialogueEdits(segments: CreationDialogueSegment[]): CreationDialogueEdit[] {
  return segments.map(segment => ({
    segmentId: segment.segmentId,
    exactText: segment.exactText,
  }))
}

function sameDialogue(
  left: CreationDialogueEdit[],
  right: CreationDialogueEdit[],
) {
  return (
    left.length === right.length
    && left.every((segment, index) => (
      segment.segmentId === right[index]?.segmentId
      && segment.exactText === right[index]?.exactText
    ))
  )
}

function spokenCharacterCount(segments: CreationDialogueEdit[]) {
  return segments
    .map(segment => segment.exactText)
    .join('')
    .replace(/[\s，。！？、；：,.!?;:'"“”‘’（）()\[\]《》—…-]/g, '')
    .length
}

function speakerLabel(role: string, index: number) {
  const normalized = role.trim().toLowerCase()
  const labels: Record<string, string> = {
    customer: '顾客画外音',
    customer_voiceover: '顾客画外音',
    offscreen_customer: '顾客画外音',
    voiceover: '画外音',
    narrator: '旁白',
    narration: '旁白',
    staff: '工作人员回答',
    employee: '工作人员回答',
    therapist: '工作人员回答',
    merchant: '商家回答',
    owner: '老板回答',
  }
  return labels[normalized] || role.trim() || `第 ${index + 1} 段`
}

function storyboardTime(start: number | null, end: number | null, index: number) {
  if (start === null || end === null) return `第 ${index + 1} 段`
  const startLabel = Number.isInteger(start) ? String(start) : start.toFixed(1)
  const endLabel = Number.isInteger(end) ? String(end) : end.toFixed(1)
  return `${startLabel}–${endLabel} 秒`
}

function storyboardRole(role: string, index: number) {
  const normalized = role.trim().toLowerCase()
  const labels: Record<string, string> = {
    hook: '开场抓住注意',
    opening: '开场抓住注意',
    trigger: '开场抓住注意',
    proof: '让项目价值被看见',
    value: '让项目价值被看见',
    process: '展开服务过程',
    development: '继续推进动作',
    cta: '人物动作收尾',
    close: '人物动作收尾',
    ending: '人物动作收尾',
  }
  return labels[normalized] || role.trim() || `画面 ${index + 1}`
}

function readStoredDraft(
  key: string,
  original: CreationDialogueEdit[],
  originalVisualBrief: string,
): LocalScriptDraft | null {
  try {
    const value = JSON.parse(
      localStorage.getItem(key) || 'null',
    ) as StoredDialogueDraft | null
    if (
      !value
      || value.version !== 2
      || !Array.isArray(value.segments)
      || value.segments.length !== original.length
    ) return null
    const storedById = new Map(
      value.segments.map(segment => [segment.segmentId, segment.exactText]),
    )
    if (original.some(segment => !storedById.has(segment.segmentId))) return null
    return {
      segments: original.map(segment => ({
        segmentId: segment.segmentId,
        exactText: String(storedById.get(segment.segmentId) || ''),
      })),
      visualBrief: String(value.visualBrief || originalVisualBrief),
    }
  } catch {
    return null
  }
}

function writeStoredDraft(
  key: string,
  runId: string,
  edit: CreationScriptEditState,
  segments: CreationDialogueEdit[],
  visualBrief: string,
) {
  try {
    localStorage.setItem(key, JSON.stringify({
      version: 2,
      runId,
      candidateId: edit.candidateId,
      sourceHash: edit.sourceHash,
      segments,
      visualBrief,
      updatedAt: new Date().toISOString(),
    } satisfies StoredDialogueDraft))
  } catch {
    // The server still owns the original script. Private-mode storage failures
    // should not block the user from confirming the current in-memory draft.
  }
}

function removeStoredDraft(key: string) {
  try {
    localStorage.removeItem(key)
  } catch {
    // Storage can be unavailable in browser privacy modes.
  }
}

export function ScriptDialogueEditor({
  runId,
  title,
  edit,
  backgroundProgress = '',
  submitting,
  error,
  onBack,
  onClearError,
  onRewrite,
  onWholeRewrite,
  onConfirm,
}: {
  runId: string
  title: string
  edit: CreationScriptEditState
  backgroundProgress?: string
  submitting: boolean
  error: string
  onBack: () => void
  onClearError: () => void
  onRewrite: (request: CreationSegmentRewriteRequest) => Promise<CreationSegmentRewriteResponse | null>
  onWholeRewrite: (request: CreationWholeRewriteRequest) => Promise<CreationWholeRewriteResponse | null>
  onConfirm: (segments: CreationDialogueEdit[], visualBrief: string) => Promise<boolean>
}) {
  const headingRef = useRef<HTMLHeadingElement>(null)
  const original = useMemo(
    () => dialogueEdits(edit.originalSegments),
    [edit.originalSegments],
  )
  const initialServerDraft = useMemo(
    () => edit.finalSegments?.length
      ? dialogueEdits(edit.finalSegments)
      : original,
    [edit.finalSegments, original],
  )
  const originalVisualBrief = edit.originalVisualBrief
  const visualBrief = (
    edit.finalVisualBrief
    || originalVisualBrief
    || '以真实门店场景为主，画面随口播自然推进'
  ).trim().slice(0, 600)
  const originalFingerprint = original
    .map(segment => `${segment.segmentId}:${segment.exactText}`)
    .join('|')
  const identity = [
    runId,
    edit.candidateId,
    edit.sourceHash,
    originalFingerprint,
    originalVisualBrief,
  ].join(':')
  const storageKey = draftStorageKey(
    runId,
    edit.candidateId,
    edit.sourceHash || 'missing-source-hash',
  )
  const [segments, setSegments] = useState<CreationDialogueEdit[]>(initialServerDraft)
  const [restoredFromStorage, setRestoredFromStorage] = useState(false)
  const [undoRestore, setUndoRestore] = useState<LocalScriptDraft | null>(null)
  const [selectedPassage, setSelectedPassage] = useState<SelectedPassage | null>(null)
  const [rewriteInstruction, setRewriteInstruction] = useState('')
  const [rewriteSuggestion, setRewriteSuggestion] = useState<RewriteSuggestion | null>(null)
  const [rewriting, setRewriting] = useState(false)
  const [rewriteMode, setRewriteMode] = useState<'overall' | 'precise'>('overall')
  const [wholeInstruction, setWholeInstruction] = useState('')
  const [wholeHistory, setWholeHistory] = useState<CreationRewriteHistoryMessage[]>([])
  const [wholeDirections, setWholeDirections] = useState<CreationRewriteDirection[]>([])
  const [wholeProposal, setWholeProposal] = useState<CreationWholeRewriteProposal | null>(null)
  const [wholeRewriting, setWholeRewriting] = useState(false)
  const [wholeUndo, setWholeUndo] = useState<LocalScriptDraft | null>(null)

  useEffect(() => {
    const stored = readStoredDraft(storageKey, original, originalVisualBrief)
    setSegments(stored?.segments || initialServerDraft)
    setRestoredFromStorage(Boolean(stored && (
      !sameDialogue(stored.segments, original)
    )))
    setUndoRestore(null)
    setSelectedPassage(null)
    setRewriteInstruction('')
    setRewriteSuggestion(null)
    setRewriteMode('overall')
    setWholeInstruction('')
    setWholeHistory([])
    setWholeDirections([])
    setWholeProposal(null)
    setWholeRewriting(false)
    setWholeUndo(null)
    window.requestAnimationFrame(() => headingRef.current?.focus())
  // identity intentionally changes only when the selected source script changes.
  // Polling updates for the other four slots must not overwrite this draft.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [identity])

  const characterCount = spokenCharacterCount(segments)
  const isThirtySecondScript = edit.originalSegments.length >= 4
  const maximumCharacters = isThirtySecondScript ? 120 : 65
  const preferredMinimum = isThirtySecondScript ? 75 : 38
  const preferredMaximum = isThirtySecondScript ? 100 : 60
  const hasEmptySegment = segments.some(segment => !segment.exactText.trim())
  const hasValidSegmentCount = segments.length >= 2 && segments.length <= 6
  const withinHardLimit = characterCount <= maximumCharacters
  const withinPreferredRange = (
    characterCount >= preferredMinimum
    && characterCount <= preferredMaximum
  )
  const changed = (
    !sameDialogue(segments, original)
  )
  const aiBusy = rewriting || wholeRewriting
  const canConfirm = (
    Boolean(edit.candidateId)
    && Boolean(edit.sourceHash)
    && hasValidSegmentCount
    && !hasEmptySegment
    && withinHardLimit
    && visualBrief.trim().length >= 4
    && visualBrief.trim().length <= 600
    && !submitting
    && !aiBusy
  )

  function store(next: CreationDialogueEdit[]) {
    if (sameDialogue(next, original)) removeStoredDraft(storageKey)
    else writeStoredDraft(
      storageKey,
      runId,
      edit,
      next,
      visualBrief,
    )
  }

  function updateSegment(segmentId: string, exactText: string) {
    const next = segments.map(segment => (
      segment.segmentId === segmentId
        ? { ...segment, exactText }
        : segment
    ))
    setSegments(next)
    setUndoRestore(null)
    setWholeUndo(null)
    setWholeProposal(null)
    setRestoredFromStorage(false)
    if (selectedPassage?.segmentId === segmentId) setSelectedPassage(null)
    if (rewriteSuggestion?.target.segmentId === segmentId) setRewriteSuggestion(null)
    store(next)
    if (error) onClearError()
  }

  function captureSelection(
    event: SyntheticEvent<HTMLTextAreaElement>,
    segmentId: string,
  ) {
    const textarea = event.currentTarget
    const start = textarea.selectionStart
    const end = textarea.selectionEnd
    const text = textarea.value.slice(start, end)
    if (start === end || !text.trim()) {
      setSelectedPassage(null)
      setRewriteSuggestion(null)
      return
    }
    setSelectedPassage({
      targetKind: 'dialogue',
      segmentId,
      segmentText: textarea.value,
      start,
      end,
      text,
    })
    setRewriteSuggestion(null)
    if (error) onClearError()
  }

  async function requestRewrite() {
    if (!selectedPassage || rewriteInstruction.trim().length < 2 || rewriting) return
    setRewriting(true)
    setRewriteSuggestion(null)
    const result = await onRewrite({
      candidateId: edit.candidateId,
      sourceHash: edit.sourceHash,
      targetKind: selectedPassage.targetKind,
      segmentId: selectedPassage.segmentId,
      segmentText: selectedPassage.segmentText,
      selectedText: selectedPassage.text,
      instruction: rewriteInstruction.trim(),
    })
    if (result?.replacement) {
      setRewriteSuggestion({
        target: selectedPassage,
        instruction: rewriteInstruction.trim(),
        replacement: result.replacement,
      })
    }
    setRewriting(false)
  }

  function applyRewriteSuggestion() {
    if (!rewriteSuggestion) return
    const target = rewriteSuggestion.target
    const current = segments.find(segment => segment.segmentId === target.segmentId)
    if (!current || current.exactText !== target.segmentText) {
      setRewriteSuggestion(null)
      setSelectedPassage(null)
      return
    }
    updateSegment(
      target.segmentId,
      `${current.exactText.slice(0, target.start)}${rewriteSuggestion.replacement}${current.exactText.slice(target.end)}`,
    )
    setRewriteInstruction('')
    setSelectedPassage(null)
    setRewriteSuggestion(null)
  }

  async function requestWholeRewrite(action: 'discuss' | 'rewrite') {
    const instruction = wholeInstruction.trim()
    if (instruction.length < 2 || wholeRewriting || submitting) return
    setWholeRewriting(true)
    setWholeProposal(null)
    const result = await onWholeRewrite({
      candidateId: edit.candidateId,
      sourceHash: edit.sourceHash,
      action,
      segments,
      visualBrief,
      instruction,
      history: wholeHistory,
    })
    if (result) {
      setWholeHistory(current => [
        ...current,
        { role: 'user', content: instruction } as CreationRewriteHistoryMessage,
        { role: 'assistant', content: result.reply } as CreationRewriteHistoryMessage,
      ].slice(-8))
      setWholeDirections(result.directions || [])
      setWholeProposal(result.proposal)
    }
    setWholeRewriting(false)
  }

  function applyWholeProposal() {
    if (!wholeProposal) return
    const nextSegments = wholeProposal.segments.map(segment => ({
      segmentId: segment.segment_id,
      exactText: segment.exact_text,
    }))
    if (
      nextSegments.length !== segments.length
      || nextSegments.some((segment, index) => (
        segment.segmentId !== segments[index]?.segmentId
      ))
    ) {
      setWholeProposal(null)
      return
    }
    setWholeUndo({ segments, visualBrief })
    setUndoRestore(null)
    setSegments(nextSegments)
    setRestoredFromStorage(false)
    setSelectedPassage(null)
    setRewriteSuggestion(null)
    store(nextSegments)
    setWholeProposal(null)
    if (error) onClearError()
  }

  function undoWholeRewrite() {
    if (!wholeUndo) return
    setSegments(wholeUndo.segments)
    store(wholeUndo.segments)
    setWholeUndo(null)
    setSelectedPassage(null)
    setRewriteSuggestion(null)
    if (error) onClearError()
  }

  function restoreOriginal() {
    if (!changed) return
    setUndoRestore({ segments, visualBrief })
    setWholeUndo(null)
    setWholeProposal(null)
    setSegments(original)
    setRestoredFromStorage(false)
    removeStoredDraft(storageKey)
    if (error) onClearError()
  }

  function undoOriginalRestore() {
    if (!undoRestore) return
    setSegments(undoRestore.segments)
    store(undoRestore.segments)
    setUndoRestore(null)
  }

  async function confirm() {
    if (!canConfirm) return
    const normalized = segments.map(segment => ({
      segmentId: segment.segmentId,
      exactText: segment.exactText.trim(),
    }))
    const confirmed = await onConfirm(normalized, visualBrief.trim())
    if (confirmed) removeStoredDraft(storageKey)
  }

  if (
    edit.originalSegments.length < 2
    || edit.originalSegments.length > 6
    || !edit.sourceHash
  ) {
    return (
      <section className="creation-dialogue-editor" aria-labelledby="dialogue-editor-title">
        <div className="creation-dialogue-editor-error" role="alert">
          <div>
            <small>这条脚本暂时不能微调</small>
            <h3 id="dialogue-editor-title">没有拿到完整的原稿段落</h3>
            <p>请返回脚本列表重新选择。系统不会用空白台词继续生成素材或视频。</p>
          </div>
          <button className="btn btn-outline" type="button" onClick={onBack}>
            返回脚本列表
          </button>
        </div>
      </section>
    )
  }

  return (
    <section className="creation-dialogue-editor" aria-labelledby="dialogue-editor-title">
      <header className="creation-dialogue-editor-heading">
        <div>
          <small>已选择 · {title || '当前脚本'}</small>
          <h3 id="dialogue-editor-title" ref={headingRef} tabIndex={-1}>
            确认台词和粗分镜
          </h3>
          <p>
            大致拍法已经随脚本设计好了。这里主要确认口播；选好真实素材后，
            系统会按最终台词把粗分镜细化成可执行镜头。
          </p>
        </div>
        {backgroundProgress && (
          <span className="creation-dialogue-background-status">
            {backgroundProgress}
          </span>
        )}
      </header>

      {restoredFromStorage && (
        <p className="creation-dialogue-recovered" role="status">
          已恢复你上次未确认的修改。
        </p>
      )}

      <div className="creation-dialogue-workspace">
        <div className="creation-dialogue-segments">
          <div className="creation-content-section-title">
            <div>
              <small>01</small>
              <h4>口播文案</h4>
            </div>
            <span>可直接修改，也可选中文字让 AI 只改这段</span>
          </div>
          {edit.originalSegments.map((originalSegment, index) => {
            const segment = segments.find(
              item => item.segmentId === originalSegment.segmentId,
            ) || {
              segmentId: originalSegment.segmentId,
              exactText: '',
            }
            const fieldId = `dialogue-segment-${index + 1}`
            const hintId = `${fieldId}-hint`
            return (
              <label className="creation-dialogue-segment" htmlFor={fieldId} key={segment.segmentId}>
                <span className="creation-dialogue-segment-label">
                  <b>{index === 0
                    ? '前 3 秒钩子'
                    : speakerLabel(originalSegment.speakerRole, index)}</b>
                  {originalSegment.delivery && <em>{originalSegment.delivery}</em>}
                </span>
                <textarea
                  id={fieldId}
                  aria-describedby={hintId}
                  value={segment.exactText}
                  rows={3}
                  maxLength={120}
                  disabled={submitting || aiBusy}
                  onSelect={event => captureSelection(event, segment.segmentId)}
                  onChange={event => updateSegment(
                    segment.segmentId,
                    event.currentTarget.value,
                  )}
                />
                <small id={hintId}>
                  {index === edit.originalSegments.length - 1
                    ? '最后一段会作为视频结尾邀请。'
                    : '可直接修改；也可选中几个字，让右侧 AI 只改这部分。'}
                </small>
              </label>
            )
          })}
          <section className="creation-rough-storyboard" aria-labelledby="rough-storyboard-title">
            <header className="creation-content-section-title">
              <div>
                <small>02</small>
                <h4 id="rough-storyboard-title">粗分镜</h4>
              </div>
              <span>
                {edit.roughStoryboard.length
                  ? `已预排 ${edit.roughStoryboard.length} 段 · 素材确认后继续细化`
                  : '素材确认后自动细化'}
              </span>
            </header>
            <p className="creation-rough-storyboard-note">
              这是视频的大致画面顺序，不是最终逐镜执行稿。修改台词后这里不会反复调用 AI 重算，
              后续会结合你确认的真实素材和最终台词统一调整。
            </p>
            {edit.roughStoryboard.length ? (
              <ol className="creation-rough-storyboard-list">
                {edit.roughStoryboard.map((beat, index) => (
                  <li key={beat.id || `${beat.start}-${beat.end}-${index}`}>
                    <time>{storyboardTime(beat.start, beat.end, index)}</time>
                    <div className="creation-rough-storyboard-content">
                      <b>{storyboardRole(beat.role, index)}</b>
                      <p>{beat.visual || beat.action}</p>
                      {(beat.action || beat.camera) && (
                        <dl>
                          {beat.action && (
                            <div>
                              <dt>动作</dt>
                              <dd>{beat.action}</dd>
                            </div>
                          )}
                          {beat.camera && (
                            <div>
                              <dt>镜头</dt>
                              <dd>{beat.camera}</dd>
                            </div>
                          )}
                        </dl>
                      )}
                    </div>
                  </li>
                ))}
              </ol>
            ) : (
              <p className="creation-rough-storyboard-empty">
                这条旧脚本没有保存粗分镜。你仍可正常确认口播，系统会在选好素材后自动设计最终镜头。
              </p>
            )}
          </section>
        </div>

        <aside className="creation-script-chat" aria-labelledby="creation-script-chat-title">
          <div className="creation-script-chat-modes" role="tablist" aria-label="AI 修改方式">
            <button
              type="button"
              role="tab"
              aria-selected={rewriteMode === 'overall'}
              disabled={aiBusy || submitting}
              onClick={() => setRewriteMode('overall')}
            >
              整体方向
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={rewriteMode === 'precise'}
              disabled={aiBusy || submitting}
              onClick={() => setRewriteMode('precise')}
            >
              精细修改
              {selectedPassage && <span aria-label="已有选中文字" />}
            </button>
          </div>

          {rewriteMode === 'overall' ? (
            <div className="creation-script-chat-panel" role="tabpanel">
              <header>
                <small>整版 AI 共创</small>
                <h4 id="creation-script-chat-title">只说大概感觉也可以</h4>
                <p>先和 AI 聊方向，或者直接让它修改钩子、正文和结尾。</p>
              </header>

              <div className="creation-script-overall-conversation" aria-live="polite">
                {wholeHistory.length ? wholeHistory.map((message, index) => (
                  <div
                    className="creation-script-overall-message"
                    data-role={message.role}
                    key={`${message.role}-${index}-${message.content.slice(0, 12)}`}
                  >
                    <span>{message.role === 'user' ? '你' : 'AI'}</span>
                    <p>{message.content}</p>
                  </div>
                )) : (
                  <div className="creation-script-overall-empty">
                    <b>不知道具体怎么改，也能开始</b>
                    <p>比如只说“这版太平了”“更像真人分享”“别太像广告”。</p>
                  </div>
                )}
              </div>

              {wholeDirections.length > 0 && (
                <div className="creation-script-overall-directions" aria-label="AI 建议的整体方向">
                  <span>可以沿着这些方向继续</span>
                  <div>
                    {wholeDirections.map(direction => (
                      <button
                        type="button"
                        key={`${direction.label}-${direction.instruction}`}
                        onClick={() => {
                          setWholeInstruction(direction.instruction)
                          setWholeProposal(null)
                          if (error) onClearError()
                        }}
                      >
                        <b>{direction.label}</b>
                        <small>{direction.instruction}</small>
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {wholeProposal && (
                <div className="creation-script-overall-proposal" role="status">
                  <header>
                    <span>整版修改预览</span>
                    <small>{wholeProposal.spoken_character_count} 个口播字</small>
                  </header>
                  <p>{wholeProposal.change_summary}</p>
                  <div className="creation-script-overall-copy">
                    {wholeProposal.segments.map((segment, index) => (
                      <p key={segment.segment_id}>
                        <b>{index === 0
                          ? '钩子'
                          : index === wholeProposal.segments.length - 1
                            ? '结尾'
                            : '正文'}</b>
                        <span>{segment.exact_text}</span>
                      </p>
                    ))}
                  </div>
                  <div className="creation-script-overall-proposal-actions">
                    <button type="button" onClick={() => setWholeProposal(null)}>不用这版</button>
                    <button type="button" onClick={applyWholeProposal}>应用整版修改</button>
                  </div>
                </div>
              )}

              <label className="creation-script-chat-input">
                <span>说说整条想往什么方向改</span>
                <textarea
                  rows={3}
                  maxLength={300}
                  value={wholeInstruction}
                  disabled={submitting || aiBusy}
                  placeholder="例如：这版有点平，开头更抓人，但整体不要太像广告"
                  onChange={event => {
                    setWholeInstruction(event.currentTarget.value)
                    setWholeProposal(null)
                    if (error) onClearError()
                  }}
                />
              </label>
              <div className="creation-script-chat-quick" aria-label="常用整体方向">
                {['开头更抓人', '更像真人分享', '团购价值更清楚', '结尾更自然'].map(item => (
                  <button
                    type="button"
                    key={item}
                    onClick={() => {
                      setWholeInstruction(item)
                      setWholeProposal(null)
                    }}
                  >
                    {item}
                  </button>
                ))}
              </div>
              <div className="creation-script-overall-actions">
                <button
                  className="btn btn-outline"
                  type="button"
                  disabled={wholeInstruction.trim().length < 2 || aiBusy || submitting}
                  onClick={() => void requestWholeRewrite('discuss')}
                >
                  {wholeRewriting ? 'AI 正在处理…' : '先聊聊方向'}
                </button>
                <button
                  className="btn btn-primary"
                  type="button"
                  disabled={wholeInstruction.trim().length < 2 || aiBusy || submitting}
                  onClick={() => void requestWholeRewrite('rewrite')}
                >
                  {wholeRewriting ? 'AI 正在处理…' : '按这个方向改整版'}
                </button>
              </div>
              <small className="creation-script-chat-note">整版结果会先预览，不会直接覆盖当前内容。</small>
            </div>
          ) : (
            <div className="creation-script-chat-panel" role="tabpanel">
              <header>
                <small>局部 AI 修改</small>
                <h4 id="creation-script-chat-title">
                  只改你选中的台词
                </h4>
                <p>在左侧台词里选中一段，再告诉 AI 怎么改。</p>
              </header>

              <div className={`creation-script-chat-target${selectedPassage ? ' has-selection' : ''}`}>
                <span>{selectedPassage
                  ? '已选中台词'
                  : '等待选中文字'}</span>
                <p>{selectedPassage?.text || '可以选中一小段台词，再说“更口语化”或“精简一点”。'}</p>
              </div>

              {rewriteSuggestion && (
                <div className="creation-script-chat-suggestion" role="status">
                  <span>AI 建议</span>
                  <p>{rewriteSuggestion.replacement}</p>
                  <small>按你的要求：{rewriteSuggestion.instruction}</small>
                  <div>
                    <button type="button" onClick={() => setRewriteSuggestion(null)}>不用这版</button>
                    <button type="button" onClick={applyRewriteSuggestion}>应用修改</button>
                  </div>
                </div>
              )}

              <label className="creation-script-chat-input">
                <span>告诉 AI 怎么改</span>
                <textarea
                  rows={3}
                  maxLength={200}
                  value={rewriteInstruction}
                  disabled={submitting || aiBusy}
                  placeholder="例如：更口语化，短一点"
                  onChange={event => {
                    setRewriteInstruction(event.currentTarget.value)
                    setRewriteSuggestion(null)
                    if (error) onClearError()
                  }}
                />
              </label>
              <div className="creation-script-chat-quick" aria-label="快捷修改要求">
                {['更口语化', '精简一点', '不要太焦虑'].map(item => (
                  <button
                    type="button"
                    key={item}
                    onClick={() => {
                      setRewriteInstruction(item)
                      setRewriteSuggestion(null)
                    }}
                  >
                    {item}
                  </button>
                ))}
              </div>
              <button
                className="btn btn-primary creation-script-chat-submit"
                type="button"
                disabled={!selectedPassage || rewriteInstruction.trim().length < 2 || aiBusy || submitting}
                onClick={() => void requestRewrite()}
              >
                {rewriting
                  ? 'AI 正在只改这段…'
                  : '让 AI 只改这段台词'}
              </button>
              <small className="creation-script-chat-note">AI 建议不会直接覆盖，应用后仍可撤销或手动修改。</small>
            </div>
          )}
        </aside>
      </div>

      <div className="creation-dialogue-check">
        <div>
          <span>{isThirtySecondScript ? '约 30 秒口播字数' : '短口播字数'}</span>
          <strong data-state={
            !withinHardLimit
              ? 'invalid'
              : withinPreferredRange
                ? 'preferred'
                : 'valid'
          }>
            {characterCount}
          </strong>
        </div>
        <p>
          推荐 {preferredMinimum}–{preferredMaximum} 个字；
          不超过 {maximumCharacters} 个字即可提交，偏短只会提示，不会拦截。
          标点和空格不计入字数。
        </p>
      </div>

      {(!hasValidSegmentCount || hasEmptySegment || !withinHardLimit) && (
        <p className="creation-dialogue-validation" role="status">
          {!hasValidSegmentCount
            ? '原稿段落数量不正确，请返回重新选择。'
            : hasEmptySegment
              ? '每一段都需要保留台词，不能提交空段。'
              : `台词太长，精简到 ${maximumCharacters} 个字以内再确认。`}
        </p>
      )}

      {error && (
        <div className="creation-dialogue-api-error" role="alert">
          <b>这版内容和画面还不能确认</b>
          <p>{error}</p>
          <small>你的修改仍保留在当前页面，可以继续调整后再试。</small>
        </div>
      )}

      {undoRestore && (
        <div className="creation-dialogue-undo" role="status">
          <span>已恢复 AI 原稿。</span>
          <button type="button" onClick={undoOriginalRestore}>撤销恢复</button>
        </div>
      )}

      {wholeUndo && (
        <div className="creation-dialogue-undo" role="status">
          <span>已应用整版修改。</span>
          <button type="button" onClick={undoWholeRewrite}>撤销这次整版修改</button>
        </div>
      )}

      <footer className="creation-dialogue-editor-actions">
        <button
          className="creation-text-button"
          type="button"
          disabled={submitting || aiBusy}
          onClick={onBack}
        >
          返回换一条
        </button>
        <div>
          <button
            className="btn btn-outline"
            type="button"
            disabled={!changed || submitting || aiBusy}
            onClick={restoreOriginal}
          >
            恢复 AI 原稿
          </button>
          <button
            className="btn btn-primary"
            type="button"
            disabled={!canConfirm}
            onClick={() => void confirm()}
          >
            {submitting ? '正在确认台词…' : '确认台词，继续选素材'}
          </button>
        </div>
      </footer>
    </section>
  )
}
