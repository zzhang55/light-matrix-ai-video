import { useEffect, useMemo, useRef, useState } from 'react'

const STANDARD_STEP_MS = 28
const CLAUSE_PAUSE_MS = 72
const SENTENCE_PAUSE_MS = 132
const MAX_REVEAL_DURATION_MS = 5_000

function graphemes(value: string) {
  if (typeof Intl.Segmenter === 'function') {
    const segmenter = new Intl.Segmenter('zh-CN', { granularity: 'grapheme' })
    return Array.from(segmenter.segment(value), part => part.segment)
  }
  return Array.from(value)
}

function delayAfter(grapheme: string) {
  if (/[。！？!?…]/u.test(grapheme)) return SENTENCE_PAUSE_MS
  if (/[，、；：,;:]/u.test(grapheme)) return CLAUSE_PAUSE_MS
  return STANDARD_STEP_MS
}

function revealDelays(parts: string[]) {
  const naturalDelays = parts.map((_, index) => (
    index === 0 ? STANDARD_STEP_MS : delayAfter(parts[index - 1])
  ))
  const naturalDuration = naturalDelays.reduce((sum, delay) => sum + delay, 0)
  if (naturalDuration <= MAX_REVEAL_DURATION_MS) return naturalDelays

  const scale = MAX_REVEAL_DURATION_MS / naturalDuration
  return naturalDelays.map(delay => Math.max(1, Math.floor(delay * scale)))
}

function useReducedMotion() {
  const [reduced, setReduced] = useState(() => (
    typeof window !== 'undefined'
      && typeof window.matchMedia === 'function'
      && window.matchMedia('(prefers-reduced-motion: reduce)').matches
  ))

  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return undefined
    const query = window.matchMedia('(prefers-reduced-motion: reduce)')
    const update = () => setReduced(query.matches)
    query.addEventListener('change', update)
    return () => query.removeEventListener('change', update)
  }, [])

  return reduced
}

export function ProgressiveAssistantMessage({
  content,
  animate,
  onProgress,
}: {
  content: string
  animate: boolean
  onProgress: () => void
}) {
  const parts = useMemo(() => graphemes(content), [content])
  const delays = useMemo(() => revealDelays(parts), [parts])
  const reducedMotion = useReducedMotion()
  const [visibleCount, setVisibleCount] = useState(() => (
    animate && !reducedMotion ? 0 : parts.length
  ))
  const progressCallback = useRef(onProgress)
  const animationFinished = useRef(!animate || reducedMotion)

  useEffect(() => {
    progressCallback.current = onProgress
  }, [onProgress])

  useEffect(() => {
    let timer = 0
    let frame = 0

    if (!animate || reducedMotion || parts.length === 0 || animationFinished.current) {
      animationFinished.current = true
      setVisibleCount(parts.length)
      return undefined
    }

    setVisibleCount(0)
    const revealNext = (currentCount: number) => {
      const nextCount = currentCount + 1
      setVisibleCount(nextCount)
      frame = window.requestAnimationFrame(() => progressCallback.current())
      if (nextCount >= parts.length) {
        animationFinished.current = true
        return
      }
      timer = window.setTimeout(
        () => revealNext(nextCount),
        delays[nextCount],
      )
    }
    timer = window.setTimeout(() => revealNext(0), delays[0])

    return () => {
      window.clearTimeout(timer)
      window.cancelAnimationFrame(frame)
    }
  }, [animate, delays, parts, reducedMotion])

  if (!animate) return content

  return (
    <>
      <span
        className={reducedMotion
          ? 'gcc-progressive-text__reduced'
          : 'gcc-progressive-text__measure'}
        aria-hidden="true"
      >
        {content}
      </span>
      {!reducedMotion && (
        <span className="gcc-progressive-text__visible" aria-hidden="true">
          {parts.slice(0, visibleCount).join('')}
        </span>
      )}
      <span
        key="complete-assistant-message"
        className="gcc-visually-hidden"
        role="status"
        aria-live="polite"
        aria-atomic="true"
      >
        {content}
      </span>
    </>
  )
}
