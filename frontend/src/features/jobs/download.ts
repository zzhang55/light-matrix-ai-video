import { ApiError, clearToken, readToken } from '../../api/client'

const VIDEO_CONTENT_TYPE = /^video\/mp4(?:\s*;|$)/i

function responseFilename(header: string | null, fallback: string) {
  if (!header) return fallback

  const utf8Match = header.match(/filename\*\s*=\s*UTF-8''([^;]+)/i)
  if (utf8Match) {
    try {
      return safeFilename(decodeURIComponent(utf8Match[1].trim()))
    } catch {
      // A malformed extended filename must not discard the server's safe
      // ASCII fallback below.
    }
  }

  const basicMatch = header.match(/filename\s*=\s*(?:"([^"]+)"|([^;]+))/i)
  return safeFilename((basicMatch?.[1] || basicMatch?.[2] || fallback).trim())
}

function safeFilename(value: string) {
  const cleaned = value.replace(/[\u0000-\u001f\u007f/\\]/g, '-').trim()
  return cleaned || 'video.mp4'
}

async function errorMessage(response: Response) {
  const data = await response.clone().json().catch(() => null) as { error?: string } | null
  if (data?.error) return data.error
  return response.status === 409 ? '片段尚不可下载' : '下载失败，请稍后重试'
}

export async function downloadAuthenticatedVideo(path: string, fallbackFilename: string) {
  const token = readToken()
  const response = await fetch(path, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    cache: 'no-store',
  })

  if (!response.ok) {
    if (response.status === 401) {
      clearToken()
      window.dispatchEvent(new Event('light-matrix:session-expired'))
    }
    throw new ApiError(await errorMessage(response), response.status)
  }

  const contentType = response.headers.get('Content-Type') || ''
  if (!VIDEO_CONTENT_TYPE.test(contentType)) {
    throw new Error('服务器没有返回可下载的视频文件')
  }

  const blob = await response.blob()
  if (!blob.size) throw new Error('片段文件为空，请刷新后重试')

  const objectUrl = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = objectUrl
  link.download = responseFilename(
    response.headers.get('Content-Disposition'),
    safeFilename(fallbackFilename),
  )
  link.hidden = true
  document.body.appendChild(link)
  try {
    link.click()
  } finally {
    link.remove()
    // WebKit can take over the download asynchronously.  Releasing the Blob
    // URL in the same task can produce an empty or cancelled download.
    window.setTimeout(() => URL.revokeObjectURL(objectUrl), 30_000)
  }
}
