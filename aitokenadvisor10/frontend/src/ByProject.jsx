import { useCallback } from 'react'
import { api } from './api'
import { useView } from './useView'
import { fmtInt, fmtUSD } from './format'
import {
  Panel,
  RefreshBar,
  Loading,
  ErrorBox,
  EmptyState,
  ApproxBadge,
} from './components.jsx'

export default function ByProject() {
  const loader = useCallback(async () => {
    const r = await api.byProject()
    return r.projects
  }, [])

  const { data, loading, error, importing, importError, load, refresh } = useView(loader)

  return (
    <div className="view">
      <RefreshBar onImport={refresh} busy={importing} lastError={importError} />
      {loading && <Loading />}
      {error && <ErrorBox error={error} onRetry={load} />}
      {!loading && !error && data && (
        data.length === 0 ? (
          <EmptyState message="No local transcripts imported yet — click Import to scan your Claude Code logs." />
        ) : (
          <Panel
            title="By project (local transcripts)"
            actions={<ApproxBadge text="notional cost approximate" />}
          >
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Project</th>
                    <th className="num">Turns</th>
                    <th className="num">Sessions</th>
                    <th className="num">Total tokens</th>
                    <th className="num">Notional cost</th>
                  </tr>
                </thead>
                <tbody>
                  {data.map((p) => (
                    <tr key={p.project}>
                      <td className="mono">{p.project}</td>
                      <td className="num">{fmtInt(p.turns)}</td>
                      <td className="num">{fmtInt(p.sessions)}</td>
                      <td className="num">{fmtInt(p.total_tokens)}</td>
                      <td className="num muted">{fmtUSD(p.notional_cost)} est.</td>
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
