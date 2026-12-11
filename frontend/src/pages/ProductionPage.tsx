import { useEffect, useRef, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { loadMe } from '../api/client'
import type { MeResponse } from '../api/types'
import { CreationProgress } from '../features/creation/CreationProgress'
import { CreationStageNav } from '../features/creation/CreationStageNav'
import { MaterialSelection } from '../features/creation/MaterialSelection'
import { RoleReferenceSelection } from '../features/creation/RoleReferenceSelection'
import {
  creationActionPath,
  creationStagePathsForRun,
  defaultCreationStagePaths,
  templateCreationStagePaths,
} from '../features/creation/navigation'
import {
  isCreationRunAwaitingAction,
  isCreationRunAwaitingScript,
  isCreationRunAwaitingScriptEdit,
  isCreationRunFailedStatus,
  isCreationRunSuccessStatus,
} from '../features/creation/normalize'
import type {
  CreationAssetBinding,
  CreationRoleReferenceDraft,
} from '../features/creation/types'
import { useCreationRun } from '../features/creation/useCreationRun'
import { invalidateJobsCache } from '../features/jobs/api'
import '../features/creation/creation.css'

export function ProductionPage({
  me,
  onMeChange,
}: {
  me: MeResponse
  onMeChange: (me: MeResponse) => void
}) {
  const navigate = useNavigate()
  const location = useLocation()
  const templateRoute = location.pathname.startsWith('/templates/')
  const completedJobRef = useRef('')
  const initializedRoleReferencesRef = useRef('')
  const [roleReferences, setRoleReferences] = useState<CreationRoleReferenceDraft[]>([])
  const creation = useCreationRun({
    storeId: me.store?.id,
    scopeKey: `user-${me.user.id}`,
    enabled: true,
  })
  const run = creation.run
  const stagePaths = run
    ? creationStagePathsForRun(run)
    : templateRoute ? templateCreationStagePaths() : defaultCreationStagePaths
  const hasConfirmedScript = Boolean(
    run?.selectionConfirmed || run?.scriptEdit?.state === 'confirmed',
  )
  const success = run ? isCreationRunSuccessStatus(run.status) : false
  const failed = run ? isCreationRunFailedStatus(run.status) : false
  const awaitingAction = isCreationRunAwaitingAction(run)
  const action = run?.requiredAction || creation.errorAction
  const actionPath = creationActionPath(action, stagePaths.production)
  const assetPlan = run?.assetPlanSnapshot || null
  const requiredAssetCount = assetPlan?.requirements
    .filter(requirement => requirement.required)
    .reduce((total, requirement) => total + requirement.count, 0) ?? 0
  const awaitingMaterials = Boolean(
    assetPlan
    && (
      run?.status.toLowerCase() === 'awaiting_materials'
      || (awaitingAction && (run?.assetBindingsSnapshot.length || 0) < requiredAssetCount)
      || /asset|material|素材|场景/.test(
        `${action?.code || ''} ${action?.stage || ''} ${action?.message || ''}`.toLowerCase(),
      )
    ),
  )
  const estimatedCost = creation.readiness?.maxVideoCoinCost
    ?? creation.readiness?.estimatedCoinCost
    ?? run?.estimatedCoinCost
    ?? 0
  const confirmationStage = action?.stage
  const confirmationCost = action?.coinCost
    ?? (confirmationStage === 'script' ? run?.scriptCoinCost : run?.estimatedCoinCost)
    ?? 0

  const roleReferenceKey = run
    ? `${run.id}:${run.roleReferencesSnapshot.map(item => `${item.roleId}:${item.voiceReference?.id || 0}`).join('|')}`
    : ''

  useEffect(() => {
    if (!run || initializedRoleReferencesRef.current === roleReferenceKey) return
    initializedRoleReferencesRef.current = roleReferenceKey
    setRoleReferences(run.roleReferenceSpecs.map((spec) => {
      const saved = run.roleReferencesSnapshot.find(item => item.roleId === spec.roleId)
      return {
        roleId: spec.roleId,
        roleLabel: spec.roleLabel,
        voiceReference: saved?.voiceReference || null,
      }
    }))
  }, [roleReferenceKey, run])

  useEffect(() => {
    if (!success || !run?.jobId || completedJobRef.current === run.jobId) return
    completedJobRef.current = run.jobId
    invalidateJobsCache()
    void loadMe().then(onMeChange).catch(() => undefined)
  }, [onMeChange, run?.jobId, success])

  useEffect(() => {
    if (creation.restoring || !run) return
    const templateRun = run.sourceType === 'template_gallery'
    if (templateRoute === templateRun) return
    navigate(
      templateRun ? '/templates/production' : '/create/production',
      { replace: true },
    )
  }, [creation.restoring, navigate, run, templateRoute])

  if (creation.restoring && !run) {
    return (
      <div className="creation-page">
        <CreationStageNav
          current="production"
          scriptVariant={templateRoute ? 'single' : 'batch'}
          paths={stagePaths}
        />
        <div className="creation-loading" role="status">
          <span />
          <div><b>正在恢复制作进度…</b><small>15 秒成片任务不会因为离开页面而中断。</small></div>
        </div>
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
          <small>还没有制作中的视频</small>
          <h2>先生成并选择一条脚本</h2>
          <p>选中脚本后，按脚本要求选择人物与场景素材，再生成一条 15 秒视频。</p>
          <Link className="btn btn-primary" to={templateRoute ? '/templates' : '/create'}>
            {templateRoute ? '返回模板广场' : '返回创建视频'}
          </Link>
        </section>
      </div>
    )
  }

  if (isCreationRunAwaitingScriptEdit(run)) {
    return (
      <div className="creation-page">
        <CreationStageNav
          current="scripts"
          scriptsAvailable={Boolean(run.scripts.length)}
          scriptVariant={run.sourceType === 'template_gallery' ? 'single' : 'batch'}
          paths={stagePaths}
        />
        <section className="creation-empty-state">
          <small>台词还没有确认</small>
          <h2>先确认这条视频要说的话</h2>
          <p>当前只选中了脚本，还没有锁定最终台词。确认后才会出现这条脚本需要的人物与场景素材。</p>
          <Link className="btn btn-primary" to={stagePaths.scripts}>继续微调台词</Link>
        </section>
      </div>
    )
  }

  if (
    !hasConfirmedScript
    || (
      isCreationRunAwaitingScript(run)
      && run.scriptEdit?.state !== 'confirmed'
    )
  ) {
    return (
      <div className="creation-page">
        <CreationStageNav
          current="scripts"
          scriptsAvailable={Boolean(run.scripts.length)}
          scriptVariant={run.sourceType === 'template_gallery' ? 'single' : 'batch'}
          paths={stagePaths}
        />
        <section className="creation-empty-state">
          <small>还差一步</small>
          <h2>先从 3 条脚本里选一条</h2>
          <p>系统需要先锁定最终台词和素材需求，选好真实素材后再编排最终分镜。</p>
          <Link className="btn btn-primary" to={stagePaths.scripts}>去选择脚本</Link>
        </section>
      </div>
    )
  }

  async function startAgain() {
    if (!run) return
    if (!window.confirm('结束当前制作记录并返回创建页？已经完成的阶段不会被删除。')) return
    if (success || failed) creation.dismissRun()
    else {
      const cancelled = await creation.cancel()
      if (!cancelled) return
    }
    navigate(stagePaths.start)
  }

  async function confirmMaterials(bindings: CreationAssetBinding[]) {
    if (!run) return false
    const personRequirements = new Map(
      (assetPlan?.requirements || [])
        .filter(requirement => requirement.allowedAssetKinds.includes('person'))
        .map(requirement => [requirement.requirementId, requirement]),
    )
    const personAssetIdsByRole = run.roleReferenceSpecs.map(() => null as number | null)
    bindings.forEach((binding) => {
      const requirement = personRequirements.get(binding.requirementId)
      if (!requirement) return
      let roleIndex = binding.requirementId === 'reference_character_2' ? 1 : -1
      if (roleIndex < 0) {
        roleIndex = run.roleReferenceSpecs.findIndex(spec => (
          requirement.label.includes(spec.roleLabel)
        ))
      }
      if (roleIndex < 0) {
        roleIndex = personAssetIdsByRole.findIndex(value => value === null)
      }
      if (roleIndex >= 0 && roleIndex < personAssetIdsByRole.length) {
        personAssetIdsByRole[roleIndex] = binding.assetId
      }
    })
    const next = await creation.resume(
      Math.max(estimatedCost, confirmationCost),
      0,
      {
        asset_bindings: bindings.map(binding => ({
          requirement_id: binding.requirementId,
          asset_id: binding.assetId,
        })),
        role_references: {
          version: 1,
          roles: run.roleReferenceSpecs.map((spec, index) => {
            const role = roleReferences.find(item => item.roleId === spec.roleId)
            const voice = role?.voiceReference
            return {
              role_id: spec.roleId,
              role_label: spec.roleLabel,
              person_asset_id: personAssetIdsByRole[index],
              voice_reference: voice ? {
                ...(voice.id ? { id: voice.id } : {}),
                name: voice.name,
                mime_type: voice.mimeType,
                size_bytes: voice.sizeBytes,
                ...(voice.dataUrl ? { data_url: voice.dataUrl } : {}),
                ...(voice.dataUrl ? {
                  consent_confirmed: voice.consentConfirmed === true,
                } : {}),
              } : null,
            }
          }),
        },
      },
    )
    return Boolean(next)
  }

  async function returnToScriptEditing() {
    const next = await creation.reopenScript()
    if (!next) return
    navigate(stagePaths.scripts)
  }

  return (
    <div className="creation-page">
      <CreationStageNav
        current="production"
        scriptsAvailable
        productionAvailable
        scriptVariant={run.sourceType === 'template_gallery' ? 'single' : 'batch'}
        paths={stagePaths}
      />

      <header className="creation-page-header creation-page-header-compact">
        <span>自动成片</span>
        <h2>
          {success
            ? '视频已经做好了'
            : failed
              ? '制作停在了当前阶段'
              : awaitingMaterials
                ? '先选好这条脚本需要的素材'
                : '接下来交给系统完成'}
        </h2>
        <p>
          {success
            ? '15 秒视频已经生成，可以打开作品查看或下载。'
            : awaitingMaterials
              ? '人物、环境和细节图都按照当前脚本动态出现；这里不会固定要求三张图。'
              : '系统会先按已确认脚本和素材编排最终分镜，再生成一条完整的 15 秒视频；只有确实缺少素材或需要确认费用时才会请你处理。'}
        </p>
      </header>

      <CreationProgress run={run} />

      {awaitingMaterials && assetPlan && (
        <>
          <RoleReferenceSelection
            specs={run.roleReferenceSpecs}
            value={roleReferences}
            disabled={creation.retrying}
            onChange={setRoleReferences}
          />
          <MaterialSelection
            plan={assetPlan}
            initialBindings={run.assetBindingsSnapshot}
            submitting={creation.retrying}
            onConfirm={confirmMaterials}
            returnTo={stagePaths.production}
          />
        </>
      )}

      {(creation.error || failed) && (
        <section className="creation-alert" role="alert">
          <div>
            <b>{failed ? '这次制作没有完成' : '进度更新暂时失败'}</b>
            <span>{creation.error || run.error || '可以重新尝试，系统会从可恢复的阶段继续。'}</span>
          </div>
          <div>
            {failed && !run.jobId && run.scriptEdit?.candidateId && (
              <button
                className="btn btn-ghost"
                type="button"
                disabled={creation.retrying}
                onClick={() => void returnToScriptEditing()}
              >
                返回修改脚本
              </button>
            )}
            {(run.retryable || creation.error) && (
              <button
                className="btn btn-outline"
                type="button"
                disabled={creation.retrying}
                onClick={() => void creation.retry()}
              >
                {creation.retrying ? '正在重试…' : '从这里重试'}
              </button>
            )}
          </div>
        </section>
      )}

      {awaitingAction && !awaitingMaterials && (
        <section className="creation-action-panel" aria-labelledby="creation-action-title">
          <div>
            <small>需要你处理一项准备</small>
            <h3 id="creation-action-title">{action?.label || run.stageLabel || '继续完成视频'}</h3>
            <p>{action?.message || '处理完成后，任务会从当前阶段继续，不用重新生成脚本。'}</p>
          </div>
          <div className="creation-action-buttons">
            {actionPath && (
              <button className="btn btn-outline" type="button" onClick={() => navigate(actionPath)}>
                {action?.label || '去处理'}
              </button>
            )}
            <button
              className="btn btn-primary"
              type="button"
              disabled={creation.retrying}
              onClick={() => void creation.resume(
                confirmationStage === 'script'
                  ? 0
                  : Math.max(estimatedCost, confirmationCost),
                confirmationStage === 'script' ? confirmationCost : 0,
              )}
            >
              {creation.retrying
                ? '正在继续…'
                : confirmationCost > 0
                  ? `确认 ${confirmationCost} ${me.billing?.name || '光影点'}并继续`
                  : '我已处理，继续制作'}
            </button>
          </div>
        </section>
      )}

      {success && (
        <section className="creation-complete" aria-labelledby="creation-complete-title">
          <div>
            <small>本次制作完成</small>
            <h3 id="creation-complete-title">门店团购视频已进入作品库</h3>
            <p>可以查看完整的 15 秒成片和下载文件。</p>
          </div>
          <div>
            {run.jobId && (
              <Link className="btn btn-primary" to={`/jobs?play=${run.jobId}`}>
                打开这条作品
              </Link>
            )}
            <button className="btn btn-ghost" type="button" onClick={() => void startAgain()}>
              再做一条
            </button>
          </div>
        </section>
      )}

      {!success && (
        <footer className="creation-production-footer">
          <span>任务编号 {run.id} · 页面关闭后仍会继续</span>
          <button
            type="button"
            className="creation-text-button"
            disabled={creation.cancelling}
            onClick={() => void startAgain()}
          >
            {creation.cancelling ? '正在结束…' : '结束本次制作'}
          </button>
        </footer>
      )}
    </div>
  )
}
