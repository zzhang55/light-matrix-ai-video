import type { KeyboardEvent } from 'react'

const previousKeys = new Set(['ArrowLeft', 'ArrowUp'])
const nextKeys = new Set(['ArrowRight', 'ArrowDown'])

export function handleRadioGroupKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
  if (
    !previousKeys.has(event.key)
    && !nextKeys.has(event.key)
    && event.key !== 'Home'
    && event.key !== 'End'
  ) return

  const group = event.currentTarget.closest<HTMLElement>('[role="radiogroup"]')
  if (!group) return
  const radios = Array.from(
    group.querySelectorAll<HTMLButtonElement>('[role="radio"]:not(:disabled)'),
  )
  if (!radios.length) return

  const currentIndex = Math.max(0, radios.indexOf(event.currentTarget))
  const nextIndex = event.key === 'Home'
    ? 0
    : event.key === 'End'
      ? radios.length - 1
      : previousKeys.has(event.key)
        ? (currentIndex - 1 + radios.length) % radios.length
        : (currentIndex + 1) % radios.length

  event.preventDefault()
  const nextRadio = radios[nextIndex]
  nextRadio.focus()
  nextRadio.click()
}
