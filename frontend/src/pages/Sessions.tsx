import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { getSessions } from '../api';
import type { CCSession } from '../api';
import { fmtTokens, fmtCost, fmtDate } from '../utils';

type SortKey = keyof CCSession;

export default function Sessions() {
  const [sessions, setSessions] = useState<CCSession[]>([]);
  const [lifecycleCount, setLifecycleCount] = useState(0);
  const [showLifecycle, setShowLifecycle] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [sortKey, setSortKey] = useState<SortKey>('start_time');
  const [sortAsc, setSortAsc] = useState(false);
  const navigate = useNavigate();

  useEffect(() => {
    setLoading(true);
    // Fetch both default and lifecycle-included to get count
    Promise.all([
      getSessions({ include_lifecycle: showLifecycle }),
      getSessions({ include_lifecycle: true }),
    ])
      .then(([visible, all]) => {
        setSessions(visible);
        const lc = all.filter(s => s.is_lifecycle === 1).length;
        setLifecycleCount(lc);
      })
      .catch(e => setError(String(e)))
      .finally(() => setLoading(false));
  }, [showLifecycle]);

  const toggleSort = (key: SortKey) => {
    if (sortKey === key) setSortAsc(a => !a);
    else { setSortKey(key); setSortAsc(false); }
  };

  const sorted = [...sessions].sort((a, b) => {
    const av = a[sortKey] ?? '';
    const bv = b[sortKey] ?? '';
    const cmp = av < bv ? -1 : av > bv ? 1 : 0;
    return sortAsc ? cmp : -cmp;
  });

  if (loading) return <div className="p-8 text-center opacity-60">Loading sessions...</div>;

  return (
    <div className="max-w-7xl mx-auto px-4 py-6">
      <div className="flex items-center justify-between mb-6">
        <h1 className="text-2xl font-bold" style={{ color: 'var(--text)' }}>
          Sessions ({sessions.length})
        </h1>
        {lifecycleCount > 0 && (
          <span className="text-sm" style={{ color: 'var(--text-muted)' }}>
            Lifecycle/empty sessions: {lifecycleCount}{' '}
            <button
              className="underline cursor-pointer"
              style={{ color: 'var(--accent)' }}
              onClick={() => setShowLifecycle(v => !v)}
            >
              {showLifecycle ? 'hide' : 'show'}
            </button>
          </span>
        )}
      </div>

      {error && (
        <div className="mb-4 p-3 rounded text-sm" style={{ background: '#fee2e2', color: '#991b1b' }}>
          {error}
        </div>
      )}

      <div className="rounded-lg border overflow-auto" style={{ background: 'var(--surface)', borderColor: 'var(--border)' }}>
        <table className="w-full text-sm">
          <thead>
            <tr style={{ borderBottom: `1px solid var(--border)` }}>
              <SortTh label="Start" k="start_time" current={sortKey} asc={sortAsc} onSort={toggleSort} />
              <SortTh label="End" k="end_time" current={sortKey} asc={sortAsc} onSort={toggleSort} />
              <SortTh label="CWD" k="cwd" current={sortKey} asc={sortAsc} onSort={toggleSort} />
              <SortTh label="Branch" k="git_branch" current={sortKey} asc={sortAsc} onSort={toggleSort} />
              <SortTh label="Events" k="event_count" current={sortKey} asc={sortAsc} onSort={toggleSort} />
              <SortTh label="Tokens" k="total_input_tokens" current={sortKey} asc={sortAsc} onSort={toggleSort} />
              <SortTh label="Notional Cost" k="notional_cost" current={sortKey} asc={sortAsc} onSort={toggleSort} />
            </tr>
          </thead>
          <tbody>
            {sorted.map(s => (
              <tr
                key={s.session_id}
                onClick={() => navigate(`/prompts?session_id=${encodeURIComponent(s.session_id)}`)}
                className="cursor-pointer transition-colors"
                style={{
                  borderBottom: `1px solid var(--border)`,
                  opacity: s.is_lifecycle ? 0.6 : 1,
                }}
                onMouseEnter={e => (e.currentTarget.style.background = 'var(--accent-light)')}
                onMouseLeave={e => (e.currentTarget.style.background = '')}
              >
                <td className="px-4 py-3 text-xs">{fmtDate(s.start_time)}</td>
                <td className="px-4 py-3 text-xs">{fmtDate(s.end_time)}</td>
                <td className="px-4 py-3 font-mono text-xs max-w-48 truncate" title={s.cwd ?? ''}>
                  {s.cwd ? s.cwd.split(/[\\/]/).pop() : '—'}
                </td>
                <td className="px-4 py-3 font-mono text-xs">{s.git_branch ?? '—'}</td>
                <td className="px-4 py-3">{s.event_count}</td>
                <td className="px-4 py-3">{fmtTokens(s.total_input_tokens + s.total_output_tokens)}</td>
                <td className="px-4 py-3 opacity-60">{fmtCost(s.notional_cost)}</td>
              </tr>
            ))}
            {sorted.length === 0 && (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center" style={{ color: 'var(--text-muted)' }}>
                  No sessions found. Run an ingest from the Dashboard.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function SortTh({
  label, k, current, asc, onSort,
}: {
  label: string; k: string; current: string; asc: boolean;
  onSort: (k: SortKey) => void;
}) {
  const active = current === k;
  return (
    <th
      className="px-4 py-3 text-left font-medium cursor-pointer select-none"
      style={{ color: active ? 'var(--accent)' : 'var(--text-muted)' }}
      onClick={() => onSort(k as SortKey)}
    >
      {label} {active ? (asc ? '↑' : '↓') : ''}
    </th>
  );
}
