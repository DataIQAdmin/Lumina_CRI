import { Component, type ReactNode } from 'react'

const RELOADED = 'lumina-reloaded-after-error'

// A page that fails to draw shows a message here instead of turning the whole screen white.
// When the browser holds a mix of old and new app files (after the development server restarts, or after a new
// version is deployed while a tab stays open), calls like "api.match is not a function" fail: the page reloads
// itself once to fetch every file fresh. A second failure soon after shows the message, so it never loops.
export class PageErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state: { error: Error | null } = { error: null }

  static getDerivedStateFromError(error: Error) {
    return { error }
  }

  componentDidCatch(error: Error) {
    const stale = /is not a function|is not defined|dynamically imported module|Importing a module script failed/i.test(
      error.message,
    )
    let last = 0
    try {
      last = Number(sessionStorage.getItem(RELOADED) || 0)
    } catch {
      // storage blocked: just show the message
    }
    if (stale && Date.now() - last > 30_000) {
      try {
        sessionStorage.setItem(RELOADED, String(Date.now()))
      } catch {
        // storage blocked: the reload still happens once per page load
      }
      window.location.reload()
    }
  }

  render() {
    if (!this.state.error) return this.props.children
    return (
      <section className="card" role="alert" style={{ padding: 24 }}>
        <h2>This page could not be shown</h2>
        <p className="muted">{this.state.error.message}</p>
        <button type="button" className="btn btn-primary" onClick={() => window.location.reload()}>
          Reload the page
        </button>
      </section>
    )
  }
}
