import { useCallback } from 'react'
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
} from 'recharts'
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

const axisStyle = { fontSize: 12, fill: '#9aa3b2' }
const tooltipStyle = {
  background: '#161a23',
  border: '1px solid #2a3142',
  borderRadius: 8,
  color: '#e6e9ef',
}

export default function ByModel() {
  const loader = useCallback(async () => {
    const r = await api.byModel()
    return r.models
  }, [])

  const { data, loading, error, importing, importError, load, refresh } = useView(loader)

  return (
    <div className="view">
      <RefreshBar onImport={refresh} busy={importing} lastError={importError} />
      {loading && <Loading />}
      {error && <ErrorBox error={error} onRetry={load} />}
      {!loading && !error && data && <ByModelBody models={data} />}
    </div>
  )
}

function ByModelBody({ models }) {
  if (!models || models.length === 0) return <EmptyState />

  const chartData = models.map((m) => ({ model: m.model, total_tokens: m.total_tokens }))

  return (
    <>
      <Panel title="Tokens by model">
        <ResponsiveContainer width="100%" height={320}>
          <BarChart data={chartData} margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#2a3142" />
            <XAxis dataKey="model" tick={axisStyle} interval={0} angle={-15} textAnchor="end" height={60} />
            <YAxis tick={axisStyle} tickFormatter={fmtInt} width={70} />
            <Tooltip contentStyle={tooltipStyle} formatter={(v) => [fmtInt(v), 'Total tokens']} />
            <Bar dataKey="total_tokens" fill="#7c9cff" radius={[4, 4, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </Panel>

      <Panel title="By model" actions={<ApproxBadge text="est. cost approximate" />}>
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Model</th>
                <th className="num">Input</th>
                <th className="num">Cache read</th>
                <th className="num">Cache write</th>
                <th className="num">Output</th>
                <th className="num">Total</th>
                <th className="num">Cost (Admin)</th>
                <th className="num">Cost (est.)</th>
              </tr>
            </thead>
            <tbody>
              {models.map((m) => (
                <tr key={m.model}>
                  <td className="mono">{m.model}</td>
                  <td className="num">{fmtInt(m.input)}</td>
                  <td className="num">{fmtInt(m.cache_read)}</td>
                  <td className="num">{fmtInt(m.cache_write)}</td>
                  <td className="num">{fmtInt(m.output)}</td>
                  <td className="num">{fmtInt(m.total_tokens)}</td>
                  <td className="num">{m.cost_usd === null || m.cost_usd === undefined ? '—' : fmtUSD(m.cost_usd)}</td>
                  <td className="num muted">{m.est_cost_usd === null || m.est_cost_usd === undefined ? '—' : `${fmtUSD(m.est_cost_usd)} est.`}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
    </>
  )
}
