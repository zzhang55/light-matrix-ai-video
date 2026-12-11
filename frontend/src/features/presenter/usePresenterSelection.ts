import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api } from '../../api/client'
import type { Asset, AssetsResponse } from '../resources/types'
import type {
  PresenterMode,
  PresenterProfile,
  PresenterProfileResponse,
  PresenterSelection,
  PresenterSelectionState,
} from './types'

const NO_PRESENTER: PresenterSelection = {
  mode: 'none',
  profileId: null,
  personAssetId: null,
  asset: null,
}

function isNormalPerson(asset: Asset) {
  return asset.kind === 'person'
    && (asset.status || 'normal') === 'normal'
    && asset.consent_checked === true
}

function isUsablePlatformPerson(asset: Asset) {
  return asset.presenter_usable === true
    && asset.presenter_mode === 'platform'
    && isNormalPerson(asset)
    && asset.is_platform_asset === true
    && asset.asset_origin === 'volcengine_official_virtual'
}

function isUsableOwnPerson(asset: Asset) {
  return asset.presenter_usable === true
    && asset.presenter_mode === 'own'
    && isNormalPerson(asset)
    && asset.is_platform_asset !== true
    && Boolean(asset.verified_bound_at)
}

function sortAssets(items: Asset[]) {
  return [...items].sort((left, right) => (
    left.id - right.id || left.name.localeCompare(right.name, 'zh-CN')
  ))
}

function visiblePlatformPeople(items: Asset[], defaultAssetId?: number | null) {
  const all = sortAssets(items.filter(isUsablePlatformPerson))
  const visible = all.slice(0, 4)
  const savedDefault = all.find(asset => asset.id === defaultAssetId)
  if (savedDefault && !visible.some(asset => asset.id === savedDefault.id)) {
    visible.splice(Math.max(visible.length - 1, 0), 1, savedDefault)
  }
  return visible
}

function selectionFor(asset: Asset, profileId: number): PresenterSelection {
  return {
    mode: asset.is_platform_asset ? 'platform' : 'own',
    profileId,
    personAssetId: asset.id,
    asset,
  }
}

function validProfileId(profile: PresenterProfile | null) {
  return profile && Number.isFinite(profile.id) && profile.id > 0
    ? profile.id
    : null
}

export function usePresenterSelection({
  enabled,
  storeId,
}: {
  enabled: boolean
  storeId?: number
}): PresenterSelectionState {
  const [profile, setProfile] = useState<PresenterProfile | null>(null)
  const [assets, setAssets] = useState<Asset[]>([])
  const [selection, setSelection] = useState<PresenterSelection>(NO_PRESENTER)
  const [loading, setLoading] = useState(enabled)
  const [loadError, setLoadError] = useState('')
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState('')
  const [pendingAsset, setPendingAsset] = useState<Asset | null>(null)
  const loadSequence = useRef(0)
  const saveSequence = useRef(0)
  const savingRef = useRef(false)

  const platformOptions = useMemo(
    () => visiblePlatformPeople(assets, profile?.default_person_asset_id),
    [assets, profile?.default_person_asset_id],
  )
  const ownOptions = useMemo(
    () => sortAssets(assets.filter(isUsableOwnPerson)),
    [assets],
  )

  const reload = useCallback(async () => {
    const sequence = ++loadSequence.current
    saveSequence.current += 1
    savingRef.current = false
    setSaving(false)
    if (!enabled || !storeId) {
      setProfile(null)
      setAssets([])
      setSelection(NO_PRESENTER)
      setLoading(false)
      setLoadError('')
      setSaving(false)
      setSaveError('')
      setPendingAsset(null)
      return
    }

    setLoading(true)
    setLoadError('')
    setSaveError('')
    setPendingAsset(null)
    try {
      const [profileResponse, assetsResponse] = await Promise.all([
        api<PresenterProfileResponse>('/api/presenter-profile'),
        api<AssetsResponse>('/api/assets'),
      ])
      if (sequence !== loadSequence.current) return
      const nextProfile = profileResponse.profile || null
      const nextAssets = Array.isArray(assetsResponse.items) ? assetsResponse.items : []
      const nextPlatform = visiblePlatformPeople(
        nextAssets,
        nextProfile?.default_person_asset_id,
      )
      const nextOwn = sortAssets(nextAssets.filter(isUsableOwnPerson))
      const defaultAsset = [...nextPlatform, ...nextOwn].find(
        asset => asset.id === nextProfile?.default_person_asset_id,
      )
      const profileId = validProfileId(nextProfile)

      setProfile(nextProfile)
      setAssets(nextAssets)
      setSelection(
        defaultAsset && profileId
          ? selectionFor(defaultAsset, profileId)
          : NO_PRESENTER,
      )
    } catch (reason) {
      if (sequence !== loadSequence.current) return
      setProfile(null)
      setAssets([])
      setSelection(NO_PRESENTER)
      setLoadError(reason instanceof Error ? reason.message : '出镜设置读取失败')
    } finally {
      if (sequence === loadSequence.current) setLoading(false)
    }
  }, [enabled, storeId])

  useEffect(() => {
    void reload()
    return () => {
      loadSequence.current += 1
      saveSequence.current += 1
      savingRef.current = false
    }
  }, [reload])

  const chooseNone = useCallback(() => {
    if (savingRef.current) return
    setSelection(NO_PRESENTER)
    setSaveError('')
    setPendingAsset(null)
  }, [])

  const choosePerson = useCallback(async (asset: Asset) => {
    if (
      savingRef.current
      || (!isUsablePlatformPerson(asset) && !isUsableOwnPerson(asset))
    ) return false

    const sequence = ++saveSequence.current
    savingRef.current = true
    setSaving(true)
    setSaveError('')
    setPendingAsset(asset)
    setSelection({
      mode: (asset.is_platform_asset ? 'platform' : 'own') as PresenterMode,
      profileId: validProfileId(profile),
      personAssetId: asset.id,
      asset,
    })

    try {
      const response = await api<PresenterProfileResponse>('/api/presenter-profile', {
        method: 'PUT',
        body: JSON.stringify({
          default_person_asset_id: asset.id,
        }),
      })
      if (sequence !== saveSequence.current) return false
      const nextProfile = response.profile
      const profileId = validProfileId(nextProfile)
      if (!nextProfile || !profileId || nextProfile.default_person_asset_id !== asset.id) {
        throw new Error('人物已提交，但没有确认保存成功，请重试')
      }
      setProfile(nextProfile)
      setSelection(selectionFor(asset, profileId))
      setPendingAsset(null)
      return true
    } catch (reason) {
      if (sequence !== saveSequence.current) return false
      setSaveError(reason instanceof Error ? reason.message : '人物保存失败，请重试')
      return false
    } finally {
      if (sequence === saveSequence.current) {
        savingRef.current = false
        setSaving(false)
      }
    }
  }, [profile])

  const retrySave = useCallback(async () => {
    if (!pendingAsset) return false
    return choosePerson(pendingAsset)
  }, [choosePerson, pendingAsset])

  return {
    selection,
    platformOptions,
    ownOptions,
    loading,
    loadError,
    saving,
    saveError,
    generationBlocked: loading || Boolean(loadError) || saving || Boolean(saveError),
    reload,
    chooseNone,
    choosePerson,
    retrySave,
  }
}
