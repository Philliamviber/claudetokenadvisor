import { useCallback, useEffect, useState } from 'react'
import { api } from './api'
import { useView } from './useView'
import { fmtInt, fmtDate } from './format'
import {
  Panel,
  RefreshBar,
  Loading,
  ErrorBox,
} from './components.jsx'

export default function Sources() {
  const loader = useCallback(async () => {
    const [sources, runs, settings] = await Promise.all([
      api.sources(),
      api.runs(10),
      api.getSettings(),
    ])
    return { sources, runs, settings }
  }, [])

  const { data, loading, error, importing, importError, load, refresh } = useView(loader)

  return (
    <div className="view">
      <RefreshBar onImport={refresh} busy={importing} lastError={importError} />
      {loading && <Loading />}
      {error && <ErrorBox error={error} onRetry={load} />}
      {!loading && !error && data && (
        <>
          <SourceStatus sources={data.sources} />
          <CapsForm settings={data.settings} onSaved={load} />
          <ImportHistory runs={data.runs} />
        </>
      )}
    </div>
  )
}

function SourceLine({ name, enabled, note, rows, lastRun }) {
  return (
    <div className="source-line">
      <div className="source-head">
        <span className={`dot ${enabled ? 'dot-on' : 'dot-off'}`} />
        <strong>{name}</strong>
        <span className="source-state">{enabled ? 'enabled' : 'disabled'}</span>
      </div>
      <div className="source-meta">
        {rows.map((r) => (
          <span key={r.label}>{r.label}: <b>{r.value}</b></span>
        ))}
        <span>last run: <b>{lastRun ? fmtDate(lastRun.finished_at || lastRun.started_at) : 'never'}</b></span>
        {lastRun?.status ? <span>status: <b>{lastRun.status}</b></span> : null}
      </div>
      {note ? <div className="source-note">{note}</div> : null}
    </div>
  )
}

function SourceStatus({ sources }) {
  const a = sources.admin_api
  const o = sources.otel
  const t = sources.transcripts
  return (
    <Panel title="Sources">
      <SourceLine
        name="Admin API (Usage + Cost)"
        enabled={a.enabled}
        note={a.note}
        lastRun={a.last_run}
        rows={[
          { label: 'usage rows', value: fmtInt(a.usage_rows) },
          { label: 'cost rows', value: fmtInt(a.cost_rows) },
        ]}
      />
      <SourceLine
        name="OpenTelemetry"
        enabled={o.enabled}
        note={o.endpoint ? `endpoint: ${o.endpoint}` : null}
        lastRun={o.last_run}
        rows={[{ label: 'series rows', value: fmtInt(o.series_rows) }]}
      />
      <SourceLine
        name="Local transcripts"
        enabled={t.enabled}
        note={t.data_dir ? `data dir: ${t.data_dir}` : null}
        lastRun={t.last_run}
        rows={[{ label: 'events', value: fmtInt(t.events) }]}
      />
    </Panel>
  )
}

function CapsForm({ settings, onSaved }) {
  const [window5h, setWindow5h] = useState('')
  const [weekly, setWeekly] = useState('')
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState(null)
  const [saved, setSaved] = useState(false)

  useEffect(() => {
    setWindow5h(String(settings.cap_5h_window_tokens ?? 0))
    setWeekly(String(settings.cap_weekly_tokens ?? 0))
  }, [settings])

  async function onSubmit(e) {
    e.preventDefault()
    setSaving(true)
    setSaveError(null)
    setSaved(false)
    try {
      const body = {
        cap_5h_window_tokens: parseInt(window5h, 10) || 0,
        cap_weekly_tokens: parseInt(weekly, 10) || 0,
      }
      await api.putSettings(body)
      setSaved(true)
      if (onSaved) await onSaved()
    } catch (err) {
      setSaveError(err)
    } finally {
      setSaving(false)
    }
  }

  return (
    <Panel title="Settings — usage caps">
      <p className="note">
        Token caps (0 = hidden). Anthropic does not publish exact limits; set these to match your plan.
      </p>
      <form className="settings-form" onSubmit={onSubmit}>
        <label>
          5-hour window cap (tokens)
          <input
            type="number"
            min="0"
            step="1"
            value={window5h}
            onChange={(e) => setWindow5h(e.target.value)}
          />
        </label>
        <label>
          Weekly cap (tokens)
          <input
            type="number"
            min="0"
            step="1"
            value={weekly}
            onChange={(e) => setWeekly(e.target.value)}
          />
        </label>
        <div className="settings-actions">
          <button className="btn btn-primary" type="submit" disabled={saving}>
            {saving ? 'Saving…' : 'Save caps'}
          </button>
          {saved ? <span className="save-ok">Saved.</span> : null}
          {saveError ? <span className="save-err">{String(saveError.message || saveError)}</span> : null}
        </div>
      </form>
    </Panel>
  )
}

function ImportHistory({ runs }) {
  return (
    <Panel title="Import history">
      {!runs || runs.length === 0 ? (
        <p className="note">No imports recorded yet.</p>
      ) : (
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th className="num">ID</th>
                <th>Source</th>
                <th>Started</th>
                <th>Finished</th>
                <th>Status</th>
                <th className="num">Rows</th>
                <th>Detail</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((r) => (
                <tr key={r.id}>
                  <td className="num">{r.id}</td>
                  <td className="mono">{r.source}</td>
                  <td>{fmtDate(r.started_at)}</td>
                  <td>{fmtDate(r.finished_at)}</td>
                  <td><StatusPill status={r.status} /></td>
                  <td className="num">{fmtInt(r.rows)}</td>
                  <td className="detail" title={r.detail || ''}>{r.detail || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  )
}

function StatusPill({ status }) {
  const ok = status === 'ok' || status === 'success'
  return <span className={`pill ${ok ? 'pill-ok' : 'pill-warn'}`}>{status || '—'}</span>
}
