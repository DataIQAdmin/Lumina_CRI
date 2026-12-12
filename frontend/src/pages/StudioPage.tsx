import { NavLink, Navigate, Route, Routes } from 'react-router-dom'

import { Icon, type IconName } from '../components/Icon'
import { PageHeader } from '../components/ui'
import { AuditPage } from './AuditPage'
import { GovernancePage } from './GovernancePage'
import { SettingsPage } from './SettingsPage'
import { DataSection } from './studio/DataSection'
import { TenantSection } from './studio/TenantSection'

// Studio: the administrator's workspace. Each operation is a tab in the Studio navbar.
// Add new operations here: one entry in SECTIONS and one <Route> below.
const SECTIONS: { to: string; label: string; icon: IconName }[] = [
  { to: '/studio/tenant', label: 'Tenant', icon: 'customers' },
  { to: '/studio/data', label: 'Data', icon: 'connectors' },
  { to: '/studio/settings', label: 'Settings', icon: 'gear' },
  { to: '/studio/audit', label: 'Audit log', icon: 'audit' },
  { to: '/studio/ai-governance', label: 'AI governance', icon: 'shield' },
]

export function StudioPage() {
  return (
    <>
      <PageHeader title="Studio" description="Administrator tools for this organization." />
      <nav className="studio-nav" aria-label="Studio">
        {SECTIONS.map((s) => (
          <NavLink key={s.to} to={s.to} className="studio-tab">
            <Icon name={s.icon} size={16} /> {s.label}
          </NavLink>
        ))}
      </nav>
      <Routes>
        <Route index element={<Navigate to="/studio/tenant" replace />} />
        <Route path="tenant/*" element={<TenantSection />} />
        <Route path="data/*" element={<DataSection />} />
        <Route path="settings" element={<div className="studio-section"><SettingsPage /></div>} />
        <Route path="audit" element={<div className="studio-section"><AuditPage /></div>} />
        <Route path="ai-governance" element={<div className="studio-section"><GovernancePage /></div>} />
        <Route path="*" element={<Navigate to="/studio/tenant" replace />} />
      </Routes>
    </>
  )
}
