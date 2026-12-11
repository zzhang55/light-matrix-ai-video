import {
  isCreationRunAwaitingAction,
  isCreationRunFailedStatus,
  isCreationRunSuccessStatus,
} from './normalize'
import type { CreationRun } from './types'

const stages = [
  {
    label: '锁定脚本',
    detail: '已经选择完整台词与镜头方向',
  },
  {
    label: '生成画面',
    detail: '匹配真实门店素材并生成视频镜头',
  },
  {
    label: '剪辑交付',
    detail: '合成镜头、口播与最终成片',
  },
]

function compactStageIndex(run: CreationRun) {
  if (isCreationRunSuccessStatus(run.status)) return 2
  if (run.stageIndex >= 5) return 2
  if (run.stageIndex >= 3) return 1
  return 0
}

function heading(run: CreationRun) {
  if (isCreationRunSuccessStatus(run.status)) return '自动成片已完成'
  if (isCreationRunFailedStatus(run.status)) return '制作停在当前阶段'
  if (isCreationRunAwaitingAction(run)) return run.stageLabel || '等待一项准备'
  return run.stageLabel || '正在自动制作'
}

export function CreationProgress({ run }: { run: CreationRun }) {
  const current = compactStageIndex(run)
  const success = isCreationRunSuccessStatus(run.status)
  const failed = isCreationRunFailedStatus(run.status)
  const waiting = isCreationRunAwaitingAction(run)

  return (
    <section className="creation-run-panel" aria-labelledby="creation-run-title">
      <header className="creation-run-heading">
        <div>
          <span
            className={`creation-run-signal${success ? ' is-complete' : failed ? ' is-failed' : ''}`}
            aria-hidden="true"
          />
          <div>
            <small>{waiting ? '等待处理' : success ? '已经完成' : '系统正在后台处理'}</small>
            <h3 id="creation-run-title">{heading(run)}</h3>
          </div>
        </div>
        <strong>{Math.round(run.progress)}%</strong>
      </header>

      <div
        className="creation-progress-track"
        role="progressbar"
        aria-label="自动成片进度"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(run.progress)}
      >
        <span style={{ width: `${run.progress}%` }} />
      </div>

      <ol className="creation-production-stages">
        {stages.map((stage, index) => {
          const state = success || index < current
            ? 'done'
            : index === current
              ? failed ? 'failed' : waiting ? 'waiting' : 'current'
              : 'next'
          return (
            <li key={stage.label} data-state={state}>
              <span aria-hidden="true">{state === 'done' ? '✓' : index + 1}</span>
              <div>
                <b>{stage.label}</b>
                <small>{stage.detail}</small>
              </div>
            </li>
          )
        })}
      </ol>

      <p className="creation-run-live" aria-live="polite">
        {failed
          ? run.error || '系统保留了已完成的阶段，处理后可从这里重试。'
          : waiting
            ? run.requiredAction?.message || '按下方提示处理后，可以从当前阶段继续。'
            : success
              ? '成片已经保存到作品页。'
              : '页面可以关闭，任务会继续运行，回来后自动恢复。'}
      </p>
    </section>
  )
}
