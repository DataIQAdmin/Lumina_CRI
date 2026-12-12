import { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'

import { api } from '../api/client'
import type { Capability } from '../api/types'
import { useAuth } from '../auth/AuthContext'
import { Icon } from './Icon'
import { useScrollLock } from './scrollLock'

type Item = { label: string; hint: string; to: string; needs?: Capability[]; words?: string }

// Every page in the app. Keep in step with the sidebar (Layout.tsx) and Studio (pages/StudioPage.tsx).
const LIMITABLE = ['home', 'customers', 'approvals', 'data-quality', 'customers-data-visual']

const PAGES: Item[] = [
  { label: 'Home', hint: 'Page', to: '/' },
  { label: 'Customers', hint: 'Page', to: '/customers', words: 'golden records people' },
  { label: 'Review queue', hint: 'Page', to: '/approvals', needs: ['view_matches'], words: 'approvals matches duplicates' },
  { label: 'Data quality', hint: 'Page', to: '/data-quality', words: 'accuracy completeness trust' },
  { label: 'Customers data visual', hint: 'Page', to: '/customers-data-visual', needs: ['view_breakdown'], words: 'breakdown chart country' },
  { label: 'Change password', hint: 'Account', to: '/password' },
  { label: 'Studio', hint: 'Studio', to: '/studio', needs: ['manage_users'], words: 'admin' },
  { label: 'Users', hint: 'Studio · Tenant', to: '/studio/tenant/users', needs: ['manage_users'], words: 'users and roles staff people' },
  { label: 'Profiles', hint: 'Studio · Tenant', to: '/studio/tenant/profiles', needs: ['manage_users'], words: 'roles page access permissions' },
  { label: 'Sources', hint: 'Studio · Data', to: '/studio/data/sources', needs: ['manage_users'], words: 'connectors' },
  { label: 'Field mapping', hint: 'Studio · Data', to: '/studio/data/field-mapping', needs: ['manage_users'], words: 'map columns' },
  { label: 'Data profiling', hint: 'Studio · Data', to: '/studio/data/profiling', needs: ['manage_users'] },
  { label: 'Rules', hint: 'Studio · Data', to: '/studio/data/rules', needs: ['manage_users'], words: 'regex validation' },
  { label: 'Silver layer', hint: 'Studio · Data', to: '/studio/data/silver', needs: ['manage_users'], words: 'clean rows held back' },
  { label: 'Regex library', hint: 'Studio · Data', to: '/studio/data/regex', needs: ['manage_users'], words: 'patterns' },
  { label: 'AI governance', hint: 'Studio', to: '/studio/ai-governance', needs: ['view_audit'], words: 'ai usage questions ratings compliance' },
  { label: 'Settings', hint: 'Studio', to: '/studio/settings', needs: ['manage_users'], words: 'matching trust score source order' },
  { label: 'Audit log', hint: 'Studio', to: '/studio/audit', needs: ['manage_users'], words: 'history events' },
  { label: 'New connector', hint: 'Studio · Data', to: '/connectors/new', needs: ['manage_connectors'], words: 'add source' },
]

// Ctrl+K: jump to any page or profiled table by typing its name.
export function CommandPalette({ onClose }: { onClose: () => void }) {
  const navigate = useNavigate()
  const { user } = useAuth()
  // Only pages this person can open: their capabilities, and their page access from Studio > Profiles.
  const pages = useMemo(
    () =>
      PAGES.filter((p) => {
        if (p.needs && !p.needs.some((c) => user?.capabilities.includes(c))) return false
        const key = p.to.split('/')[1] || 'home'
        return !user?.pages || !LIMITABLE.includes(key) || user.pages.includes(key)
      }),
    [user],
  )
  useScrollLock()
  const [q, setQ] = useState('')
  const [tables, setTables] = useState<Item[]>([])
  const [at, setAt] = useState(0)

  useEffect(() => {
    let live = true
    api.rawSources().then(async ({ sources }) => {
      const found: Item[] = []
      // All sources at once, not one after another.
      const withTables = sources.filter((x) => x.tables > 0)
      const lists = await Promise.all(withTables.map((s) => api.rawTables(s.code).catch(() => null)))
      lists.forEach((t, i) => {
        const s = withTables[i]
        t?.tables.forEach((x) => found.push({ label: x.name, hint: `Table · ${s.name}`, to: `/studio/data/profiling?${new URLSearchParams({ source: s.code, table: x.name })}` }))
      })
      if (live) setTables(found)
    }, () => undefined)
    return () => {
      live = false
    }
  }, [])

  const items = useMemo(() => {
    const term = q.trim().toLowerCase()
    const hit = (i: Item) => `${i.label} ${i.hint} ${i.words ?? ''}`.toLowerCase().includes(term)
    // Tables open profiling, which is in Studio: only for people who can open Studio.
    const canTables = !!user?.capabilities.includes('manage_users')
    return [...pages.filter(hit), ...(canTables && term ? tables.filter(hit) : [])].slice(0, 20)
  }, [q, tables, pages, user])
  const go = (item: Item | undefined) => {
    if (!item) return
    onClose()
    navigate(item.to)
  }

  return (
    <div className="dlg-scrim is-top" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <section className="dlg is-md palette" role="dialog" aria-modal="true" aria-label="Search">
        <label className="palette-in">
          <Icon name="search" size={18} />
          <input
            autoFocus
            placeholder="Search pages and tables"
            aria-label="Search"
            value={q}
            onChange={(e) => {
              setQ(e.target.value)
              setAt(0)
            }}
            onKeyDown={(e) => {
              if (e.key === 'Escape') onClose()
              if (e.key === 'ArrowDown') setAt(Math.min(at + 1, items.length - 1))
              if (e.key === 'ArrowUp') setAt(Math.max(at - 1, 0))
              if (e.key === 'Enter') go(items[at])
            }}
          />
          <kbd>Esc</kbd>
        </label>
        <div className="palette-list" role="listbox">
          {items.length === 0 && <p className="muted palette-empty">Nothing found.</p>}
          {items.map((item, i) => (
            <button
              key={`${item.to}`}
              type="button"
              role="option"
              aria-selected={i === at}
              className={i === at ? 'is-on' : undefined}
              onMouseEnter={() => setAt(i)}
              onClick={() => go(item)}
            >
              <span>{item.label}</span>
              <small>{item.hint}</small>
            </button>
          ))}
        </div>
      </section>
    </div>
  )
}
