import { FormEvent, useEffect, useRef, useState } from 'react'
import { Navigate, NavLink, Outlet, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { api, clearToken, loadMe, login, readToken, saveToken } from '../api/client'
import type { MeResponse, UserRole } from '../api/types'
import { JobsPage } from '../pages/JobsPage'
import { StorePage } from '../pages/StorePage'
import { BillingPage } from '../pages/BillingPage'
import { AssetsPage } from '../pages/AssetsPage'
import { CampaignCreatePage } from '../pages/CampaignCreatePage'
import { TemplateGalleryPage } from '../pages/TemplateGalleryPage'
import { ScriptImportPage } from '../pages/ScriptImportPage'
import { ScriptSelectionPage } from '../pages/ScriptSelectionPage'
import { ProductionPage } from '../pages/ProductionPage'
import { AdminPage } from '../pages/AdminPage'
import { DebugPage } from '../pages/DebugPage'
import { AdminVideoJobDetailPage } from '../legacy/AdminVideoJobDetailPage'
import { invalidateJobsCache } from '../features/jobs/api'
import { GroupBuyWorkspacePage } from '../features/group-buy'
import { GroupBuyCoCreatePage, GroupBuyCoCreateProduction } from '../features/group-buy-cocreate'

const pageLabels: Record<string, string> = {
  'group-buy': '团购引流',
  create: '智能创作',
  templates: '模板广场',
  script: '我有脚本',
  jobs: '创作与作品',
  store: '门店设置',
  billing: '充值会员',
  assets: '素材管理',
  admin: '管理后台',
  debug: '调试画布',
}

const rolePages: Record<UserRole, string[]> = {
  merchant: ['group-buy', 'create', 'script', 'templates', 'assets', 'jobs', 'store'],
  admin: ['admin', 'debug'],
  debugger: ['debug'],
}

function defaultPage(role: UserRole) {
  return role === 'admin' ? 'admin' : role === 'debugger' ? 'debug' : 'group-buy'
}

export function App() {
  const [me, setMe] = useState<MeResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [trialMode, setTrialMode] = useState(true)
  const [publicDemoMode, setPublicDemoMode] = useState(false)

  useEffect(() => {
    api<{ trial_mode?: boolean; public_demo_mode?: boolean }>('/api/config')
      .then(async (config) => {
        const enabled = Boolean(config.public_demo_mode)
        setTrialMode(Boolean(config.trial_mode))
        setPublicDemoMode(enabled)
        if (enabled) {
          clearToken()
          setMe(await loadMe())
        }
      })
      .catch(() => setTrialMode(true))
      .finally(() => setLoading(false))
  }, [])

  useEffect(() => {
    if (publicDemoMode || !readToken()) return
    loadMe()
      .then(setMe)
      .catch(() => clearToken())
  }, [publicDemoMode])

  useEffect(() => {
    const expireSession = () => { invalidateJobsCache(); setMe(null) }
    window.addEventListener('light-matrix:session-expired', expireSession)
    return () => window.removeEventListener('light-matrix:session-expired', expireSession)
  }, [])

  if (loading) {
    return <div className="migration-boot">正在恢复登录状态…</div>
  }
  if (!me) {
    return <LoginPage onLogin={setMe} />
  }
  return <AuthenticatedApp me={me} trialMode={trialMode} publicDemoMode={publicDemoMode} onMeChange={setMe} onLogout={() => { invalidateJobsCache(); clearToken(); setMe(null) }} />
}

function LoginPage({ onLogin }: { onLogin: (me: MeResponse) => void }) {
  const [error, setError] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [account, setAccount] = useState('')
  const [password, setPassword] = useState('')

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setSubmitting(true)
    const form = new FormData(event.currentTarget)
    try {
      const result = await login(String(form.get('account') || ''), String(form.get('password') || ''))
      invalidateJobsCache()
      saveToken(result.token)
      onLogin(await loadMe())
    } catch (reason) {
      clearToken()
      setError(reason instanceof Error ? reason.message : '登录失败')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <main className="login-page">
      <section className="login-art">
        <div className="brand"><span className="brand-mark">✦</span> 光影矩阵</div>
        <div className="hero-copy">
          <div className="eyebrow">LIGHT MATRIX</div>
          <h1>门店团购视频<br /><span>一键生成</span></h1>
          <p>保存一次门店资料，AI 自动完成引流脚本、画面生成与剪辑成片。</p>
        </div>
      </section>
      <section className="login-side">
        <form className="login-box" onSubmit={submit}>
          <h2>欢迎回来</h2>
          <p>登录后开始生成门店团购视频</p>
          <div className="field"><label htmlFor="login-account">账号</label><input className="input" id="login-account" name="account" autoComplete="username" value={account} onChange={(event) => setAccount(event.target.value)} required /></div>
          <div className="field"><label htmlFor="login-password">密码</label><input className="input" id="login-password" name="password" type="password" autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} required /></div>
          {error && <div className="migration-error">{error}</div>}
          <button className="btn btn-primary btn-block" disabled={submitting}>{submitting ? '正在登录…' : '进入创作台 →'}</button>
        </form>
      </section>
    </main>
  )
}

function AuthenticatedApp({ me, trialMode, publicDemoMode, onMeChange, onLogout }: { me: MeResponse; trialMode: boolean; publicDemoMode: boolean; onMeChange: (me: MeResponse) => void; onLogout: () => void }) {
  const navigate = useNavigate()
  return (
    <Routes>
      <Route element={<AppShell me={me} onLogout={onLogout} publicDemoMode={publicDemoMode} />}>
        <Route index element={<Navigate to={`/${defaultPage(me.user.role)}`} replace />} />
        {me.user.role==='merchant'&&<>
          <Route path="group-buy" element={<GroupBuyWorkspacePage me={me} onMeChange={onMeChange} />} />
          <Route
            path="group-buy/ai/:sessionId"
            element={(
              <GroupBuyCoCreatePage
                onChangeContext={() => navigate('/group-buy')}
                billingName={me.billing?.name || '光影点'}
                renderHandoff={(snapshot) => (
                  <GroupBuyCoCreateProduction
                    creationRunId={snapshot.session.creation_run_id || snapshot.handoff?.creation_run_id}
                    sessionId={snapshot.session.id}
                    storeId={snapshot.session.store_id}
                    billingName={me.billing?.name || '光影点'}
                    onOpenWorks={(run) => navigate(run.jobId ? `/jobs?play=${encodeURIComponent(run.jobId)}` : '/jobs')}
                  />
                )}
              />
            )}
          />
          <Route path="create" element={<CampaignCreatePage me={me} onMeChange={onMeChange} />} />
          <Route path="templates" element={<TemplateGalleryPage />} />
          <Route path="templates/use" element={<CampaignCreatePage me={me} onMeChange={onMeChange} />} />
          <Route path="templates/scripts" element={<ScriptSelectionPage me={me} />} />
          <Route path="templates/production" element={<ProductionPage me={me} onMeChange={onMeChange} />} />
          <Route path="script" element={<ScriptImportPage me={me} />} />
          <Route path="create/scripts" element={<ScriptSelectionPage me={me} />} />
          <Route path="create/production" element={<ProductionPage me={me} onMeChange={onMeChange} />} />
          <Route path="jobs" element={<JobsPage />} />
          <Route path="store" element={<StorePage me={me} onMeChange={onMeChange} />} />
          <Route path="assets" element={<AssetsPage />} />
          {!trialMode && <Route path="billing" element={<BillingPage me={me} onMeChange={onMeChange} />} />}
        </>}
        {me.user.role==='admin'&&<>
          <Route path="admin" element={<AdminPage />} />
          <Route path="admin/jobs/:jobId" element={<AdminVideoJobDetailPage billingName={me.billing?.name || '光影点'} />} />
        </>}
        {(me.user.role==='admin'||me.user.role==='debugger')&&<Route path="debug" element={<DebugPage />} />}
        <Route path="*" element={<Navigate to={`/${defaultPage(me.user.role)}`} replace />} />
      </Route>
    </Routes>
  )
}

function AppShell({ me, onLogout, publicDemoMode }: { me: MeResponse; onLogout: () => void; publicDemoMode: boolean }) {
  const location = useLocation()
  const [mobileOpen, setMobileOpen] = useState(false)
  const [mobileViewport, setMobileViewport] = useState(() => (
    typeof window !== 'undefined' && window.matchMedia('(max-width: 760px)').matches
  ))
  const sidebarRef = useRef<HTMLElement>(null)
  const mobileMenuRef = useRef<HTMLButtonElement>(null)
  const pages = rolePages[me.user.role]
  const activePage = location.pathname.split('/').filter(Boolean)[0] || defaultPage(me.user.role)
  const mobileSidebarHidden = mobileViewport && !mobileOpen

  useEffect(() => {
    const media = window.matchMedia('(max-width: 760px)')
    const syncViewport = () => setMobileViewport(media.matches)
    syncViewport()
    media.addEventListener('change', syncViewport)
    return () => media.removeEventListener('change', syncViewport)
  }, [])

  useEffect(() => {
    if (!mobileViewport || !mobileOpen) return
    const frame = window.requestAnimationFrame(() => {
      sidebarRef.current?.querySelector<HTMLElement>('a[href], button:not(:disabled)')?.focus()
    })
    function closeOnEscape(event: KeyboardEvent) {
      if (event.key !== 'Escape') return
      event.preventDefault()
      setMobileOpen(false)
      window.requestAnimationFrame(() => mobileMenuRef.current?.focus())
    }
    document.addEventListener('keydown', closeOnEscape)
    return () => {
      window.cancelAnimationFrame(frame)
      document.removeEventListener('keydown', closeOnEscape)
    }
  }, [mobileOpen, mobileViewport])

  return (
    <div className="shell">
      <aside
        ref={sidebarRef}
        id="app-primary-navigation"
        className={`sidebar${mobileOpen ? ' open' : ''}`}
        aria-hidden={mobileSidebarHidden || undefined}
        inert={mobileSidebarHidden || undefined}
      >
        <div className="brand"><span className="brand-mark">✦</span> 光影矩阵</div>
        <nav className="nav" aria-label="主导航">
          {pages.map((page) => (
            <NavLink
              key={page}
              to={`/${page}`}
              onClick={() => {
                setMobileOpen(false)
                if (mobileViewport) {
                  window.requestAnimationFrame(() => mobileMenuRef.current?.focus({ preventScroll: true }))
                }
              }}
              className={({ isActive }) => isActive ? 'active' : ''}
            >
              <span className="nav-dot" aria-hidden="true">✦</span>
              <span className="nav-copy">
                {pageLabels[page]}
                {page === 'templates' && <small className="nav-beta">Beta</small>}
              </span>
            </NavLink>
          ))}
        </nav>
        <div className="side-bottom">
          <div className="user-chip">
            <div className="avatar">{me.user.role === 'merchant' ? '店' : me.user.role === 'admin' ? '管' : '调'}</div>
            <div className="user-meta"><b>{me.store?.name || pageLabels[defaultPage(me.user.role)]}</b><span>{me.user.account}</span></div>
            {!publicDemoMode && <button className="logout" aria-label="退出" title="退出" onClick={onLogout}>↗</button>}
          </div>
        </div>
      </aside>
      <main className="main">
        <header className="topbar">
          <div className="migration-heading">
            <button
              ref={mobileMenuRef}
              className="mobile-menu"
              aria-label={mobileOpen ? '关闭导航' : '打开导航'}
              aria-controls="app-primary-navigation"
              aria-expanded={mobileOpen}
              onClick={() => setMobileOpen((open) => !open)}
            >☰</button>
            <div className="migration-title"><small>光影矩阵</small><b>{pageLabels[activePage] || '创作工作台'}</b></div>
          </div>
          <div className="topbar-right">
            {me.user.role === 'merchant' && <div className="quota-pill">{me.billing?.name || '光影点'} <b>{Number(me.user.coin_balance || 0).toLocaleString('zh-CN')}</b></div>}
          </div>
        </header>
        <div className="content"><Outlet /></div>
      </main>
    </div>
  )
}
