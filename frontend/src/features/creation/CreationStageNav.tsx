import { Link } from 'react-router-dom'
import {
  defaultCreationStagePaths,
} from './navigation'
import type {
  CreationStage,
  CreationStagePaths,
} from './navigation'

const stages: Array<{
  key: CreationStage
  label: string
  detail: string
}> = [
  { key: 'start', label: '生成脚本', detail: '选内容来源' },
  { key: 'scripts', label: '选择脚本', detail: '每次 3 条' },
  { key: 'production', label: '自动成片', detail: '生成并剪辑' },
]

export function CreationStageNav({
  current,
  scriptsAvailable = false,
  productionAvailable = false,
  scriptVariant = 'batch',
  paths = defaultCreationStagePaths,
}: {
  current: CreationStage
  scriptsAvailable?: boolean
  productionAvailable?: boolean
  scriptVariant?: 'batch' | 'single'
  paths?: CreationStagePaths
}) {
  const visibleStages = scriptVariant === 'single'
    ? stages.map(stage => {
        if (stage.key === 'start') {
          return { ...stage, label: '替换内容', detail: '确认门店信息' }
        }
        if (stage.key === 'scripts') {
          return { ...stage, label: '确认单稿', detail: '固定结构' }
        }
        return { ...stage, label: '替换素材并生成', detail: '自动成片' }
      })
    : stages
  const currentIndex = visibleStages.findIndex(stage => stage.key === current)

  return (
    <nav className="creation-stage-nav" aria-label="本次视频制作进度">
      <ol>
        {visibleStages.map((stage, index) => {
          const available = stage.key === 'start'
            || (stage.key === 'scripts' && (scriptsAvailable || current !== 'start'))
            || (stage.key === 'production' && (productionAvailable || current === 'production'))
          const state = index < currentIndex ? 'done' : index === currentIndex ? 'current' : 'next'
          const content = (
            <>
              <span aria-hidden="true">{state === 'done' ? '✓' : index + 1}</span>
              <div>
                <b>{stage.label}</b>
                <small>{stage.detail}</small>
              </div>
            </>
          )
          return (
            <li key={stage.key} data-state={state}>
              {available
                ? (
                    <Link
                      to={paths[stage.key]}
                      aria-current={state === 'current' ? 'step' : undefined}
                    >
                      {content}
                    </Link>
                  )
                : <div aria-disabled="true">{content}</div>}
            </li>
          )
        })}
      </ol>
    </nav>
  )
}
