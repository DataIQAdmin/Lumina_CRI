import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom'

import type { Capability } from './api/types'

import { AuthProvider, useAuth } from './auth/AuthContext'
import { Icon } from './components/Icon'
import { Layout } from './components/Layout'
import { Loader } from './components/Loader'
import { ToastProvider } from './components/Toasts'
import { OrganizationGate } from './components/OrganizationGate'
import { WakingBanner } from './components/WakingBanner'
import { ORG_BASE } from './organization'
import { AuditPage } from './pages/AuditPage'
import { ChangePasswordPage } from './pages/ChangePasswordPage'
import { DataQualityPage } from './pages/DataQualityPage'
import { FieldMappingPage } from './pages/FieldMappingPage'
import { RegexLibraryPage } from './pages/RegexLibraryPage'
import { ConnectorSetupPage } from './pages/ConnectorSetupPage'
import { CustomersDataVisualPage } from './pages/CustomersDataVisualPage'
import { CustomersPage } from './pages/CustomersPage'
import { GoldenPage } from './pages/GoldenPage'
import { QualityPage } from './pages/QualityPage'
import { ReviewQueuePage } from './pages/ReviewQueuePage'
import { HomePage } from './pages/HomePage'
import { LoginPage } from './pages/LoginPage'
import { NewConnectorPage } from './pages/NewConnectorPage'
import { SettingsPage } from './pages/SettingsPage'
import { UnderBuildingPage } from './pages/UnderBuildingPage'
import { UsersPage } from './pages/UsersPage'
import { StudioPage } from './pages/StudioPage'

// Old page address moved into Studio: go to the new one and keep ?source=…&table=…
function KeepQuery({ to }: { to: string }) {
  const { search } = useLocation()
  return <Navigate to={to + search} replace />
}

function Routed() {
  const { user, checking, logout } = useAuth()
  if (checking) {
    return (
      <main className="splash">
        <Loader label="Opening Lumina" size={72} />
      </main>
    )
  }
  if (!user) return <LoginPage />
  // An administrator set a temporary password: nothing else opens until the person chooses their own.
  if (user.must_change_password) return <ChangePasswordPage forced />
  if (!user.role) {
    return (
      <main className="login">
        <div className="glass login-card" style={{ borderRadius: 'var(--radius-lg)' }}>
          <h1>No role assigned yet</h1>
          <p className="muted">
            You are signed in as <strong>{user.username}</strong>, but your account has no Lumina role. Ask an
            administrator to add you to one of: Relationship manager, Contact centre agent, Data steward, Compliance
            officer.
          </p>
          <button type="button" className="btn" onClick={logout}>
            <Icon name="logout" size={16} /> Sign out
          </button>
        </div>
      </main>
    )
  }
  const can = (c: Capability) => user.capabilities.includes(c)

  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<HomePage />} />
        <Route path="/sources" element={<KeepQuery to="/studio/data/sources" />} />
        <Route path="/customers" element={<CustomersPage />} />
        <Route path="/customers/:person" element={<GoldenPage />} />
        <Route path="/review" element={<Navigate to="/customers?tab=match" replace />} />
        {can('view_matches') && <Route path="/approvals" element={<ReviewQueuePage />} />}
        <Route path="/data-quality" element={<QualityPage />} />
        <Route path="/compliance" element={<UnderBuildingPage title="Compliance" />} />
        {can('view_breakdown') && <Route path="/customers-data-visual" element={<CustomersDataVisualPage />} />}
        <Route path="/audit" element={<KeepQuery to="/studio/audit" />} />
        <Route path="/connectors" element={<Navigate to="/studio/data/sources" replace />} />
        <Route path="/profiling" element={<KeepQuery to="/studio/data/profiling" />} />
        <Route path="/rules" element={<KeepQuery to="/studio/data/rules" />} />
        <Route path="/regex" element={<KeepQuery to="/studio/data/regex" />} />
        <Route path="/silver" element={<KeepQuery to="/studio/data/silver" />} />
        <Route path="/field-mapping" element={<KeepQuery to="/studio/data/field-mapping" />} />
        {can('manage_connectors') && <Route path="/connectors/new" element={<NewConnectorPage />} />}
        {can('manage_connectors') && <Route path="/connectors/:code" element={<ConnectorSetupPage />} />}
        <Route path="/how-it-works" element={<UnderBuildingPage title="How it works" />} />
        <Route path="/password" element={<ChangePasswordPage />} />
        <Route path="/users" element={<Navigate to="/studio/tenant/users" replace />} />
        {can('manage_users') && <Route path="/studio/*" element={<StudioPage />} />}
        <Route path="/settings" element={<Navigate to="/studio/settings" replace />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  )
}

export default function App() {
  return (
    <>
      <WakingBanner />
      <OrganizationGate>
        <AuthProvider>
          <ToastProvider>
            {/* Every page lives under /t/<org>/, so links like "/customers" stay inside this organization. */}
            <BrowserRouter basename={ORG_BASE}>
              <Routed />
            </BrowserRouter>
          </ToastProvider>
        </AuthProvider>
      </OrganizationGate>
    </>
  )
}
