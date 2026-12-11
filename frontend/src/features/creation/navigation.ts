import type { CreationRequiredAction } from './types'
import {
  STORE_ATMOSPHERE_TEMPLATE_ID,
  STORE_ATMOSPHERE_TEMPLATE_VERSION_ID,
  templateCreatePath,
} from '../templates/types'

export type CreationStage = 'start' | 'scripts' | 'production'

export type CreationStagePaths = Record<CreationStage, string>

export const defaultCreationStagePaths: CreationStagePaths = {
  start: '/create',
  scripts: '/create/scripts',
  production: '/create/production',
}

export function templateCreationStagePaths(start = '/templates'): CreationStagePaths {
  return {
    start,
    scripts: '/templates/scripts',
    production: '/templates/production',
  }
}

export function creationStagePathsForRun(run: {
  sourceType?: string
  galleryTemplateId?: string
  galleryTemplateVersionId?: string
}) {
  if (run.sourceType === 'group_buy_workspace') {
    return {
      start: '/group-buy',
      scripts: '/create/scripts',
      production: '/create/production',
    }
  }
  if (run.sourceType !== 'template_gallery') return defaultCreationStagePaths
  return templateCreationStagePaths(templateCreatePath({
    galleryTemplateId: run.galleryTemplateId || STORE_ATMOSPHERE_TEMPLATE_ID,
    galleryTemplateVersionId: run.galleryTemplateVersionId || STORE_ATMOSPHERE_TEMPLATE_VERSION_ID,
  }))
}

const allowedCreationReturnPaths = new Set([
  '/group-buy',
  '/create',
  '/create/scripts',
  '/create/production',
  '/templates',
  '/templates/use',
  '/templates/scripts',
  '/templates/production',
  '/store',
])

function safeCreationReturnToValue(value: string | null, fallback: string, depth: number): string {
  if (!value) return fallback
  try {
    const url = new URL(value, 'http://local')
    const isGroupBuyCocreatePath = /^\/group-buy\/ai\/\d+$/.test(url.pathname)
    if (
      url.origin !== 'http://local'
      || (!allowedCreationReturnPaths.has(url.pathname) && !isGroupBuyCocreatePath)
    ) {
      return fallback
    }
    if (url.pathname === '/templates/use') {
      const template = url.searchParams.get('template')?.trim() || ''
      const version = url.searchParams.get('version')?.trim() || ''
      if (!template || !version) return fallback
      const query = new URLSearchParams({ template, version })
      return `${url.pathname}?${query.toString()}`
    }
    if (url.pathname === '/store' && depth === 0) {
      const nestedReturnTo = safeCreationReturnToValue(
        url.searchParams.get('returnTo'),
        '',
        depth + 1,
      )
      return nestedReturnTo ? withReturnTo('/store', nestedReturnTo) : '/store'
    }
    return url.pathname
  } catch {
    return fallback
  }
}

export function safeCreationReturnTo(value: string | null, fallback = '/create') {
  return safeCreationReturnToValue(value, fallback, 0)
}

export function withReturnTo(path: string, returnTo: string) {
  const url = new URL(path, 'http://local')
  url.searchParams.set('returnTo', returnTo)
  return `${url.pathname}${url.search}`
}

export function creationActionPath(
  action: CreationRequiredAction | null,
  returnTo = '/create/production',
) {
  if (action?.path) {
    const normalized = action.path.replace(/^\/react(?=\/|$)/, '') || '/'
    if (normalized.startsWith('/')) {
      if (normalized === '/create/production') return returnTo
      if (normalized.startsWith('/assets')) {
        const url = new URL(normalized, 'http://local')
        url.searchParams.set('returnTo', returnTo)
        return `${url.pathname}${url.search}`
      }
      if (normalized.startsWith('/store')) {
        return withReturnTo(normalized, returnTo)
      }
      return normalized
    }
  }
  const source = `${action?.code || ''} ${action?.message || ''}`.toLowerCase()
  if (/person|presenter|portrait|人物|老板照片/.test(source)) {
    return `/assets?kind=person&returnTo=${encodeURIComponent(returnTo)}`
  }
  if (/asset|scene|material|素材|场景|门店照片/.test(source)) {
    return `/assets?kind=scene&returnTo=${encodeURIComponent(returnTo)}`
  }
  if (/store|profile|offer|deal|门店|团购|项目/.test(source)) {
    return `/store?returnTo=${encodeURIComponent(returnTo)}`
  }
  if (/bill|balance|coin|充值|余额|光影点/.test(source)) return '/billing'
  return ''
}
