import { useEffect, useState } from 'react'
import { Link, NavLink, Navigate, Outlet, useLocation } from 'react-router-dom'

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
      { to: '/', label: 'Home', icon: 'home', end: true },
      { to: '/customers', label: 'Customers', icon: 'customers' },
      { to: '/approvals', label: 'Review queue', icon: 'inbox', needs: ['view_matches'] },
      { to: '/data-quality', label: 'Data quality', icon: 'gauge' },
    ],
  },
  {
    label: 'Admin',
    items: [
      { to: '/studio', label: 'Studio', icon: 'studio', needs: ['manage_users'] },
      { to: '/customers-data-visual', label: 'Customers data visual', icon: 'chart', needs: ['view_breakdown'] },
    ],
  },
]

// Studio > Tenant > Page access works on these keys: the first part of the path ('' is Home).
function pageKey(path: string) {
  return path.split('/')[1] || 'home'
}

// Page keys an administrator can switch off per role (same list as backend accounts/pages.py).
const LIMITABLE = new Set(['home', 'sources', 'profiling', 'rules', 'silver', 'field-mapping', 'regex', 'customers', 'approvals', 'data-quality', 'customers-data-visual', 'audit'])

const PAGE_TITLES = [
  { path: '/connectors', title: 'Sources' },
  { path: '/customers-data-visual', title: 'Customers data visual' },
  { path: '/customers', title: 'Customers' },
  { path: '/approvals', title: 'Review queue' },
  { path: '/data-quality', title: 'Data quality' },
  { path: '/password', title: 'Change password' },
  { path: '/studio', title: 'Studio' },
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
  // Desktop menu: open with names by default; the arrow collapses it to icons. Remembered on this browser.
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem('lumina.rail') === 'collapsed')
  const toggleRail = () => {
    setCollapsed((c) => {
      localStorage.setItem('lumina.rail', c ? 'open' : 'collapsed')
      return !c
    })
    setTip(null)
  }
  // Icon rail: the name of the hovered icon shows in a small label beside it.
  const [tip, setTip] = useState<{ text: string; top: number } | null>(null)
  const showTip = (text: string) => (e: React.MouseEvent | React.FocusEvent) => {
    if (!collapsed) return
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect()
    setTip({ text, top: r.top + r.height / 2 })
  }
  const tipProps = (text: string) => ({ onMouseEnter: showTip(text), onFocus: showTip(text), onMouseLeave: () => setTip(null), onBlur: () => setTip(null) })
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

  // A role limited in Studio sees only its pages. Pages outside the list (Studio, Settings, Users…) follow capabilities.
  const pageAllowed = (path: string) => !user?.pages || !LIMITABLE.has(pageKey(path)) || user.pages.includes(pageKey(path))
  const blocked = !pageAllowed(location.pathname)
  const firstAllowed = user?.pages?.[0]

  const page = location.pathname === '/' ? { title: 'Home' } : PAGE_TITLES.find((p) => location.pathname.startsWith(p.path))

  return (
    <div className={`shell${genieOpen ? ' genie-open' : ''}${collapsed ? ' rail-collapsed' : ''}`}>
      <aside id="main-nav" className={`sidebar${navOpen ? ' open' : ''}`} aria-label="Main navigation">
        <Link to="/" className="brand" onClick={closeNav} {...tipProps('Home')}>
          <BrandMark />
          <div className="rail-text">
            <div className="brand-name">Lumina</div>
            <div className="brand-sub">Data operations platform</div>
          </div>
        </Link>
        <button
          type="button"
          className="rail-toggle"
          onClick={toggleRail}
          aria-label={collapsed ? 'Expand menu' : 'Collapse menu'}
          aria-expanded={!collapsed}
          {...tipProps(collapsed ? 'Expand menu' : 'Collapse menu')}
        >
          <Icon name="chevronRight" size={14} />
        </button>

        {GROUPS.map((group) => ({ ...group, items: group.items.filter((i) => (!i.needs || i.needs.some((c) => user?.capabilities.includes(c))) && pageAllowed(i.to)) }))
          .filter((group) => group.items.length > 0)
          .map((group) => (
          <nav key={group.label} className="nav-group" aria-label={group.label}>
            {group.label && (
              <div className="nav-label">
                <span className="rail-text">{group.label}</span>
              </div>
            )}
            {group.items.map((item) => (
              <NavLink key={item.to} to={item.to} end={item.end} className={`nav-link${item.sub ? ' is-sub' : ''}`} onClick={closeNav} aria-label={item.label} {...tipProps(item.label)}>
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
          <span className="sidebar-avatar" {...tipProps(`${user?.name ?? ''} · ${user?.role_label ?? ''}`)}>
            <Avatar name={user?.name ?? ''} />
          </span>
          <div className="sidebar-user rail-text">
            <strong>{user?.name}</strong>
            <span>{user?.role_label}</span>
          </div>
          <button
            type="button"
            className="btn btn-ghost btn-icon theme-toggle"
            onClick={toggleTheme}
            {...tipProps(theme === 'light' ? 'Dark theme' : 'Light theme')}
          >
            <Icon name={theme === 'light' ? 'moon' : 'sun'} label={theme === 'light' ? 'Dark theme' : 'Light theme'} />
          </button>
          <Link to="/password" className="btn btn-ghost btn-icon" onClick={closeNav} {...tipProps('Change password')}>
            <Icon name="key" label="Change password" />
          </Link>
          <button type="button" className="btn btn-ghost btn-icon" onClick={logout} {...tipProps('Sign out')}>
            <Icon name="logout" label="Sign out" />
          </button>
        </div>
      </aside>
      {tip && !navOpen && (
        <div className="rail-tip" role="tooltip" style={{ top: tip.top }}>
          {tip.text}
        </div>
      )}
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
              {blocked ? (
                firstAllowed && firstAllowed !== pageKey(location.pathname) ? (
                  <Navigate to={firstAllowed === 'home' ? '/' : `/${firstAllowed}`} replace />
                ) : (
                  <p className="muted">Your role does not have access to this page.</p>
                )
              ) : (
                <Outlet />
              )}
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
