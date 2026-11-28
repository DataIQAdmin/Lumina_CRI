import { useEffect, useState } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'

import { api } from '../api/client'
import type { Capability } from '../api/types'
import { applyTheme, getTheme, type Theme } from '../theme'
import { useAuth } from '../auth/AuthContext'
import { BrandMark } from './BrandMark'
import { CommandPalette } from './CommandPalette'
import { useScrollLock } from './scrollLock'
import { Icon, type IconName } from './Icon'
import { GeniePanel, onOpenGenie } from './GeniePanel'
import { ProfileJobPanel } from './ProfileJobPanel'
import { Avatar } from './ui'
import { PageErrorBoundary } from './PageErrorBoundary'
import { useReading } from './useReading'

type NavItem = { to: string; label: string; icon: IconName; end?: boolean; needs?: Capability[] }

// Data work is split into dedicated destinations, with the regex library as a peer feature in the menu.
const GROUPS: { label: string; items: (NavItem & { sub?: boolean })[] }[] = [
  {
    label: '',
    items: [
      { to: '/', label: 'Home', icon: 'overview', end: true },
      { to: '/sources', label: 'Sources', icon: 'connectors' },
      { to: '/profiling', label: 'Data profiling', icon: 'shield' },
      { to: '/rules', label: 'Rules', icon: 'sliders' },
      { to: '/silver', label: 'Silver layer', icon: 'layers' },
      { to: '/field-mapping', label: 'Field mapping', icon: 'merge', needs: ['manage_sources'] },
      { to: '/regex', label: 'Regex library', icon: 'key', needs: ['manage_sources'] },
      { to: '/customers', label: 'Customers', icon: 'customers' },
      { to: '/approvals', label: 'Review queue', icon: 'check', needs: ['view_matches'] },
      { to: '/data-quality', label: 'Data quality', icon: 'overview' },
    ],
  },
  {
    label: 'Admin',
    items: [
      { to: '/settings', label: 'Settings', icon: 'sliders', needs: ['manage_settings'] },
      { to: '/users', label: 'Users and roles', icon: 'customers', needs: ['manage_users'] },
      { to: '/customers-data-visual', label: 'Customers data visual', icon: 'overview', needs: ['view_breakdown'] },
      { to: '/audit', label: 'Audit log', icon: 'audit', needs: ['view_audit'] },
    ],
  },
]

const PAGE_TITLES = [
  { path: '/sources', title: 'Sources' },
  { path: '/connectors', title: 'Sources' },
  { path: '/customers-data-visual', title: 'Customers data visual' },
  { path: '/customers', title: 'Customers' },
  { path: '/approvals', title: 'Review queue' },
  { path: '/data-quality', title: 'Data quality' },
  { path: '/audit', title: 'Audit log' },
  { path: '/users', title: 'Users and roles' },
  { path: '/settings', title: 'Settings' },
  { path: '/password', title: 'Change password' },
  { path: '/profiling', title: 'Data profiling' },
  { path: '/rules', title: 'Rules' },
  { path: '/silver', title: 'Silver layer' },
  { path: '/regex', title: 'Regex library' },
]

export function Layout() {
  const { user, logout } = useAuth()
  const location = useLocation()
  const reading = useReading()
  const [pending, setPending] = useState<number | null>(null)
  const [pendingCorrections, setPendingCorrections] = useState<number | null>(null)
  const [theme, setTheme] = useState<Theme>(getTheme)
  // Phones and small tablets: the menu is a drawer that slides in from the left.
  const [navOpen, setNavOpen] = useState(false)
  const [palette, setPalette] = useState(false)
  const [genieOpen, setGenieOpen] = useState(false)
  useScrollLock(navOpen)
  useEffect(() => onOpenGenie(() => setGenieOpen(true)), [])
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setPalette(true)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
  const closeNav = () => setNavOpen(false)

  useEffect(() => {
    if (!navOpen) return
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setNavOpen(false)
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [navOpen])

  const toggleTheme = () => {
    const next = theme === 'light' ? 'dark' : 'light'
    applyTheme(next)
    setTheme(next)
  }

  // Refresh the "Match review" count whenever the user moves between pages.
  const canSeeMatches = !!user?.capabilities.includes('view_matches')
  const canApprove = !!user?.capabilities.includes('approve_corrections')
  useEffect(() => {
    if (canApprove) {
      api
        .pendingCorrections()
        .then((page) => setPendingCorrections(page.count))
        .catch(() => setPendingCorrections(null))
    }
    if (canSeeMatches) {
      api
        .match()
        .then((m) => setPending(m.summary.review + m.summary.conflicts))
        .catch(() => setPending(null))
    }
  }, [location.pathname, canSeeMatches, canApprove])

  const page = location.pathname === '/' ? { title: 'Home' } : PAGE_TITLES.find((p) => location.pathname.startsWith(p.path))

  return (
    <div className={`shell${genieOpen ? ' genie-open' : ''}`}>
      <aside id="main-nav" className={`sidebar${navOpen ? ' open' : ''}`} aria-label="Main navigation">
        <Link to="/" className="brand" title="Go to Home" onClick={closeNav}>
          <BrandMark />
          <div className="rail-text">
            <div className="brand-name">Lumina</div>
            <div className="brand-sub">Data operations platform</div>
          </div>
        </Link>

        {GROUPS.map((group) => ({ ...group, items: group.items.filter((i) => !i.needs || i.needs.some((c) => user?.capabilities.includes(c))) }))
          .filter((group) => group.items.length > 0)
          .map((group) => (
          <nav key={group.label} className="nav-group" aria-label={group.label}>
            {group.label && (
              <div className="nav-label">
                <span className="rail-text">{group.label}</span>
              </div>
            )}
            {group.items.map((item) => (
              <NavLink key={item.to} to={item.to} end={item.end} className={`nav-link${item.sub ? ' is-sub' : ''}`} onClick={closeNav}>
                <Icon name={item.icon} />
                <span className="rail-text">{item.label}</span>
                {item.to === '/customers' && pending ? <span className="nav-count">{pending}</span> : null}
                {item.to === '/approvals' && pendingCorrections ? (
                  <span className="nav-count">{pendingCorrections}</span>
                ) : null}
              </NavLink>
            ))}
          </nav>
        ))}

        <div className="sidebar-foot">
          <Avatar name={user?.name ?? ''} />
          <div className="sidebar-user rail-text">
            <strong>{user?.name}</strong>
            <span>{user?.role_label}</span>
          </div>
          <button
            type="button"
            className="btn btn-ghost btn-icon theme-toggle"
            onClick={toggleTheme}
            title={theme === 'light' ? 'Switch to dark theme' : 'Switch to light theme'}
          >
            <Icon name={theme === 'light' ? 'moon' : 'sun'} label={theme === 'light' ? 'Dark theme' : 'Light theme'} />
          </button>
          <Link to="/password" className="btn btn-ghost btn-icon" title="Change password" onClick={closeNav}>
            <Icon name="key" label="Change password" />
          </Link>
          <button type="button" className="btn btn-ghost btn-icon" onClick={logout} title="Sign out">
            <Icon name="logout" label="Sign out" />
          </button>
        </div>
      </aside>
      {navOpen && <div className="nav-backdrop" onClick={closeNav} aria-hidden="true" />}

      <main className="content">
        <header className="topbar glass">
          <button
            type="button"
            className="btn btn-ghost btn-icon menu-btn"
            onClick={() => setNavOpen(true)}
            aria-label="Open menu"
            aria-expanded={navOpen}
            aria-controls="main-nav"
          >
            <Icon name="menu" />
          </button>
          <Link to="/" className="topbar-brand" title="Go to Home">
            <BrandMark size={28} />
            <span>{page?.title ?? 'Lumina'}</span>
          </Link>
          <div className="topbar-path">
            <Link to="/" className="topbar-home">
              Lumina
            </Link>
            <Icon name="chevronRight" size={14} />
            <strong>{page?.title ?? 'Workspace'}</strong>
          </div>
          <div className="topbar-right">
            <button type="button" className="find" onClick={() => setPalette(true)} aria-label="Search (Ctrl K)">
              <Icon name="search" size={15} />
              <span className="find-text">Search pages and tables…</span>
              <kbd>Ctrl K</kbd>
            </button>
            <button type="button" className={`genie-trigger${genieOpen ? ' is-active' : ''}`} onClick={() => setGenieOpen((open) => !open)} aria-expanded={genieOpen} aria-controls="genie-panel">
              <span className="genie-trigger-mark" aria-hidden="true"><BrandMark size={20} /></span>
              <span>Lumina AI</span>
            </button>
          </div>
        </header>
        {reading && <div className="read-bar" role="progressbar" aria-label="Loading" />}
        <div className="content-inner">
          <div className={`page${reading ? ' is-reading' : ''}`} aria-busy={reading}>
            {/* keyed by page: moving to another page clears an error shown on the last one */}
            <PageErrorBoundary key={location.pathname}>
              <Outlet />
            </PageErrorBoundary>
          </div>
        </div>
      </main>
      <ProfileJobPanel />
      {palette && <CommandPalette onClose={() => setPalette(false)} />}
      <GeniePanel open={genieOpen} onClose={() => setGenieOpen(false)} />
    </div>
  )
}
