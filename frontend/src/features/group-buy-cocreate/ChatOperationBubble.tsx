import { chatOperationPresentation } from './chat-operation'
import type { CoCreateApplySection, CoCreateChatOperation } from './types'

export function ChatOperationBubble({
  operation,
  hasPendingChanges,
  changeCount,
  stopping,
  retrying,
  refreshing,
  changes,
  onShowChanges,
  onShowSection,
  onRetry,
  onRefresh,
}: {
  operation: CoCreateChatOperation
  hasPendingChanges: boolean
  changeCount: number
  stopping: boolean
  retrying: boolean
  refreshing: boolean
  changes: Array<{ section: CoCreateApplySection; label: string; count: number }>
  onShowChanges: () => void
  onShowSection: (section: CoCreateApplySection) => void
  onRetry: () => void
  onRefresh: () => void
}) {
  const presentation = chatOperationPresentation(
    operation,
    hasPendingChanges,
    changeCount,
  )
  const semanticLabel = operation.status === 'succeeded'
    && operation.response_type === 'proposal'
    ? 'AI 修改摘要'
    : presentation.active
      ? 'AI 正在处理'
      : 'AI 回复状态'

  return (
    <section
      className={`gcc-chat-operation gcc-chat-operation--${presentation.tone}`}
      role={presentation.tone === 'error' ? 'alert' : 'status'}
      aria-live={presentation.tone === 'error' ? 'assertive' : 'polite'}
      aria-busy={presentation.active}
      aria-labelledby="gcc-chat-operation-title"
    >
      <div className="gcc-chat-operation__mark" aria-hidden="true">
        {presentation.active ? <i /> : presentation.tone === 'success' ? '✓' : '!'}
      </div>
      <div className="gcc-chat-operation__body">
        <small>{semanticLabel}</small>
        <h3 id="gcc-chat-operation-title">{presentation.title}</h3>
        <p>{presentation.detail}</p>
        {operation.status === 'succeeded' && changes.length > 0 && (
          <ul className="gcc-chat-operation__changes" aria-label="AI 修改摘要">
            {changes.map(change => (
              <li key={change.section}>
                <button type="button" onClick={() => onShowSection(change.section)}>
                  <span>{change.label}</span>
                  <b>{change.count} 处 · 去查看</b>
                </button>
              </li>
            ))}
          </ul>
        )}
        {!presentation.active
          && (presentation.canRetry || presentation.canRefresh || hasPendingChanges)
          && (
          <div className="gcc-chat-operation__actions">
            {hasPendingChanges && operation.status === 'succeeded' && (
              <button type="button" onClick={onShowChanges}>定位到完整对比</button>
            )}
            {presentation.canRetry && (
              <button type="button" disabled={retrying || stopping} onClick={onRetry}>
                {retrying
                  ? presentation.retryLabel === '自动精简并重排'
                    ? '正在精简并重排…'
                    : '正在重试…'
                  : presentation.retryLabel}
              </button>
            )}
            {presentation.canRefresh && (
              <button type="button" disabled={refreshing} onClick={onRefresh}>
                {refreshing ? '正在刷新…' : '刷新状态'}
              </button>
            )}
          </div>
        )}
      </div>
    </section>
  )
}
