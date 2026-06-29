import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { getSessions, getRuns, getRunDetail } from '../api';
import type { CCSession, OrchestratorRun, RunDetail } from '../api';
import { fmtTokens, fmtCost, fmtDate } from '../utils';

type SortKey = keyof CCSession;

const STATUS_BADGE: Record<string, { label: string; bg: string; color: string }> = {
  success: { label: 'SUCCESS', bg: '#dcfce7', color: '#15803d' },
  redflag: { label: 'RED FLAG', bg: '#fee2e2', color: '#991b1b' },
  blocked: { label: 'BLOCKED', bg: '#fef9c3', color: '#854d0e' },
  unknown: { label: 'UNKNOWN', bg: '#f1f5f9', color: '#64748b' },
};

function StatusBadge({ status }: { status: string | null }) {
  const s = status ?? 'unknown';
  const cfg = STATUS_BADGE[s] ?? STATUS_BADGE.unknown;
  return (
    <span
      className="px-2 py-0.5 rounded text-xs font-semibold"
      style={{ background: cfg.bg, color: cfg.color }}
    >
      {cfg.label}
    </span>
  );
}

export default function Sessions() {
  const [sessions, setSessions] = useState<CCSession[]>([]);
  const [lifecycleCount, setLifecycleCount] = useState(0);
  const [showLifecycle, setShowLifecycle] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [sortKey, setSortKey] = useState<SortKey>('start_time');
  const [sortAsc, setSortAsc] = useState(false);
  const [runs, setRuns] = useState<OrchestratorRun[]>([]);
  const [expandedRun, setExpandedRun] = useState<string | null>(null);
  const [runDetail, setRunDetail] = useState<RunDetail | null>(null);
  const navigate = useNavigate();

  useEffect(() => {
    setLoading(true);
    Promise.all([
      getSessions({ include_lifecycle: showLifecycle }),
      getSessions({ include_lifecycle: true }),
      getRuns(),
    ])
      .then(([visible, all, runsData]) => {
        setSessions(visible);
        const lc = all.filter(s => s.is_lifecycle === 1).length;
        setLifecycleCount(lc);
        setRuns(runsData);
      })
      .catch(e => setError(String(e)))
      .finally(() => setLoading(false));
  }, [showLifecycle]);

  const toggleRun = (run_id: string) => {
    if (expandedRun === run_id) {
      setExpandedRun(null);
      setRunDetail(null);
    } else {
      setExpandedRun(run_id);
      setRunDetail(null);
      getRunDetail(run_id).then(setRunDetail).catch(() => {});
    }
  };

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

      {runs.length > 0 && (
        <section className="mt-10">
          <h2 className="text-lg font-semibold mb-4" style={{ color: 'var(--text)' }}>
            Orchestration Runs ({runs.length})
          </h2>
          <div className="space-y-3">
            {runs.map(run => (
              <div
                key={run.run_id}
                className="rounded-lg border"
                style={{ background: 'var(--surface)', borderColor: 'var(--border)' }}
              >
                <button
                  className="w-full flex items-center justify-between px-4 py-3 text-left"
                  onClick={() => toggleRun(run.run_id)}
                >
                  <span className="flex items-center gap-3">
                    <span className="font-mono text-xs opacity-60">{run.run_id.slice(0, 8)}</span>
                    <span className="text-sm font-medium">{run.repo ?? '—'}</span>
                    <span className="text-xs opacity-60">{run.branch ?? ''}</span>
                    <span className="text-xs px-2 py-0.5 rounded" style={{ background: 'var(--accent-light)', color: 'var(--accent)' }}>
                      {run.source}
                    </span>
                  </span>
                  <span className="flex items-center gap-4 text-xs opacity-70">
                    <span>{run.pr_count} PRs</span>
                    <span>{fmtCost(run.total_notional_cost)}</span>
                    <span>{expandedRun === run.run_id ? '▲' : '▼'}</span>
                  </span>
                </button>

                {expandedRun === run.run_id && (
                  <div className="border-t px-4 py-3" style={{ borderColor: 'var(--border)' }}>
                    {!runDetail ? (
                      <p className="text-sm opacity-60">Loading...</p>
                    ) : (
                      <>
                        <div className="flex gap-6 mb-3 text-xs opacity-70">
                          <span>Success: <strong>{runDetail.outcomes.counts.success}</strong></span>
                          <span>Red flag: <strong>{runDetail.outcomes.counts.redflag}</strong></span>
                          <span>Blocked: <strong>{runDetail.outcomes.counts.blocked}</strong></span>
                          <span>Unknown: <strong>{runDetail.outcomes.counts.unknown}</strong></span>
                          {runDetail.outcomes.cost_per_successful_pr != null && (
                            <span>Cost/success: <strong>{fmtCost(runDetail.outcomes.cost_per_successful_pr)}</strong></span>
                          )}
                          {runDetail.outcomes.cost_per_failed_pr != null && (
                            <span>Cost/fail: <strong>{fmtCost(runDetail.outcomes.cost_per_failed_pr)}</strong></span>
                          )}
                        </div>
                        <table className="w-full text-xs">
                          <thead>
                            <tr style={{ borderBottom: '1px solid var(--border)' }}>
                              <th className="text-left py-1 px-2 font-medium opacity-60">PR</th>
                              <th className="text-left py-1 px-2 font-medium opacity-60">Status</th>
                              <th className="text-left py-1 px-2 font-medium opacity-60">Flag</th>
                              <th className="text-left py-1 px-2 font-medium opacity-60">Cost</th>
                              <th className="text-left py-1 px-2 font-medium opacity-60">Tokens</th>
                              <th className="text-left py-1 px-2 font-medium opacity-60">Runtime</th>
                            </tr>
                          </thead>
                          <tbody>
                            {runDetail.pr_runs.map(pr => (
                              <tr key={pr.pr_number} style={{ borderBottom: '1px solid var(--border)' }}>
                                <td className="py-1.5 px-2 font-mono">PR{pr.pr_number}</td>
                                <td className="py-1.5 px-2"><StatusBadge status={pr.status} /></td>
                                <td className="py-1.5 px-2 opacity-60">{pr.flag_status ?? '—'}</td>
                                <td className="py-1.5 px-2">{fmtCost(pr.notional_cost)}</td>
                                <td className="py-1.5 px-2">{pr.total_tokens != null ? fmtTokens(pr.total_tokens) : '—'}</td>
                                <td className="py-1.5 px-2">{pr.runtime_minutes != null ? `${pr.runtime_minutes.toFixed(1)}m` : '—'}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </>
                    )}
                  </div>
                )}
              </div>
            ))}
          </div>
        </section>
      )}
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
