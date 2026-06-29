import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  LineChart, Line, BarChart, Bar, PieChart, Pie, Cell,
  XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer,
} from 'recharts';
import { getStats, getWindows } from '../api';
import type { StatsData, Window5h } from '../api';
import { fmtTokens, fmtCost } from '../utils';

const COLORS = ['#6366f1', '#10b981', '#f59e0b', '#ef4444'];

export default function Stats() {
  const [data, setData] = useState<StatsData | null>(null);
  const [windows, setWindows] = useState<Window5h[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [searchParams, setSearchParams] = useSearchParams();
  const windowId = searchParams.get('window_id') ?? undefined;

  useEffect(() => {
    setLoading(true);
    Promise.all([getStats(windowId ? { window_id: windowId } : undefined), getWindows()])
      .then(([s, w]) => { setData(s); setWindows(w); })
      .catch(e => setError(String(e)))
      .finally(() => setLoading(false));
  }, [windowId]);

  if (loading) return <div className="p-8 text-center opacity-60">Loading stats...</div>;
  if (error) return <div className="p-8 text-center" style={{ color: '#ef4444' }}>{error}</div>;
  if (!data) return null;

  // Prepare tokens-over-time data
  const tokenTimeline = data.tokens_over_time.map(d => ({
    time: new Date(d.timestamp).toLocaleTimeString(),
    input: d.total_input_tokens,
    output: d.total_output_tokens,
    cache_read: d.total_cache_read_tokens,
    cache_write: d.total_cache_write_tokens,
  }));

  // Top 20 cost per prompt
  const costData = data.cost_per_prompt.map(d => ({
    name: new Date(d.timestamp).toLocaleDateString(),
    cost: d.notional_cost ? parseFloat(d.notional_cost.toFixed(4)) : 0,
    tokens: d.total_tokens,
    model: d.model ?? 'unknown',
  }));

  // Token split (donut)
  const split = data.token_split;
  const pieData = [
    { name: 'Input', value: split.total_input ?? 0 },
    { name: 'Output', value: split.total_output ?? 0 },
    { name: 'Cache Read', value: split.total_cache_read ?? 0 },
    { name: 'Cache Write', value: split.total_cache_write ?? 0 },
  ].filter(d => d.value > 0);

  return (
    <div className="max-w-7xl mx-auto px-4 py-6">
      <div className="flex items-center justify-between mb-6">
        <h1 className="text-2xl font-bold" style={{ color: 'var(--text)' }}>Stats</h1>
        <select
          className="px-3 py-1.5 rounded border text-sm"
          style={{ background: 'var(--surface)', borderColor: 'var(--border)', color: 'var(--text)' }}
          value={windowId ?? ''}
          onChange={e => {
            const p = new URLSearchParams();
            if (e.target.value) p.set('window_id', e.target.value);
            setSearchParams(p);
          }}
        >
          <option value="">All windows</option>
          {windows.map(w => (
            <option key={w.window_id} value={w.window_id}>
              {new Date(w.start_time).toLocaleString()}
            </option>
          ))}
        </select>
      </div>

      {/* Line chart: tokens over time */}
      <ChartCard title="Tokens Over Time">
        {tokenTimeline.length > 0 ? (
          <ResponsiveContainer width="100%" height={260}>
            <LineChart data={tokenTimeline}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
              <XAxis dataKey="time" tick={{ fontSize: 10 }} />
              <YAxis tickFormatter={(v: unknown) => fmtTokens(v as number)} tick={{ fontSize: 10 }} />
              <Tooltip formatter={(v: unknown) => fmtTokens(v as number)} />
              <Legend />
              <Line type="monotone" dataKey="input" stroke={COLORS[0]} dot={false} name="Input" />
              <Line type="monotone" dataKey="output" stroke={COLORS[1]} dot={false} name="Output" />
              <Line type="monotone" dataKey="cache_read" stroke={COLORS[2]} dot={false} name="Cache Read" />
            </LineChart>
          </ResponsiveContainer>
        ) : (
          <Empty />
        )}
      </ChartCard>

      {/* Bar chart: cost per prompt (top 20) */}
      <ChartCard title="Notional Cost per Prompt (Top 20)">
        {costData.length > 0 ? (
          <ResponsiveContainer width="100%" height={260}>
            <BarChart data={costData}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
              <XAxis dataKey="name" tick={{ fontSize: 10 }} />
              <YAxis tickFormatter={(v: unknown) => `$${v}`} tick={{ fontSize: 10 }} />
              <Tooltip
                formatter={(v: unknown, _: unknown, p: { payload?: { tokens?: number; model?: string } }) => [
                  `${fmtCost(v as number)} · ${fmtTokens(p?.payload?.tokens)} tokens`,
                  p?.payload?.model ?? '',
                ]}
              />
              <Bar dataKey="cost" fill={COLORS[0]} name="Notional cost" />
            </BarChart>
          </ResponsiveContainer>
        ) : (
          <Empty />
        )}
      </ChartCard>

      {/* Donut: token split */}
      <ChartCard title="Token Split (Input / Output / Cache)">
        {pieData.length > 0 ? (
          <div className="flex items-center gap-8">
            <ResponsiveContainer width="50%" height={220}>
              <PieChart>
                <Pie
                  data={pieData}
                  cx="50%"
                  cy="50%"
                  innerRadius={60}
                  outerRadius={90}
                  dataKey="value"
                  label={({ name, percent }: { name?: string; percent?: number }) => `${name ?? ''} ${((percent ?? 0) * 100).toFixed(0)}%`}
                  labelLine={false}
                >
                  {pieData.map((_, i) => (
                    <Cell key={i} fill={COLORS[i % COLORS.length]} />
                  ))}
                </Pie>
                <Tooltip formatter={(v: unknown) => fmtTokens(v as number)} />
              </PieChart>
            </ResponsiveContainer>
            <div className="space-y-2">
              {pieData.map((d, i) => (
                <div key={d.name} className="flex items-center gap-2 text-sm">
                  <span className="w-3 h-3 rounded-full inline-block" style={{ background: COLORS[i % COLORS.length] }} />
                  <span>{d.name}:</span>
                  <strong>{fmtTokens(d.value)}</strong>
                </div>
              ))}
            </div>
          </div>
        ) : (
          <Empty />
        )}
      </ChartCard>
    </div>
  );
}

function ChartCard({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-lg border p-5 mb-6" style={{ background: 'var(--surface)', borderColor: 'var(--border)' }}>
      <h2 className="text-base font-semibold mb-4" style={{ color: 'var(--text)' }}>{title}</h2>
      {children}
    </div>
  );
}

function Empty() {
  return <p className="text-sm py-8 text-center" style={{ color: 'var(--text-muted)' }}>No data available for this filter.</p>;
}
