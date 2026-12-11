import { useEffect, useMemo, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import type { MeResponse } from '../api/types'
import { CreationStageNav } from '../features/creation/CreationStageNav'
import { CreationScripts } from '../features/creation/CreationScripts'
import { ScriptDialogueEditor } from '../features/creation/ScriptDialogueEditor'
import {
  isCreationRunAwaitingAction,
  isCreationRunAwaitingScriptEdit,
  isCreationRunFailedStatus,
} from '../features/creation/normalize'
import type {
  CreationDialogueEdit,
  CreationScriptCandidate,
  CreationScriptSlot,
} from '../features/creation/types'
import { useCreationRun } from '../features/creation/useCreationRun'
import {
  creationStagePathsForRun,
  defaultCreationStagePaths,
  templateCreationStagePaths,
} from '../features/creation/navigation'
import '../features/creation/creation.css'

const restoringSlots: CreationScriptSlot[] = Array.from({ length: 3 }, (_, index) => ({
  candidateId: '',
  index,
  direction: '',
  routeId: '',
  status: 'queued',
  script: null,
  failureCategory: '',
  failureMessage: '',
  retryable: false,
  attemptCount: 0,
}))

function createPathForRun(run: NonNullable<ReturnType<typeof useCreationRun>['run']>) {
  return creationStagePathsForRun(run).start
}

export function ScriptSelectionPage({ me }: { me: MeResponse }) {
  const navigate = useNavigate()
  const location = useLocation()
  const templateRoute = location.pathname.startsWith('/templates/')
  const [showEditor, setShowEditor] = useState(false)
  const creation = useCreationRun({
    storeId: me.store?.id,
    scopeKey: `user-${me.user.id}`,
    enabled: true,
  })
  const run = creation.run
  const templateGalleryRun = run?.sourceType === 'template_gallery'
  const massageQuickRun = (
    run?.sourceType === 'group_buy_workspace'
    && run.groupBuyMode === 'massage_template'
  )
  const singleScriptRun = templateGalleryRun || massageQuickRun
  const stagePaths = run
    ? creationStagePathsForRun(run)
    : templateRoute ? templateCreationStagePaths() : defaultCreationStagePaths
  const displayedSlots = useMemo(() => {
    const slots = run?.scriptSlots || []
    if (templateGalleryRun) {
      return slots.map(slot => (
        slot.script
          ? {
              ...slot,
              script: {
                ...slot.script,
                recommended: false,
                peoplePlan: ['全片无真人，以品牌画外音配合真实门店环境和项目细节。'],
              },
            }
          : slot
      ))
    }
    if (!massageQuickRun) return slots
    const readySlots = slots.filter(slot => (
      slot.status === 'ready' && Boolean(slot.script?.scriptText.trim())
    ))
    const preferred = readySlots.find(slot => slot.script?.recommended)
      || readySlots[0]
      || slots[0]
    return preferred ? [preferred] : []
  }, [massageQuickRun, run, templateGalleryRun])
  const scriptEdit = run?.scriptEdit || null
  const editingScript = Boolean(
    scriptEdit
    && scriptEdit.state === 'draft'
    && !run?.selectionConfirmed,
  )
  const maxVideoCoinCost = creation.readiness?.maxVideoCoinCost
    ?? creation.readiness?.estimatedCoinCost
    ?? 0

  useEffect(() => {
    if (editingScript) setShowEditor(true)
    if (run?.selectionConfirmed) setShowEditor(false)
  }, [
    editingScript,
    run?.selectionConfirmed,
    scriptEdit?.candidateId,
    scriptEdit?.sourceHash,
  ])

  useEffect(() => {
    if (creation.restoring || !run || templateRoute === templateGalleryRun) return
    navigate(
      templateGalleryRun ? '/templates/scripts' : '/create/scripts',
      { replace: true },
    )
  }, [creation.restoring, navigate, run, templateGalleryRun, templateRoute])

  async function chooseScript(script: CreationScriptCandidate) {
    if (
      scriptEdit?.state === 'draft'
      && scriptEdit.candidateId === script.id
    ) {
      creation.clearError()
      setShowEditor(true)
      return
    }
    const next = await creation.selectScript(script.index, script.id, maxVideoCoinCost)
    if (!next) return
    if (next.selectionConfirmed) {
      navigate(creationStagePathsForRun(next).production)
      return
    }
    if (next.scriptEdit?.state === 'draft') setShowEditor(true)
  }

  async function confirmDialogue(
    segments: CreationDialogueEdit[],
    visualBrief: string,
  ) {
    if (!scriptEdit) return false
    const next = await creation.confirmScriptDialogue(
      scriptEdit.candidateId,
      scriptEdit.sourceHash,
      segments,
      visualBrief,
    )
    if (!next?.selectionConfirmed) return false
    navigate(creationStagePathsForRun(next).production)
    return true
  }

  async function confirmTemplateScript() {
    if (!scriptEdit) return
    const segments = scriptEdit.originalSegments.map(segment => ({
      segmentId: segment.segmentId,
      exactText: segment.exactText,
    }))
    await confirmDialogue(segments, scriptEdit.originalVisualBrief)
  }

  async function startAgain() {
    if (!run) {
      navigate(templateRoute ? '/templates' : '/create')
      return
    }
    if (!window.confirm(
      singleScriptRun
        ? '结束这次模板单稿并重新开始？当前单稿仍会保留在历史数据中。'
        : '结束这一批脚本并重新生成？当前脚本仍会保留在历史数据中。',
    )) return
    const cleared = isCreationRunFailedStatus(run.status)
      ? (creation.dismissRun(), true)
      : await creation.cancel()
    if (cleared) navigate(createPathForRun(run))
  }

  if (creation.restoring && !run) {
    return (
      <div className="creation-page">
        <CreationStageNav
          current="scripts"
          scriptVariant={templateRoute ? 'single' : 'batch'}
          paths={stagePaths}
        />
        <header className="creation-page-header creation-page-header-compact">
          <span>正在恢复生成进度</span>
          <h2>脚本会回到原来的位置</h2>
          <p>正在找回上次的脚本和已保存状态，请稍等。</p>
        </header>
        <CreationScripts
          slots={restoringSlots}
          allowSelection={false}
          selecting={false}
          onSelect={() => undefined}
          onRetry={() => undefined}
        />
      </div>
    )
  }

  if (!run) {
    return (
      <div className="creation-page">
        <CreationStageNav
          current="start"
          scriptVariant={templateRoute ? 'single' : 'batch'}
          paths={stagePaths}
        />
        <section className="creation-empty-state">
          <small>还没有本次脚本</small>
          <h2>先从创建页开始</h2>
          <p>选择常规创作或模板后，脚本会继续回到这里确认。</p>
          <Link className="btn btn-primary" to={templateRoute ? '/templates' : '/create'}>
            {templateRoute ? '返回模板广场' : '返回创建视频'}
          </Link>
        </section>
      </div>
    )
  }

  const scriptTotal = singleScriptRun ? 1 : run.scriptSlotCounts.total || 3
  const allScriptsReady = (
    displayedSlots.length === scriptTotal
    && displayedSlots.every(
      slot => slot.status === 'ready' && Boolean(slot.script?.scriptText.trim()),
    )
  )
  const hasSelectableScript = displayedSlots.some(
    slot => slot.status === 'ready' && Boolean(slot.script?.scriptText.trim()),
  )
  const displayedReadyCount = hasSelectableScript ? 1 : 0
  const stillGenerating = (
    !run.selectionConfirmed
    && !allScriptsReady
    && run.scriptSlotCounts.queued + run.scriptSlotCounts.generating > 0
  )
  const hasSlotFailures = singleScriptRun
    ? !hasSelectableScript && displayedSlots.some(slot => slot.status === 'failed')
    : run.scriptSlotCounts.failed > 0
  const hasSkippedSlots = run.scriptSlotCounts.skipped > 0
  const actionRequired = isCreationRunAwaitingAction(run)
  const failed = isCreationRunFailedStatus(run.status)
  const editorVisible = showEditor && editingScript && Boolean(scriptEdit)
  const editingCandidate = scriptEdit
    ? run.scripts.find(script => (
        script.id === scriptEdit.candidateId
        || script.index === scriptEdit.scriptIndex
      ))
    : null
  const templateCandidate = singleScriptRun
    ? displayedSlots.find(slot => slot.status === 'ready' && slot.script)?.script || null
    : null

  return (
    <div className="creation-page">
      <CreationStageNav
        current="scripts"
        scriptsAvailable={hasSelectableScript}
        productionAvailable={run.selectionConfirmed}
        scriptVariant={singleScriptRun ? 'single' : 'batch'}
        paths={stagePaths}
      />

      <header className="creation-page-header creation-page-header-compact">
        <span>{templateGalleryRun ? '模板同款 · 单稿确认' : massageQuickRun ? '按摩推拿自动模板 · 单稿确认' : '常规引流 · 门店定制'}</span>
        <h2>
          {singleScriptRun
            ? run.selectionConfirmed
              ? '模板单稿已经确认'
              : editorVisible
                ? '核对唯一一稿和固定结构'
                : editingScript
                  ? '继续确认模板单稿'
                  : allScriptsReady || hasSelectableScript
                    ? '模板单稿已经准备好'
                    : hasSlotFailures
                      ? '模板单稿暂时没准备好'
                      : '正在准备模板单稿'
            : run.selectionConfirmed
            ? '脚本已经选定'
            : editorVisible
              ? '确认这条视频的台词和粗分镜'
              : editingScript
                ? '继续修改，或者改选其他脚本'
                : allScriptsReady
                  ? `${scriptTotal} 条都好了，从里面选一条`
                  : hasSelectableScript
                    ? '已完成的脚本可以直接选'
                    : hasSlotFailures
                      ? '这批暂时没有可选脚本'
                    : '脚本正在一条条生成'}
        </h2>
        <p>
          {singleScriptRun
            ? run.selectionConfirmed
              ? '这一稿已经按已确认门店事实锁定，接下来只会按固定结构匹配素材并制作。'
              : editorVisible
                ? '这里只核对模板编译出的画外音和镜头顺序，不提供换稿或 AI 改写，避免改变你刚确认的事实。'
                : editingScript
                  ? '当前只有这一稿；继续查看完整画外音和固定粗分镜，确认后进入素材准备。'
                  : hasSelectableScript
                    ? '查看唯一一稿的完整画外音和固定镜头结构，确认前不会开始生成视频。'
                    : '离开页面不会中断；单稿通过事实和结构检查后会出现在这里。'
            : run.selectionConfirmed
            ? '这次制作已经锁定下面标记的脚本，门店资料和内容事实不会在后续偷偷改变。'
            : editorVisible
              ? '粗分镜已经随脚本设计好。这里可以直接改口播，也可以选中一小段让 AI 只改那一部分；素材确认后系统再细化最终镜头。'
              : editingScript
                ? '当前脚本已经选中。可以继续确认口播和粗分镜，也可以直接改选另一条已经完成的脚本。'
                : allScriptsReady
                  ? '每条都是一份完整文稿。展开看口播和画面方向，选中一条后就可以修改并开始生成视频。'
                  : hasSelectableScript && hasSlotFailures
                    ? '已经完成的脚本可以直接选择。失败的脚本只有在你还想要那个方向时才需要重新生成，不处理也不会影响其他脚本。'
                    : `哪条先写好就可以先选，不用等满 ${scriptTotal} 条。遇到事实或格式问题，会直接在对应位置说明原因。`}
        </p>
      </header>

      {stillGenerating && !editorVisible && (
        <section className="creation-waiting" role="status" aria-live="polite">
          <div className="creation-waiting-head">
            <div>
              <small>{singleScriptRun ? '正在准备模板单稿' : 'AI 正在逐条写脚本'}</small>
              <h3>{singleScriptRun ? '正在生成唯一一稿' : `已经完成 ${run.scriptSlotCounts.ready} / ${scriptTotal} 条`}</h3>
            </div>
            <strong>{singleScriptRun ? displayedReadyCount : run.scriptSlotCounts.ready}/{scriptTotal}</strong>
          </div>
          <div className="creation-progress-line" aria-hidden="true">
            <span style={{ width: `${((singleScriptRun ? displayedReadyCount : run.scriptSlotCounts.ready) / scriptTotal) * 100}%` }} />
          </div>
          <p>
            {singleScriptRun
              ? '通过事实和模板结构检查后，就可以查看并确认；离开页面不会中断。'
              : hasSelectableScript
              ? '已完成的脚本现在就能选择，其余位置会继续生成。'
              : '第一条通过检查后就可以选择；离开页面也不会中断生成。'}
          </p>
        </section>
      )}

      {!editorVisible && (
        creation.error
        || (failed && !hasSlotFailures)
        || (actionRequired && !hasSlotFailures)
      ) && (
        <section className="creation-alert" role="alert">
          <div>
            <b>{failed ? (singleScriptRun ? '模板单稿没有完整生成' : '这批脚本没有完整生成') : '需要处理后继续'}</b>
            <span>
              {creation.error
                || run.error
                || run.requiredAction?.message
                || '处理完成后可以从当前进度继续。'}
            </span>
          </div>
          <div>
            {run.retryable && (
              <button
                type="button"
                className="btn btn-outline"
                disabled={creation.retrying}
                onClick={() => void creation.retry()}
              >
                {creation.retrying ? '正在重试…' : '重新尝试'}
              </button>
            )}
            <button type="button" className="btn btn-ghost" onClick={() => void startAgain()}>
              {singleScriptRun ? '返回模板设置' : '重新生成一批'}
            </button>
          </div>
        </section>
      )}

      {!editorVisible && (
        <section id="creation-scripts" aria-labelledby="creation-scripts-title">
          <div className="creation-section-heading">
            <div>
              <small>
                {singleScriptRun
                  ? editingScript ? '已打开唯一一稿' : hasSelectableScript ? '唯一一稿已完成' : '唯一一稿准备中'
                  : editingScript
                  ? `已选择 1 条${hasSkippedSlots ? ` · ${run.scriptSlotCounts.skipped} 条已停止` : ''}`
                  : allScriptsReady
                    ? `${scriptTotal} 条完整脚本`
                    : `已完成 ${run.scriptSlotCounts.ready} / ${scriptTotal}${hasSlotFailures ? ` · ${run.scriptSlotCounts.failed} 条可选重写` : ''}`}
              </small>
              <h3 id="creation-scripts-title">
                {singleScriptRun
                  ? isCreationRunAwaitingScriptEdit(run) ? '继续确认唯一一稿' : hasSelectableScript ? '查看并确认唯一一稿' : '等待模板单稿'
                  : isCreationRunAwaitingScriptEdit(run)
                  ? '继续修改或改选脚本'
                  : allScriptsReady
                    ? '选择你最想发布的一条'
                    : hasSelectableScript
                      ? '已完成的脚本可以先选'
                      : hasSlotFailures
                        ? '失败的脚本可以单独重写'
                        : `${scriptTotal} 个脚本位置`}
              </h3>
            </div>
            {!singleScriptRun && !run.selectionConfirmed && (
              <button
                type="button"
                className="btn btn-ghost"
                disabled={creation.cancelling}
                onClick={() => void startAgain()}
              >
                换一批
              </button>
            )}
          </div>
          <CreationScripts
            slots={displayedSlots}
            allowSelection={!singleScriptRun && hasSelectableScript && !run.selectionConfirmed}
            selectionCandidateId={editingScript ? scriptEdit?.candidateId : ''}
            selecting={creation.selectingScript}
            retryingScriptId={creation.retryingScriptId}
            onSelect={script => void chooseScript(script)}
            onRetry={slot => void creation.retryScriptSlot(slot.candidateId)}
          />
          {singleScriptRun && templateCandidate && !run.selectionConfirmed && (
            <div className="creation-template-single-action">
              <button
                type="button"
                className="btn btn-primary"
                disabled={creation.selectingScript}
                onClick={() => void chooseScript(templateCandidate)}
              >
                {creation.selectingScript
                  ? '正在打开模板单稿…'
                  : editingScript ? '继续确认唯一一稿' : '查看并确认唯一一稿'}
              </button>
            </div>
          )}
          {!run.selectionConfirmed && (
            <p className="creation-script-selection-lock" role="status">
              {hasSelectableScript
                ? singleScriptRun
                  ? editingScript
                    ? '当前模板单稿已打开；核对后确认即可，不会提供换稿或 AI 改写。'
                    : '模板单稿准备好后即可查看并确认；确认前不会开始生成视频。'
                  : editingScript
                  ? '当前选中的脚本可以继续修改；其他已完成脚本也可以直接改选。'
                  : '已完成的脚本可以直接选择；选择后其余未完成位置会停止生成。'
                : singleScriptRun
                  ? '唯一一稿通过事实和结构检查后即可确认。'
                  : `第一条通过检查后即可选择，不用等 ${scriptTotal} 条全部完成。`}
            </p>
          )}
        </section>
      )}

      {editorVisible && scriptEdit && (
        singleScriptRun ? (
          <section className="creation-dialogue-editor creation-template-readonly" aria-labelledby="template-script-confirm-title">
            <header className="creation-dialogue-editor-heading">
              <div>
                <small>唯一一稿 · {editingCandidate?.title || '15秒门店氛围与项目卖点'}</small>
                <h3 id="template-script-confirm-title">核对完整画外音和固定结构</h3>
                <p>这份单稿由你刚确认的事实编译而成。为保持模板结构和事实边界，这里只查看与确认，不提供手动或 AI 改写。</p>
              </div>
            </header>
            <div className="creation-template-readonly-body">
              <section>
                <small>完整画外音</small>
                <div className="creation-template-readonly-dialogue">
                  {scriptEdit.originalSegments.map((segment, index) => (
                    <p key={segment.segmentId}>
                      <b>{segment.speakerRole || `第 ${index + 1} 段`}</b>
                      <span>{segment.exactText}</span>
                    </p>
                  ))}
                </div>
              </section>
              <section>
                <small>固定镜头结构</small>
                {scriptEdit.roughStoryboard.length ? (
                  <ol className="creation-rough-storyboard-list">
                    {scriptEdit.roughStoryboard.map((beat, index) => (
                      <li key={beat.id || `${beat.start}-${beat.end}-${index}`}>
                        <time>
                          {beat.start !== null && beat.end !== null
                            ? `${beat.start}–${beat.end} 秒`
                            : `画面 ${index + 1}`}
                        </time>
                        <div className="creation-rough-storyboard-content">
                          <b>{beat.role || `画面 ${index + 1}`}</b>
                          <p>{beat.visual || beat.action}</p>
                          {beat.camera && <small>镜头：{beat.camera}</small>}
                        </div>
                      </li>
                    ))}
                  </ol>
                ) : (
                  <p className="creation-rough-storyboard-empty">{scriptEdit.originalVisualBrief}</p>
                )}
              </section>
            </div>
            {creation.error && (
              <div className="creation-dialogue-api-error" role="alert">
                <b>这份模板单稿暂时不能确认</b>
                <p>{creation.error}</p>
              </div>
            )}
            <footer className="creation-dialogue-editor-actions">
              <button
                className="creation-text-button"
                type="button"
                disabled={creation.confirmingScript}
                onClick={() => {
                  creation.clearError()
                  setShowEditor(false)
                }}
              >
                返回查看单稿
              </button>
              <button
                className="btn btn-primary"
                type="button"
                disabled={
                  creation.confirmingScript
                  || !scriptEdit.candidateId
                  || !scriptEdit.sourceHash
                  || scriptEdit.originalSegments.some(segment => !segment.exactText.trim())
                }
                onClick={() => void confirmTemplateScript()}
              >
                {creation.confirmingScript
                  ? '正在确认…'
                  : massageQuickRun
                    ? '确认唯一一稿，开始生成视频'
                    : '确认唯一一稿，继续准备素材'}
              </button>
            </footer>
          </section>
        ) : (
          <ScriptDialogueEditor
            runId={run.id}
            title={editingCandidate?.title || ''}
            edit={scriptEdit}
            backgroundProgress={stillGenerating
              ? `其余脚本仍在后台生成 · 已完成 ${run.scriptSlotCounts.ready}/${scriptTotal}`
              : ''}
            submitting={creation.confirmingScript}
            error={creation.error}
            onBack={() => {
              creation.clearError()
              setShowEditor(false)
            }}
            onClearError={creation.clearError}
            onRewrite={creation.rewriteScriptSegment}
            onWholeRewrite={creation.rewriteWholeScript}
            onConfirm={confirmDialogue}
          />
        )
      )}

      {run.selectionConfirmed && (
        <div className="creation-sticky-next">
          <div>
            <b>{singleScriptRun ? '模板单稿已锁定' : '脚本已锁定'}</b>
            <span>
              {singleScriptRun
                ? massageQuickRun
                  ? '已带入参考声音、店长人物和护理室图片，后续会自动进入原有生成流程。'
                  : '后续保持固定镜头结构，只在缺少门店外观、室内或项目细节图时请你补充。'
                : 'AI 会结合粗分镜和真实素材细化最终镜头，只在缺少必要素材时请你补充。'}
            </span>
          </div>
          <button className="btn btn-primary" type="button" onClick={() => navigate(stagePaths.production)}>
            查看生成进度
          </button>
        </div>
      )}
    </div>
  )
}
