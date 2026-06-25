import { useCallback } from 'react'
import {
  ResponsiveContainer,
  LineChart,
  Line,
  AreaChart,
  Area,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
} from 'recharts'
import { api } from './api'
import { useView } from './useView'
import { fmtInt, fmtUSD } from './format'
import {
  StatCard,
  Panel,
  RefreshBar,
  Loading,
  ErrorBox,
  EmptyState,
} from './components.jsx'

const chartColors = {
  cost: '#7c9cff',
  input: '#7c9cff',
  cache_read: '#5ad1c0',
  cache_write: '#f4b860',
  output: '#e06c9f',
}

const axisStyle = { fontSize: 12, fill: '#9aa3b2' }
const tooltipStyle = {
  background: '#161a23',
  border: '1px solid #2a3142',
  borderRadius: 8,
  color: '#e6e9ef',
}

export default function Dashboard() {
  const loader = useCallback(async () => {
    const [summary, cost, usage] = await Promise.all([
      api.summary(),
      api.costTimeseries(),
      api.usageTimeseries(),
    ])
    return { summary, cost: cost.series, usage: usage.series }
  }, [])

  const { data, loading, error, importing, importError, load, refresh } = useView(loader)

  return (
    <div className="view">
      <RefreshBar onImport={refresh} busy={importing} lastError={importError} />
      {loading && <Loading />}
      {error && <ErrorBox error={error} onRetry={load} />}
      {!loading && !error && data && <DashboardBody data={data} />}
    </div>
  )
}

function DashboardBody({ data }) {
  const { summary, cost, usage } = data
  const hasData =
    summary.admin_total_tokens > 0 ||
    summary.transcript_total_tokens > 0 ||
    summary.total_cost_usd > 0 ||
    cost.length > 0 ||
    usage.length > 0

  return (
    <>
      <div className="stat-grid">
        <StatCard label="Total cost (Admin)" value={fmtUSD(summary.total_cost_usd)} sub="From Cost API" />
        <StatCard label="Admin tokens" value={fmtInt(summary.admin_total_tokens)} sub="Usage API" />
        <StatCard
          label="Transcript tokens"
          value={fmtInt(summary.transcript_total_tokens)}
          sub="Local Claude Code logs"
        />
        <StatCard label="Transcript sessions" value={fmtInt(summary.transcript_sessions)} />
        <StatCard
          label="Admin API"
          value={summary.admin_enabled ? 'Enabled' : 'Disabled'}
          sub={summary.admin_enabled ? 'ANTHROPIC_ADMIN_KEY set' : 'Set ANTHROPIC_ADMIN_KEY'}
        />
      </div>

      {!hasData && <EmptyState />}

      {hasData && (
        <>
          <Panel title="Daily cost (USD)">
            {cost.length === 0 ? (
              <EmptyState message="No cost data yet — enable the Admin Cost API and import." />
            ) : (
              <ResponsiveContainer width="100%" height={300}>
                <LineChart data={cost} margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#2a3142" />
                  <XAxis dataKey="day" tick={axisStyle} />
                  <YAxis tick={axisStyle} tickFormatter={(v) => `$${v}`} />
                  <Tooltip
                    contentStyle={tooltipStyle}
                    formatter={(v) => [fmtUSD(v), 'Cost']}
                  />
                  <Line
                    type="monotone"
                    dataKey="cost_usd"
                    name="Cost"
                    stroke={chartColors.cost}
                    strokeWidth={2}
                    dot={false}
                  />
                </LineChart>
              </ResponsiveContainer>
            )}
          </Panel>

          <Panel title="Daily tokens by class">
            {usage.length === 0 ? (
              <EmptyState message="No token usage yet — import from the Admin Usage API." />
            ) : (
              <ResponsiveContainer width="100%" height={300}>
                <AreaChart data={usage} margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#2a3142" />
                  <XAxis dataKey="day" tick={axisStyle} />
                  <YAxis tick={axisStyle} tickFormatter={fmtInt} width={70} />
                  <Tooltip
                    contentStyle={tooltipStyle}
                    formatter={(v, name) => [fmtInt(v), name]}
                  />
                  <Legend wrapperStyle={{ fontSize: 12 }} />
                  <Area type="monotone" dataKey="input" stackId="1" stroke={chartColors.input} fill={chartColors.input} fillOpacity={0.6} name="Input" />
                  <Area type="monotone" dataKey="cache_read" stackId="1" stroke={chartColors.cache_read} fill={chartColors.cache_read} fillOpacity={0.6} name="Cache read" />
                  <Area type="monotone" dataKey="cache_write" stackId="1" stroke={chartColors.cache_write} fill={chartColors.cache_write} fillOpacity={0.6} name="Cache write" />
                  <Area type="monotone" dataKey="output" stackId="1" stroke={chartColors.output} fill={chartColors.output} fillOpacity={0.6} name="Output" />
                </AreaChart>
              </ResponsiveContainer>
            )}
          </Panel>
        </>
      )}
    </>
  )
}
