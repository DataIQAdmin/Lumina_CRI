import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'

import { api } from '../../api/client'
import type { OrgUser, RoleCode } from '../../api/types'
import { useApi } from '../../api/useApi'
import { useAuth } from '../../auth/AuthContext'
import { Icon } from '../../components/Icon'
import { useToast } from '../../components/Toasts'
import { Card, ErrorAlert } from '../../components/ui'
import { AddUserCard, ROLES } from '../UsersPage'
import { IssuedPassword } from './IssuedPassword'

// Studio > Tenant > Users: everyone who can sign in. Click a username to open their page.
export function StudioUsers() {
  const { user: me } = useAuth()
  const toast = useToast()
  const { data, error, loading, reload } = useApi(() => api.users(), [])
  const [query, setQuery] = useState('')
  const [profile, setProfile] = useState<RoleCode | ''>('')
  const [access, setAccess] = useState<'' | 'on' | 'off'>('')
  const [picked, setPicked] = useState<number[]>([])
  const [adding, setAdding] = useState(false)
  const [issued, setIssued] = useState<OrgUser | null>(null)

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase()
    return (data ?? []).filter(
      (u) =>
        (!q || u.username.includes(q) || u.name.toLowerCase().includes(q)) &&
        (!profile || u.role === profile) &&
        (!access || u.is_active === (access === 'on')),
    )
  }, [data, query, profile, access])

  const setActive = async (users: OrgUser[], active: boolean) => {
    const todo = users.filter((u) => u.username !== me?.username && u.is_active !== active)
    try {
      for (const u of todo) await api.updateUser(u.id, { is_active: active })
      toast('success', `${todo.length} user${todo.length === 1 ? '' : 's'} ${active ? 'enabled' : 'disabled'}.`)
    } catch (e) {
      toast('error', (e as Error).message)
    }
    setPicked([])
    reload()
  }

  const allPicked = rows.length > 0 && rows.every((u) => picked.includes(u.id))
  const pickedUsers = rows.filter((u) => picked.includes(u.id))

  return (
    <>
      {issued && <IssuedPassword user={issued} onClose={() => setIssued(null)} />}
      {adding && (
        <AddUserCard
          onAdded={(u) => {
            setIssued(u)
            setAdding(false)
            toast('success', `${u.username} added.`)
            reload()
          }}
        />
      )}
      <Card flush>
        <div className="su-toolbar">
          <label className="su-search">
            <Icon name="search" size={15} />
            <input placeholder="Search username or name" value={query} onChange={(e) => setQuery(e.target.value)} />
            {query && (
              <button type="button" className="btn btn-ghost btn-icon" aria-label="Clear search" onClick={() => setQuery('')}>
                <Icon name="x" size={14} />
              </button>
            )}
          </label>
          <select className="select su-filter" value={profile} onChange={(e) => setProfile(e.target.value as RoleCode | '')} aria-label="Profile">
            <option value="">All profiles</option>
            {ROLES.map((r) => (
              <option key={r.value} value={r.value}>{r.label}</option>
            ))}
          </select>
          <select className="select su-filter" value={access} onChange={(e) => setAccess(e.target.value as '' | 'on' | 'off')} aria-label="Access">
            <option value="">All access</option>
            <option value="on">Enabled</option>
            <option value="off">Disabled</option>
          </select>
          {pickedUsers.length > 0 && (
            <>
              <button type="button" className="btn btn-sm" onClick={() => setActive(pickedUsers, true)}>Enable {pickedUsers.length}</button>
              <button type="button" className="btn btn-sm" onClick={() => setActive(pickedUsers, false)}>Disable {pickedUsers.length}</button>
            </>
          )}
          <button type="button" className="btn btn-primary su-create" onClick={() => setAdding((v) => !v)}>
            <Icon name={adding ? 'x' : 'customers'} size={16} /> {adding ? 'Close' : 'Create user'}
          </button>
        </div>
        {error && <ErrorAlert message={error} />}
        <div className="table-wrap">
          <table className="table su-table">
            <thead>
              <tr>
                <th className="su-check">
                  <input
                    type="checkbox"
                    aria-label="Select all"
                    checked={allPicked}
                    onChange={() => setPicked(allPicked ? [] : rows.map((u) => u.id))}
                  />
                </th>
                <th>Username</th>
                <th>Name</th>
                <th>Access</th>
                <th>Profile</th>
                <th className="right">Permissions</th>
              </tr>
            </thead>
            <tbody>
              {loading && !data && (
                <tr><td colSpan={6} className="muted">Loading users…</td></tr>
              )}
              {data && rows.length === 0 && (
                <tr><td colSpan={6} className="muted">No users match.</td></tr>
              )}
              {rows.map((u) => {
                const self = u.username === me?.username
                return (
                  <tr key={u.id}>
                    <td className="su-check">
                      <input
                        type="checkbox"
                        aria-label={`Select ${u.username}`}
                        checked={picked.includes(u.id)}
                        onChange={() => setPicked((p) => (p.includes(u.id) ? p.filter((x) => x !== u.id) : [...p, u.id]))}
                      />
                    </td>
                    <td>
                      <Link to={`/studio/tenant/users/${u.id}`} className="su-user">{u.username}</Link>
                    </td>
                    <td>{u.name}</td>
                    <td>
                      <Switch
                        on={u.is_active}
                        disabled={self}
                        title={self ? 'You cannot disable yourself' : undefined}
                        onChange={() => setActive([u], !u.is_active)}
                      />
                    </td>
                    <td>{u.role_label}</td>
                    <td className="right">
                      <Link to={`/studio/tenant/users/${u.id}`} className="su-count" title="Pages this person can open">
                        {u.pages_count ?? '—'}
                      </Link>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </Card>
    </>
  )
}

export function Switch({ on, disabled, title, onChange }: { on: boolean; disabled?: boolean; title?: string; onChange: () => void }) {
  return (
    <button type="button" role="switch" aria-checked={on} className={`su-switch${on ? ' is-on' : ''}`} disabled={disabled} title={title} onClick={onChange}>
      <span className="su-knob" aria-hidden="true" />
      <span className="su-switch-text">{on ? 'Enabled' : 'Disabled'}</span>
    </button>
  )
}
