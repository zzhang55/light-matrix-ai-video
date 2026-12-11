import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api/client'
import {
  normalizeTemplateGalleryItem,
  templateCreatePath,
} from '../features/templates/types'
import type {
  TemplateGalleryItem,
  TemplateGalleryResponse,
} from '../features/templates/types'
import '../features/templates/templates.css'

const previewBeats = [
  ['0–3 秒', '门店外观'],
  ['3–7 秒', '室内氛围'],
  ['7–11 秒', '项目细节'],
  ['11–15 秒', '室内收尾'],
]

export function TemplateGalleryPage() {
  const [items, setItems] = useState<TemplateGalleryItem[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [reloadKey, setReloadKey] = useState(0)

  const load = useCallback(async (signal: AbortSignal) => {
    setLoading(true)
    setError('')
    try {
      const response = await api<TemplateGalleryResponse>('/api/template-gallery', {
        signal,
        cache: 'no-store',
      })
      if (signal.aborted) return
      const nextItems = (Array.isArray(response.items) ? response.items : [])
        .map(normalizeTemplateGalleryItem)
        .filter((item): item is TemplateGalleryItem => Boolean(item))
      setItems(nextItems)
    } catch (reason) {
      if (signal.aborted) return
      setError(reason instanceof Error ? reason.message : '模板暂时读取失败')
    } finally {
      if (!signal.aborted) setLoading(false)
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    void load(controller.signal)
    return () => controller.abort()
  }, [load, reloadKey])

  return (
    <div className="template-gallery-page">
      <header className="template-gallery-header">
        <span>模板广场 · 内测</span>
        <h2>先看结构，再替换成你的门店</h2>
        <p>模板会固定时长、镜头顺序和素材位置。你只确认门店事实与替换素材，后续仍走同一套脚本确认和视频制作流程。</p>
      </header>

      {loading ? (
        <div className="template-gallery-skeleton" role="status" aria-label="正在读取模板" />
      ) : error ? (
        <section className="template-gallery-state" role="alert">
          <h3>模板暂时没有加载出来</h3>
          <p>{error}</p>
          <button className="btn btn-outline" type="button" onClick={() => setReloadKey(key => key + 1)}>重新读取</button>
        </section>
      ) : items.length === 0 ? (
        <section className="template-gallery-state">
          <h3>当前没有可试用模板</h3>
          <p>只有已发布并通过检查的模板才会出现在这里。</p>
        </section>
      ) : (
        <div className="template-gallery-list">
          {items.map(item => {
            const assetSlots = item.slots.filter(slot => (
              slot.required && ['scene', 'product', 'person'].includes(slot.slotType)
            ))
            return (
              <article className="template-card" key={item.galleryTemplateVersionId}>
                <figure className="template-structure-preview">
                  <span className="template-preview-badge">结构示意，非成片预览</span>
                  <div className="template-preview-frame" aria-label="15 秒镜头结构">
                    {previewBeats.map(([time, label]) => (
                      <div className="template-preview-beat" key={time}>
                        <b>{label}</b><span>{time}</span>
                      </div>
                    ))}
                  </div>
                  <figcaption>暂无真实样片 · 此处只展示镜头结构</figcaption>
                </figure>

                <div className="template-card-copy">
                  <small>内测模板 · 暂无真实样片</small>
                  <h3>{item.title}</h3>
                  <p>{item.summary}</p>
                  <ul className="template-card-meta" aria-label="模板规格">
                    <li>{item.durationSeconds || 15} 秒</li>
                    <li>{item.aspectRatio || '9:16'}</li>
                    <li>{item.presenterMode === 'none' ? '无真人' : '含人物'}</li>
                    <li>{item.capabilities.bgm ? '含背景音乐' : '无 BGM'}</li>
                  </ul>
                  <div className="template-card-requirements">
                    <b>试用前需要准备</b>
                    <ul>
                      {assetSlots.map(slot => (
                        <li key={slot.slotId}>{slot.label} × {slot.count || 1}</li>
                      ))}
                    </ul>
                  </div>
                  <p className="template-card-note">使用后先确认门店、项目卖点和完整画外音，再生成唯一一稿；不会从广场直接创建任务。</p>
                  <Link className="btn btn-primary" to={templateCreatePath(item)}>查看结构并试用</Link>
                </div>
              </article>
            )
          })}
        </div>
      )}
    </div>
  )
}
