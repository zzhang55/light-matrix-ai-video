import {
  FormEvent,
  useCallback,
  useEffect,
  useState,
} from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, loadMe } from '../api/client'
import {
  safeCreationReturnTo,
  withReturnTo,
} from '../features/creation/navigation'
import type {
  MeResponse,
  StoreInformationItem,
  StoreInformationOrganizeResponse,
  StoreOffer,
  StoreOfferComponent,
  StoreOfferDraft,
  StoreOffersResponse,
  StoreProfile,
  StoreSummary,
  StoresResponse,
} from '../api/types'
import './StorePage.css'

type StoreDraft = {
  name: string
  city: string
  industry: string
  script_brief: string
}

type StoreProfileInput = StoreDraft & {
  script_profile_saved: boolean
  information_items: StoreInformationItem[]
}

type StoreCreateResponse = StoreProfile & {
  reused_existing?: boolean
}

const informationCategories = [
  { value: 'brand_scale', label: '品牌与规模' },
  { value: 'service_promise', label: '服务承诺' },
  { value: 'target_customer', label: '目标顾客' },
  { value: 'professional_strength', label: '专业资历' },
  { value: 'core_service', label: '核心服务' },
  { value: 'environment', label: '环境与体验' },
  { value: 'location', label: '位置与到店' },
  { value: 'other', label: '其他信息' },
]
const informationCategoryValues = new Set(
  informationCategories.map(category => category.value),
)

const emptyDraft = (): StoreDraft => ({
  name: '',
  city: '',
  industry: '',
  script_brief: '',
})

function storeDraft(store?: StoreSummary | null): StoreDraft {
  if (!store) return emptyDraft()
  return {
    name: store.name || '',
    city: store.city || '',
    industry: store.industry || '',
    script_brief: store.script_brief || store.description || '',
  }
}

function errorMessage(reason: unknown, fallback: string) {
  return reason instanceof Error ? reason.message : fallback
}

function informationId() {
  return `draft-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
}

function informationSourceText(items?: StoreInformationItem[]) {
  return Array.from(new Set(
    (items || [])
      .map(item => String(item.source_text || '').trim())
      .filter(Boolean),
  )).join('\n\n')
}

function normalizedInformationItems(
  items?: StoreInformationItem[],
  fallbackSource = '',
) {
  const sourceParts = fallbackSource
    .split(/\n\s*\n/)
    .map(item => item.trim())
    .filter(Boolean)
  return (Array.isArray(items) ? items : []).map((item, index) => {
    const category = String(item.category || 'other').trim()
    return {
      id: item.id || informationId(),
      label: String(item.label || '').trim(),
      value: String(item.value || '').trim(),
      category: informationCategoryValues.has(category) ? category : 'other',
      source_text: String(
        item.source_text
        || sourceParts[index]
        || fallbackSource,
      ).trim() || undefined,
      confirmed: Boolean(item.confirmed),
      updated_at: item.updated_at,
    }
  })
}

function componentSource(component: StoreOfferComponent) {
  return (
    component.source_text
    || [component.duration_text, component.name].filter(Boolean).join('')
    || component.name
  )
}

function normalizedComponents(
  draft: StoreOfferDraft,
  sourceText: string,
): StoreOfferComponent[] {
  if (Array.isArray(draft.components) && draft.components.length) {
    return draft.components.map((component, index) => ({
      ...component,
      id: String(component.id || component.component_id || `component-${index + 1}`),
      name: String(component.name || component.source_text || '').trim(),
      source_text: String(component.source_text || componentSource(component)).trim(),
      duration_text: String(component.duration_text || '').trim(),
      duration_minutes: component.duration_minutes ?? null,
    })).filter(component => component.name || component.source_text)
  }
  if (Array.isArray(draft.service_items) && draft.service_items.length) {
    return draft.service_items.map((item, index) => ({
      id: `component-${index + 1}`,
      name: item,
      source_text: item,
      duration_text: '',
      duration_minutes: null,
    }))
  }
  return sourceText
    ? [{
        id: 'component-1',
        name: sourceText,
        source_text: sourceText,
        duration_text: '',
        duration_minutes: null,
      }]
    : []
}

function offerSourceText(offer: StoreOffer) {
  return (
    offer.source_text
    || offer.components?.map(componentSource).filter(Boolean).join('➕')
    || offer.service_items?.filter(Boolean).join('➕')
    || offer.name
  )
}

function offerComponentSummary(offer: StoreOffer) {
  const components = offer.components?.filter(component => component.name || component.source_text) || []
  if (components.length) {
    return components.map(componentSource).join(' + ')
  }
  if (offer.service_items?.length) return offer.service_items.join(' + ')
  return offer.source_text || offer.name
}

function offerPrice(offer: StoreOffer | StoreOfferDraft) {
  return offer.price_text || offer.deal_price || ''
}

function looksLikeLegacyOfferBrief(value: string) {
  return /(团购|套餐|价格|(?:\d+(?:\.\d+)?)\s*(?:元|块)|主要做|主推|传统推拿|按摩|精油|SPA|艾灸|热敷)/i.test(value)
}

export function StorePage({
  me,
  onMeChange,
}: {
  me: MeResponse
  onMeChange: (me: MeResponse) => void
}) {
  const [searchParams] = useSearchParams()
  const store = me.store
  const [draft, setDraft] = useState<StoreDraft>(() => storeDraft(store))
  const [stores, setStores] = useState<StoreSummary[]>(() => store ? [store] : [])
  const [activeStoreId, setActiveStoreId] = useState<number | null>(store?.id || null)
  const [storesLoading, setStoresLoading] = useState(false)
  const [storesError, setStoresError] = useState('')
  const [addingStore, setAddingStore] = useState(false)
  const [creatingStore, setCreatingStore] = useState(false)
  const [switchingStoreId, setSwitchingStoreId] = useState<number | null>(null)
  const [deletingStoreId, setDeletingStoreId] = useState<number | null>(null)
  const [newStoreName, setNewStoreName] = useState('')
  const [newStoreCity, setNewStoreCity] = useState('')
  const [informationText, setInformationText] = useState(
    () => informationSourceText(store?.information_items),
  )
  const [informationItems, setInformationItems] = useState<StoreInformationItem[]>(
    () => normalizedInformationItems(store?.information_items),
  )
  const [informationNeedsOrganize, setInformationNeedsOrganize] = useState(false)
  const [informationHasPendingChanges, setInformationHasPendingChanges] = useState(false)
  const [organizingInformation, setOrganizingInformation] = useState(false)
  const [informationError, setInformationError] = useState('')
  const [informationNotice, setInformationNotice] = useState('')
  const [savingSection, setSavingSection] = useState<'identity' | 'location' | ''>('')
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [offers, setOffers] = useState<StoreOffer[]>([])
  const [offersLoading, setOffersLoading] = useState(false)
  const [offerError, setOfferError] = useState('')
  const [offerText, setOfferText] = useState('')
  const [organizedOffer, setOrganizedOffer] = useState<StoreOfferDraft | null>(null)
  const [editingOfferId, setEditingOfferId] = useState<number | null>(null)
  const [organizingOffer, setOrganizingOffer] = useState(false)
  const [savingOffer, setSavingOffer] = useState(false)
  const [archivingOfferId, setArchivingOfferId] = useState<number | null>(null)
  const [offerConfirmed, setOfferConfirmed] = useState(false)
  const requestedReturn = searchParams.get('returnTo')
  const returnTo = safeCreationReturnTo(requestedReturn)
  const returnPathname = new URL(returnTo, 'http://local').pathname
  const returnLabel = returnPathname.endsWith('/production')
    ? '返回制作进度'
    : returnPathname.startsWith('/templates') ? '返回模板流程' : '去创作'
  const storePagePath = withReturnTo('/store', returnTo)

  useEffect(() => {
    const nextInformationItems = normalizedInformationItems(store?.information_items)
    setDraft(storeDraft(store))
    setActiveStoreId(store?.id || null)
    setInformationItems(nextInformationItems)
    setInformationText(informationSourceText(nextInformationItems))
    setInformationNeedsOrganize(false)
    setInformationHasPendingChanges(false)
    setInformationError('')
    setInformationNotice('')
    setOfferText('')
    setOrganizedOffer(null)
    setEditingOfferId(null)
    setOfferConfirmed(false)
  }, [
    store?.id,
    store?.name,
    store?.city,
    store?.industry,
    store?.script_brief,
    store?.description,
    store?.information_items,
  ])

  const loadStores = useCallback(async (signal?: AbortSignal) => {
    setStoresLoading(true)
    setStoresError('')
    try {
      const response = await api<StoresResponse>('/api/stores', {
        signal,
        cache: 'no-store',
      })
      if (signal?.aborted) return
      const nextStores = Array.isArray(response.items) ? response.items : []
      setStores(nextStores)
      setActiveStoreId(response.active_store_id ?? store?.id ?? null)
    } catch (reason) {
      if (signal?.aborted) return
      setStoresError(errorMessage(reason, '门店列表暂时没有加载成功，请重试。'))
      setStores(current => current.length ? current : store ? [store] : [])
    } finally {
      if (!signal?.aborted) setStoresLoading(false)
    }
  }, [store])

  useEffect(() => {
    const controller = new AbortController()
    void loadStores(controller.signal)
    return () => controller.abort()
  }, [loadStores])

  const loadOffers = useCallback(async (signal?: AbortSignal) => {
    if (!store?.id) {
      setOffers([])
      setOffersLoading(false)
      return
    }
    setOffersLoading(true)
    setOfferError('')
    try {
      const response = await api<StoreOffersResponse>('/api/store-offers?status=active', {
        signal,
        cache: 'no-store',
      })
      if (!signal?.aborted) setOffers(Array.isArray(response.items) ? response.items : [])
    } catch (reason) {
      if (!signal?.aborted) setOfferError(errorMessage(reason, '团购项目读取失败'))
    } finally {
      if (!signal?.aborted) setOffersLoading(false)
    }
  }, [store?.id])

  useEffect(() => {
    const controller = new AbortController()
    void loadOffers(controller.signal)
    return () => controller.abort()
  }, [loadOffers])

  async function refreshActiveStore() {
    const next = await loadMe()
    onMeChange(next)
    setActiveStoreId(next.store?.id || null)
    return next
  }

  async function switchStore(storeId: number) {
    if (
      storeId === activeStoreId
      || switchingStoreId !== null
      || creatingStore
      || deletingStoreId !== null
      || Boolean(savingSection)
    ) return
    setSwitchingStoreId(storeId)
    setStoresError('')
    setError('')
    setMessage('')
    let switched = false
    try {
      const response = await api<{ store?: StoreSummary }>(`/api/stores/${storeId}/switch`, {
        method: 'POST',
        body: JSON.stringify({}),
      })
      switched = true
      setActiveStoreId(response.store?.id || storeId)
      setOffers([])
      setOfferError('')
      resetOfferEditor()
      const next = await refreshActiveStore()
      await loadStores()
      setMessage(`已切换到“${next.store?.name || '当前门店'}”，团购项目和素材会使用这家门店的数据。`)
    } catch (reason) {
      setStoresError(
        switched
          ? '门店已经切换，但最新资料没有加载成功。请重新加载门店列表或刷新页面。'
          : errorMessage(reason, '门店切换失败，请稍后重试。'),
      )
    } finally {
      setSwitchingStoreId(null)
    }
  }

  async function createStore(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const name = newStoreName.trim()
    const city = newStoreCity.trim()
    if (
      !name
      || creatingStore
      || switchingStoreId !== null
      || deletingStoreId !== null
      || Boolean(savingSection)
    ) return
    setCreatingStore(true)
    setStoresError('')
    setError('')
    setMessage('')
    let createdStore: StoreCreateResponse | null = null
    try {
      createdStore = await api<StoreCreateResponse>('/api/stores', {
        method: 'POST',
        body: JSON.stringify({
          name,
          city,
          industry: store?.industry || '美业',
        }),
      })
      setActiveStoreId(createdStore.id)
      setOffers([])
      setOfferError('')
      resetOfferEditor()
      const next = await refreshActiveStore()
      await loadStores()
      setNewStoreName('')
      setNewStoreCity('')
      setAddingStore(false)
      setMessage(
        createdStore.reused_existing
          ? `识别到“${next.store?.name || name}”已经保存，已直接切换到原门店，没有重复创建。`
          : `“${next.store?.name || name}”已创建并切换为当前门店，请继续完善门店资料。`,
      )
    } catch (reason) {
      setStoresError(
        createdStore
          ? '新门店已经创建，但最新资料没有加载成功。请重新加载门店列表或刷新页面。'
          : errorMessage(reason, '新门店创建失败，请检查名称和城市后重试。'),
      )
    } finally {
      setCreatingStore(false)
    }
  }

  async function deleteStore(item: StoreSummary) {
    if (
      stores.length <= 1
      || deletingStoreId !== null
      || creatingStore
      || switchingStoreId !== null
      || Boolean(savingSection)
    ) return
    const confirmed = window.confirm(
      `确定删除“${item.name}”吗？\n\n这家门店保存的素材也会被删除，操作完成后不能撤销。`,
    )
    if (!confirmed) return
    const deletingActiveStore = item.id === (activeStoreId || store?.id)
    setDeletingStoreId(item.id)
    setStoresError('')
    setError('')
    setMessage('')
    try {
      await api<{ ok: boolean; store?: StoreProfile }>(`/api/stores/${item.id}`, {
        method: 'DELETE',
      })
      const next = await refreshActiveStore()
      await loadStores()
      setAddingStore(false)
      if (deletingActiveStore) {
        setOffers([])
        setOfferError('')
        resetOfferEditor()
      }
      setMessage(
        deletingActiveStore
          ? `“${item.name}”已删除，当前已切换到“${next.store?.name || '保留门店'}”。`
          : `“${item.name}”已删除。`,
      )
    } catch (reason) {
      setStoresError(errorMessage(reason, '门店删除失败，请稍后重试。'))
    } finally {
      setDeletingStoreId(null)
    }
  }

  async function organizeInformation() {
    const sourceText = informationText.trim()
    if (!sourceText || organizingInformation || !store?.id) return
    setOrganizingInformation(true)
    setInformationError('')
    setInformationNotice('')
    setError('')
    setMessage('')
    try {
      const response = await api<StoreInformationOrganizeResponse>(
        '/api/store-information/organize',
        {
          method: 'POST',
          body: JSON.stringify({
            text: sourceText,
            store_id: store.id,
          }),
        },
      )
      const nextItems = normalizedInformationItems(response.items, sourceText)
      if (!nextItems.length) {
        throw new Error('没有识别出可保存的信息，请换一种说法后再试。')
      }
      setInformationItems(nextItems)
      setInformationNeedsOrganize(false)
      setInformationHasPendingChanges(true)
      setInformationNotice(
        response.warning
        || `AI 已整理出 ${nextItems.length} 条信息。请逐项核对，保存后才会用于创作。`,
      )
    } catch (reason) {
      setInformationError(errorMessage(reason, 'AI 暂时没有完成整理，原文仍在，可以直接重试。'))
    } finally {
      setOrganizingInformation(false)
    }
  }

  function updateInformationItem(
    itemId: StoreInformationItem['id'],
    field: 'label' | 'value' | 'category',
    value: string,
  ) {
    setInformationItems(current => current.map(item => (
      item.id === itemId
        ? { ...item, [field]: value, confirmed: false }
        : item
    )))
    setInformationHasPendingChanges(true)
    setInformationError('')
    setError('')
    setInformationNotice('修改已保留，保存门店资料后生效。')
  }

  function removeInformationItem(itemId: StoreInformationItem['id']) {
    setInformationItems(current => current.filter(item => item.id !== itemId))
    setInformationHasPendingChanges(true)
    setInformationError('')
    setError('')
    setInformationNotice('已从待确认列表移除，保存门店资料后生效。')
  }

  function addInformationItem() {
    setInformationItems(current => [
      ...current,
      {
        id: informationId(),
        label: '',
        value: '',
        category: 'other',
        confirmed: false,
      },
    ])
    setInformationHasPendingChanges(true)
    setInformationError('')
    setError('')
    setInformationNotice('已新增一条空白信息，请填写完整后保存。')
  }

  async function submitProfile(
    event: FormEvent<HTMLFormElement>,
    section: 'identity' | 'location',
  ) {
    event.preventDefault()
    if (
      informationNeedsOrganize
      && informationText.trim()
    ) {
      setInformationError('补充原文已经变化，请先点击“AI 识别并整理”，再保存门店资料。')
      setError('自由信息库还有尚未整理的原文，请先完成整理再保存。')
      return
    }
    if (section === 'location' && informationHasPendingChanges) {
      setInformationError('自由信息库还有待确认修改，请先点击上方“确认并保存门店资料”。')
      setError('请先保存自由信息库中的待确认修改，再保存到店补充。')
      return
    }
    const completeInformationItems = informationItems.filter(item => (
      item.label.trim()
      && item.value.trim()
      && item.category.trim()
    ))
    if (
      completeInformationItems.length !== informationItems.length
    ) {
      setInformationError('待确认信息中还有空白项，请补全名称、内容和分类，或删除该项。')
      setError('自由信息库还有未填写完整的项目，请处理后再保存。')
      return
    }
    const confirmedInformationItems = completeInformationItems.map(item => ({
      ...item,
      label: item.label.trim(),
      value: item.value.trim(),
      category: item.category.trim(),
      source_text: item.source_text?.trim() || undefined,
      confirmed: true,
    }))
    const payload: StoreProfileInput = {
      name: draft.name.trim(),
      city: draft.city.trim(),
      industry: draft.industry.trim(),
      script_brief: draft.script_brief.trim(),
      script_profile_saved: true,
      information_items: confirmedInformationItems,
    }
    if (!payload.name || !payload.city || !payload.industry) return

    setSavingSection(section)
    setError('')
    setInformationError('')
    setMessage('')
    let profileSavedOnServer = false
    try {
      const saved = await api<StoreProfile>('/api/store', {
        method: 'PUT',
        body: JSON.stringify(payload),
      })
      profileSavedOnServer = true
      setDraft(storeDraft(saved))
      setInformationItems(normalizedInformationItems(
        saved.information_items || confirmedInformationItems,
      ))
      setInformationNeedsOrganize(false)
      setInformationHasPendingChanges(false)
      setInformationNotice('')
      await refreshActiveStore()
      await loadStores()
      setMessage(
        section === 'identity'
          ? '门店资料已保存，确认的信息现在可以用于脚本和视频创作。'
          : '门店位置与到店补充已保存。',
      )
    } catch (reason) {
      setError(
        profileSavedOnServer
          ? '门店资料已经保存，但最新页面状态没有加载成功。请刷新页面确认。'
          : errorMessage(reason, '门店设置保存失败'),
      )
    } finally {
      setSavingSection('')
    }
  }

  function resetOfferEditor() {
    setOfferText('')
    setOrganizedOffer(null)
    setEditingOfferId(null)
    setOfferConfirmed(false)
  }

  function beginOfferEdit(offer: StoreOffer) {
    const sourceText = offerSourceText(offer)
    setEditingOfferId(offer.id)
    setOfferText(sourceText)
    setOrganizedOffer({
      ...offer,
      source_text: sourceText,
      components: normalizedComponents(offer, sourceText),
    })
    setOfferConfirmed(false)
    setOfferError('')
  }

  async function organizeOffer() {
    const sourceText = offerText.trim()
    if (!sourceText || organizingOffer) return
    setOrganizingOffer(true)
    setOfferError('')
    setMessage('')
    setOfferConfirmed(false)
    try {
      const response = await api<StoreOfferDraft>('/api/store-offers/organize', {
        method: 'POST',
        body: JSON.stringify({ text: sourceText }),
      })
      setOrganizedOffer({
        ...response,
        source_text: response.source_text || sourceText,
        name: response.name || sourceText,
        components: normalizedComponents(response, sourceText),
      })
    } catch (reason) {
      setOfferError(errorMessage(reason, '团购项目整理失败'))
    } finally {
      setOrganizingOffer(false)
    }
  }

  async function saveOffer() {
    if (
      !organizedOffer
      || organizedOffer.requires_split_confirmation
      || !offerConfirmed
      || savingOffer
    ) return
    const components = normalizedComponents(organizedOffer, offerText.trim())
    const sourceText = organizedOffer.source_text || offerText.trim()
    const payload = {
      name: organizedOffer.name || sourceText,
      source_text: sourceText,
      components,
      components_confirmed: true,
      confirmed_total_duration: organizedOffer.confirmed_total_duration || '',
      price_text: organizedOffer.price_text || '',
      booking_rule: organizedOffer.booking_rule || '',
      restrictions: organizedOffer.restrictions || '',
      validity_text: organizedOffer.validity_text || '',
      platforms: organizedOffer.platforms?.length
        ? organizedOffer.platforms
        : ['douyin', 'meituan'],
      original_price: organizedOffer.original_price || '',
      deal_price: organizedOffer.deal_price || organizedOffer.price_text || '',
      service_items: organizedOffer.service_items?.length
        ? organizedOffer.service_items
        : components.map(componentSource),
      service_duration: organizedOffer.service_duration || '',
      benefits: organizedOffer.benefits || [],
      target_customers: organizedOffer.target_customers || [],
      selling_points: organizedOffer.selling_points || [],
      usage_limits: (
        organizedOffer.usage_limits
        || organizedOffer.booking_rule
        || organizedOffer.restrictions
        || ''
      ),
      default_cta: organizedOffer.default_cta || '',
    }
    setSavingOffer(true)
    setOfferError('')
    setMessage('')
    try {
      await api<StoreOffer>(
        editingOfferId ? `/api/store-offers/${editingOfferId}` : '/api/store-offers',
        {
          method: editingOfferId ? 'PUT' : 'POST',
          body: JSON.stringify(payload),
        },
      )
      const wasEditing = Boolean(editingOfferId)
      resetOfferEditor()
      await loadOffers()
      setMessage(wasEditing ? '团购项目已更新。' : '团购项目已保存，可以去创建视频了。')
    } catch (reason) {
      setOfferError(errorMessage(reason, '团购项目保存失败'))
    } finally {
      setSavingOffer(false)
    }
  }

  async function archiveOffer(offer: StoreOffer) {
    if (archivingOfferId) return
    if (!window.confirm(`停用“${offer.name}”？停用后创建视频时将不再显示这个项目。`)) return
    setArchivingOfferId(offer.id)
    setOfferError('')
    setMessage('')
    try {
      await api(`/api/store-offers/${offer.id}`, { method: 'DELETE' })
      if (editingOfferId === offer.id) resetOfferEditor()
      await loadOffers()
      setMessage('团购项目已停用。')
    } catch (reason) {
      setOfferError(errorMessage(reason, '团购项目停用失败'))
    } finally {
      setArchivingOfferId(null)
    }
  }

  const profileSaved = Boolean(
    store
    && store.name?.trim()
    && store.city?.trim(),
  )
  const storeActionBusy = (
    creatingStore
    || switchingStoreId !== null
    || deletingStoreId !== null
  )
  const profileBusy = Boolean(savingSection) || storeActionBusy
  const offerBusy = organizingOffer || savingOffer || Boolean(archivingOfferId)
  const organizedComponents = organizedOffer
    ? normalizedComponents(organizedOffer, offerText.trim())
    : []
  const legacyLocationContent = looksLikeLegacyOfferBrief(draft.script_brief)

  return (
    <div className="store-settings-page">
      <header className="store-settings-head">
        <div>
          <h2>门店设置</h2>
          <p>先保存店名和城市，再把每个团购套餐单独录入。创作时只会使用你选中的那一个项目。</p>
        </div>
        <span className={`store-settings-status${profileSaved ? ' is-ready' : ''}`}>
          {profileSaved ? '门店已保存' : '先保存门店'}
        </span>
      </header>

      <section className="store-switcher" aria-labelledby="store-switcher-title">
        <div className="store-switcher-head">
          <div>
            <h3 id="store-switcher-title">我的门店</h3>
            <p>切换后，下方资料、团购项目和素材都会跟随当前门店。</p>
          </div>
          <button
            type="button"
            className="store-switcher-add"
            disabled={storeActionBusy || Boolean(savingSection)}
            aria-expanded={addingStore}
            onClick={() => {
              setAddingStore(current => !current)
              setStoresError('')
            }}
          >
            {addingStore ? '收起新增' : '＋ 新增门店'}
          </button>
        </div>

        {storesLoading && !stores.length ? (
          <p className="store-switcher-loading" role="status">正在读取门店…</p>
        ) : (
          <div className="store-switcher-list" aria-label="选择当前门店">
            {stores.map(item => {
              const active = item.id === (activeStoreId || store?.id)
              return (
                <div className="store-switcher-item" key={item.id}>
                  <button
                    type="button"
                    className={`store-switcher-option${active ? ' is-active' : ''}`}
                    aria-pressed={active}
                    disabled={storeActionBusy || Boolean(savingSection)}
                    onClick={() => void switchStore(item.id)}
                  >
                    <span>{item.name}</span>
                    <small>
                      {switchingStoreId === item.id
                        ? '正在切换…'
                        : active
                          ? '当前门店'
                          : item.city || '城市待补充'}
                    </small>
                  </button>
                  <button
                    type="button"
                    className="store-switcher-delete"
                    aria-label={`删除门店${item.name}`}
                    title={stores.length <= 1 ? '至少需要保留一个门店' : `删除${item.name}`}
                    disabled={
                      stores.length <= 1
                      || storeActionBusy
                      || Boolean(savingSection)
                    }
                    onClick={() => void deleteStore(item)}
                  >
                    {deletingStoreId === item.id ? '删除中…' : '删除'}
                  </button>
                </div>
              )
            })}
          </div>
        )}

        {addingStore && (
          <form className="store-switcher-create" onSubmit={event => void createStore(event)}>
            <div>
              <label htmlFor="new-store-name">门店名称</label>
              <input
                id="new-store-name"
                className="input"
                value={newStoreName}
                maxLength={60}
                autoComplete="organization"
                disabled={storeActionBusy}
                placeholder="例如：肩肩熊光谷店"
                required
                onChange={event => setNewStoreName(event.target.value)}
              />
            </div>
            <div>
              <label htmlFor="new-store-city">城市 <span>选填</span></label>
              <input
                id="new-store-city"
                className="input"
                value={newStoreCity}
                maxLength={30}
                autoComplete="address-level2"
                disabled={storeActionBusy}
                placeholder="例如：武汉"
                onChange={event => setNewStoreCity(event.target.value)}
              />
            </div>
            <button
              className="btn btn-primary"
              disabled={storeActionBusy || !newStoreName.trim()}
            >
              {creatingStore ? '正在创建…' : '创建并切换'}
            </button>
          </form>
        )}

        {storesError && (
          <div className="store-switcher-error" role="alert">
            <span>{storesError}</span>
            <button
              type="button"
              disabled={storeActionBusy}
              onClick={() => void loadStores()}
            >
              重新加载
            </button>
          </div>
        )}
      </section>

      {error && (
        <div className="migration-inline-error store-settings-feedback" role="alert">
          <span>{error}</span>
          <button type="button" className="btn btn-ghost" onClick={() => setError('')}>
            关闭
          </button>
        </div>
      )}

      {message && (
        <div className="notice store-settings-feedback" role="status">
          <span>{message}</span>
          <Link className="btn btn-ghost migration-button-link" to={returnTo}>
            {returnLabel}
          </Link>
        </div>
      )}

      <form
        className="card store-settings-form"
        onSubmit={event => void submitProfile(event, 'identity')}
        aria-busy={savingSection === 'identity' || organizingInformation}
      >
        <div className="store-settings-form-head">
          <div>
            <h3>门店资料</h3>
            <p>先确认店名和城市，再把稳定的品牌、服务与环境信息整理成可复用资料。</p>
          </div>
          <span>第 1 步</span>
        </div>

        <div className="store-settings-grid">
          <div className="field">
            <label htmlFor="store-name">店名</label>
            <input
              id="store-name"
              className="input"
              value={draft.name}
              maxLength={60}
              autoComplete="organization"
              disabled={profileBusy}
              onChange={(event) => setDraft((current) => ({
                ...current,
                name: event.target.value,
              }))}
              placeholder="例如：安心推拿光谷店"
              required
            />
          </div>

          <div className="field">
            <label htmlFor="store-city">城市</label>
            <input
              id="store-city"
              className="input"
              value={draft.city}
              maxLength={30}
              autoComplete="address-level2"
              disabled={profileBusy}
              onChange={(event) => setDraft((current) => ({
                ...current,
                city: event.target.value,
              }))}
              placeholder="例如：武汉"
              required
            />
          </div>

          <div className="field store-settings-wide-field">
            <label htmlFor="store-industry">行业</label>
            <input
              id="store-industry"
              className="input"
              value={draft.industry}
              maxLength={60}
              disabled={profileBusy}
              onChange={(event) => setDraft((current) => ({
                ...current,
                industry: event.target.value,
              }))}
              placeholder="例如：按摩推拿、产后康复、轻食餐饮"
              required
            />
          </div>
        </div>

        <div className="store-information-section">
          <div className="store-information-head">
            <div>
              <h4>自由信息库</h4>
              <p>把品牌介绍、服务特色、环境、客群或经营规则按自然语言粘贴进来，段落之间留一个空行。</p>
            </div>
            <span>
              {informationItems.length
                ? informationNeedsOrganize
                  ? '原文待整理'
                  : informationHasPendingChanges
                    ? '有修改待确认'
                  : `${informationItems.length} 条已保存`
                : '暂未整理'}
            </span>
          </div>

          <div className="store-information-source">
            <label htmlFor="store-information-source">补充信息原文</label>
            <textarea
              id="store-information-source"
              className="textarea"
              value={informationText}
              rows={7}
              maxLength={6000}
              disabled={profileBusy || organizingInformation}
              aria-describedby="store-information-source-help"
              placeholder={'例如：\n我们在武汉经营 15 年，专注上班族肩颈放松。\n\n门店位于光谷软件园附近，地铁口步行约 5 分钟。'}
              onChange={event => {
                setInformationText(event.target.value)
                setInformationNeedsOrganize(true)
                setInformationHasPendingChanges(true)
                setInformationError('')
                setInformationNotice('原文已保留，重新整理后再保存。')
              }}
            />
            <div className="store-information-source-actions">
              <p id="store-information-source-help">
                AI 只负责拆成结构化信息；原文会随整理结果保留，保存前仍由你逐项确认。
              </p>
              <button
                type="button"
                className="btn btn-outline"
                disabled={
                  profileBusy
                  || organizingInformation
                  || !informationText.trim()
                  || !store?.id
                }
                onClick={() => void organizeInformation()}
              >
                {organizingInformation
                  ? '正在识别…'
                  : informationItems.length
                    ? 'AI 重新识别并整理'
                    : 'AI 识别并整理'}
              </button>
            </div>
          </div>

          {informationError && (
            <div className="store-information-feedback is-error" role="alert">
              {informationError}
            </div>
          )}
          {informationNotice && !informationError && (
            <div className="store-information-feedback" role="status">
              {informationNotice}
            </div>
          )}

          <div className="store-information-review">
            <div className="store-information-review-head">
              <div>
                <h5>逐项核对</h5>
                <p>名称、内容和分类都可以修改；删除只会影响待保存版本。</p>
              </div>
              <button
                type="button"
                className="store-information-add"
                disabled={profileBusy || organizingInformation}
                onClick={addInformationItem}
              >
                ＋ 新增一条
              </button>
            </div>

            {informationItems.length ? (
              <div className="store-information-list">
                {informationItems.map((item, index) => (
                  <div className="store-information-row" key={item.id}>
                    <div className="store-information-field">
                      <label htmlFor={`store-information-category-${index}`}>分类</label>
                      <select
                        id={`store-information-category-${index}`}
                        className="select"
                        value={item.category}
                        disabled={profileBusy || organizingInformation}
                        onChange={event => updateInformationItem(
                          item.id,
                          'category',
                          event.target.value,
                        )}
                      >
                        {informationCategories.map(category => (
                          <option value={category.value} key={category.value}>
                            {category.label}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div className="store-information-field">
                      <label htmlFor={`store-information-label-${index}`}>信息名称</label>
                      <input
                        id={`store-information-label-${index}`}
                        className="input"
                        value={item.label}
                        maxLength={40}
                        disabled={profileBusy || organizingInformation}
                        placeholder="例如：经营年限"
                        onChange={event => updateInformationItem(
                          item.id,
                          'label',
                          event.target.value,
                        )}
                      />
                    </div>
                    <div className="store-information-field store-information-value">
                      <label htmlFor={`store-information-value-${index}`}>信息内容</label>
                      <textarea
                        id={`store-information-value-${index}`}
                        className="textarea"
                        value={item.value}
                        rows={2}
                        maxLength={1000}
                        disabled={profileBusy || organizingInformation}
                        placeholder="填写脚本创作可以直接使用的真实信息"
                        onChange={event => updateInformationItem(
                          item.id,
                          'value',
                          event.target.value,
                        )}
                      />
                    </div>
                    <button
                      type="button"
                      className="store-information-remove"
                      disabled={profileBusy || organizingInformation}
                      aria-label={`删除“${item.label || `第 ${index + 1} 条信息`}”`}
                      onClick={() => removeInformationItem(item.id)}
                    >
                      删除
                    </button>
                    {item.source_text && (
                      <p className="store-information-origin">
                        <b>原文</b>
                        <span>{item.source_text}</span>
                      </p>
                    )}
                  </div>
                ))}
              </div>
            ) : (
              <p className="store-information-empty">
                还没有待确认信息。可以先粘贴原文让 AI 整理，也可以手动新增一条。
              </p>
            )}
          </div>
        </div>

        <div className="store-settings-save-row">
          <p>保存后，已确认的信息会用于脚本与视频创作；团购套餐仍在下一栏单独维护。</p>
          <button
            className="btn btn-primary"
            disabled={
              profileBusy
              || organizingInformation
              || !draft.name.trim()
              || !draft.city.trim()
              || !draft.industry.trim()
            }
          >
            {savingSection === 'identity' ? '正在保存…' : '确认并保存门店资料'}
          </button>
        </div>
      </form>

      <section className="card store-offers-section" aria-labelledby="store-offers-title">
        <div className="store-offers-head">
          <div>
            <h3 id="store-offers-title">团购项目</h3>
            <p>一个项目写一条。系统只整理你写出的项目和时长，不会自己合并总时长。</p>
          </div>
          <span>{offers.length ? `${offers.length} 个使用中` : '第 2 步'}</span>
        </div>

        {!profileSaved ? (
          <div className="store-offers-empty">
            <b>先保存上面的店名和城市</b>
            <p>保存门店后，就可以逐个添加团购项目。</p>
          </div>
        ) : (
          <>
            {offerError && (
              <div className="migration-inline-error store-offer-feedback" role="alert">
                <span>{offerError}</span>
                <button type="button" className="btn btn-ghost" onClick={() => setOfferError('')}>
                  关闭
                </button>
              </div>
            )}

            {offersLoading ? (
              <div className="store-offers-loading" role="status">
                <span aria-hidden="true" />
                <p>正在读取团购项目…</p>
              </div>
            ) : offers.length ? (
              <ul className="store-offer-list">
                {offers.map(offer => (
                  <li key={offer.id}>
                    <div className="store-offer-list-copy">
                      <div>
                        <strong>{offer.name}</strong>
                        {offer.version && <span>版本 {offer.version}</span>}
                      </div>
                      <p>{offerComponentSummary(offer)}</p>
                      {(offerPrice(offer) || offer.booking_rule || offer.usage_limits) && (
                        <small>
                          {[offerPrice(offer), offer.booking_rule || offer.usage_limits]
                            .filter(Boolean)
                            .join(' · ')}
                        </small>
                      )}
                    </div>
                    <div className="store-offer-list-actions">
                      <button
                        type="button"
                        className="btn btn-ghost"
                        disabled={offerBusy}
                        onClick={() => beginOfferEdit(offer)}
                      >
                        编辑
                      </button>
                      <button
                        type="button"
                        className="btn btn-ghost store-offer-archive"
                        disabled={offerBusy}
                        onClick={() => void archiveOffer(offer)}
                      >
                        {archivingOfferId === offer.id ? '正在停用…' : '停用'}
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            ) : (
              <div className="store-offers-empty">
                <b>还没有团购项目</b>
                <p>直接把团购页上的项目原话粘贴到下面，一条套餐保存成一个项目。</p>
              </div>
            )}

            <div className="store-offer-editor" aria-busy={organizingOffer || savingOffer}>
              <div className="store-offer-editor-head">
                <div>
                  <h4>{editingOfferId ? '修改团购项目' : '添加一个团购项目'}</h4>
                  <p>例如：60分钟全身传统推拿➕20分钟草本热敷</p>
                </div>
                {editingOfferId && (
                  <button
                    type="button"
                    className="btn btn-ghost"
                    disabled={offerBusy}
                    onClick={resetOfferEditor}
                  >
                    取消修改
                  </button>
                )}
              </div>

              <label className="field store-offer-source-field">
                <span>团购项目原文</span>
                <textarea
                  className="textarea"
                  value={offerText}
                  rows={3}
                  maxLength={600}
                  disabled={offerBusy}
                  onChange={event => {
                    setOfferText(event.target.value)
                    setOrganizedOffer(null)
                    setOfferConfirmed(false)
                  }}
                  placeholder="一条套餐写在这里，不要把两套不同团购写在同一条。"
                />
                <small>{offerText.length}/600</small>
              </label>

              <div className="store-offer-organize-row">
                <button
                  type="button"
                  className="btn btn-outline"
                  disabled={offerBusy || !offerText.trim()}
                  onClick={() => void organizeOffer()}
                >
                  {organizingOffer ? '正在整理…' : organizedOffer ? '重新整理' : '整理并检查'}
                </button>
                <p>整理后先核对每个服务与时长，再确认保存。</p>
              </div>

              {organizedOffer && (
                <div className="store-offer-confirmation">
                  <div className="store-offer-confirmation-head">
                    <div>
                      <span>待你确认</span>
                      <h4>{organizedOffer.name || offerText}</h4>
                    </div>
                    {offerPrice(organizedOffer) && <strong>{offerPrice(organizedOffer)}</strong>}
                  </div>

                  <ol className="store-offer-components">
                    {organizedComponents.map((component, index) => (
                      <li key={component.id || index}>
                        <span>{index + 1}</span>
                        <div>
                          <strong>{component.name || component.source_text}</strong>
                          <small>{component.duration_text || '原文未写明独立时长'}</small>
                        </div>
                      </li>
                    ))}
                  </ol>

                  <p className="store-offer-total-duration">
                    {organizedOffer.confirmed_total_duration
                      ? `已确认总时长：${organizedOffer.confirmed_total_duration}`
                      : '没有自动合并总时长；脚本会分别使用上面的项目与对应时长。'}
                  </p>

                  {organizedOffer.requires_split_confirmation && (
                    <div className="store-offer-split-warning" role="alert">
                      <strong>这段文字可能包含多个套餐</strong>
                      <span>请拆成多张项目卡，每张只保留一个完整团购项目，然后重新整理。</span>
                    </div>
                  )}

                  {Boolean(organizedOffer.needs_confirmation?.length) && (
                    <p className="store-offer-needs-confirmation">
                      还需留意：{organizedOffer.needs_confirmation?.join('、')}
                    </p>
                  )}

                  <label className="store-offer-confirm-check">
                    <input
                      type="checkbox"
                      checked={offerConfirmed}
                      disabled={savingOffer || organizedOffer.requires_split_confirmation}
                      onChange={event => setOfferConfirmed(event.target.checked)}
                    />
                    <span>我已核对项目组成和各自时长，确认按这份内容保存。</span>
                  </label>

                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={
                      !offerConfirmed
                      || savingOffer
                      || organizedOffer.requires_split_confirmation
                    }
                    onClick={() => void saveOffer()}
                  >
                    {savingOffer ? '正在保存…' : '确认无误并保存'}
                  </button>
                </div>
              )}
            </div>
          </>
        )}
      </section>

      <form
        className="card store-settings-form store-location-form"
        onSubmit={event => void submitProfile(event, 'location')}
        aria-busy={savingSection === 'location'}
      >
        <div className="store-settings-form-head">
          <div>
            <h3>门店位置与到店补充</h3>
            <p>选填。只写商圈、附近地标、交通或停车等相对稳定的信息。</p>
          </div>
          <span>需要时再填</span>
        </div>

        <div className="field">
          <div className="store-settings-field-label">
            <label htmlFor="store-script-brief">
              到店补充 <span>选填</span>
            </label>
            <small aria-hidden="true">{draft.script_brief.length}/500</small>
          </div>
          <textarea
            id="store-script-brief"
            className="textarea"
            value={draft.script_brief}
            rows={4}
            maxLength={500}
            disabled={profileBusy}
            aria-describedby="store-script-brief-help store-script-brief-count"
            onChange={(event) => setDraft((current) => ({
              ...current,
              script_brief: event.target.value,
            }))}
            placeholder="例如：位于光谷软件园附近，地铁口步行约 5 分钟，楼下可停车。"
          />
          <p id="store-script-brief-help" className="store-settings-help">
            团购项目、价格和服务时长请放在上面的独立项目中，不写在这里。
          </p>
          {legacyLocationContent && (
            <p className="store-location-legacy-warning" role="alert">
              这段旧资料里包含服务或团购内容。请先把项目移到上面的项目卡，再只保留商圈、地标、交通或停车信息。
            </p>
          )}
          <span id="store-script-brief-count" className="sr-only">
            已输入 {draft.script_brief.length} 个字，最多 500 个字
          </span>
        </div>

        <div className="store-settings-save-row">
          <p>没有位置补充也不影响创作。</p>
          <button
            className="btn btn-outline"
            disabled={profileBusy || !draft.name.trim() || !draft.city.trim()}
          >
            {savingSection === 'location' ? '正在保存…' : '保存到店补充'}
          </button>
        </div>
      </form>

      <section className="card store-assets-section" aria-labelledby="store-assets-title">
        <div className="store-assets-head">
          <div>
            <h3 id="store-assets-title">真实素材</h3>
            <p>需要时再上传。素材会按类型保存，创作视频时可以继续使用。</p>
          </div>
        </div>

        <nav className="store-assets-links" aria-label="真实素材管理">
          <Link to={withReturnTo('/assets?kind=scene', storePagePath)}>
            <span className="store-asset-kind">场景</span>
            <span>
              <strong>门店场景</strong>
              <small>门头、前台、房间和服务环境</small>
            </span>
            <b aria-hidden="true">管理 →</b>
          </Link>
          <Link to={withReturnTo('/assets?kind=person', storePagePath)}>
            <span className="store-asset-kind">人物</span>
            <span>
              <strong>人物素材</strong>
              <small>老板或员工出镜；人物认证也在这里办理</small>
            </span>
            <b aria-hidden="true">管理 →</b>
          </Link>
          <Link to={withReturnTo('/assets?kind=product', storePagePath)}>
            <span className="store-asset-kind">产品</span>
            <span>
              <strong>产品素材</strong>
              <small>产品、仪器、套餐或服务项目参考图</small>
            </span>
            <b aria-hidden="true">管理 →</b>
          </Link>
        </nav>
      </section>
    </div>
  )
}
