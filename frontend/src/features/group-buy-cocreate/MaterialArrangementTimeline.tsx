import type { CSSProperties } from 'react'
import type { Asset } from '../resources/types'
import type {
  CoCreateExecutionSegment,
  CoCreateMaterialArrangementSegment,
} from './types'

const FIT_DURATION_SECONDS = 20
const PIXELS_PER_SECOND = 24

function seconds(value: number) {
  return Number.isInteger(value) ? String(value) : value.toFixed(1)
}

function selectedAssetName(assets: Asset[], assetId: number | null | undefined) {
  if (!assetId) return ''
  return assets.find(asset => asset.id === assetId)?.name || `素材 #${assetId}`
}

export function MaterialArrangementTimeline({
  totalDuration,
  segments,
  executionSegments,
  assets,
  sceneSelections,
  personName,
  voiceName,
  onOpenSegment,
}: {
  totalDuration: number
  segments: CoCreateMaterialArrangementSegment[]
  executionSegments: CoCreateExecutionSegment[]
  assets: Asset[]
  sceneSelections: Record<number, number | 'none' | null>
  personName: string
  voiceName: string
  onOpenSegment: (segmentIndex: number) => void
}) {
  const safeDuration = Math.max(1, totalDuration)
  const columnTemplate = segments
    .map(segment => `${Math.max(1, segment.duration_seconds)}fr`)
    .join(' ')
  const trackMinimumWidth = safeDuration > FIT_DURATION_SECONDS
    ? Math.ceil(safeDuration * PIXELS_PER_SECOND)
    : 560
  const style = {
    '--gcc-arrangement-columns': columnTemplate || '1fr',
    '--gcc-arrangement-track-min': `${trackMinimumWidth}px`,
  } as CSSProperties

  return (
    <div
      className="gcc-arrangement-timeline__scroller"
      role="region"
      aria-label="人物、声音和场景使用时间轴，可左右滑动或使用方向键查看"
      tabIndex={0}
      onKeyDown={(event) => {
        if (event.target !== event.currentTarget) return
        const scroller = event.currentTarget
        let nextScrollLeft: number | undefined
        if (event.key === 'ArrowLeft') nextScrollLeft = scroller.scrollLeft - 96
        if (event.key === 'ArrowRight') nextScrollLeft = scroller.scrollLeft + 96
        if (event.key === 'Home') nextScrollLeft = 0
        if (event.key === 'End') nextScrollLeft = scroller.scrollWidth - scroller.clientWidth
        if (nextScrollLeft === undefined) return
        event.preventDefault()
        const reducedMotion = typeof window.matchMedia === 'function'
          && window.matchMedia('(prefers-reduced-motion: reduce)').matches
        scroller.scrollTo({
          left: Math.max(0, nextScrollLeft),
          behavior: reducedMotion ? 'auto' : 'smooth',
        })
      }}
    >
      <div className="gcc-arrangement-timeline__canvas" style={style}>
        <div className="gcc-arrangement-timeline__row gcc-arrangement-timeline__scale">
          <b className="gcc-arrangement-timeline__label">时间</b>
          <div className="gcc-arrangement-timeline__track" aria-hidden="true">
            {segments.map(segment => (
              <span key={segment.segment_index}>{seconds(segment.start_seconds)}秒</span>
            ))}
            <span className="is-end">{seconds(totalDuration)}秒</span>
          </div>
        </div>

        <div className="gcc-arrangement-timeline__row">
          <b className="gcc-arrangement-timeline__label">人物</b>
          <div className="gcc-arrangement-timeline__track">
            {segments.map(segment => {
              const onScreen = segment.person_usage === 'on_screen'
              return (
                <span
                  key={segment.segment_index}
                  className={`gcc-arrangement-timeline__block is-person${onScreen ? '' : ' is-muted'}`}
                >
                  <small>片段 {segment.segment_index}</small>
                  <strong>{onScreen ? personName || '待选择人物' : '人物不出镜'}</strong>
                </span>
              )
            })}
          </div>
        </div>

        <div className="gcc-arrangement-timeline__row">
          <b className="gcc-arrangement-timeline__label">声音</b>
          <div className="gcc-arrangement-timeline__track">
            {segments.map((segment, index) => {
              const hasDialogue = Boolean(executionSegments[index]?.dialogue.trim())
              return (
                <span
                  key={segment.segment_index}
                  className={`gcc-arrangement-timeline__block is-voice${hasDialogue ? '' : ' is-muted'}`}
                >
                  <small>{hasDialogue ? '口播' : '无口播'}</small>
                  <strong>{hasDialogue ? voiceName || '待选择声音' : '保留环境声'}</strong>
                </span>
              )
            })}
          </div>
        </div>

        <div className="gcc-arrangement-timeline__row">
          <b className="gcc-arrangement-timeline__label">场景</b>
          <div className="gcc-arrangement-timeline__track">
            {segments.map(segment => {
              const selection = sceneSelections[segment.segment_index]
              const noSceneReference = selection === 'none'
              const assetName = selectedAssetName(
                assets,
                typeof selection === 'number' ? selection : null,
              )
              const sceneRequired = segment.scene_assignment.required
              const sceneLabel = !sceneRequired
                ? '本段不需要主场景'
                : noSceneReference
                  ? '无场景参考图'
                  : assetName || '待选择场景'
              return (
                <button
                  key={segment.segment_index}
                  type="button"
                  className={`gcc-arrangement-timeline__block is-scene${assetName || noSceneReference || !sceneRequired ? '' : ' is-missing'}${sceneRequired ? '' : ' is-muted'}${noSceneReference ? ' is-no-reference' : ''}`}
                  aria-label={`片段 ${segment.segment_index}，${seconds(segment.start_seconds)} 到 ${seconds(segment.end_seconds)} 秒，${sceneLabel}，前往查看`}
                  onClick={() => onOpenSegment(segment.segment_index)}
                >
                  <small>{seconds(segment.start_seconds)}–{seconds(segment.end_seconds)} 秒</small>
                  <strong>{sceneLabel}</strong>
                </button>
              )
            })}
          </div>
        </div>
      </div>
    </div>
  )
}
