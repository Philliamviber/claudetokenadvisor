import { useCallback } from 'react'
import { api } from './api'
import { useView } from './useView'
import { fmtInt, fmtUSD, fmtDate } from './format'
import {
  Panel,
  RefreshBar,
  Loading,
  ErrorBox,
  EmptyState,
  ApproxBadge,
} from './components.jsx'

export default function Sessions() {
  const loader = useCallback(async () => {
    const r = await api.sessions(100)
    return r.sessions
  }, [])

  const { data, loading, error, importing, importError, load, refresh } = useView(loader)

  return (
    <div className="view">
      <RefreshBar onImport={refresh} busy={importing} lastError={importError} />
      {loading && <Loading />}
      {error && <ErrorBox error={error} onRetry={load} />}
      {!loading && !error && data && (
        data.length === 0 ? (
          <EmptyState message="No sessions yet — import local Claude Code transcripts to populate this." />
        ) : (
          <Panel
            title={`Recent sessions (${data.length})`}
            actions={<ApproxBadge text="notional cost approximate" />}
          >
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Session</th>
                    <th>Project</th>
                    <th>Branch</th>
                    <th>Started</th>
                    <th>Ended</th>
                    <th className="num">Turns</th>
                    <th className="num">Total tokens</th>
                    <th className="num">Notional cost</th>
                  </tr>
                </thead>
                <tbody>
                  {data.map((s) => (
                    <tr key={s.session_id}>
                      <td className="mono" title={s.session_id}>{shorten(s.session_id)}</td>
                      <td className="mono">{s.project || '—'}</td>
                      <td className="mono">{s.git_branch || '—'}</td>
                      <td>{fmtDate(s.started)}</td>
                      <td>{fmtDate(s.ended)}</td>
                      <td className="num">{fmtInt(s.turns)}</td>
                      <td className="num">{fmtInt(s.total_tokens)}</td>
                      <td className="num muted">{fmtUSD(s.notional_cost)} est.</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Panel>
        )
      )}
    </div>
  )
}

function shorten(id) {
  if (!id) return '—'
  return id.length > 12 ? `${id.slice(0, 8)}…${id.slice(-4)}` : id
}
