import { useId, useState } from 'react'
import { Link } from 'react-router-dom'
import type { Asset } from '../resources/types'
import type { PresenterSelectionState } from './types'
import './presenter.css'

function optionDescription(asset: Asset) {
  return asset.is_platform_asset
    ? '平台演示人物'
    : '已完成真人授权认证'
}

function PersonOption({
  asset,
  checked,
  name,
  onChange,
}: {
  asset: Asset
  checked: boolean
  name: string
  onChange: () => void
}) {
  return (
    <label className={`presenter-option${checked ? ' is-selected' : ''}`}>
      <input
        type="radio"
        name={name}
        checked={checked}
        onChange={onChange}
      />
      <span className="presenter-option-image" aria-hidden="true">
        {asset.url
          ? (
              <img
                src={asset.url}
                alt=""
                loading="lazy"
                style={{ objectPosition: asset.object_position || '50% 50%' }}
              />
            )
          : asset.name.slice(0, 1)}
      </span>
      <span className="presenter-option-copy">
        <b>{asset.name}</b>
        <small>{optionDescription(asset)}</small>
      </span>
      <span className="presenter-option-check" aria-hidden="true">✓</span>
    </label>
  )
}

export function PresenterSetting({
  presenter,
  disabled,
}: {
  presenter: PresenterSelectionState
  disabled: boolean
}) {
  const [expanded, setExpanded] = useState(false)
  const panelId = useId()
  const radioName = useId()
  const selectedAsset = presenter.selection.asset
  const summary = presenter.loading
    ? '正在读取出镜设置…'
    : presenter.loadError
      ? '暂时没有读取成功'
      : selectedAsset
        ? `${presenter.selection.mode === 'platform' ? '平台人物' : '已认证真人'} · ${selectedAsset.name}`
        : '不出镜 · 使用门店实景'
  const statusSuffix = presenter.saving
    ? '（保存中…）'
    : presenter.saveError
      ? '（未保存）'
      : ''

  return (
    <section className="presenter-setting" aria-labelledby={`${panelId}-title`}>
      <div className="presenter-summary" aria-busy={presenter.loading || presenter.saving}>
        <span className={`presenter-summary-image${selectedAsset ? '' : ' is-empty'}`} aria-hidden="true">
          {selectedAsset?.url
            ? (
                <img
                  src={selectedAsset.url}
                  alt=""
                  style={{ objectPosition: selectedAsset.object_position || '50% 50%' }}
                />
              )
            : '—'}
        </span>
        <span className="presenter-summary-copy">
          <small id={`${panelId}-title`}>本次出镜</small>
          <b>{summary}{statusSuffix}</b>
        </span>
        <button
          type="button"
          className="presenter-change"
          aria-expanded={expanded}
          aria-controls={panelId}
          disabled={disabled || presenter.loading || presenter.saving || Boolean(presenter.loadError)}
          onClick={() => setExpanded(value => !value)}
        >
          {expanded ? '收起' : '更换'}
        </button>
      </div>

      {presenter.loadError && (
        <div className="presenter-feedback is-error" role="alert">
          <span>{presenter.loadError}</span>
          <button type="button" onClick={() => void presenter.reload()}>重新读取</button>
        </div>
      )}

      {expanded && !presenter.loadError && (
        <div className="presenter-picker" id={panelId}>
          <fieldset disabled={disabled || presenter.loading || presenter.saving}>
            <legend>选择这条视频由谁出镜</legend>

            <label className={`presenter-option presenter-option-none${presenter.selection.mode === 'none' ? ' is-selected' : ''}`}>
              <input
                type="radio"
                name={radioName}
                checked={presenter.selection.mode === 'none'}
                onChange={() => {
                  presenter.chooseNone()
                  setExpanded(false)
                }}
              />
              <span className="presenter-option-image is-empty" aria-hidden="true">—</span>
              <span className="presenter-option-copy">
                <b>本次不出镜</b>
                <small>不会清除已保存的默认人物</small>
              </span>
              <span className="presenter-option-check" aria-hidden="true">✓</span>
            </label>

            <div className="presenter-option-group">
              <div className="presenter-option-heading">
                <b>平台演示人物</b>
                <small>可直接用于老板口播</small>
              </div>
              {presenter.platformOptions.length ? (
                <div className="presenter-option-grid">
                  {presenter.platformOptions.map(asset => (
                    <PersonOption
                      key={asset.id}
                      asset={asset}
                      checked={presenter.selection.personAssetId === asset.id}
                      name={radioName}
                      onChange={() => {
                        void presenter.choosePerson(asset).then(saved => {
                          if (saved) setExpanded(false)
                        })
                      }}
                    />
                  ))}
                </div>
              ) : (
                <p className="presenter-empty">当前没有可用的平台演示人物。</p>
              )}
            </div>

            <div className="presenter-option-group">
              <div className="presenter-option-heading">
                <b>我的已认证真人</b>
                <small>只显示当前门店可用人物</small>
              </div>
              {presenter.ownOptions.length ? (
                <div className="presenter-option-grid">
                  {presenter.ownOptions.map(asset => (
                    <PersonOption
                      key={asset.id}
                      asset={asset}
                      checked={presenter.selection.personAssetId === asset.id}
                      name={radioName}
                      onChange={() => {
                        void presenter.choosePerson(asset).then(saved => {
                          if (saved) setExpanded(false)
                        })
                      }}
                    />
                  ))}
                </div>
              ) : (
                <p className="presenter-empty">
                  还没有已认证真人。可以先用平台人物或不出镜，
                  <Link to="/assets?kind=person&returnTo=/create">去认证真人</Link>。
                </p>
              )}
            </div>
          </fieldset>

          <div className="presenter-status" aria-live="polite">
            {presenter.saving && <span>正在保存人物，请稍候…</span>}
            {presenter.saveError && (
              <span className="is-error">
                {presenter.saveError}
                <button
                  type="button"
                  onClick={() => {
                    void presenter.retrySave().then(saved => {
                      if (saved) setExpanded(false)
                    })
                  }}
                >
                  重试保存
                </button>
              </span>
            )}
          </div>
        </div>
      )}
      {!expanded && presenter.saveError && (
        <div className="presenter-feedback is-error" role="alert">
          <span>{presenter.saveError}</span>
          <button
            type="button"
            onClick={() => {
              void presenter.retrySave().then(saved => {
                if (!saved) setExpanded(true)
              })
            }}
          >
            重试保存
          </button>
        </div>
      )}
    </section>
  )
}
