// Small shared UI primitives used across views.

export function StatCard({ label, value, sub }) {
  return (
    <div className="card stat-card">
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
      {sub ? <div className="stat-sub">{sub}</div> : null}
    </div>
  )
}

export function Panel({ title, children, actions }) {
  return (
    <div className="card panel">
      {(title || actions) && (
        <div className="panel-head">
          {title ? <h2>{title}</h2> : <span />}
          {actions}
        </div>
      )}
      {children}
    </div>
  )
}

export function ApproxBadge({ text = 'approximate' }) {
  return <span className="badge badge-approx" title="These figures are approximate">≈ {text}</span>
}

export function Loading({ label = 'Loading…' }) {
  return <div className="state state-loading">{label}</div>
}

export function ErrorBox({ error, onRetry }) {
  return (
    <div className="state state-error">
      <strong>Something went wrong.</strong>
      <div className="state-error-msg">{String(error?.message || error)}</div>
      {onRetry ? (
        <button className="btn" onClick={onRetry}>Try again</button>
      ) : null}
    </div>
  )
}

export function EmptyState({
  message = 'No usage imported yet — set ANTHROPIC_ADMIN_KEY and click Import, or import local transcripts.',
}) {
  return <div className="state state-empty">{message}</div>
}

export function RefreshBar({ onImport, busy, lastError }) {
  return (
    <div className="refresh-bar">
      <button className="btn btn-primary" onClick={onImport} disabled={busy}>
        {busy ? 'Importing…' : 'Refresh / Import'}
      </button>
      <span className="refresh-hint">
        Runs <code>POST /api/import</code> (all sources), then reloads this view.
      </span>
      {lastError ? <span className="refresh-error">{String(lastError.message || lastError)}</span> : null}
    </div>
  )
}

export function ProgressBar({ pct }) {
  const clamped = pct === null || pct === undefined ? 0 : Math.min(100, Math.max(0, pct))
  const over = pct !== null && pct !== undefined && pct >= 90
  return (
    <div className="progress">
      <div
        className={`progress-fill${over ? ' progress-fill-warn' : ''}`}
        style={{ width: `${clamped}%` }}
      />
    </div>
  )
}
