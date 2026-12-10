import { useEffect, useState } from 'react'
import { NavLink, Navigate, Route, Routes } from 'react-router-dom'

import { api } from '../../api/client'
import type { PageAccess, RoleCode } from '../../api/types'
import { useApi } from '../../api/useApi'
import { Loader } from '../../components/Loader'
import { useToast } from '../../components/Toasts'
import { Icon } from '../../components/Icon'
import { Card, ErrorAlert } from '../../components/ui'
import { PersonPage } from './PersonPage'
import { StudioUsers } from './StudioUsers'

// Studio > Tenant: people, their roles, and which pages each role can open.
export function TenantSection() {
  return (
    <div className="studio-section">
      <nav className="studio-subnav" aria-label="Tenant">
        <NavLink to="/studio/tenant/users" className="studio-subtab">Users</NavLink>
        <NavLink to="/studio/tenant/profiles" className="studio-subtab">Profiles</NavLink>
      </nav>
      <Routes>
        <Route index element={<Navigate to="/studio/tenant/users" replace />} />
        <Route path="users" element={<StudioUsers />} />
        <Route path="users/:id" element={<PersonPage />} />
        <Route path="profiles" element={<PageAccessEditor />} />
        <Route path="*" element={<Navigate to="/studio/tenant/users" replace />} />
      </Routes>
    </div>
  )
}

// One row per role, one column per page. Ticked = the role sees that page in its menu and can open it.
function PageAccessEditor() {
  const toast = useToast()
  const { data, error, loading } = useApi(() => api.pageAccess(), [])
  const [access, setAccess] = useState<PageAccess | null>(null)
  const [draft, setDraft] = useState<Record<string, string[]>>({})
  const [saving, setSaving] = useState<string | null>(null)

  useEffect(() => {
    if (data) load(data)
  }, [data])

  function load(a: PageAccess) {
    setAccess(a)
    const all = a.pages.map((p) => p.key)
    setDraft(Object.fromEntries(a.roles.map((r) => [r.role, r.pages ?? all])))
  }

  const toggle = (role: string, key: string) =>
    setDraft((d) => ({ ...d, [role]: d[role].includes(key) ? d[role].filter((k) => k !== key) : [...d[role], key] }))

  const save = async (role: RoleCode, pages: string[] | null) => {
    setSaving(role)
    try {
      load(await api.savePageAccess(role, pages))
      toast('success', 'Page access saved.')
    } catch (e) {
      toast('error', (e as Error).message)
    } finally {
      setSaving(null)
    }
  }

  if (error) return <ErrorAlert message={error} />
  if (loading || !access) return <Loader label="Loading page access" />

  const allKeys = access.pages.map((p) => p.key)
  // Pages the role can really open: ticked and allowed by its capabilities.
  const open = (r: PageAccess['roles'][number]) => (r.pages ?? allKeys).filter((k) => r.allowed.includes(k))
  return (
    <Card
      flush
      title="Profiles"
      description="Each profile is a set of menu pages. Everyone with that profile gets those pages; extra pages for one person are set on their own page. A lock means the profile's role cannot open that page at all. Studio pages are for administrators only. Organization admins always see every page. A role still cannot do what its role does not allow, even on a page it can open."
    >
      <div className="table-wrap">
        <table className="table studio-access">
          <thead>
            <tr>
              <th>Profile</th>
              {access.pages.map((p) => (
                <th key={p.key} className="studio-access-col">{p.label}</th>
              ))}
              <th />
            </tr>
          </thead>
          <tbody>
            {access.roles.map((r) => {
              const picked = draft[r.role] ?? allKeys
              const saved = r.pages ?? allKeys
              const changed = picked.length !== saved.length || picked.some((k) => !saved.includes(k))
              return (
                <tr key={r.role}>
                  <th scope="row">
                    {r.label}
                    <div className="text-xs muted">
                      {r.users} user{r.users === 1 ? '' : 's'} · {open(r).length} of {r.allowed.length} pages
                    </div>
                  </th>
                  {access.pages.map((p) => {
                    const can = r.allowed.includes(p.key)
                    return (
                      <td key={p.key} className="studio-access-col">
                        {can ? (
                          <input
                            type="checkbox"
                            aria-label={`${r.label}: ${p.label}`}
                            checked={picked.includes(p.key)}
                            onChange={() => toggle(r.role, p.key)}
                          />
                        ) : (
                          <span className="studio-locked" title={`This profile's role cannot open ${p.label} (needs ${p.needs?.replace('_', ' ')})`}>
                            <Icon name="lock" size={14} />
                          </span>
                        )}
                      </td>
                    )
                  })}
                  <td className="studio-access-actions">
                    <button
                      type="button"
                      className="btn btn-sm btn-primary"
                      disabled={!changed || picked.length === 0 || saving === r.role}
                      title={picked.length === 0 ? 'Leave at least one page on' : undefined}
                      onClick={() => save(r.role, picked.length === allKeys.length ? null : picked)}
                    >
                      {saving === r.role ? 'Saving…' : 'Save'}
                    </button>
                    {r.pages !== null && (
                      <button type="button" className="btn btn-sm btn-ghost" disabled={saving === r.role} onClick={() => save(r.role, null)}>
                        Allow all
                      </button>
                    )}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </Card>
  )
}
