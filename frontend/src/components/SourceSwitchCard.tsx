import { useState } from 'react'

import { api } from '../api/client'
import type { Source } from '../api/types'
import { Icon } from './Icon'
import { useToast } from './Toasts'
import { Card } from './ui'

// Connector setup: switch a source off (Lumina stops reading it and matching leaves it out) or back on.
// Nothing is deleted either way; the change shows on Customers after matching runs again.
export function SourceSwitchCard({ source, onChanged }: { source: Source; onChanged: () => void }) {
  const toast = useToast()
  const [busy, setBusy] = useState(false)
  const on = source.enabled

  const flip = async () => {
    setBusy(true)
    try {
      await api.updateSource(source.code, { enabled: !on })
      toast(
        'success',
        on
          ? `${source.name} switched off. Run matching again to leave it out of the customers.`
          : `${source.name} switched on. Run matching again to bring its customers back.`,
      )
      onChanged()
    } catch (e) {
      toast('error', (e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card
      title={on ? 'Switched on' : 'Switched off'}
      description={
        on
          ? 'Lumina reads this source, and matching uses it for customers and golden records.'
          : 'Lumina does not read this source, and matching leaves it out. Nothing it read is deleted.'
      }
    >
      <button type="button" className={on ? 'btn' : 'btn btn-primary'} disabled={busy} onClick={flip}>
        <Icon name={on ? 'x' : 'check'} size={16} />{' '}
        {busy ? (on ? 'Switching off…' : 'Switching on…') : on ? 'Switch off' : 'Switch on'}
      </button>
    </Card>
  )
}
