import { useCallback, useEffect, useId, useMemo, useState, type FormEvent } from 'react'
import { api } from '../../api/client'
import type {
  VoiceAsset,
  VoiceAssetPlaybackResponse,
  VoiceAssetsResponse,
} from './types'
import { handleRadioGroupKeyDown } from './radioKeyboard'
import './voice-asset-picker.css'

const MAX_AUDIO_BYTES = 15 * 1024 * 1024
const ACCEPTED_EXTENSIONS = new Set(['mp3', 'wav', 'm4a', 'aac'])

export interface VoiceAssetPickerProps {
  storeId: number | null
  value?: number | null
  onChange?: (asset: VoiceAsset | null) => void
  mode?: 'select' | 'manage'
  title?: string
  description?: string
  emptyText?: string
  disabled?: boolean
  allowUpload?: boolean
  className?: string
  assetAvailability?: (asset: VoiceAsset) => {
    disabled: boolean
    reason?: string
  }
}

function errorMessage(reason: unknown, fallback: string) {
  return reason instanceof Error && reason.message ? reason.message : fallback
}

function fileAsDataUrl(file: File) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result || ''))
    reader.onerror = () => reject(new Error('这段声音暂时无法读取。'))
    reader.readAsDataURL(file)
  })
}

function formatBytes(value?: number) {
  if (!value) return ''
  if (value < 1024 * 1024) return `${Math.max(1, Math.round(value / 1024))}KB`
  return `${(value / 1024 / 1024).toFixed(1)}MB`
}

function voiceReady(asset: VoiceAsset) {
  return asset.status !== 'deleted'
    && asset.storage_status === 'ready'
    && asset.consent_confirmed === true
}

function extensionOf(file: File) {
  return file.name.split('.').pop()?.toLowerCase() || ''
}

function playbackPath(asset: VoiceAsset, storeId: number | null) {
  const base = asset.playback_url || `/api/voice-assets/${asset.id}/play`
  if (!storeId) return base
  return `${base}${base.includes('?') ? '&' : '?'}store_id=${encodeURIComponent(storeId)}`
}

export function VoiceAssetPicker({
  storeId,
  value = null,
  onChange,
  mode = 'select',
  title = mode === 'manage' ? '声音素材' : '参考声音',
  description = mode === 'manage'
    ? '声音按门店保存，可试听、改名并在后续创作中重复使用。'
    : '选择一段已授权声音；上传后会进入声音素材，之后可以直接复用。',
  emptyText = '当前门店还没有可复用的声音素材。',
  disabled = false,
  allowUpload = true,
  className = '',
  assetAvailability,
}: VoiceAssetPickerProps) {
  const titleId = useId()
  const [items, setItems] = useState<VoiceAsset[]>([])
  const [loading, setLoading] = useState(Boolean(storeId))
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [uploadOpen, setUploadOpen] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [playbackUrls, setPlaybackUrls] = useState<Record<number, string>>({})
  const [playbackExpiresAt, setPlaybackExpiresAt] = useState<Record<number, number>>({})
  const [playbackLoadingId, setPlaybackLoadingId] = useState<number | null>(null)
  const [editingId, setEditingId] = useState<number | null>(null)
  const [renameValue, setRenameValue] = useState('')
  const [renaming, setRenaming] = useState(false)
  const [deletingId, setDeletingId] = useState<number | null>(null)

  const selected = useMemo(
    () => items.find(item => item.id === value) || null,
    [items, value],
  )
  const isSelectable = (asset: VoiceAsset) => (
    voiceReady(asset) && assetAvailability?.(asset).disabled !== true
  )
  const focusableAssetId = (
    selected && isSelectable(selected) ? selected.id : items.find(isSelectable)?.id
  )

  const loadAssets = useCallback(async (signal?: AbortSignal) => {
    if (!storeId) {
      setItems([])
      setLoading(false)
      return
    }
    setLoading(true)
    setError('')
    try {
      const response = await api<VoiceAssetsResponse>(
        `/api/voice-assets?store_id=${encodeURIComponent(storeId)}`,
        { signal, cache: 'no-store' },
      )
      if (!signal?.aborted) setItems(Array.isArray(response.items) ? response.items : [])
    } catch (reason) {
      if (!signal?.aborted) setError(errorMessage(reason, '声音素材读取失败，请重试。'))
    } finally {
      if (!signal?.aborted) setLoading(false)
    }
  }, [storeId])

  useEffect(() => {
    const controller = new AbortController()
    setPlaybackUrls({})
    setPlaybackExpiresAt({})
    setEditingId(null)
    setUploadOpen(false)
    void loadAssets(controller.signal)
    return () => controller.abort()
  }, [loadAssets])

  useEffect(() => {
    if (!loading && !error && value !== null && !selected) onChange?.(null)
  }, [error, loading, onChange, selected, value])

  function choose(asset: VoiceAsset) {
    if (disabled || !isSelectable(asset) || mode !== 'select') return
    setError('')
    onChange?.(asset)
  }

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!storeId || uploading) return
    const form = new FormData(event.currentTarget)
    const file = form.get('voice')
    const name = String(form.get('name') || '').trim()
    const consentConfirmed = form.get('consent') === 'on'
    setError('')
    setNotice('')
    if (!(file instanceof File) || !file.size) {
      setError('请选择一段声音文件。')
      return
    }
    if (!ACCEPTED_EXTENSIONS.has(extensionOf(file))) {
      setError('只支持 MP3、WAV、M4A 或 AAC。')
      return
    }
    if (file.size > MAX_AUDIO_BYTES) {
      setError('单段声音不能超过 15MB。')
      return
    }
    if (!name) {
      setError('请填写声音名称，方便以后复用。')
      return
    }
    if (!consentConfirmed) {
      setError('请先确认已获得声音本人的使用授权。')
      return
    }
    setUploading(true)
    try {
      const created = await api<VoiceAsset>('/api/voice-assets', {
        method: 'POST',
        body: JSON.stringify({
          store_id: storeId,
          name,
          audio_data: await fileAsDataUrl(file),
          consent_confirmed: true,
        }),
      })
      setItems(current => [created, ...current.filter(item => item.id !== created.id)])
      setUploadOpen(false)
      setNotice(created.reused_existing ? '这段声音已存在，已直接复用原素材。' : '声音已保存到当前门店的素材库。')
      if (mode === 'select' && voiceReady(created)) onChange?.(created)
    } catch (reason) {
      setError(errorMessage(reason, '声音上传失败，请重试。'))
    } finally {
      setUploading(false)
    }
  }

  async function loadPlayback(asset: VoiceAsset) {
    const cachedUrl = playbackUrls[asset.id]
    const expiresAt = playbackExpiresAt[asset.id] || 0
    if (cachedUrl && expiresAt > Date.now() + 30_000) return
    if (playbackLoadingId !== null) return
    setPlaybackLoadingId(asset.id)
    setError('')
    try {
      const response = await api<VoiceAssetPlaybackResponse>(
        playbackPath(asset, storeId),
        { cache: 'no-store' },
      )
      if (!response.url) throw new Error('服务端没有返回可试听地址。')
      setPlaybackUrls(current => ({ ...current, [asset.id]: response.url }))
      setPlaybackExpiresAt(current => ({
        ...current,
        [asset.id]: Date.now() + Math.max(30, Number(response.expires_in) || 900) * 1000,
      }))
    } catch (reason) {
      setError(errorMessage(reason, '声音暂时无法试听，请重试。'))
    } finally {
      setPlaybackLoadingId(null)
    }
  }

  function startRename(asset: VoiceAsset) {
    setEditingId(asset.id)
    setRenameValue(asset.name)
    setError('')
    setNotice('')
  }

  async function rename(event: FormEvent<HTMLFormElement>, asset: VoiceAsset) {
    event.preventDefault()
    const name = renameValue.trim()
    if (!name || renaming) return
    setRenaming(true)
    setError('')
    try {
      const updated = await api<VoiceAsset>(`/api/voice-assets/${asset.id}`, {
        method: 'PUT',
        body: JSON.stringify({ name }),
      })
      setItems(current => current.map(item => item.id === updated.id ? updated : item))
      setEditingId(null)
      setNotice('声音名称已更新。')
      if (value === updated.id) onChange?.(updated)
    } catch (reason) {
      setError(errorMessage(reason, '声音改名失败，请重试。'))
    } finally {
      setRenaming(false)
    }
  }

  async function remove(asset: VoiceAsset) {
    if (deletingId !== null || !window.confirm(`删除“${asset.name}”？已生成的视频不会受影响。`)) return
    setDeletingId(asset.id)
    setError('')
    setNotice('')
    try {
      await api(`/api/voice-assets/${asset.id}`, { method: 'DELETE' })
      setItems(current => current.filter(item => item.id !== asset.id))
      setPlaybackUrls(current => {
        const next = { ...current }
        delete next[asset.id]
        return next
      })
      if (value === asset.id) onChange?.(null)
      setNotice('声音素材已删除。')
    } catch (reason) {
      setError(errorMessage(reason, '声音删除失败，请重试。'))
    } finally {
      setDeletingId(null)
    }
  }

  return (
    <section className={`voice-picker${className ? ` ${className}` : ''}`} aria-labelledby={titleId}>
      <header className="voice-picker__head">
        <div>
          <h3 id={titleId}>{title}</h3>
          <p>{description}</p>
        </div>
        {allowUpload && storeId && (
          <button
            className="voice-picker__secondary"
            type="button"
            aria-expanded={uploadOpen}
            disabled={disabled || uploading}
            onClick={() => { setUploadOpen(open => !open); setError(''); setNotice('') }}
          >
            {uploadOpen ? '收起上传' : '上传新声音'}
          </button>
        )}
      </header>

      {!storeId && <div className="voice-picker__empty">请先选择门店，再管理声音素材。</div>}

      {uploadOpen && storeId && (
        <form className="voice-picker__upload" aria-label="上传参考声音" onSubmit={upload}>
          <div className="voice-picker__upload-intro">
            <b>上传一段参考声音</b>
            <span>命名并选择文件，确认授权后会保存到当前门店。</span>
          </div>
          <div className="voice-picker__upload-fields">
            <label>
              <span>声音名称</span>
              <input name="name" maxLength={40} placeholder="例如：店长温柔口播" required />
            </label>
            <label>
              <span>声音文件</span>
              <input name="voice" type="file" accept=".mp3,.wav,.m4a,.aac,audio/mpeg,audio/wav,audio/mp4,audio/aac" required />
            </label>
          </div>
          <small className="voice-picker__upload-help">支持 MP3、WAV、M4A 或 AAC，单段不超过 15MB。</small>
          <label className="voice-picker__consent">
            <input name="consent" type="checkbox" required />
            <span>我确认已获得声音本人的合法使用授权，同意将其保存为当前门店的可复用声音素材。</span>
          </label>
          <div className="voice-picker__upload-actions">
            <button type="button" onClick={() => setUploadOpen(false)}>取消</button>
            <button className="is-primary" disabled={uploading}>{uploading ? '正在上传…' : '上传并保存'}</button>
          </div>
        </form>
      )}

      {notice && <div className="voice-picker__message is-success" role="status">{notice}</div>}
      {error && (
        <div className="voice-picker__message is-error" role="alert">
          <span>{error}</span>
          {storeId && <button type="button" onClick={() => void loadAssets()}>重新读取</button>}
        </div>
      )}

      {storeId && loading ? (
        <div className="voice-picker__loading" role="status">正在读取声音素材…</div>
      ) : storeId && items.length ? (
        <div className="voice-picker__list" role={mode === 'select' ? 'radiogroup' : undefined} aria-label={mode === 'select' ? title : undefined}>
          {items.map((asset) => {
            const ready = voiceReady(asset)
            const availability = assetAvailability?.(asset)
            const selectable = ready && availability?.disabled !== true
            const isSelected = value === asset.id
            const playbackUrl = playbackUrls[asset.id]
            return (
              <article key={asset.id} className={`voice-picker__item${isSelected ? ' is-selected' : ''}`}>
                <div className="voice-picker__item-main">
                  {mode === 'select' ? (
                    <button
                      className="voice-picker__choice"
                      type="button"
                      role="radio"
                      aria-checked={isSelected}
                      tabIndex={!disabled && selectable && asset.id === focusableAssetId ? 0 : -1}
                      disabled={disabled || !selectable}
                      onClick={() => choose(asset)}
                      onKeyDown={handleRadioGroupKeyDown}
                    >
                      <span className="voice-picker__icon" aria-hidden="true">♪</span>
                      <span className="voice-picker__copy">
                        <b>{asset.name}</b>
                        <small>
                          {selectable
                            ? `已授权，可复用${asset.size_bytes ? ` · ${formatBytes(asset.size_bytes)}` : ''}`
                            : availability?.reason || '这段声音暂时不可用'}
                        </small>
                      </span>
                      <i aria-hidden="true">{isSelected ? '✓' : ''}</i>
                    </button>
                  ) : (
                    <div className="voice-picker__summary">
                      <span className="voice-picker__icon" aria-hidden="true">♪</span>
                      <span className="voice-picker__copy">
                        <b>{asset.name}</b>
                        <small>{ready ? `已授权，可复用${asset.size_bytes ? ` · ${formatBytes(asset.size_bytes)}` : ''}` : '暂不可用于创作'}</small>
                      </span>
                    </div>
                  )}
                  <div className="voice-picker__actions">
                    <button type="button" disabled={playbackLoadingId !== null || !ready} onClick={() => void loadPlayback(asset)}>
                      {playbackLoadingId === asset.id ? '加载中…' : playbackUrl ? '已加载' : '试听'}
                    </button>
                    {mode === 'manage' && (
                      <>
                        <button type="button" disabled={editingId !== null || deletingId !== null} onClick={() => startRename(asset)}>改名</button>
                        <button className="is-danger" type="button" disabled={deletingId !== null} onClick={() => void remove(asset)}>{deletingId === asset.id ? '删除中…' : '删除'}</button>
                      </>
                    )}
                  </div>
                </div>
                {editingId === asset.id && (
                  <form className="voice-picker__rename" onSubmit={event => void rename(event, asset)}>
                    <input value={renameValue} maxLength={40} autoFocus onChange={event => setRenameValue(event.target.value)} aria-label="新的声音名称" />
                    <button type="button" onClick={() => setEditingId(null)}>取消</button>
                    <button className="is-primary" disabled={!renameValue.trim() || renaming}>{renaming ? '保存中…' : '保存'}</button>
                  </form>
                )}
                {playbackUrl && (
                  <audio
                    controls
                    preload="metadata"
                    src={playbackUrl}
                    onError={() => {
                      setPlaybackUrls(current => {
                        const next = { ...current }
                        delete next[asset.id]
                        return next
                      })
                      setPlaybackExpiresAt(current => {
                        const next = { ...current }
                        delete next[asset.id]
                        return next
                      })
                    }}
                  />
                )}
              </article>
            )
          })}
        </div>
      ) : storeId && !uploadOpen ? (
        <div className="voice-picker__empty">
          <p>{emptyText}</p>
          {allowUpload && <button type="button" onClick={() => setUploadOpen(true)}>上传并保存声音</button>}
        </div>
      ) : null}
    </section>
  )
}
