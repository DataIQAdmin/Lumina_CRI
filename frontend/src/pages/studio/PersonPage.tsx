import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'

import { api } from '../../api/client'
import type { OrgUser, RoleCode } from '../../api/types'
import { useApi } from '../../api/useApi'
import { useAuth } from '../../auth/AuthContext'
import { formatRelative } from '../../format'
import { Icon } from '../../components/Icon'
import { Loader } from '../../components/Loader'
import { useToast } from '../../components/Toasts'
import { Avatar, Card, ErrorAlert, StatusBadge } from '../../components/ui'
import { ROLES } from '../UsersPage'
import { IssuedPassword } from './IssuedPassword'
import { Switch } from './StudioUsers'

// Studio > Tenant > Users > one person: details, profile (role), access, and extra pages for this person only.
export function PersonPage() {
  const { id } = useParams()
  const { user: me } = useAuth()
  const toast = useToast()
  const userId = Number(id)
  const person = useApi(() => api.user(userId), [userId])
  const access = useApi(() => api.pageAccess(), [])
  const [u, setU] = useState<OrgUser | null>(null)
  const [extra, setExtra] = useState<string[]>([])
  const [issued, setIssued] = useState<OrgUser | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (person.data) show(person.data)
  }, [person.data])

  function show(next: OrgUser) {
    setU(next)
    setExtra(next.extra_pages ?? [])
  }

  const change = async (body: Parameters<typeof api.updateUser>[1], done: string) => {
    setBusy(true)
    try {
      show(await api.updateUser(userId, body))
      toast('success', done)
    } catch (e) {
      toast('error', (e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const reset = async () => {
    setBusy(true)
    try {
      const result = await api.resetPassword(userId)
      show(result)
      setIssued(result)
    } catch (e) {
      toast('error', (e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  if (person.error) return <ErrorAlert message={person.error} />
  if (!u) return <Loader label="Loading person" />

  const self = u.username === me?.username
  const pages = access.data?.pages ?? []
  const fromRole = u.role_pages ?? null // null = every page
  const savedExtra = u.extra_pages ?? []
  const extraChanged = extra.length !== savedExtra.length || extra.some((k) => !savedExtra.includes(k))

  return (
    <div className="person">
      <Link to="/studio/tenant/users" className="person-back">
        <Icon name="arrowLeft" size={14} /> All users
      </Link>
      {issued && <IssuedPassword user={issued} onClose={() => setIssued(null)} />}

      <Card>
        <div className="person-head">
          <Avatar name={u.name} large />
          <div className="person-title">
            <h2>{u.name}</h2>
            <span className="muted">{u.username}</span>
          </div>
          {u.must_change_password && <StatusBadge tone="warn">Temporary password</StatusBadge>}
        </div>
        <dl className="person-facts">
          <div><dt>Access</dt><dd>
            <Switch
              on={u.is_active}
              disabled={self || busy}
              title={self ? 'You cannot disable yourself' : undefined}
              onChange={() => change({ is_active: !u.is_active }, u.is_active ? `${u.username} can no longer sign in.` : `${u.username} can sign in again.`)}
            />
          </dd></div>
          <div><dt>Profile</dt><dd>
            <select
              className="select"
              value={u.role ?? ''}
              disabled={self || busy}
              title={self ? 'Ask another administrator to change your own profile' : undefined}
              onChange={(e) => change({ role: e.target.value as RoleCode }, 'Profile changed.')}
            >
              {!u.role && <option value="">No profile</option>}
              {ROLES.map((r) => (
                <option key={r.value} value={r.value}>{r.label}</option>
              ))}
            </select>
            <div className="text-xs muted">{ROLES.find((r) => r.value === u.role)?.hint}</div>
          </dd></div>
          <div><dt>Last sign-in</dt><dd>{u.last_login ? formatRelative(u.last_login) : 'Never'}</dd></div>
          <div><dt>Created</dt><dd>{formatRelative(u.date_joined)}{u.created_by ? ` by ${u.created_by}` : ''}</dd></div>
          <div><dt>Password</dt><dd>
            <button type="button" className="btn btn-sm" disabled={busy || !u.is_active} onClick={reset}>Reset password</button>
          </dd></div>
        </dl>
      </Card>

      <Card
        title="Page access"
        description={
          fromRole === null
            ? 'This profile opens every page, so there is nothing extra to add.'
            : 'Pages ticked and greyed come from the profile. Tick more to give this person extra pages on top of it.'
        }
        actions={
          fromRole !== null && (
            <button type="button" className="btn btn-primary btn-sm" disabled={!extraChanged || busy} onClick={() => change({ extra_pages: extra }, 'Extra pages saved.')}>
              Save
            </button>
          )
        }
      >
        <div className="person-pages">
          {pages.map((p) => {
            const allowed = access.data?.roles.find((r) => r.role === u.role)?.allowed ?? pages.map((x) => x.key)
            if (!allowed.includes(p.key)) {
              return (
                <label key={p.key} className="person-page is-role" title={`Their profile's role cannot open ${p.label}`}>
                  <Icon name="lock" size={14} />
                  <span>{p.label}</span>
                  <span className="text-xs muted">Not allowed</span>
                </label>
              )
            }
            const viaRole = fromRole === null || fromRole.includes(p.key)
            return (
              <label key={p.key} className={`person-page${viaRole ? ' is-role' : ''}`}>
                <input
                  type="checkbox"
                  checked={viaRole || extra.includes(p.key)}
                  disabled={viaRole || busy}
                  onChange={() => setExtra((x) => (x.includes(p.key) ? x.filter((k) => k !== p.key) : [...x, p.key]))}
                />
                <span>{p.label}</span>
                <span className="text-xs muted">{viaRole ? 'Profile' : extra.includes(p.key) ? 'Extra' : ''}</span>
              </label>
            )
          })}
        </div>
      </Card>
    </div>
  )
}
