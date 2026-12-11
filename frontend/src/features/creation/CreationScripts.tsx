import { useState } from 'react'
import type { CreationScriptCandidate, CreationScriptSlot } from './types'

function directionName(script: CreationScriptCandidate) {
  return script.direction || `创意方案 ${script.index + 1}`
}

function scriptNumber(index: number) {
  return String(index + 1).padStart(2, '0')
}

function failureReason(message: string) {
  return message
    .trim()
    .replace(/[，,；;]?请(?:只)?重写这一条[。！!]?$/u, '')
    .replace(/[，,；;]?请稍后重写这一条[。！!]?$/u, '')
}

function visualDirection(script: CreationScriptCandidate) {
  if (script.visualBrief.trim()) return script.visualBrief.trim()
  if (script.visualBeats.length) {
    return script.visualBeats.map(beat => beat.visual).filter(Boolean).join('；')
  }
  const materials = script.materialSuggestions.filter(Boolean)
  if (materials.length) return materials.join('｜')
  const visuals = script.shots.map(shot => shot.visual).filter(Boolean)
  return visuals.join('｜') || '根据口播内容自动匹配门店、人物与服务画面'
}

function assetKindLabel(kind: string) {
  return ({
    person: '人物/店员照片',
    scene: '门店场景照片',
    product: '项目用品照片',
  } as Record<string, string>)[kind] || kind
}

function peopleDirection(script: CreationScriptCandidate) {
  if (script.peoplePlan.length) return script.peoplePlan.join('；')
  if (script.assetNeeds.some(need => need.kinds.includes('person'))) {
    return '需要一位店员、老板或顾客参考人物；选中脚本后再选择已授权照片。'
  }
  return '默认使用画外音，不要求固定店员照片；画面需要顾客或服务人员时由 AI 生成自然环境人物。'
}

function sceneDirection(script: CreationScriptCandidate) {
  if (script.scenePlan.length) return script.scenePlan.join('；')
  const visualScenes = script.visualBeats.map(beat => beat.visual).filter(Boolean)
  if (visualScenes.length) return visualScenes.join('；')
  return '建议准备门头、接待区、服务房和核心项目操作细节；下一步只补真正需要还原的门店照片。'
}

export function CreationScripts({
  slots,
  allowSelection,
  selectionCandidateId = '',
  selecting,
  retryingScriptId = '',
  onSelect,
  onRetry,
}: {
  slots: CreationScriptSlot[]
  allowSelection: boolean
  selectionCandidateId?: string
  selecting: boolean
  retryingScriptId?: string
  onSelect: (script: CreationScriptCandidate) => void
  onRetry: (slot: CreationScriptSlot) => void
}) {
  const [openId, setOpenId] = useState('')
  if (!slots.length) return null

  return (
    <div className="creation-scripts" aria-label={`${slots.length} 条门店引流脚本`}>
      <div className="creation-script-list" aria-live="polite">
        {slots.map((slot) => {
          const script = slot.script
          const loading = slot.status === 'queued' || slot.status === 'generating'
          const retrying = retryingScriptId === slot.candidateId
          const slotLabel = `脚本 ${scriptNumber(slot.index)}`
          if (loading) {
            return (
              <article
                className={`creation-script-row creation-script-slot is-${slot.status}`}
                key={slot.candidateId || `slot-${slot.index}`}
                aria-busy="true"
                aria-label={`${slotLabel}，${slot.status === 'generating' ? '正在生成' : '排队等待'}`}
              >
                <div className="creation-script-slot-head">
                  <span className="creation-script-index" aria-hidden="true">
                    {scriptNumber(slot.index)}
                  </span>
                  <div>
                    <span className="creation-script-state">
                      <i aria-hidden="true" />
                      {slot.status === 'generating' ? '正在写这一条' : '等待开始'}
                    </span>
                    <h4>{slot.direction || `正在准备第 ${slot.index + 1} 个创意方向`}</h4>
                  </div>
                </div>
                <div className="creation-script-skeleton" aria-hidden="true">
                  <span />
                  <span />
                  <span />
                </div>
                <p className="creation-script-loading-copy">
                  {slot.status === 'generating'
                    ? '写完并通过事实检查后，会直接出现在这个位置。'
                    : '前面的脚本不需要等它，谁先完成就先展示谁。'}
                </p>
              </article>
            )
          }

          if (slot.status === 'skipped') {
            return (
              <article
                className="creation-script-row creation-script-slot is-skipped"
                key={slot.candidateId || `slot-${slot.index}`}
                aria-label={`${slotLabel}，已停止生成`}
              >
                <div className="creation-script-slot-head">
                  <span className="creation-script-index" aria-hidden="true">
                    {scriptNumber(slot.index)}
                  </span>
                  <div>
                    <span className="creation-script-state">已停止</span>
                    <h4>{slot.direction || `创意方向 ${slot.index + 1}`}</h4>
                    <p>你已经选中一条脚本，这个位置不再继续等待生成。</p>
                  </div>
                </div>
              </article>
            )
          }

          if (slot.status === 'failed' || !script) {
            return (
              <article
                className="creation-script-row creation-script-slot is-failed"
                key={slot.candidateId || `slot-${slot.index}`}
              >
                <div className="creation-script-slot-error" role="alert">
                  <div className="creation-script-slot-error-copy">
                    <span className="creation-script-index" aria-hidden="true">
                      {scriptNumber(slot.index)}
                    </span>
                    <div>
                      <b>这一条没有生成成功</b>
                      <p>
                        {failureReason(slot.failureMessage) || '这一条没有通过内容检查。'}
                      </p>
                      <small>不处理也没关系，不会影响选择其他已经完成的脚本。</small>
                    </div>
                  </div>
                  <button
                    type="button"
                    className="btn btn-outline creation-script-retry"
                    disabled={retrying || !slot.retryable || !slot.candidateId}
                    onClick={() => onRetry(slot)}
                  >
                    {retrying ? '正在重新生成…' : '重新生成这条'}
                  </button>
                </div>
              </article>
            )
          }

          const open = openId === script.id
          const unavailable = !script.scriptText.trim()
          const detailsId = `creation-script-details-${script.id.replace(/[^A-Za-z0-9_-]/g, '-')}`
          return (
            <article
              className={`creation-script-row creation-script-slot is-ready${script.selected ? ' is-selected' : ''}${unavailable ? ' is-unavailable' : ''}`}
              key={slot.candidateId || script.id}
            >
              <div className="creation-script-summary">
                <span className="creation-script-index" aria-hidden="true">{scriptNumber(script.index)}</span>
                <div className="creation-script-main">
                  <div className="creation-script-labels">
                    <span>{directionName(script)}</span>
                    <span className="creation-script-ready-label">已完成</span>
                    {script.duration && <span>{script.duration} 秒</span>}
                    {script.targetAudience && <span>{script.targetAudience}</span>}
                    {script.selected && <span className="is-selected-label">已选择</span>}
                    {script.recommended && !script.selected && (
                      <span className="is-selected-label">AI 推荐</span>
                    )}
                  </div>
                  <h4>{script.title}</h4>
                  {script.hook && <p className="creation-script-hook">{script.hook}</p>}
                  {script.coreSellingPoint && (
                    <p className="creation-script-selling-point">
                      <b>这条主打：</b>{script.coreSellingPoint}
                    </p>
                  )}
                </div>
                <div className="creation-script-buttons">
                  <button
                    type="button"
                    className="creation-expand-button"
                    aria-expanded={open}
                    aria-controls={detailsId}
                    onClick={() => setOpenId(open ? '' : script.id)}
                  >
                    {open ? '收起完整脚本' : '查看完整脚本'}
                  </button>
                  {allowSelection && (
                    <button
                      type="button"
                      className="btn btn-primary creation-script-generate"
                      disabled={selecting || unavailable}
                      onClick={() => onSelect(script)}
                    >
                      {selecting
                        ? '正在打开…'
                        : script.selected
                          ? '继续修改脚本'
                          : selectionCandidateId
                            ? '改选这条'
                            : '用这条生成视频'}
                    </button>
                  )}
                </div>
              </div>

              {unavailable && (
                <p className="creation-script-unavailable">这一条内容不完整；可以选择其他脚本，如需这个方向再单独重新生成。</p>
              )}

              {open && !unavailable && (
                <div className="creation-script-details creation-script-document" id={detailsId}>
                  <div className="creation-script-document-head">
                    <strong>脚本{script.index + 1}：{script.title}</strong>
                    <span>预计时长：约 {script.duration || 30} 秒</span>
                    <span>风格：{directionName(script)}</span>
                    <span>成片：全程无字幕、无屏幕文字</span>
                  </div>
                  <section>
                    <h5>AI 画面整体方向</h5>
                    <p>{visualDirection(script)}</p>
                  </section>
                  <section className="creation-script-visual-needs">
                    <h5>人物与场景安排</h5>
                    <p><b>人物：</b>{peopleDirection(script)}</p>
                    <p><b>场景：</b>{sceneDirection(script)}</p>
                  </section>
                  {script.visualBeats.length > 0 && (
                    <section>
                      <h5>画面怎么推进</h5>
                      <ol className="creation-script-visual-beats">
                        {script.visualBeats.map((beat, index) => (
                          <li key={beat.id}>
                            <span>
                              {beat.start !== null && beat.end !== null
                                ? `${beat.start}–${beat.end} 秒`
                                : `画面 ${index + 1}`}
                            </span>
                            <div>
                              <b>{beat.visual || beat.role || `画面 ${index + 1}`}</b>
                              {beat.action && <p>动作：{beat.action}</p>}
                              {beat.camera && <p>镜头：{beat.camera}</p>}
                            </div>
                          </li>
                        ))}
                      </ol>
                    </section>
                  )}
                  {script.assetNeeds.length > 0 && (
                    <section>
                      <h5>生成视频可能需要的图片</h5>
                      <div className="creation-script-asset-needs">
                        {script.assetNeeds.map(need => (
                          <div key={need.id}>
                            <b>{need.label}</b>
                            <span>
                              {need.kinds.map(assetKindLabel).join('、') || '参考图片'}
                              {need.count > 1 ? ` · ${need.count} 张` : ''}
                            </span>
                            {need.purpose && <p>{need.purpose}</p>}
                          </div>
                        ))}
                      </div>
                      <p className="creation-script-asset-note">
                        现在不需要先填满；选中脚本后，系统只会请你补充真正影响门店还原或人物一致性的图片。
                      </p>
                    </section>
                  )}
                  <section className="creation-script-document-dialogue">
                    <h5>口播台词</h5>
                    <p>{script.scriptText || '这条脚本暂未返回完整台词。'}</p>
                  </section>
                  {script.riskNotes.length > 0 && (
                    <p className="creation-script-document-note">
                      发布前提醒：{script.riskNotes.join('；')}
                    </p>
                  )}
                </div>
              )}
            </article>
          )
        })}
      </div>
    </div>
  )
}
