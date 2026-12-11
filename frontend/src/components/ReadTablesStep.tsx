import { type ReactNode, useEffect, useState, useSyncExternalStore } from 'react'
import { Link } from 'react-router-dom'

import { api } from '../api/client'
import type { RawTable, Source } from '../api/types'
import { useCan } from '../auth/AuthContext'
import { formatRelative } from '../format'
import { profileJob } from '../profileJob'
import { Icon } from './Icon'
import { Loader } from './Loader'
import { n } from './Lx'
import { Card } from './ui'

// Connector setup, after the connection: pick the tables that hold customers and read them now, so Field mapping
// has their columns straight away. Reading only runs SELECT/find on the source; nothing is written to it.
export function ReadTablesStep({ source, title }: { source: Source; title: ReactNode }) {
  const canRead = useCan('manage_sources')
  const [names, setNames] = useState<string[] | null>(null)
  const [done, setDone] = useState<RawTable[]>([])
  const [error, setError] = useState<string | null>(null)
  const [ticked, setTicked] = useState<Set<string>>(new Set())
  const job = useSyncExternalStore(profileJob.subscribe, profileJob.get)
  const running = !!job && job.code === source.code && job.finished === null
  const finished = job?.code === source.code ? job.finished : null

  const look = () => {
    setError(null)
    setNames(null)
    api.rawDiscover(source.code).then((f) => setNames(f.tables), (e: Error) => setError(e.message))
  }
  useEffect(() => {
    if (canRead) look()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [source.code, canRead])
  // When a read ends, show what it read.
  useEffect(() => {
    api.rawTables(source.code).then((t) => setDone(t.tables), () => undefined)
  }, [source.code, finished])

  if (!canRead) return null
  const info = (t: string) => done.find((d) => d.name === t)
  const tables = names ?? []
  const toggle = (t: string) =>
    setTicked((old) => {
      const next = new Set(old)
      if (next.has(t)) next.delete(t)
      else next.add(t)
      return next
    })
  const read = () => {
    profileJob.start(source.code, source.name, tables.filter((t) => ticked.has(t)))
    setTicked(new Set())
  }

  return (
    <Card
      title={title}
      description="Tick the tables or collections that hold customers. Lumina reads them now (read-only), so you can map their fields next."
      actions={
        <button type="button" className="btn btn-sm" onClick={look} disabled={names === null && !error}>
          <Icon name="refresh" size={14} /> Look again
        </button>
      }
    >
      {error && (
        <p className="sx-error">
          {error} Save and test the connection above, then click Look again.
        </p>
      )}
      {names === null && !error && <Loader kind="scan" label="Asking the source for its tables" />}
      {names !== null && tables.length === 0 && <p className="muted">The source has no tables Lumina can read.</p>}
      {tables.length > 0 && (
        <div className="sx-checks">
          {tables.map((t) => {
            const d = info(t)
            return (
              <label key={t}>
                <input type="checkbox" checked={ticked.has(t)} disabled={running} onChange={() => toggle(t)} />
                <span className="sx-grow">
                  <b>{t}</b>
                  <small>{d ? `${n(d.rows)} rows · read ${formatRelative(d.read_at)}` : 'Not read yet'}</small>
                </span>
                {d && <span className="lx-pill is-ok">Read</span>}
              </label>
            )
          })}
        </div>
      )}
      <div className="row" style={{ marginTop: 12 }}>
        <button type="button" className="btn btn-primary" disabled={!ticked.size || running} onClick={read}>
          {running ? 'Reading…' : `Read ${ticked.size || ''} ${ticked.size === 1 ? 'table' : 'tables'}`}
        </button>
        {done.length > 0 && (
          <Link className="btn" to={`/studio/data/field-mapping?source=${encodeURIComponent(source.code)}`}>
            Next: map fields <Icon name="chevron-right" size={14} />
          </Link>
        )}
      </div>
    </Card>
  )
}
