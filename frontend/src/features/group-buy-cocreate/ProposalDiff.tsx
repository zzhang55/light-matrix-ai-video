import { useState } from 'react'
import type {
  CoCreateApplySection,
  CoCreateDialogueSegment,
  CoCreateRevision,
  CoCreateVisualBeat,
} from './types'

export type ProposalDiffKind = 'modified' | 'added' | 'removed'

export interface ProposalFieldDiff {
  label: string
  before?: string
  after?: string
}

export interface ProposalDiffItem {
  key: string
  title: string
  kind: ProposalDiffKind
  timeContext?: string
  fields: ProposalFieldDiff[]
}

export interface ProposalSectionDiff {
  section: CoCreateApplySection
  label: string
  items: ProposalDiffItem[]
}

export interface ProposalDiffData {
  sections: ProposalSectionDiff[]
  changedSections: CoCreateApplySection[]
  changeCount: number
}

interface TimelinePair<T> {
  before?: T
  after?: T
  beforeIndex: number
  afterIndex: number
}

const sectionOrder: CoCreateApplySection[] = ['visual', 'dialogue', 'meta']
const visibleSectionOrder: CoCreateApplySection[] = ['meta', 'visual', 'dialogue']
const COLLAPSED_ITEM_LIMIT = 4

const sectionLabels: Record<CoCreateApplySection, string> = {
  dialogue: '口播',
  visual: '画面',
  meta: '标题与时长',
}

const kindLabels: Record<ProposalDiffKind, string> = {
  modified: '修改',
  added: '新增',
  removed: '删除',
}

function stableValue(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(stableValue).join(',')}]`
  if (value && typeof value === 'object') {
    const source = value as Record<string, unknown>
    return `{${Object.keys(source).sort().map(key => `${JSON.stringify(key)}:${stableValue(source[key])}`).join(',')}}`
  }
  return JSON.stringify(value) ?? 'undefined'
}

function formatSecond(value: number) {
  return Number.isInteger(value) ? String(value) : value.toFixed(1)
}

function timeText(start: number, end: number) {
  return `${formatSecond(start)}–${formatSecond(end)} 秒`
}

function shownText(value: unknown) {
  const content = String(value ?? '').trim()
  return content || '未设置'
}

function readableRole(role: string) {
  const normalized = role.trim().toLowerCase()
  if (!normalized) return ''
  if (/[一-鿿]/.test(role)) return role.trim()
  if (/storefront|facade|exterior/.test(normalized)) return '门店外观'
  if (/manager|owner|portrait/.test(normalized)) return '店长形象'
  if (/staff|person|character/.test(normalized)) return '员工或人物形象'
  if (/service_detail|service_action/.test(normalized)) return '服务过程细节'
  if (/treatment|service_room|room/.test(normalized)) return '服务空间'
  if (/interior|environment/.test(normalized)) return '门店内景'
  if (/product|equipment|device|item/.test(normalized)) return '项目用品或仪器'
  if (/voice|audio|speaker/.test(normalized)) return '声音素材'
  if (/logo|brand/.test(normalized)) return '品牌标识'
  if (/store|scene/.test(normalized)) return '门店场景'
  return role.replaceAll('_', ' ')
}

function roleListText(roles: string[] | undefined) {
  const labels = Array.from(new Set((roles || []).map(readableRole).filter(Boolean)))
    .sort((left, right) => left.localeCompare(right, 'zh-CN'))
  return labels.length ? labels.join('、') : '未指定'
}

function normalizedRoleSet(roles: string[] | undefined) {
  return Array.from(new Set((roles || []).map(role => role.trim().toLowerCase()).filter(Boolean)))
    .sort((left, right) => left.localeCompare(right))
}

function readableRequirementKey(key: string) {
  const normalized = key.trim().toLowerCase()
  const known: Record<string, string> = {
    required_asset_roles: '必要素材',
    optional_asset_roles: '可选素材',
    store_scene: '门店场景',
    store_exterior: '门店外观',
    store_interior: '门店内景',
    service_detail: '服务过程',
    product: '项目用品',
    equipment: '项目仪器',
    person: '人物参考',
    character: '人物参考',
    voice: '声音素材',
    reference_audio: '声音素材',
  }
  return known[normalized] || key.replaceAll('_', ' ')
}

function readableRequirementValue(value: unknown): string {
  if (value == null || value === '') return '无'
  if (typeof value === 'boolean') return value ? '需要' : '不需要'
  if (typeof value === 'string') return readableRole(value)
  if (typeof value === 'number') return String(value)
  if (Array.isArray(value)) {
    const items = value.map(readableRequirementValue).filter(Boolean)
    return items.length ? items.join('、') : '无'
  }
  if (typeof value === 'object') {
    const items = Object.entries(value as Record<string, unknown>)
      .filter(([, item]) => item != null && item !== '' && item !== false)
      .sort(([left], [right]) => left.localeCompare(right))
      .map(([key, item]) => `${readableRequirementKey(key)}：${readableRequirementValue(item)}`)
    return items.length ? items.join('；') : '无额外要求'
  }
  return String(value)
}

function timeOverlap(
  left: { start: number; end: number },
  right: { start: number; end: number },
) {
  const overlap = Math.max(0, Math.min(left.end, right.end) - Math.max(left.start, right.start))
  const span = Math.max(1, Math.max(left.end, right.end) - Math.min(left.start, right.start))
  return overlap / span
}

function matchTimelineItems<T extends { start: number; end: number }>(
  before: T[],
  after: T[],
  getId: (item: T) => string,
): TimelinePair<T>[] {
  const pairs: TimelinePair<T>[] = []
  const usedBefore = new Set<number>()
  const usedAfter = new Set<number>()
  const allowIndexFallback = before.length === after.length

  before.forEach((item, beforeIndex) => {
    const id = getId(item).trim()
    if (!id) return
    const afterIndex = after.findIndex((candidate, index) => (
      !usedAfter.has(index) && getId(candidate).trim() === id
    ))
    if (afterIndex < 0) return
    usedBefore.add(beforeIndex)
    usedAfter.add(afterIndex)
    pairs.push({ before: item, after: after[afterIndex], beforeIndex, afterIndex })
  })

  const candidates: Array<{ beforeIndex: number; afterIndex: number; score: number }> = []
  before.forEach((left, beforeIndex) => {
    if (usedBefore.has(beforeIndex)) return
    after.forEach((right, afterIndex) => {
      if (usedAfter.has(afterIndex)) return
      const overlap = timeOverlap(left, right)
      const hasEnoughOverlap = overlap >= .2
      const sameRange = left.start === right.start && left.end === right.end
      const sameIndex = beforeIndex === afterIndex
      const score = overlap * 100 + (sameRange ? 50 : 0) + (sameIndex ? 18 : 0)
        - Math.abs(beforeIndex - afterIndex) * 2
      if (hasEnoughOverlap || (allowIndexFallback && sameIndex)) {
        candidates.push({ beforeIndex, afterIndex, score })
      }
    })
  })
  candidates.sort((left, right) => right.score - left.score)
  candidates.forEach(({ beforeIndex, afterIndex }) => {
    if (usedBefore.has(beforeIndex) || usedAfter.has(afterIndex)) return
    usedBefore.add(beforeIndex)
    usedAfter.add(afterIndex)
    pairs.push({
      before: before[beforeIndex],
      after: after[afterIndex],
      beforeIndex,
      afterIndex,
    })
  })

  const remainingBefore = before.map((_, index) => index).filter(index => !usedBefore.has(index))
  const remainingAfter = after.map((_, index) => index).filter(index => !usedAfter.has(index))
  if (allowIndexFallback && remainingBefore.length === remainingAfter.length) {
    remainingBefore.forEach((beforeIndex, index) => {
      const afterIndex = remainingAfter[index]
      usedBefore.add(beforeIndex)
      usedAfter.add(afterIndex)
      pairs.push({
        before: before[beforeIndex],
        after: after[afterIndex],
        beforeIndex,
        afterIndex,
      })
    })
  }

  before.forEach((item, beforeIndex) => {
    if (!usedBefore.has(beforeIndex)) {
      pairs.push({ before: item, beforeIndex, afterIndex: -1 })
    }
  })
  after.forEach((item, afterIndex) => {
    if (!usedAfter.has(afterIndex)) {
      pairs.push({ after: item, beforeIndex: -1, afterIndex })
    }
  })

  return pairs.sort((left, right) => {
    const leftStart = left.after?.start ?? left.before?.start ?? 0
    const rightStart = right.after?.start ?? right.before?.start ?? 0
    if (leftStart !== rightStart) return leftStart - rightStart
    const leftIndex = left.afterIndex >= 0 ? left.afterIndex : left.beforeIndex
    const rightIndex = right.afterIndex >= 0 ? right.afterIndex : right.beforeIndex
    return leftIndex - rightIndex
  })
}

function dialogueDiffs(
  before: CoCreateDialogueSegment[],
  after: CoCreateDialogueSegment[],
): ProposalDiffItem[] {
  return matchTimelineItems(before, after, item => item.segment_id).flatMap((pair, pairIndex) => {
    const previous = pair.before
    const next = pair.after
    const kind: ProposalDiffKind = previous && next ? 'modified' : previous ? 'removed' : 'added'
    const displayIndex = (pair.afterIndex >= 0 ? pair.afterIndex : pair.beforeIndex) + 1
    const fields: ProposalFieldDiff[] = []
    if (!previous || !next || previous.start !== next.start || previous.end !== next.end) {
      fields.push({
        label: '出现时间',
        before: previous ? timeText(previous.start, previous.end) : undefined,
        after: next ? timeText(next.start, next.end) : undefined,
      })
    }
    if (!previous || !next || previous.exact_text !== next.exact_text) {
      fields.push({
        label: '口播内容',
        before: previous ? shownText(previous.exact_text) : undefined,
        after: next ? shownText(next.exact_text) : undefined,
      })
    }
    if (!previous || !next || shownText(previous.speaker_role) !== shownText(next.speaker_role)) {
      if (previous?.speaker_role || next?.speaker_role) {
        fields.push({
          label: '说话人',
          before: previous ? shownText(previous.speaker_role) : undefined,
          after: next ? shownText(next.speaker_role) : undefined,
        })
      }
    }
    if (previous && next && shownText(previous.label) !== shownText(next.label)) {
      fields.push({
        label: '段落名称',
        before: shownText(previous.label),
        after: shownText(next.label),
      })
    }
    if (previous && next && pair.beforeIndex !== pair.afterIndex) {
      fields.push({
        label: '顺序',
        before: `第 ${pair.beforeIndex + 1} 段`,
        after: `第 ${pair.afterIndex + 1} 段`,
      })
    }
    if (!fields.length) return []
    const timeContext = previous && next
      && previous.start === next.start
      && previous.end === next.end
      ? timeText(next.start, next.end)
      : undefined
    return [{
      key: `dialogue-${previous?.segment_id || 'none'}-${next?.segment_id || 'none'}-${pairIndex}`,
      title: `${kind === 'added' ? '新增' : kind === 'removed' ? '删除' : ''}口播第 ${displayIndex} 段`,
      kind,
      timeContext,
      fields,
    }]
  })
}

function visualDiffs(before: CoCreateRevision, after: CoCreateRevision): ProposalDiffItem[] {
  const beatItems = matchTimelineItems(
    before.visual_beats || [],
    after.visual_beats || [],
    item => item.id,
  ).flatMap((pair, pairIndex): ProposalDiffItem[] => {
    const previous = pair.before
    const next = pair.after
    const kind: ProposalDiffKind = previous && next ? 'modified' : previous ? 'removed' : 'added'
    const displayIndex = (pair.afterIndex >= 0 ? pair.afterIndex : pair.beforeIndex) + 1
    const fields: ProposalFieldDiff[] = []
    if (!previous || !next || previous.start !== next.start || previous.end !== next.end) {
      fields.push({
        label: '画面时间',
        before: previous ? timeText(previous.start, previous.end) : undefined,
        after: next ? timeText(next.start, next.end) : undefined,
      })
    }
    const values: Array<[string, keyof CoCreateVisualBeat]> = [
      ['画面名称', 'title'],
      ['画面内容', 'visual'],
      ['人物动作', 'action'],
      ['运镜方式', 'camera'],
    ]
    values.forEach(([label, key]) => {
      if (!previous || !next || shownText(previous[key]) !== shownText(next[key])) {
        fields.push({
          label,
          before: previous ? shownText(previous[key]) : undefined,
          after: next ? shownText(next[key]) : undefined,
        })
      }
    })
    const previousRoleKeys = normalizedRoleSet(previous?.reference_roles)
    const nextRoleKeys = normalizedRoleSet(next?.reference_roles)
    if (
      (!previous || !next || stableValue(previousRoleKeys) !== stableValue(nextRoleKeys))
      && (previousRoleKeys.length || nextRoleKeys.length)
    ) {
      fields.push({
        label: '参考素材',
        before: previous ? roleListText(previous.reference_roles) : undefined,
        after: next ? roleListText(next.reference_roles) : undefined,
      })
    }
    if (previous && next && pair.beforeIndex !== pair.afterIndex) {
      fields.push({
        label: '顺序',
        before: `第 ${pair.beforeIndex + 1} 个画面`,
        after: `第 ${pair.afterIndex + 1} 个画面`,
      })
    }
    if (!fields.length) return []
    const timeContext = previous && next
      && previous.start === next.start
      && previous.end === next.end
      ? timeText(next.start, next.end)
      : undefined
    const orientationTitle = next?.title || previous?.title || ''
    return [{
      key: `visual-${previous?.id || 'none'}-${next?.id || 'none'}-${pairIndex}`,
      title: `${kind === 'added' ? '新增' : kind === 'removed' ? '删除' : ''}画面 ${displayIndex}${orientationTitle ? ` · ${orientationTitle}` : ''}`,
      kind,
      timeContext,
      fields,
    }]
  })

  const settingFields: ProposalFieldDiff[] = []
  if ((before.visual_brief || '') !== (after.visual_brief || '')) {
    settingFields.push({
      label: '整体画面方向',
      before: shownText(before.visual_brief),
      after: shownText(after.visual_brief),
    })
  }
  if (stableValue(before.asset_requirements || {}) !== stableValue(after.asset_requirements || {})) {
    settingFields.push({
      label: '素材要求',
      before: readableRequirementValue(before.asset_requirements || {}),
      after: readableRequirementValue(after.asset_requirements || {}),
    })
  }
  if (settingFields.length) {
    beatItems.push({
      key: 'visual-settings',
      title: '其他画面设置',
      kind: 'modified',
      fields: settingFields,
    })
  }
  return beatItems
}

function metaDiffs(before: CoCreateRevision, after: CoCreateRevision): ProposalDiffItem[] {
  const items: ProposalDiffItem[] = []
  if (shownText(before.title) !== shownText(after.title)) {
    items.push({
      key: 'meta-title',
      title: '脚本标题',
      kind: 'modified',
      fields: [{
        label: '标题',
        before: shownText(before.title),
        after: shownText(after.title),
      }],
    })
  }
  if (before.target_duration !== after.target_duration) {
    items.push({
      key: 'meta-duration',
      title: '总时长',
      kind: 'modified',
      fields: [{
        label: '时长',
        before: `${formatSecond(before.target_duration)} 秒`,
        after: `${formatSecond(after.target_duration)} 秒`,
      }],
    })
  }
  return items
}

export function buildProposalDiff(
  current: CoCreateRevision | null | undefined,
  pending: CoCreateRevision | null | undefined,
): ProposalDiffData {
  if (
    !current
    || !pending
    || pending.status !== 'pending'
    || Number(pending.parent_revision) !== Number(current.revision)
  ) {
    return { sections: [], changedSections: [], changeCount: 0 }
  }
  const bySection: Record<CoCreateApplySection, ProposalDiffItem[]> = {
    meta: metaDiffs(current, pending),
    dialogue: dialogueDiffs(current.dialogue_segments || [], pending.dialogue_segments || []),
    visual: visualDiffs(current, pending),
  }
  const sections = visibleSectionOrder
    .map(section => ({ section, label: sectionLabels[section], items: bySection[section] }))
    .filter(section => section.items.length > 0)
  const changedSections = sectionOrder.filter(section => bySection[section].length > 0)
  return {
    sections,
    changedSections,
    changeCount: sections.reduce((total, section) => total + section.items.length, 0),
  }
}

function DiffVersion({
  label,
  values,
  tone,
}: {
  label: string
  values: Array<{ label: string; value: string }>
  tone: 'before' | 'after' | 'removed'
}) {
  return (
    <div className={`gcc-proposal-diff__version gcc-proposal-diff__version--${tone}`}>
      <small>{label}</small>
      <dl>
        {values.map((field, index) => (
          <div key={`${field.label}-${index}`}>
            <dt>{field.label}</dt>
            <dd>{field.value}</dd>
          </div>
        ))}
      </dl>
    </div>
  )
}

function DiffItem({ item }: { item: ProposalDiffItem }) {
  const beforeValues = item.fields.flatMap(field => (
    field.before == null ? [] : [{ label: field.label, value: field.before }]
  ))
  const afterValues = item.fields.flatMap(field => (
    field.after == null ? [] : [{ label: field.label, value: field.after }]
  ))
  return (
    <article className={`gcc-proposal-diff__item is-${item.kind}`}>
      <header>
        <div>
          <b>{item.title}</b>
          {item.timeContext && <small>{item.timeContext}</small>}
        </div>
        <span>{kindLabels[item.kind]}</span>
      </header>
      <div className={`gcc-proposal-diff__versions${beforeValues.length > 0 && afterValues.length > 0 ? ' is-comparison' : ''}`}>
        {beforeValues.length > 0 && (
          <DiffVersion
            label={item.kind === 'removed' ? '将删除' : '原来'}
            values={beforeValues}
            tone={item.kind === 'removed' ? 'removed' : 'before'}
          />
        )}
        {beforeValues.length > 0 && afterValues.length > 0 && (
          <span className="gcc-proposal-diff__arrow" aria-hidden="true" />
        )}
        {afterValues.length > 0 && (
          <DiffVersion
            label={item.kind === 'added' ? '新增内容' : 'AI 建议'}
            values={afterValues}
            tone="after"
          />
        )}
      </div>
    </article>
  )
}

export function InlineProposalReviewSection({
  id,
  diff,
  selected,
  controlsDisabled,
  timelineRequired,
  onToggle,
}: {
  id: string
  diff: ProposalSectionDiff
  selected: boolean
  controlsDisabled: boolean
  timelineRequired: boolean
  onToggle: (checked: boolean) => void
}) {
  const [expanded, setExpanded] = useState(false)
  const visibleItems = expanded ? diff.items : diff.items.slice(0, COLLAPSED_ITEM_LIMIT)
  const hiddenCount = diff.items.length - visibleItems.length
  const headingId = `${id}-heading`

  return (
    <section
      id={id}
      className={`gcc-inline-review${selected ? ' is-selected' : ' is-unselected'}`}
      aria-labelledby={headingId}
      tabIndex={-1}
    >
      <header className="gcc-inline-review__head">
        <label>
          <input
            type="checkbox"
            checked={selected}
            disabled={controlsDisabled || timelineRequired}
            onChange={event => onToggle(event.target.checked)}
          />
          <span>
            <small>AI 建议修改</small>
            <b id={headingId}>{diff.label} · {diff.items.length} 处</b>
          </span>
        </label>
        <em>{timelineRequired ? '随时间线同步' : selected ? '将同步' : '保留当前'}</em>
      </header>

      <div className="gcc-inline-review__items">
        {visibleItems.map(item => <DiffItem item={item} key={item.key} />)}
      </div>

      {(hiddenCount > 0 || expanded) && diff.items.length > COLLAPSED_ITEM_LIMIT && (
        <button
          type="button"
          className="gcc-inline-review__expand"
          aria-expanded={expanded}
          onClick={() => setExpanded(value => !value)}
        >
          {expanded ? '收起部分修改' : `再看其余 ${hiddenCount} 处修改`}
        </button>
      )}
    </section>
  )
}

function ProposalDiffSection({
  diff,
  selected,
  controlsDisabled,
  timelineRequired,
  onToggle,
}: {
  diff: ProposalSectionDiff
  selected: boolean
  controlsDisabled: boolean
  timelineRequired: boolean
  onToggle: (checked: boolean) => void
}) {
  const [expanded, setExpanded] = useState(false)
  const visibleItems = expanded ? diff.items : diff.items.slice(0, COLLAPSED_ITEM_LIMIT)
  const hiddenCount = diff.items.length - visibleItems.length
  return (
    <section className={`gcc-proposal-diff__section${selected ? ' is-selected' : ' is-unselected'}`}>
      <div className="gcc-proposal-diff__selector">
        <label>
          <input
            type="checkbox"
            checked={selected}
            disabled={controlsDisabled || timelineRequired}
            onChange={event => onToggle(event.target.checked)}
          />
          <span>
            <b>{diff.label}</b>
            <small>{diff.items.length} 处具体变化</small>
          </span>
        </label>
        <em>{timelineRequired ? '随时间线同步' : selected ? '将同步' : '不同步'}</em>
      </div>
      <div className="gcc-proposal-diff__items">
        {visibleItems.map(item => <DiffItem item={item} key={item.key} />)}
      </div>
      {(hiddenCount > 0 || expanded) && diff.items.length > COLLAPSED_ITEM_LIMIT && (
        <button
          type="button"
          className="gcc-proposal-diff__expand"
          aria-expanded={expanded}
          onClick={() => setExpanded(value => !value)}
        >
          {expanded ? '收起部分修改' : `展开其余 ${hiddenCount} 处修改`}
        </button>
      )}
    </section>
  )
}

export function ProposalDiff({
  data,
  selectedSections,
  controlsDisabled,
  metaRequiredByTimeline,
  onToggle,
}: {
  data: ProposalDiffData
  selectedSections: CoCreateApplySection[]
  controlsDisabled: boolean
  metaRequiredByTimeline: boolean
  onToggle: (section: CoCreateApplySection, checked: boolean) => void
}) {
  if (!data.sections.length) return null
  return (
    <fieldset className="gcc-proposal-diff">
      <legend className="gcc-visually-hidden">选择要同步到左侧的修改</legend>
      {data.sections.map(diff => (
        <ProposalDiffSection
          key={diff.section}
          diff={diff}
          selected={selectedSections.includes(diff.section)}
          controlsDisabled={controlsDisabled}
          timelineRequired={diff.section === 'meta' && metaRequiredByTimeline}
          onToggle={checked => onToggle(diff.section, checked)}
        />
      ))}
    </fieldset>
  )
}
