import { useEffect, useState } from 'react';
import { getCurrentUsage, triggerIngest } from '../api';
import type { CurrentUsage } from '../api';
import { fmtTokens, fmtDuration, fmtCost } from '../utils';

export default function Dashboard() {
  const [usage, setUsage] = useState<CurrentUsage | null>(null);
  const [loading, setLoading] = useState(true);
  const [ingesting, setIngesting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    try {
      setError(null);
      const data = await getCurrentUsage();
      setUsage(data);
    } catch (e: unknown) {
      setError(String(e));
    } finally {
      setLoading(false);
    }
  };

  const handleIngest = async () => {
    setIngesting(true);
    try {
      await triggerIngest();
      await load();
    } catch (e: unknown) {
      setError(String(e));
    } finally {
      setIngesting(false);
    }
  };

  useEffect(() => { load(); }, []);

  if (loading) return <div className="p-8 text-center opacity-60">Loading usage data...</div>;

  const w = usage?.active_window;
  const pct = usage?.active_window_pct;
  const cap = usage?.cap_5h_tokens;

  // Compute used tokens for active window
  const usedTokens = w
    ? (w.total_input_tokens + w.total_output_tokens + w.total_cache_read_tokens +
       w.total_cache_write_5m_tokens + w.total_cache_write_1h_tokens)
    : 0;

  return (
    <div className="max-w-7xl mx-auto px-4 py-6">
      <div className="flex items-center justify-between mb-6">
        <h1 className="text-2xl font-bold" style={{ color: 'var(--text)' }}>Dashboard</h1>
        <button
          onClick={handleIngest}
          disabled={ingesting}
          className="px-4 py-2 rounded text-sm font-medium transition-opacity"
          style={{ background: 'var(--accent)', color: '#fff', opacity: ingesting ? 0.6 : 1 }}
        >
          {ingesting ? 'Re-ingesting...' : 'Refresh / Re-ingest'}
        </button>
      </div>

      {error && (
        <div className="mb-4 p-3 rounded text-sm" style={{ background: '#fee2e2', color: '#991b1b' }}>
          {error}
        </div>
      )}

      {/* Active 5h Window Card */}
      <div className="rounded-lg border p-5 mb-6" style={{ background: 'var(--surface)', borderColor: 'var(--border)' }}>
        <h2 className="text-lg font-semibold mb-3" style={{ color: 'var(--text)' }}>
          Active 5-Hour Window
        </h2>

        {w ? (
          <>
            <div className="grid grid-cols-2 gap-4 mb-4 sm:grid-cols-4">
              <Stat label="Input Tokens" value={fmtTokens(w.total_input_tokens)} />
              <Stat label="Output Tokens" value={fmtTokens(w.total_output_tokens)} />
              <Stat label="Cache Read" value={fmtTokens(w.total_cache_read_tokens)} />
              <Stat label="Cache Write" value={fmtTokens(w.total_cache_write_5m_tokens + w.total_cache_write_1h_tokens)} />
            </div>

            <div className="grid grid-cols-2 gap-4 mb-4 sm:grid-cols-3">
              <Stat label="Total Tokens" value={fmtTokens(usedTokens)} />
              <Stat label="Prompts" value={String(w.prompt_count)} />
              <Stat label="Notional Cost" value={fmtCost(w.notional_cost)} muted />
            </div>

            {/* Progress bar */}
            {usage?.caps_known && cap ? (
              <div>
                <div className="flex justify-between text-xs mb-1" style={{ color: 'var(--text-muted)' }}>
                  <span>{fmtTokens(usedTokens)} used</span>
                  <span>{pct != null ? `${pct}% of ${fmtTokens(cap)} cap` : fmtTokens(cap) + ' cap'}</span>
                </div>
                <div className="h-3 rounded-full overflow-hidden" style={{ background: 'var(--border)' }}>
                  <div
                    className="h-full rounded-full transition-all"
                    style={{
                      width: `${Math.min(pct ?? 0, 100)}%`,
                      background: (pct ?? 0) > 80 ? '#ef4444' : (pct ?? 0) > 50 ? '#f59e0b' : 'var(--accent)',
                    }}
                  />
                </div>
              </div>
            ) : (
              <div className="text-xs py-2 px-3 rounded" style={{ background: 'var(--accent-light)', color: 'var(--accent)' }}>
                {usage?.caps_known === false
                  ? 'Cap % unavailable — configure plan tier in Settings to see progress bar'
                  : 'Configure plan tier in Settings'}
              </div>
            )}

            {usage?.reset_in_seconds != null && (
              <p className="mt-3 text-sm" style={{ color: 'var(--text-muted)' }}>
                Window resets in <strong>{fmtDuration(usage.reset_in_seconds)}</strong>
              </p>
            )}
          </>
        ) : (
          <p style={{ color: 'var(--text-muted)' }}>No active window found. Run an ingest first.</p>
        )}
      </div>

      {/* Weekly per-model table */}
      <div className="rounded-lg border p-5" style={{ background: 'var(--surface)', borderColor: 'var(--border)' }}>
        <h2 className="text-lg font-semibold mb-4" style={{ color: 'var(--text)' }}>
          Weekly Usage by Model (last 7 days)
        </h2>
        {usage?.weekly_per_model?.length ? (
          <table className="w-full text-sm">
            <thead>
              <tr style={{ borderBottom: `1px solid var(--border)` }}>
                <Th>Model</Th>
                <Th>Tokens Used</Th>
                <Th>Weekly Cap</Th>
                <Th>% of Cap</Th>
                <Th>Notional Cost</Th>
              </tr>
            </thead>
            <tbody>
              {usage.weekly_per_model.map(row => (
                <tr key={row.model} style={{ borderBottom: `1px solid var(--border)` }}>
                  <td className="py-2 font-mono text-xs">{row.model}</td>
                  <td className="py-2">{fmtTokens(row.total_tokens)}</td>
                  <td className="py-2">{row.weekly_cap ? fmtTokens(row.weekly_cap) : '—'}</td>
                  <td className="py-2">
                    {row.pct_of_weekly_cap != null ? (
                      <span
                        className="px-2 py-0.5 rounded text-xs font-medium"
                        style={{
                          background: row.pct_of_weekly_cap > 80 ? '#fee2e2' : row.pct_of_weekly_cap > 50 ? '#fef3c7' : '#d1fae5',
                          color: row.pct_of_weekly_cap > 80 ? '#991b1b' : row.pct_of_weekly_cap > 50 ? '#92400e' : '#065f46',
                        }}
                      >
                        {row.pct_of_weekly_cap}%
                      </span>
                    ) : '—'}
                  </td>
                  <td className="py-2 opacity-60">{fmtCost(row.total_cost)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p style={{ color: 'var(--text-muted)' }}>No weekly data yet.</p>
        )}

        {usage && (
          <p className="mt-3 text-xs" style={{ color: 'var(--text-muted)' }}>
            Tier: {usage.tier_label ?? usage.tier ?? 'unknown'} ·
            Caps: {usage.caps_known ? 'from tier table' : 'unknown — configure in Settings'}
          </p>
        )}
      </div>
    </div>
  );
}

function Stat({ label, value, muted }: { label: string; value: string; muted?: boolean }) {
  return (
    <div>
      <div className="text-xs mb-1" style={{ color: 'var(--text-muted)' }}>{label}</div>
      <div className={`text-lg font-semibold ${muted ? 'opacity-60' : ''}`} style={{ color: 'var(--text)' }}>
        {value}
      </div>
    </div>
  );
}

function Th({ children }: { children: React.ReactNode }) {
  return (
    <th className="text-left py-2 pb-2 font-medium" style={{ color: 'var(--text-muted)' }}>
      {children}
    </th>
  );
}
