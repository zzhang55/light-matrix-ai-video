import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import type {
  MeResponse,
  StoreOffer,
  StoreOffersResponse,
} from '../api/types'
import { CreationStageNav } from '../features/creation/CreationStageNav'
import {
  creationStagePathsForRun,
  defaultCreationStagePaths,
  templateCreationStagePaths,
  withReturnTo,
} from '../features/creation/navigation'
import {
  isCreationRunAwaitingAction,
  isCreationRunAwaitingScript,
  isCreationRunFailedStatus,
  isCreationRunSuccessStatus,
} from '../features/creation/normalize'
import { useCreationRun } from '../features/creation/useCreationRun'
import {
  isStoreAtmosphereTemplate,
  STORE_ATMOSPHERE_TEMPLATE_ID,
  STORE_ATMOSPHERE_TEMPLATE_VERSION_ID,
  templateCreatePath,
} from '../features/templates/types'
import '../features/creation/creation.css'

function hasStoreProfile(me: MeResponse) {
  return Boolean(
    me.store?.name?.trim()
    && me.store.city?.trim(),
  )
}

function baseInstruction(extra: string) {
  return (
    extra.trim()
    || '请根据已保存的门店和项目信息，为我推荐 3 条约15秒的同城引流短视频脚本。每条前3秒必须有强钩子。'
  ).slice(0, 300)
}

function templateGalleryInstruction() {
  return '按已选的“15秒门店氛围与项目卖点”模板和商家本次确认的事实，生成唯一一稿；保持模板时长、镜头顺序和素材位置不变。'
}

function textLength(value: string) {
  return Array.from(value.trim()).length
}

function positiveQueryNumber(value: string | null) {
  const parsed = Number(value || 0)
  return Number.isInteger(parsed) && parsed > 0 ? parsed : null
}

function templateProjectNameCandidate(offer: StoreOffer | null) {
  if (!offer) return ''
  const offerName = offer.name.trim()
  if (textLength(offerName) <= 14) return offerName
  return offer.service_items?.find(item => item.trim())?.trim() || offerName
}

type CreationTemplateId = 'traffic' | 'deal' | 'trust' | 'pain'

const creationTemplates: Array<{
  id: CreationTemplateId
  title: string
  label: string
  description: string
}> = [
  {
    id: 'traffic',
    title: '同城引流视频',
    label: '最常用',
    description: '用顾客痛点和门店价值吸引附近顾客，适合抖音和美团持续发布。',
  },
  {
    id: 'deal',
    title: '团购转化视频',
    label: '推套餐',
    description: '说清这个项目适合谁、能体验什么，自然引导咨询或购买。',
  },
  {
    id: 'trust',
    title: '专业信任视频',
    label: '建立口碑',
    description: '引用已确认的经验、团队、环境和服务事实，让新顾客更放心。',
  },
  {
    id: 'pain',
    title: '顾客痛点种草',
    label: '容易代入',
    description: '从顾客常见的日常困扰切入，语气自然，不写成生硬广告。',
  },
]

function templateInstruction(
  templateId: CreationTemplateId,
  storeName: string,
  offerName: string,
) {
  const subject = offerName ? `本次主推“${offerName}”` : '本次主打门店整体服务'
  const common = `请为${storeName || '我的门店'}生成 3 条约15秒、适合抖音和美团发布的短视频脚本，${subject}。每条前3秒必须先用具体痛点、反常识判断或明确利益点做强钩子。`
  const instructions: Record<CreationTemplateId, string> = {
    traffic: '目标是吸引附近有需求的顾客；开头要有代入感，突出顾客痛点、门店价值和核心服务，语言自然，不要像硬广告，结尾引导咨询或到店。',
    deal: '重点说清项目能体验什么、适合什么需求，只使用已确认的套餐信息，结尾自然引导购买团购或咨询。',
    trust: '重点建立专业感和信任感，使用门店已确认的经验、团队、环境或服务优势，不夸大资质、排名或效果。',
    pain: '先写顾客真实、日常的困扰，让人一听就有代入感，再自然带出门店服务；不制造过度焦虑，不承诺疗效。',
  }
  return `${common}${instructions[templateId]}`.slice(0, 300)
}

function offerDescription(offer: StoreOffer) {
  const components = offer.components?.filter(component => component.name || component.source_text) || []
  if (components.length) {
    return components
      .map(component => (
        component.source_text
        || [component.duration_text, component.name].filter(Boolean).join('')
        || component.name
      ))
      .join(' + ')
  }
  if (offer.service_items?.length) return offer.service_items.join(' + ')
  return offer.source_text || offer.name
}

function offerMeta(offer: StoreOffer) {
  return [
    offer.price_text || offer.deal_price,
    offer.booking_rule || offer.usage_limits,
  ].filter(Boolean).join(' · ')
}

function storeLocationPreview(value?: string) {
  const text = String(value || '').trim()
  if (!text) return ''
  if (/(团购|套餐|价格|(?:\d+(?:\.\d+)?)\s*(?:元|块)|主要做|主推|传统推拿|按摩|精油|SPA|艾灸|热敷)/i.test(text)) {
    return '旧门店介绍里包含项目内容，请到门店设置中拆成独立团购项目。'
  }
  return text
}

function nextPathForRun(run: ReturnType<typeof useCreationRun>['run']) {
  if (!run) return ''
  if (isCreationRunSuccessStatus(run.status) && run.jobId) return `/jobs?play=${run.jobId}`
  const paths = creationStagePathsForRun(run)
  if (run.selectionConfirmed) return paths.production
  return paths.scripts
}

function runSummary(run: NonNullable<ReturnType<typeof useCreationRun>['run']>) {
  const templateRun = run.sourceType === 'template_gallery'
  if (isCreationRunSuccessStatus(run.status)) {
    return {
      title: '上次视频已经完成',
      detail: templateRun
        ? '可以直接查看成片，也可以结束这次记录后再试用模板。'
        : '可以直接查看成片，也可以结束这次记录后再生成一批。',
      action: '查看成片',
    }
  }
  if (isCreationRunFailedStatus(run.status)) {
    return {
      title: '上次制作没有完成',
      detail: run.error || '记录还在，可以查看原因或结束后重新开始。',
      action: '查看记录',
    }
  }
  if (isCreationRunAwaitingScript(run)) {
    return {
      title: templateRun ? '模板单稿已经写好' : '3 条脚本已经写好',
      detail: templateRun
        ? '继续确认这一稿的台词和粗分镜，再按提示补充三张真实门店素材。'
        : '继续选择其中一条，再按脚本挑选需要的人物和门店场景。',
      action: templateRun ? '继续确认单稿' : '继续选脚本',
    }
  }
  if (isCreationRunAwaitingAction(run)) {
    return {
      title: '上次制作还差一项准备',
      detail: run.requiredAction?.message || '处理完提示内容，就能从原进度继续。',
      action: '继续处理',
    }
  }
  return {
    title: run.selectionConfirmed
      ? '视频正在自动制作'
      : templateRun ? '模板单稿正在生成' : '3 条脚本正在生成',
    detail: '可以离开这个页面，系统会保存进度。',
    action: run.selectionConfirmed ? '查看制作进度' : '查看脚本进度',
  }
}

export function CampaignCreatePage({ me }: {
  me: MeResponse
  onMeChange: (me: MeResponse) => void
}) {
  const navigate = useNavigate()
  const location = useLocation()
  const [searchParams] = useSearchParams()
  const requestedSource = searchParams.get('source')?.trim() || ''
  const groupBuyWorkspaceMode = requestedSource === 'group-buy-workspace'
  const requestedGroupBuyMode = searchParams.get('mode')?.trim() || ''
  const groupBuyMode = requestedGroupBuyMode === 'massage-template'
    ? 'massage_template' as const
    : 'ai_co_create' as const
  const requestedGroupBuyStoreId = positiveQueryNumber(searchParams.get('storeId'))
  const requestedGroupBuyOfferId = positiveQueryNumber(searchParams.get('offerId'))
  const requestedGroupBuyOfferVersion = positiveQueryNumber(searchParams.get('offerVersion'))
  const requestedVoiceAssetId = positiveQueryNumber(searchParams.get('voiceAssetId'))
  const requestedPersonAssetId = positiveQueryNumber(searchParams.get('personAssetId'))
  const requestedRoomAssetId = positiveQueryNumber(searchParams.get('roomAssetId'))
  const autoLaunchGroupBuy = groupBuyWorkspaceMode && searchParams.get('launch') === '1'
  const templateRoute = location.pathname.startsWith('/templates/')
  const requestedTemplateId = searchParams.get('template')?.trim() || ''
  const requestedTemplateVersionId = searchParams.get('version')?.trim() || ''
  const galleryTemplateMode = isStoreAtmosphereTemplate(
    requestedTemplateId,
    requestedTemplateVersionId,
  )
  const unsupportedTemplateQuery = Boolean(
    (templateRoute || requestedTemplateId || requestedTemplateVersionId)
    && !galleryTemplateMode,
  )
  const [extra, setExtra] = useState(() => (
    groupBuyWorkspaceMode
      ? searchParams.get('brief')?.trim().slice(0, 300) || ''
      : ''
  ))
  const groupBuyLaunchAttemptedRef = useRef(false)
  const [groupBuyLaunchError, setGroupBuyLaunchError] = useState('')
  const [groupBuyLaunchRetryKey, setGroupBuyLaunchRetryKey] = useState(0)
  const [discarding, setDiscarding] = useState(false)
  const [offers, setOffers] = useState<StoreOffer[]>([])
  const [offersLoading, setOffersLoading] = useState(false)
  const [offersLoaded, setOffersLoaded] = useState(false)
  const [offersError, setOffersError] = useState('')
  const [selectedOfferId, setSelectedOfferId] = useState<number | null>(null)
  const [offerReloadKey, setOfferReloadKey] = useState(0)
  const [templateNotice, setTemplateNotice] = useState('')
  const [appliedTemplateId, setAppliedTemplateId] = useState<CreationTemplateId | null>(null)
  const [templateProjectName, setTemplateProjectName] = useState('')
  const [templateSellingPoint, setTemplateSellingPoint] = useState('')
  const [templateCtaText, setTemplateCtaText] = useState('')
  const [templateFactsConfirmed, setTemplateFactsConfirmed] = useState(false)
  const storeReady = hasStoreProfile(me)
  const creation = useCreationRun({
    storeId: me.store?.id,
    scopeKey: `user-${me.user.id}`,
    enabled: true,
  })
  const run = creation.run
  const selectedTemplatePath = galleryTemplateMode
    ? templateCreatePath({
        galleryTemplateId: requestedTemplateId,
        galleryTemplateVersionId: requestedTemplateVersionId,
      })
    : '/templates'
  const templateFlow = templateRoute || galleryTemplateMode
  const stagePaths = templateFlow
    ? templateCreationStagePaths(selectedTemplatePath)
    : defaultCreationStagePaths
  const storeSettingsPath = withReturnTo(
    '/store',
    templateFlow ? selectedTemplatePath : defaultCreationStagePaths.start,
  )
  const nonTerminalRun = Boolean(
    run
    && !isCreationRunSuccessStatus(run.status)
    && !isCreationRunFailedStatus(run.status),
  )
  const runInfo = useMemo(() => run ? runSummary(run) : null, [run])
  const selectedOffer = useMemo(
    () => offers.find(offer => offer.id === selectedOfferId) || null,
    [offers, selectedOfferId],
  )
  const templateStoreName = me.store?.name?.trim() || ''
  const templateCity = me.store?.city?.trim() || ''
  const templateProjectNameLength = textLength(templateProjectName)
  const templateSellingPointLength = textLength(templateSellingPoint)
  const templateCtaTextLength = textLength(templateCtaText)
  const templateFixedFactsValid = (
    textLength(templateStoreName) > 0
    && textLength(templateStoreName) <= 12
    && textLength(templateCity) > 0
    && textLength(templateCity) <= 10
  )
  const templateInputsValid = (
    Boolean(selectedOffer)
    && templateProjectNameLength > 0
    && templateProjectNameLength <= 14
    && templateSellingPointLength > 0
    && templateSellingPointLength <= 20
    && templateCtaTextLength > 0
    && templateCtaTextLength <= 12
    && templateFixedFactsValid
  )
  const templateSpokenCopy = templateInputsValid
    ? `在${templateCity}，走进${templateStoreName}，先看看真实环境。${templateProjectName.trim()}，${templateSellingPoint.trim()}。${templateCtaText.trim()}`
    : ''
  const busy = (
    creation.restoring
    || Boolean(creation.submittingMode)
    || discarding
  )
  const groupBuyContextError = !groupBuyWorkspaceMode
    ? ''
    : !['ai-cocreate', 'massage-template'].includes(requestedGroupBuyMode)
      ? '团购引流制作方式无效，请返回工作台重新选择。'
      : !requestedGroupBuyStoreId || requestedGroupBuyStoreId !== me.store?.id
        ? '当前门店已经变化，请返回团购引流工作台重新确认。'
        : !requestedGroupBuyOfferId
          ? '团购项目没有正确带入，请返回工作台重新确认。'
          : !requestedGroupBuyOfferVersion
            ? '团购资料版本缺失，请返回工作台重新确认。'
          : offersLoaded && !offers.some(offer => offer.id === requestedGroupBuyOfferId)
            ? '已确认的团购项目已失效，请返回工作台重新选择。'
            : offersLoaded && offers.some(offer => (
              offer.id === requestedGroupBuyOfferId
              && (offer.version || 1) !== requestedGroupBuyOfferVersion
            ))
              ? '团购资料在确认后发生了修改，请返回工作台重新确认。'
            : groupBuyMode === 'massage_template' && (
              !requestedVoiceAssetId
              || !requestedPersonAssetId
              || !requestedRoomAssetId
            )
              ? '自动模板的参考声音、店长图片或护理室图片不完整。'
              : ''
  const generationBlocked = (
    busy
    || offersLoading
    || !offersLoaded
    || Boolean(offersError)
    || Boolean(groupBuyContextError)
    || unsupportedTemplateQuery
    || (galleryTemplateMode && (!templateInputsValid || !templateFactsConfirmed))
  )
  const readinessError = creation.readinessError

  useEffect(() => {
    if (!galleryTemplateMode || templateRoute) return
    navigate(selectedTemplatePath, { replace: true })
  }, [galleryTemplateMode, navigate, selectedTemplatePath, templateRoute])

  useEffect(() => {
    if (!storeReady || !me.store?.id) {
      setOffers([])
      setSelectedOfferId(null)
      setOffersLoaded(false)
      setOffersLoading(false)
      return
    }
    const controller = new AbortController()
    setOffersLoading(true)
    setOffersLoaded(false)
    setOffersError('')
    setSelectedOfferId(null)
    void api<StoreOffersResponse>('/api/store-offers?status=active', {
      signal: controller.signal,
      cache: 'no-store',
    }).then(response => {
      if (controller.signal.aborted) return
      const nextOffers = Array.isArray(response.items) ? response.items : []
      setOffers(nextOffers)
      const savedDefault = Number(me.store?.default_offer_id || 0)
      const defaultOffer = (
        groupBuyWorkspaceMode
          ? nextOffers.find(offer => offer.id === requestedGroupBuyOfferId)
          : null
      ) || nextOffers.find(offer => offer.id === savedDefault) || nextOffers[0]
      setSelectedOfferId(defaultOffer?.id || null)
      setOffersLoaded(true)
    }).catch(reason => {
      if (controller.signal.aborted) return
      setOffersError(reason instanceof Error ? reason.message : '团购项目读取失败')
      setOffersLoaded(false)
    }).finally(() => {
      if (!controller.signal.aborted) setOffersLoading(false)
    })
    return () => controller.abort()
  }, [
    groupBuyWorkspaceMode,
    me.store?.default_offer_id,
    me.store?.id,
    offerReloadKey,
    requestedGroupBuyOfferId,
    storeReady,
  ])

  useEffect(() => {
    if (!galleryTemplateMode) return
    setTemplateProjectName(templateProjectNameCandidate(selectedOffer))
    setTemplateSellingPoint('')
    setTemplateCtaText('')
    setTemplateFactsConfirmed(false)
  }, [galleryTemplateMode, selectedOffer?.id])

  useEffect(() => {
    if (!storeReady || !offersLoaded) return
    void creation.loadReadiness({
      offerId: selectedOfferId,
      platform: 'douyin',
      contentMode: 'boss_talk',
      targetDuration: 15,
    })
  }, [
    creation.loadReadiness,
    offers.length,
    offersLoaded,
    selectedOfferId,
    storeReady,
  ])

  async function generate() {
    if (!storeReady || generationBlocked || nonTerminalRun) return null
    if (run) creation.dismissRun()
    const next = await creation.submit({
      raw_instruction: galleryTemplateMode
        ? templateGalleryInstruction()
        : baseInstruction(extra),
      store_brief: me.store?.script_brief || me.store?.description || '',
      ...(selectedOffer ? { offer_id: selectedOffer.id } : {}),
      ...(groupBuyWorkspaceMode ? {
        source_type: 'group_buy_workspace' as const,
        group_buy_mode: groupBuyMode,
        group_buy_store_id: requestedGroupBuyStoreId || undefined,
        group_buy_offer_version: requestedGroupBuyOfferVersion || undefined,
        ...(groupBuyMode === 'massage_template' ? {
          voice_asset_id: requestedVoiceAssetId || undefined,
          person_asset_id: requestedPersonAssetId || undefined,
          service_room_asset_id: requestedRoomAssetId || undefined,
        } : {}),
      } : {}),
      ...(galleryTemplateMode ? {
        source_type: 'template_gallery' as const,
        gallery_template_id: STORE_ATMOSPHERE_TEMPLATE_ID,
        gallery_template_version_id: STORE_ATMOSPHERE_TEMPLATE_VERSION_ID,
        template_inputs: {
          project_name: templateProjectName.trim(),
          project_selling_point: templateSellingPoint.trim(),
          cta_text: templateCtaText.trim(),
        },
      } : {}),
      platform: 'douyin',
      content_mode: 'boss_talk',
      target_duration: 15,
      max_video_coin_cost: 0,
      max_script_coin_cost: 0,
    }, 'scripts_first')
    if (next) navigate(stagePaths.scripts)
    return next
  }

  useEffect(() => {
    if (
      !autoLaunchGroupBuy
      || groupBuyLaunchAttemptedRef.current
      || !offersLoaded
      || generationBlocked
      || nonTerminalRun
      || selectedOfferId !== requestedGroupBuyOfferId
    ) return
    groupBuyLaunchAttemptedRef.current = true
    setGroupBuyLaunchError('')
    void generate()
      .then((next) => {
        if (!next) {
          setGroupBuyLaunchError('团购引流任务没有创建成功，请检查页面提示后重试。')
        }
      })
      .catch((reason) => {
        setGroupBuyLaunchError(
          reason instanceof Error ? reason.message : '团购引流任务创建失败，请重试。',
        )
      })
  }, [
    autoLaunchGroupBuy,
    generationBlocked,
    groupBuyLaunchRetryKey,
    nonTerminalRun,
    offersLoaded,
    requestedGroupBuyOfferId,
    selectedOfferId,
  ])

  function applyTemplate(templateId: CreationTemplateId) {
    setExtra(templateInstruction(
      templateId,
      me.store?.name?.trim() || '',
      selectedOffer?.name?.trim() || '',
    ))
    setAppliedTemplateId(templateId)
    const template = creationTemplates.find(item => item.id === templateId)
    setTemplateNotice(`已套用“${template?.title || '参考说法'}”，可以继续改上面的文字。`)
  }

  function changeOffer(nextOfferId: number | null) {
    setSelectedOfferId(nextOfferId)
    setTemplateFactsConfirmed(false)
    if (!appliedTemplateId) return
    const nextOffer = offers.find(offer => offer.id === nextOfferId)
    setExtra(templateInstruction(
      appliedTemplateId,
      me.store?.name?.trim() || '',
      nextOffer?.name?.trim() || '',
    ))
    const template = creationTemplates.find(item => item.id === appliedTemplateId)
    setTemplateNotice(`已按新项目更新“${template?.title || '参考说法'}”，可以继续修改。`)
  }

  async function discardRun() {
    if (!run || discarding) return
    if (!window.confirm('结束上一次记录并重新开始？已经生成的脚本会保留在历史数据中，但当前页面不再继续它。')) {
      return
    }
    setDiscarding(true)
    try {
      if (isCreationRunSuccessStatus(run.status) || isCreationRunFailedStatus(run.status)) {
        creation.dismissRun()
      } else {
        await creation.cancel()
      }
    } finally {
      setDiscarding(false)
    }
  }

  return (
    <div className="creation-page">
      <CreationStageNav
        current="start"
        scriptsAvailable={Boolean(run?.scripts.length)}
        productionAvailable={Boolean(run?.selectionConfirmed)}
        scriptVariant={templateFlow || run?.sourceType === 'template_gallery' ? 'single' : 'batch'}
        paths={stagePaths}
      />

      <header className="creation-page-header">
        <span>{galleryTemplateMode ? '模板同款 · 内测' : 'AI 引流脚本'}</span>
        <h2>{galleryTemplateMode ? '替换门店信息，生成同结构视频' : '告诉 AI，这次想做什么视频'}</h2>
        <p>
          {galleryTemplateMode
            ? '固定 15 秒、9:16、无真人、无 BGM 和镜头顺序；先复核会公开朗读的事实，再生成唯一一稿。'
            : '一句话就可以。不知道怎么说，就从下面的引流模板开始。'}
        </p>
      </header>

      {unsupportedTemplateQuery && (
        <section className="creation-alert" role="alert">
          <div>
            <b>这个模板版本暂时不可用</b>
            <span>当前页面不会带着未知模板创建任务，可以回模板广场重新选择。</span>
          </div>
          <Link className="btn btn-outline" to="/templates">返回模板广场</Link>
        </section>
      )}

      {(groupBuyContextError || groupBuyLaunchError) && (
        <section className="creation-alert" role="alert">
          <div>
            <b>团购引流信息需要重新确认</b>
            <span>{groupBuyContextError || groupBuyLaunchError}</span>
          </div>
          <div className="form-actions">
            {groupBuyLaunchError && !groupBuyContextError && (
              <button
                className="btn btn-primary"
                type="button"
                onClick={() => {
                  creation.clearError()
                  setGroupBuyLaunchError('')
                  groupBuyLaunchAttemptedRef.current = false
                  setGroupBuyLaunchRetryKey(current => current + 1)
                }}
              >
                重新提交
              </button>
            )}
            <Link className="btn btn-outline" to="/group-buy">返回团购引流</Link>
          </div>
        </section>
      )}

      {autoLaunchGroupBuy && !groupBuyContextError && !groupBuyLaunchError && !creation.error && !run && (
        <section className="creation-resume" aria-live="polite">
          <div>
            <small>团购引流工作台</small>
            <h3>正在带入已确认信息</h3>
            <p>门店、团购和制作方式确认无误后，会直接进入脚本共创。</p>
          </div>
        </section>
      )}

      {!storeReady ? (
        <section className="creation-setup" aria-labelledby="creation-setup-title">
          <small>第一次使用</small>
          <h3 id="creation-setup-title">先保存店名和城市</h3>
          <p>只需要两项基础信息。保存后可以逐个添加团购项目，位置与到店补充可以留空。</p>
          <Link className="btn btn-primary" to={storeSettingsPath}>去填写门店资料</Link>
        </section>
      ) : (
        <>
          <section className="creation-store-strip" aria-label="本次使用的门店资料">
            <div>
              <small>本次门店</small>
              <b>{me.store?.name}</b>
              <span>{me.store?.city}</span>
            </div>
            <p>
              {storeLocationPreview(
                me.store?.script_brief || me.store?.description,
              )
                || '暂未填写位置与到店补充，不影响选择团购项目和生成脚本。'}
            </p>
            <Link to={storeSettingsPath}>查看或修改</Link>
          </section>

          {run && runInfo && (
            <section className="creation-resume" aria-live="polite">
              <div>
                <small>已找到上次记录</small>
                <h3>{runInfo.title}</h3>
                <p>{runInfo.detail}</p>
              </div>
              <div className="creation-resume-actions">
                <button
                  className="btn btn-primary"
                  type="button"
                  onClick={() => navigate(nextPathForRun(run))}
                >
                  {runInfo.action}
                </button>
                <button
                  className="btn btn-ghost"
                  type="button"
                  disabled={discarding}
                  onClick={() => void discardRun()}
                >
                  {discarding ? '正在结束…' : '结束这次，重新生成'}
                </button>
              </div>
            </section>
          )}

          <section className="creation-launch creation-launch-simple">
            <section className="creation-prompt" aria-labelledby="creation-prompt-title">
              <div className="creation-prompt-heading">
                <div>
                  <h3 id="creation-prompt-title">{galleryTemplateMode ? '快速替换与确认' : '这次想做什么？'}</h3>
                  <p>
                    {galleryTemplateMode
                      ? '结构保持不变，只替换当前门店、项目和三项明确确认的文案。'
                      : '可以只说大概需求；不填也可以，AI 会直接推荐 3 个引流方向。'}
                  </p>
                </div>
                <span>{galleryTemplateMode ? '唯一一稿' : '只需一句话'}</span>
              </div>
              {galleryTemplateMode ? (
                <div className="creation-gallery-template-contract">
                  <div>
                    <small>已选模板</small>
                    <strong>15秒门店氛围与项目卖点</strong>
                    <p>门店外观 → 室内氛围 → 项目细节 → 室内收尾；15 秒、9:16、无真人、无 BGM。</p>
                  </div>
                  <Link to="/templates">换一个模板</Link>
                </div>
              ) : (
                <>
                  <textarea
                    className="textarea creation-prompt-textarea"
                    value={extra}
                    maxLength={300}
                    onChange={event => {
                      setExtra(event.target.value)
                      setTemplateNotice('')
                      setAppliedTemplateId(null)
                    }}
                    placeholder={'例如：给我做 3 条约15秒的同城引流视频，重点推上门催乳，开头要抓人，语气温柔一点，不要制造焦虑。'}
                    disabled={busy || nonTerminalRun}
                    aria-describedby="creation-prompt-help"
                  />
                  <div className="creation-prompt-meta" id="creation-prompt-help">
                    <span>{templateNotice || '门店名、项目和已确认卖点会自动引用。'}</span>
                    <small>{extra.length}/300</small>
                  </div>
                </>
              )}

              <div className="creation-source-line" aria-busy={offersLoading}>
                <div>
                  <small>{galleryTemplateMode ? '门店与城市' : '本次引用'}</small>
                  <strong>{me.store?.name}{galleryTemplateMode ? ` · ${me.store?.city}` : ''}</strong>
                </div>
                {offersLoading ? (
                  <span>正在读取项目…</span>
                ) : offersError ? (
                  <span className="is-error">{offersError}</span>
                ) : offers.length > 0 ? (
                  <label>
                    <span>主推项目</span>
                    <select
                      value={selectedOfferId || ''}
                      disabled={busy || nonTerminalRun}
                      onChange={event => changeOffer(Number(event.currentTarget.value) || null)}
                    >
                      {offers.map(offer => (
                        <option key={offer.id} value={offer.id}>{offer.name}</option>
                      ))}
                    </select>
                  </label>
                ) : (
                  <span>{galleryTemplateMode ? '模板必须先添加并选择一个团购项目' : '未选团购，将生成基础门店引流脚本'}</span>
                )}
                <Link to={storeSettingsPath}>管理门店资料</Link>
                {offersError && (
                  <button type="button" onClick={() => setOfferReloadKey(current => current + 1)}>
                    重新读取
                  </button>
                )}
              </div>
              {selectedOffer && (
                <p className="creation-source-preview">
                  {offerDescription(selectedOffer)}
                  {offerMeta(selectedOffer) ? ` · ${offerMeta(selectedOffer)}` : ''}
                </p>
              )}

              {galleryTemplateMode && (
                <div className="creation-template-quick-replace">
                  <div className="creation-template-input-grid">
                    <label>
                      <span>视频里的项目名称 <small>必填 · 最多 14 字</small></span>
                      <input
                        className="input"
                        value={templateProjectName}
                        disabled={busy || nonTerminalRun}
                        aria-invalid={templateProjectNameLength === 0 || templateProjectNameLength > 14}
                        onChange={event => {
                          setTemplateProjectName(event.target.value)
                          setTemplateFactsConfirmed(false)
                        }}
                        placeholder="填写愿意公开朗读的项目简称"
                      />
                      <small className={templateProjectNameLength > 14 ? 'is-error' : ''}>{templateProjectNameLength}/14 字，不会自动截断</small>
                    </label>
                    <label>
                      <span>项目卖点 <small>必填 · 最多 20 字</small></span>
                      <input
                        className="input"
                        value={templateSellingPoint}
                        disabled={busy || nonTerminalRun}
                        aria-invalid={templateSellingPointLength === 0 || templateSellingPointLength > 20}
                        onChange={event => {
                          setTemplateSellingPoint(event.target.value)
                          setTemplateFactsConfirmed(false)
                        }}
                        placeholder="填写一个可核实、愿意公开的卖点"
                      />
                      <small className={templateSellingPointLength > 20 ? 'is-error' : ''}>{templateSellingPointLength}/20 字，不会自动补写</small>
                    </label>
                    <label>
                      <span>结尾行动引导 <small>必填 · 最多 12 字</small></span>
                      <input
                        className="input"
                        value={templateCtaText}
                        disabled={busy || nonTerminalRun}
                        aria-invalid={templateCtaTextLength === 0 || templateCtaTextLength > 12}
                        onChange={event => {
                          setTemplateCtaText(event.target.value)
                          setTemplateFactsConfirmed(false)
                        }}
                        placeholder="例如：想了解可以提前预约"
                      />
                      <small className={templateCtaTextLength > 12 ? 'is-error' : ''}>{templateCtaTextLength}/12 字，不使用系统默认 CTA</small>
                    </label>
                  </div>

                  <section className="creation-template-fact-review" aria-labelledby="template-fact-review-title">
                    <div>
                      <small>生成前复核</small>
                      <h4 id="template-fact-review-title">这些内容会锁定进本次模板任务</h4>
                    </div>
                    <dl>
                      <div><dt>门店</dt><dd>{templateStoreName || '未填写'}{textLength(templateStoreName) > 12 && <em>超过 12 字，请先修改</em>}</dd></div>
                      <div><dt>城市</dt><dd>{templateCity || '未填写'}{textLength(templateCity) > 10 && <em>超过 10 字，请先修改</em>}</dd></div>
                      <div><dt>项目</dt><dd>{templateProjectName.trim() || '待填写'}</dd></div>
                      <div><dt>卖点</dt><dd>{templateSellingPoint.trim() || '待填写'}</dd></div>
                      <div><dt>行动引导</dt><dd>{templateCtaText.trim() || '待填写'}</dd></div>
                    </dl>
                    <div className="creation-template-spoken-copy">
                      <small>完整画外音</small>
                      <p>{templateSpokenCopy || '补齐并修正上面的内容后，这里会逐字显示本次完整画外音；系统不会自动补写卖点或行动引导。'}</p>
                    </div>
                    <label className="creation-template-confirmation">
                      <input
                        type="checkbox"
                        checked={templateFactsConfirmed}
                        disabled={!templateInputsValid || busy || nonTerminalRun}
                        onChange={event => setTemplateFactsConfirmed(event.currentTarget.checked)}
                      />
                      <span>我已核对以上门店、城市、项目、卖点、行动引导和完整画外音，同意按这些事实生成。</span>
                    </label>
                  </section>
                </div>
              )}
            </section>

            {!galleryTemplateMode && <section className="creation-template-library" aria-labelledby="creation-template-title">
              <div className="creation-template-heading">
                <div>
                  <h3 id="creation-template-title">不知道怎么说？参考这些写法</h3>
                  <p>点击后会带入上面的输入框，你可以再修改。</p>
                </div>
              </div>
              <div className="creation-template-list">
                {creationTemplates.map((template, index) => (
                  <article
                    className={`creation-template${index === 0 ? ' is-primary' : ''}`}
                    key={template.id}
                  >
                    <div className="creation-template-copy">
                      <span>{template.label}</span>
                      <h4>{template.title}</h4>
                      <p>{template.description}</p>
                      {index === 0 && (
                        <blockquote>
                          “前3秒先用具体痛点或反常识抓住附近顾客，再说清门店价值和到店理由。”
                        </blockquote>
                      )}
                    </div>
                    <button
                      type="button"
                      className={index === 0 ? 'btn btn-primary' : 'btn btn-outline'}
                      disabled={busy || nonTerminalRun}
                      onClick={() => applyTemplate(template.id)}
                    >
                      使用这个写法
                    </button>
                  </article>
                ))}
              </div>
            </section>}

            {(creation.error || readinessError) && (
              <div className="creation-alert" role="alert">
                <div>
                  <b>暂时没能继续</b>
                  <span>{creation.error || readinessError}</span>
                </div>
                {creation.error && /(本机|提交结果|恢复)/.test(creation.error) && (
                  <button className="btn btn-outline" type="button" onClick={() => void creation.recover()}>
                    恢复任务
                  </button>
                )}
              </div>
            )}

            <button
              type="button"
              className="btn btn-primary creation-generate"
              disabled={generationBlocked || nonTerminalRun}
              onClick={() => void generate()}
            >
              {galleryTemplateMode
                ? creation.submittingMode
                  ? '正在准备模板单稿…'
                  : !selectedOffer
                    ? '请先添加并选择团购项目'
                    : !templateFixedFactsValid
                      ? '请先修正门店与城市'
                      : templateProjectNameLength === 0 || templateSellingPointLength === 0 || templateCtaTextLength === 0
                        ? '请补齐项目名称、卖点和行动引导'
                        : templateProjectNameLength > 14 || templateSellingPointLength > 20 || templateCtaTextLength > 12
                          ? '请修正超出字数的内容'
                          : !templateFactsConfirmed
                            ? '请先确认生成事实和完整口播'
                            : '按这个模板生成唯一一稿'
                : creation.submittingMode
                  ? '正在开始写 3 条脚本…'
                  : extra.trim()
                    ? '按这个需求生成 3 条脚本'
                    : 'AI 帮我推荐 3 条引流脚本'}
            </button>
            <p className="creation-generate-note">
              {galleryTemplateMode
                ? '点击后仍会创建一条现有创作任务；下一步只确认唯一一稿，不会另开一套模板生成流程。'
                : selectedOffer
                ? `本次会引用“${selectedOffer.name}”的已确认信息；脚本满意后再生成视频。`
                : '本次为基础门店引流，不会加入任何团购价格、时长或套餐事实。'}
            </p>
          </section>
        </>
      )}
    </div>
  )
}
