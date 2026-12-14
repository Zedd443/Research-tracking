import { lazy, Suspense, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider, useMutation, useQuery } from '@tanstack/react-query'
import { BrowserRouter, Link, NavLink, Outlet, Route, Routes } from 'react-router-dom'
import { ArrowDownUp, BookOpen, Bookmark, Database, LayoutDashboard, Menu, Moon, PanelLeftClose, PanelLeftOpen, Search, Settings2, Sun, X } from 'lucide-react'
import { api, json, type Settings, type Theme } from './api'
import { Loading } from './ui'
import './styles.css'

const Overview = lazy(() => import('./overview'))
const SearchPage = lazy(() => import('./search'))
const Publication = lazy(() => import('./publication'))
const SettingsPage = lazy(() => import('./settings'))
const SyncPage = lazy(() => import('./sync'))

const queryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 15_000, gcTime: 120_000, retry: 1, refetchOnWindowFocus: false } },
})
const navigation = [
  { label: 'Workspace', links: [
    { to: '/', text: 'Overview', icon: LayoutDashboard },
    { to: '/search', text: 'Search', icon: Search },
    { to: '/library', text: 'My Library', icon: BookOpen },
    { to: '/bookmarks', text: 'Bookmarks', icon: Bookmark },
  ] },
  { label: 'Management', links: [
    { to: '/sync', text: 'Metadata Sync', icon: ArrowDownUp },
    { to: '/settings', text: 'Settings', icon: Settings2 },
  ] },
]

function Frame() {
  const [collapsed, setCollapsed] = useState(() => {
    const preference = localStorage.getItem('research-sidebar')
    return preference === 'hidden' || preference === 'collapsed'
  })
  const [menu, setMenu] = useState(false)
  const [prefersDark, setPrefersDark] = useState(() => matchMedia('(prefers-color-scheme: dark)').matches)
  const { data } = useQuery({ queryKey: ['settings'], queryFn: () => api<Settings>('/settings') })
  const theme = data?.theme ?? 'system'
  const dark = theme === 'dark' || (theme === 'system' && prefersDark)
  const changeTheme = useMutation({
    mutationFn: (value: Theme) => api<Settings>('/settings', json('PATCH', { theme: value })),
    onSuccess: value => queryClient.setQueryData(['settings'], value),
  })
  useEffect(() => {
    document.documentElement.dataset.theme = dark ? 'dark' : 'light'
  }, [dark])
  useEffect(() => {
    const preference = matchMedia('(prefers-color-scheme: dark)')
    const onChange = (event: MediaQueryListEvent) => setPrefersDark(event.matches)
    preference.addEventListener('change', onChange)
    return () => preference.removeEventListener('change', onChange)
  }, [])
  useEffect(() => {
    localStorage.setItem('research-sidebar', collapsed ? 'hidden' : 'expanded')
  }, [collapsed])

  return <div className={'frame ' + (collapsed ? 'sidebar-hidden ' : '') + (menu ? 'mobile-menu-open' : '')}>
    {menu && <button className="sidebar-scrim" aria-label="Close navigation" onClick={() => setMenu(false)} />}
    <aside className="sidebar" id="workspace-sidebar">
      <Link className="brand" to="/" onClick={() => setMenu(false)} aria-label="Research Library overview">
        <span className="brand-icon"><BookOpen size={20} strokeWidth={1.8} /></span>
        <span className="brand-name">Research<br /><strong>Library</strong></span>
      </Link>
      <nav aria-label="Main navigation">
        {navigation.map(group => <div className="nav-group" key={group.label}><p>{group.label}</p>
          {group.links.map(({ to, text, icon: Icon }) =>
            <NavLink key={to} to={to} end={to === '/'} title={text} aria-label={text} onClick={() => setMenu(false)}>
              <Icon size={18} strokeWidth={1.8} /><span>{text}</span>
            </NavLink>)}
        </div>)}
      </nav>
      <div className="local-label" title="Local workspace"><Database size={16} /><span>Local workspace</span></div>
    </aside>
    <div className="shell">
      <div className="topbar">
        <button className="button desktop-toggle" aria-controls="workspace-sidebar" aria-expanded={!collapsed} onClick={() => setCollapsed(value => !value)}>
          {collapsed ? <PanelLeftOpen size={18} /> : <PanelLeftClose size={18} />}
          {collapsed ? 'Show sidebar' : 'Hide sidebar'}
        </button>
        <button className="icon-button mobile-toggle" title="Toggle navigation" aria-label="Toggle navigation" aria-controls="workspace-sidebar" aria-expanded={menu} onClick={() => setMenu(!menu)}>
          {menu ? <X size={20} /> : <Menu size={20} />}
        </button>
        <span className="topbar-label">Research workspace</span>
        <div className="topbar-right">
          <button className="icon-button" title={dark ? 'Switch to light mode' : 'Switch to dark mode'} aria-label={dark ? 'Switch to light mode' : 'Switch to dark mode'} disabled={changeTheme.isPending} onClick={() => changeTheme.mutate(dark ? 'light' : 'dark')}>
            {dark ? <Sun size={18} /> : <Moon size={18} />}
          </button>
        </div>
      </div>
      <main className="page"><Suspense fallback={<Loading />}><Outlet /></Suspense></main>
    </div>
  </div>
}

function NotFound() {
  return <div className="empty"><h1>Page not found</h1><Link className="button" to="/">Go to overview</Link></div>
}

createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={queryClient}>
    <BrowserRouter>
      <Routes>
        <Route element={<Frame />}>
          <Route index element={<Overview />} />
          <Route path="search" element={<SearchPage key="search" scope="all" />} />
          <Route path="library" element={<SearchPage key="library" scope="library" />} />
          <Route path="bookmarks" element={<SearchPage key="bookmarks" scope="bookmarks" />} />
          <Route path="publications/:id" element={<Publication />} />
          <Route path="settings" element={<SettingsPage />} />
          <Route path="sync" element={<SyncPage />} />
          <Route path="*" element={<NotFound />} />
        </Route>
      </Routes>
    </BrowserRouter>
  </QueryClientProvider>,
)
