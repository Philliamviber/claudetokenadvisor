import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  LineChart, Line, BarChart, Bar, PieChart, Pie, Cell,
  XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer,
} from 'recharts';
import { getStats, getWindows, getCacheEconomics, getQualityTrends } from '../api';
import type { StatsData, Window5h, CacheEconomics, QualityTrends } from '../api';
import { fmtTokens, fmtCost } from '../utils';

const COLORS = ['#6366f1', '#10b981', '#f59e0b', '#ef4444'];

export default function Stats() {
  const [data, setData] = useState<StatsData | null>(null);
  const [windows, setWindows] = useState<Window5h[]>([]);
  const [cacheEcon, setCacheEcon] = useState<CacheEconomics | null>(null);
  const [qualityTrends, setQualityTrends] = useState<QualityTrends | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [searchParams, setSearchParams] = useSearchParams();
  const windowId = searchParams.get('window_id') ?? undefined;

  useEffect(() => {
    setLoading(true);
    Promise.all([
      getStats(windowId ? { window_id: windowId } : undefined),
      getWindows(),
      getCacheEconomics().catch(() => null),
      getQualityTrends().catch(() => null),
    ])
      .then(([s, w, ce, qt]) => { setData(s); setWindows(w); setCacheEcon(ce); setQualityTrends(qt); })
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

      {/* Cache economics */}
      <CacheEconomicsCard cacheEcon={cacheEcon} />

      {/* Quality trends */}
      <QualityTrendsCard trends={qualityTrends} />
    </div>
  );
}

// ── Cache Economics Card (PR4 / FR-007) ───────────────────────────────────

function CacheEconomicsCard({ cacheEcon }: { cacheEcon: CacheEconomics | null }) {
  if (!cacheEcon) return null;

  const ratio = cacheEcon.cache_hit_ratio;
  const ratioColor = ratio >= 0.5 ? '#10b981' : ratio >= 0.3 ? '#f59e0b' : '#ef4444';

  const barData = [
    { name: 'Cache Read',    tokens: cacheEcon.cache_read_tokens },
    { name: 'Cache Write 5m', tokens: cacheEcon.cache_write_5m_tokens },
    { name: 'Cache Write 1h', tokens: cacheEcon.cache_write_1h_tokens },
    { name: 'Base Input',    tokens: cacheEcon.total_input_tokens },
  ].filter(d => d.tokens > 0);

  return (
    <ChartCard title="Cache Economics">
      <div className="flex flex-wrap gap-6 mb-4">
        <div className="text-center">
          <div className="text-2xl font-bold" style={{ color: ratioColor }}>
            {(ratio * 100).toFixed(1)}%
          </div>
          <div className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>hit ratio</div>
        </div>
        <div className="text-center">
          <div className="text-lg font-semibold" style={{ color: 'var(--text)' }}>
            {cacheEcon.session_count}
          </div>
          <div className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>sessions</div>
        </div>
        <div className="text-center">
          <div className="text-lg font-semibold" style={{ color: cacheEcon.fresh_session_count > 0 ? '#f59e0b' : 'var(--text)' }}>
            {cacheEcon.fresh_session_count}
          </div>
          <div className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>fresh sessions</div>
        </div>
        <div className="text-center">
          <div className="text-lg font-semibold" style={{ color: 'var(--text)' }}>
            {fmtCost(cacheEcon.fresh_session_overhead_cost)}
          </div>
          <div className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>fresh overhead</div>
        </div>
        <div className="text-center">
          <div className="text-lg font-semibold" style={{ color: 'var(--text)' }}>
            {fmtCost(cacheEcon.estimated_cache_write_cost)}
          </div>
          <div className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>write cost</div>
        </div>
      </div>
      {barData.length > 0 ? (
        <ResponsiveContainer width="100%" height={200}>
          <BarChart data={barData} layout="vertical">
            <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
            <XAxis type="number" tickFormatter={(v: unknown) => fmtTokens(v as number)} tick={{ fontSize: 10 }} />
            <YAxis type="category" dataKey="name" tick={{ fontSize: 10 }} width={100} />
            <Tooltip formatter={(v: unknown) => fmtTokens(v as number)} />
            <Bar dataKey="tokens" fill={COLORS[0]} name="Tokens" />
          </BarChart>
        </ResponsiveContainer>
      ) : (
        <Empty />
      )}
      {cacheEcon.note && (
        <p className="mt-2 text-xs" style={{ color: 'var(--text-muted)' }}>{cacheEcon.note}</p>
      )}
    </ChartCard>
  );
}

// ── Quality Trends Card (FR-010) ───────────────────────────────────────────

function QualityTrendsCard({ trends }: { trends: QualityTrends | null }) {
  if (!trends || trends.trends.length === 0) return null;

  const data = trends.trends.map(b => ({
    week: b.week,
    avg_score: b.avg_score,
    count: b.count,
  }));

  return (
    <ChartCard title="Prompt Quality Trend (Deterministic Score, Weekly)">
      <ResponsiveContainer width="100%" height={220}>
        <LineChart data={data}>
          <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
          <XAxis dataKey="week" tick={{ fontSize: 10 }} />
          <YAxis domain={[0, 10]} tickFormatter={(v: unknown) => String(v)} tick={{ fontSize: 10 }} />
          <Tooltip
            formatter={(v: unknown, _: unknown, p: { payload?: { count?: number } }) => [
              `${v}/10 (${p?.payload?.count ?? 0} prompt${(p?.payload?.count ?? 0) !== 1 ? 's' : ''})`,
              'Avg deterministic score',
            ]}
          />
          <Legend />
          <Line
            type="monotone"
            dataKey="avg_score"
            stroke={COLORS[0]}
            dot
            name="Avg quality score"
          />
        </LineChart>
      </ResponsiveContainer>
      <p className="mt-2 text-xs" style={{ color: 'var(--text-muted)' }}>
        Only prompts scanned via the quality check are included. Run checks from Prompt Detail pages.
      </p>
    </ChartCard>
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
