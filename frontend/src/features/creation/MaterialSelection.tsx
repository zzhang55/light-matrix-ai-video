import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../../api/client'
import type { Asset, AssetKind, AssetsResponse } from '../resources/types'
import { withReturnTo } from './navigation'
import type {
  CreationAssetBinding,
  CreationAssetPlanSnapshot,
  CreationAssetRequirement,
} from './types'

type Slot = {
  key: string
  index: number
  requirement: CreationAssetRequirement
}

const kindLabels: Record<AssetKind, string> = {
  person: '参考人物',
  scene: '场景',
  product: '产品 / 仪器',
}

function slotsForPlan(plan: CreationAssetPlanSnapshot) {
  return plan.requirements.flatMap(requirement => (
    Array.from({ length: requirement.count }, (_, index) => ({
      key: `${requirement.requirementId}:${index}`,
      index,
      requirement,
    }))
  ))
}

function initialSelections(slots: Slot[], bindings: CreationAssetBinding[]) {
  const availableByRequirement = new Map<string, number[]>()
  bindings.forEach((binding) => {
    const ids = availableByRequirement.get(binding.requirementId) || []
    ids.push(binding.assetId)
    availableByRequirement.set(binding.requirementId, ids)
  })
  return Object.fromEntries(slots.map((slot) => {
    const ids = availableByRequirement.get(slot.requirement.requirementId) || []
    return [slot.key, ids[slot.index] || null]
  })) as Record<string, number | null>
}

function canSelectAsset(asset: Asset) {
  if (asset.status && asset.status !== 'normal') return false
  if (asset.delivery?.ready === false) return false
  if (asset.kind === 'person') return asset.presenter_usable === true
  return true
}

function unavailableReason(asset: Asset) {
  if (asset.kind === 'person') {
    return asset.presenter_unavailable_reason || '人物还未完成授权认证'
  }
  return asset.delivery?.message || '这张素材暂时不可用于生成'
}

function assetsManagerPath(kind: AssetKind, storeId?: number | null) {
  const query = new URLSearchParams({ kind })
  if (storeId) query.set('storeId', String(storeId))
  return `/assets?${query.toString()}`
}

export function MaterialSelection({
  plan,
  initialBindings,
  submitting,
  onConfirm,
  returnTo = '/create/production',
  storeId,
}: {
  plan: CreationAssetPlanSnapshot
  initialBindings: CreationAssetBinding[]
  submitting: boolean
  onConfirm: (bindings: CreationAssetBinding[]) => Promise<boolean>
  returnTo?: string
  storeId?: number | null
}) {
  const slots = useMemo(() => slotsForPlan(plan), [plan])
  const [assets, setAssets] = useState<Asset[]>([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [submitError, setSubmitError] = useState('')
  const [selections, setSelections] = useState<Record<string, number | null>>(
    () => initialSelections(slots, initialBindings),
  )

  useEffect(() => {
    setSelections(initialSelections(slots, initialBindings))
  }, [initialBindings, slots])

  const loadAssets = useCallback(async () => {
    setLoading(true)
    setLoadError('')
    try {
      const query = storeId ? `?store_id=${encodeURIComponent(storeId)}` : ''
      const response = await api<AssetsResponse>(`/api/assets${query}`, { cache: 'no-store' })
      setAssets(response.items || [])
    } catch (reason) {
      setLoadError(reason instanceof Error ? reason.message : '素材库读取失败')
    } finally {
      setLoading(false)
    }
  }, [storeId])

  useEffect(() => {
    void loadAssets()
  }, [loadAssets])

  const requiredSlots = slots.filter(slot => slot.requirement.required)
  const requiredKinds = Array.from(new Set(
    requiredSlots.flatMap(slot => slot.requirement.allowedAssetKinds),
  ))
  const requiredKindSummary = requiredKinds
    .map(kind => kindLabels[kind])
    .join('、')
  const selectedRequiredCount = requiredSlots.filter((slot) => {
    const assetId = selections[slot.key]
    const asset = assets.find(item => item.id === assetId)
    return Boolean(
      asset
      && canSelectAsset(asset)
      && slot.requirement.allowedAssetKinds.includes(asset.kind),
    )
  }).length
  const selectedAssetIds = Object.values(selections).filter(
    (assetId): assetId is number => Boolean(assetId),
  )
  const hasDuplicateSelections = new Set(selectedAssetIds).size !== selectedAssetIds.length
  const ready = !loading
    && !loadError
    && !hasDuplicateSelections
    && selectedRequiredCount === requiredSlots.length

  function choose(slot: Slot, assetId: number) {
    setSubmitError('')
    setSelections(current => ({
      ...current,
      [slot.key]: current[slot.key] === assetId ? null : assetId,
    }))
  }

  async function confirm() {
    if (!ready || submitting) return
    const bindings = slots.flatMap((slot) => {
      const assetId = selections[slot.key]
      return assetId
        ? [{ requirementId: slot.requirement.requirementId, assetId }]
        : []
    })
    setSubmitError('')
    const confirmed = await onConfirm(bindings)
    if (!confirmed) setSubmitError('素材没有确认成功，请检查提示后再试。')
  }

  return (
    <section className="creation-materials" aria-labelledby="creation-materials-title">
      <header className="creation-materials-heading">
        <div>
          <small>脚本已经选好</small>
          <h3 id="creation-materials-title">选择这条视频要使用的素材</h3>
          <p>
            这条脚本需要{requiredKindSummary || '参考素材'}。每个位置都来自当前门店素材库，
            参考人物用于保持出镜形象一致，场景用于还原真实门店环境。
          </p>
        </div>
        <strong>{selectedRequiredCount}/{requiredSlots.length}</strong>
      </header>

      {plan.selectionGuidance && (
        <p className="creation-materials-guidance">{plan.selectionGuidance}</p>
      )}

      {loadError && (
        <div className="creation-alert creation-materials-error" role="alert">
          <div>
            <b>暂时没能读取素材库</b>
            <span>{loadError}</span>
          </div>
          <button className="btn btn-outline" type="button" onClick={() => void loadAssets()}>
            重新读取
          </button>
        </div>
      )}

      {loading ? (
        <div className="creation-materials-loading" role="status">
          <span />
          <div>
            <b>正在读取门店素材…</b>
            <small>马上就好</small>
          </div>
        </div>
      ) : !loadError && (
        <ol className="creation-material-requirements">
          {plan.requirements.map((requirement) => {
            const requirementSlots = slots.filter(
              slot => slot.requirement.requirementId === requirement.requirementId,
            )
            const matchingAssets = assets.filter(
              asset => (
                requirement.allowedAssetKinds.includes(asset.kind)
                && (
                  !requirement.evidenceAssetIds.length
                  || requirement.evidenceAssetIds.includes(asset.id)
                )
              ),
            )
            const uploadKind = requirement.allowedAssetKinds[0]
            return (
              <li key={requirement.requirementId}>
                <div className="creation-material-requirement-copy">
                  <span>
                    {requirement.required ? '需要' : '选填'}
                    {requirement.count > 1 ? ` · ${requirement.count} 张` : ''}
                  </span>
                  <h4>{requirement.label}</h4>
                  {requirement.purpose && <p>{requirement.purpose}</p>}
                </div>

                <div className="creation-material-slots">
                  {requirementSlots.map(slot => (
                    <fieldset key={slot.key} className="creation-material-slot">
                      <legend>
                        {requirement.count > 1
                          ? `选择第 ${slot.index + 1} 张`
                          : `选择${requirement.allowedAssetKinds.map(kind => kindLabels[kind]).join('或')}`}
                      </legend>
                      {matchingAssets.length ? (
                        <div className="creation-material-options">
                          {matchingAssets.map((asset) => {
                            const selected = selections[slot.key] === asset.id
                            const usedByAnotherSlot = Object.entries(selections).some(
                              ([key, assetId]) => key !== slot.key && assetId === asset.id,
                            )
                            const selectable = canSelectAsset(asset) && !usedByAnotherSlot
                            return (
                              <button
                                key={asset.id}
                                type="button"
                                className={`creation-material-option${selected ? ' is-selected' : ''}`}
                                aria-pressed={selected}
                                disabled={!selectable && !selected}
                                title={!canSelectAsset(asset) ? unavailableReason(asset) : undefined}
                                onClick={() => choose(slot, asset.id)}
                              >
                                <span className="creation-material-image">
                                  <img src={asset.url} alt="" loading="lazy" />
                                </span>
                                <span className="creation-material-name">
                                  <b>{asset.name}</b>
                                  <small>
                                    {selected
                                      ? '已选'
                                      : usedByAnotherSlot
                                        ? '已用于其他位置'
                                        : canSelectAsset(asset)
                                          ? kindLabels[asset.kind]
                                          : unavailableReason(asset)}
                                  </small>
                                </span>
                                <span className="creation-material-check" aria-hidden="true">
                                  {selected ? '✓' : ''}
                                </span>
                              </button>
                            )
                          })}
                        </div>
                      ) : (
                        <div className="creation-material-empty">
                          <span>素材库里还没有合适的{requirement.allowedAssetKinds.map(kind => kindLabels[kind]).join('或')}图片。</span>
                          <Link
                            to={withReturnTo(assetsManagerPath(uploadKind, storeId), returnTo)}
                            className="btn btn-outline"
                          >
                            去添加素材
                          </Link>
                        </div>
                      )}
                    </fieldset>
                  ))}
                  <Link
                    to={withReturnTo(assetsManagerPath(uploadKind, storeId), returnTo)}
                    className="creation-material-add"
                  >
                    ＋ 添加新的{kindLabels[uploadKind]}素材
                  </Link>
                </div>
              </li>
            )
          })}
        </ol>
      )}

      {!loading && !loadError && (
        <footer className="creation-materials-footer">
          <div aria-live="polite">
            <b>
              {hasDuplicateSelections
                ? '同一张图片不能同时用于两个位置'
                : ready
                ? '素材已经选齐，可以开始生成'
                : `还要选择 ${requiredSlots.length - selectedRequiredCount} 张素材`}
            </b>
            <span>只有确认后才会进入视频生成；返回素材库补图不会丢失已选脚本。</span>
            {submitError && <em role="alert">{submitError}</em>}
          </div>
          <button
            className="btn btn-primary"
            type="button"
            disabled={!ready || submitting}
            onClick={() => void confirm()}
          >
            {submitting ? '正在确认素材…' : '确认素材，开始生成视频'}
          </button>
        </footer>
      )}
    </section>
  )
}
