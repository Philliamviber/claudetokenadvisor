import { useCallback } from 'react'
import { api } from './api'
import { useView } from './useView'
import { fmtInt, fmtDate } from './format'
import {
  Panel,
  RefreshBar,
  Loading,
  ErrorBox,
  ApproxBadge,
  ProgressBar,
} from './components.jsx'

export default function Caps() {
  const loader = useCallback(() => api.caps(), [])
  const { data, loading, error, importing, importError, load, refresh } = useView(loader)

  return (
    <div className="view">
      <RefreshBar onImport={refresh} busy={importing} lastError={importError} />
      {loading && <Loading />}
      {error && <ErrorBox error={error} onRetry={load} />}
      {!loading && !error && data && (
        <Panel
          title="Usage caps"
          actions={data.approximate ? <ApproxBadge /> : null}
        >
          {data.note ? <p className="note">{data.note}</p> : null}

          <CapRow
            label="5-hour window"
            cap={data.window_5h}
            extra={
              data.window_5h?.resets_at
                ? <span className="cap-reset">Resets at {fmtDate(data.window_5h.resets_at)}</span>
                : null
            }
          />
          <CapRow label="Weekly" cap={data.weekly} />
        </Panel>
      )}
    </div>
  )
}

function CapRow({ label, cap, extra }) {
  if (!cap) return null
  const capSet = cap.cap_tokens !== null && cap.cap_tokens !== undefined
  return (
    <div className="cap-row">
      <div className="cap-head">
        <span className="cap-label">{label}</span>
        {extra}
      </div>
      {capSet ? (
        <>
          <ProgressBar pct={cap.pct} />
          <div className="cap-meta">
            <span>{fmtInt(cap.used_tokens)} / {fmtInt(cap.cap_tokens)} tokens</span>
            <span className="cap-pct">{cap.pct === null || cap.pct === undefined ? '—' : `${cap.pct}%`}</span>
          </div>
        </>
      ) : (
        <div className="cap-meta">
          <span>{fmtInt(cap.used_tokens)} tokens used</span>
          <span className="cap-unset">not set — configure in Settings</span>
        </div>
      )}
    </div>
  )
}
