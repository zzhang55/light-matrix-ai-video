import { useRef, useState } from 'react'
import type {
  CreationRoleReferenceDraft,
  CreationRoleReferenceSpec,
} from './types'

const MAX_AUDIO_BYTES = 15 * 1024 * 1024
const ACCEPTED_AUDIO_TYPES = new Set([
  'audio/mpeg',
  'audio/mp3',
  'audio/wav',
  'audio/x-wav',
  'audio/wave',
  'audio/mp4',
  'audio/x-m4a',
  'audio/m4a',
  'audio/aac',
  'audio/x-aac',
])

function fileAsDataUrl(file: File) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result || ''))
    reader.onerror = () => reject(new Error('这段音频暂时无法读取'))
    reader.readAsDataURL(file)
  })
}

function formatBytes(value: number) {
  if (!value) return ''
  if (value < 1024 * 1024) return `${Math.max(1, Math.round(value / 1024))}KB`
  return `${(value / 1024 / 1024).toFixed(1)}MB`
}

export function RoleReferenceSelection({
  specs,
  value,
  disabled,
  onChange,
}: {
  specs: CreationRoleReferenceSpec[]
  value: CreationRoleReferenceDraft[]
  disabled?: boolean
  onChange: (value: CreationRoleReferenceDraft[]) => void
}) {
  const inputRefs = useRef<Record<string, HTMLInputElement | null>>({})
  const [errors, setErrors] = useState<Record<string, string>>({})

  function currentRole(spec: CreationRoleReferenceSpec) {
    return value.find(item => item.roleId === spec.roleId) || {
      roleId: spec.roleId,
      roleLabel: spec.roleLabel,
      voiceReference: null,
    }
  }

  function updateRole(spec: CreationRoleReferenceSpec, voiceReference: CreationRoleReferenceDraft['voiceReference']) {
    const next = specs.map(item => {
      const current = currentRole(item)
      return item.roleId === spec.roleId
        ? { ...current, roleLabel: spec.roleLabel, voiceReference }
        : current
    })
    onChange(next)
  }

  async function chooseAudio(spec: CreationRoleReferenceSpec, file?: File) {
    if (!file) return
    setErrors(current => ({ ...current, [spec.roleId]: '' }))
    const inferredType = file.type || (
      file.name.toLowerCase().endsWith('.mp3') ? 'audio/mpeg'
        : file.name.toLowerCase().endsWith('.wav') ? 'audio/wav'
          : file.name.toLowerCase().endsWith('.m4a') ? 'audio/mp4'
            : file.name.toLowerCase().endsWith('.aac') ? 'audio/aac'
              : ''
    )
    if (!ACCEPTED_AUDIO_TYPES.has(inferredType)) {
      setErrors(current => ({
        ...current,
        [spec.roleId]: '只支持 MP3、WAV、M4A 或 AAC',
      }))
      return
    }
    if (!file.size || file.size > MAX_AUDIO_BYTES) {
      setErrors(current => ({
        ...current,
        [spec.roleId]: '单段声音不能超过 15MB',
      }))
      return
    }
    try {
      const dataUrl = await fileAsDataUrl(file)
      updateRole(spec, {
        name: file.name,
        mimeType: inferredType,
        sizeBytes: file.size,
        dataUrl,
        consentConfirmed: false,
      })
    } catch (reason) {
      setErrors(current => ({
        ...current,
        [spec.roleId]: reason instanceof Error ? reason.message : '这段音频暂时无法读取',
      }))
    }
  }

  if (!specs.length) return null

  return (
    <section className="creation-role-references" aria-labelledby="creation-role-references-title">
      <header>
        <div>
          <small>角色参考</small>
          <h3 id="creation-role-references-title">让 AI 认准每个人的脸和声音</h3>
          <p>声音会随视频任务一起提交，用来参考这个角色的音色和语气；最终说的仍然是你已确认的脚本。</p>
        </div>
        <span>最多 {specs.length} 个说话角色</span>
      </header>

      <div className="creation-role-reference-grid">
        {specs.map((spec, index) => {
          const role = currentRole(spec)
          const voice = role.voiceReference
          const playbackUrl = voice?.dataUrl || voice?.playbackUrl
          const generatedByDefault = index > 0
          return (
            <article key={spec.roleId} className="creation-role-reference-card">
              <div className="creation-role-reference-title">
                <span>{index + 1}</span>
                <div>
                  <b>{spec.roleLabel}</b>
                  <small>{generatedByDefault ? '可选，不传就由 AI 自动生成' : '这条视频的主要说话人'}</small>
                </div>
              </div>

              <div className="creation-role-reference-face">
                <b>人物照片</b>
                <span>
                  {spec.visibleOnScreen
                    ? '在下方对应的人物素材位选择'
                    : '当前为画外音，不强制人物出镜'}
                </span>
              </div>

              <div className="creation-role-reference-voice">
                <div>
                  <b>参考声音（选填）</b>
                  <span>{voice ? `${voice.name}${voice.sizeBytes ? ` · ${formatBytes(voice.sizeBytes)}` : ''}` : 'AI 自动生成声音'}</span>
                </div>
                <input
                  ref={(node) => { inputRefs.current[spec.roleId] = node }}
                  type="file"
                  accept=".mp3,.wav,.m4a,.aac,audio/mpeg,audio/wav,audio/mp4,audio/aac"
                  hidden
                  disabled={disabled}
                  onChange={(event) => {
                    void chooseAudio(spec, event.target.files?.[0])
                    event.target.value = ''
                  }}
                />
                <div className="creation-role-reference-actions">
                  <button
                    type="button"
                    className="btn btn-outline"
                    disabled={disabled}
                    onClick={() => inputRefs.current[spec.roleId]?.click()}
                  >
                    {voice ? '换一段' : '上传声音'}
                  </button>
                  {voice && (
                    <button
                      type="button"
                      className="creation-text-button"
                      disabled={disabled}
                      onClick={() => updateRole(spec, null)}
                    >
                      改用 AI 声音
                    </button>
                  )}
                </div>
                {playbackUrl && <audio controls preload="metadata" src={playbackUrl} />}
                {voice?.dataUrl && (
                  <label className="creation-role-reference-consent">
                    <input
                      type="checkbox"
                      checked={voice.consentConfirmed === true}
                      disabled={disabled}
                      onChange={event => updateRole(spec, {
                        ...voice,
                        consentConfirmed: event.target.checked,
                      })}
                    />
                    <span>我确认已获得声音本人的合法使用授权。</span>
                  </label>
                )}
                {errors[spec.roleId] && <em role="alert">{errors[spec.roleId]}</em>}
              </div>
            </article>
          )
        })}
      </div>

      <p className="creation-role-reference-note">
        请只上传本人已同意使用的声音；参考音频不会额外调用第二次视频生成，也不会改变“最终视频无字幕”规则。
      </p>
    </section>
  )
}
