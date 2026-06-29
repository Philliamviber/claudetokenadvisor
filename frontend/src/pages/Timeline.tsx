import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { getRuns, getRunDetail, getRunFailures } from '../api';
import type { OrchestratorRun, RunDetail, PrRun, RunFailuresResponse } from '../api';
import { fmtCost, fmtDate } from '../utils';

// ── Status colour map (PR3 convention) ────────────────────────────────────────

const FLAG_COLOR: Record<string, { bg: string; border: string; text: string }> = {
  GREEN:   { bg: '#dcfce7', border: '#16a34a', text: '#15803d' },
  RED:     { bg: '#fee2e2', border: '#dc2626', text: '#991b1b' },
  YELLOW:  { bg: '#fef9c3', border: '#ca8a04', text: '#854d0e' },
};

const STATUS_COLOR: Record<string, { bg: string; border: string; text: string }> = {
  done:    { bg: '#dcfce7', border: '#16a34a', text: '#15803d' },
  success: { bg: '#dcfce7', border: '#16a34a', text: '#15803d' },
  redflag: { bg: '#fee2e2', border: '#dc2626', text: '#991b1b' },
  blocked: { bg: '#fef9c3', border: '#ca8a04', text: '#854d0e' },
  failed:  { bg: '#fee2e2', border: '#dc2626', text: '#991b1b' },
  pending: { bg: '#f1f5f9', border: '#94a3b8', text: '#475569' },
  unknown: { bg: '#f1f5f9', border: '#94a3b8', text: '#475569' },
};

function barColor(pr: PrRun): { bg: string; border: string; text: string } {
  const flag = pr.flag_status?.toUpperCase();
  if (flag && FLAG_COLOR[flag]) return FLAG_COLOR[flag];
  const st = (pr.status ?? 'unknown').toLowerCase();
  return STATUS_COLOR[st] ?? STATUS_COLOR.unknown;
}

// ── Timeline helpers ───────────────────────────────────────────────────────────

function toMs(ts: string | null | undefined): number | null {
  if (!ts) return null;
  const d = new Date(ts);
  return isNaN(d.getTime()) ? null : d.getTime();
}

function computeSpan(run: OrchestratorRun, prs: PrRun[]): { minMs: number; maxMs: number } {
  const candidates: number[] = [];
  const runStart = toMs(run.start_time);
  const runEnd   = toMs(run.end_time);
  if (runStart != null) candidates.push(runStart);
  if (runEnd   != null) candidates.push(runEnd);
  for (const pr of prs) {
    const s = toMs(pr.session_start_time);
    const e = toMs(pr.session_end_time);
    if (s != null) candidates.push(s);
    if (e != null) candidates.push(e);
  }
  if (candidates.length === 0) return { minMs: 0, maxMs: 1 };
  const minMs = Math.min(...candidates);
  let maxMs = Math.max(...candidates);
  if (maxMs <= minMs) maxMs = minMs + 60_000;
  return { minMs, maxMs };
}

// ── Sub-components ────────────────────────────────────────────────────────────

function RunSelector({
  runs,
  selectedId,
  onSelect,
}: {
  runs: OrchestratorRun[];
  selectedId: string | null;
  onSelect: (id: string) => void;
}) {
  if (runs.length === 0) {
    return (
      <p className="text-sm" style={{ color: 'var(--text-muted)' }}>
        No orchestration runs found. Seed the DB via the orchestrator to see timelines.
      </p>
    );
  }
  return (
    <div className="space-y-2">
      {runs.map(run => (
        <button
          key={run.run_id}
          onClick={() => onSelect(run.run_id)}
          className="w-full text-left rounded-lg border px-4 py-3 transition-colors"
          style={{
            background: selectedId === run.run_id ? 'var(--accent-light)' : 'var(--surface)',
            borderColor: selectedId === run.run_id ? 'var(--accent)' : 'var(--border)',
            color: 'var(--text)',
          }}
        >
          <div className="flex items-center justify-between">
            <span className="flex items-center gap-3">
              <span className="font-mono text-xs opacity-50">{run.run_id.slice(0, 8)}</span>
              <span className="font-medium text-sm">{run.repo ?? '—'}</span>
              {run.branch && (
                <span className="font-mono text-xs opacity-60">{run.branch}</span>
              )}
              {run.source && (
                <span
                  className="text-xs px-2 py-0.5 rounded"
                  style={{ background: 'var(--accent-light)', color: 'var(--accent)' }}
                >
                  {run.source}
                </span>
              )}
            </span>
            <span className="flex items-center gap-4 text-xs opacity-70">
              <span>{run.pr_count} PRs</span>
              <span>{fmtCost(run.total_notional_cost)}</span>
              <span
                className="px-2 py-0.5 rounded font-semibold"
                style={
                  run.status === 'complete'
                    ? { background: '#dcfce7', color: '#15803d' }
                    : run.status === 'failed'
                    ? { background: '#fee2e2', color: '#991b1b' }
                    : { background: '#f1f5f9', color: '#64748b' }
                }
              >
                {run.status ?? 'unknown'}
              </span>
            </span>
          </div>
          <div className="text-xs opacity-50 mt-1">
            {fmtDate(run.start_time)} – {fmtDate(run.end_time)}
          </div>
        </button>
      ))}
    </div>
  );
}

function PrBar({
  pr,
  minMs,
  spanMs,
  onClick,
}: {
  pr: PrRun;
  minMs: number;
  spanMs: number;
  onClick: () => void;
}) {
  const startMs = toMs(pr.session_start_time);
  const endMs   = toMs(pr.session_end_time);

  // Compute left% and width% from real session times, or fall back to index-based
  let leftPct = 0;
  let widthPct = 4; // minimum visible width
  let hasRealTiming = false;

  if (startMs != null && spanMs > 0) {
    leftPct = ((startMs - minMs) / spanMs) * 100;
    hasRealTiming = true;
    if (endMs != null && endMs > startMs) {
      widthPct = Math.max(2, ((endMs - startMs) / spanMs) * 100);
    } else if (pr.runtime_minutes != null) {
      widthPct = Math.max(2, (pr.runtime_minutes * 60_000 / spanMs) * 100);
    }
  }

  const colors = barColor(pr);
  const isLifecycle = !pr.session_id;
  const isExpensive = pr.is_expensive;
  const isInefficient = pr.is_inefficient;
  const lowEfficiency = pr.efficiency_score != null && pr.efficiency_score < 4;

  return (
    <div
      className="absolute top-1 bottom-1 rounded cursor-pointer transition-opacity hover:opacity-90"
      style={{
        left: `${leftPct}%`,
        width: `${widthPct}%`,
        minWidth: '2.5rem',
        background: isLifecycle ? 'var(--border)' : colors.bg,
        border: `2px solid ${
          isLifecycle
            ? 'var(--text-muted)'
            : isExpensive || lowEfficiency
            ? '#f97316'
            : colors.border
        }`,
        borderStyle: isLifecycle ? 'dashed' : 'solid',
        boxShadow: isInefficient ? '0 0 0 2px #dc2626' : undefined,
        opacity: isLifecycle ? 0.5 : 1,
      }}
      onClick={onClick}
      title={[
        `PR${pr.pr_number}`,
        `Status: ${pr.status ?? '—'}`,
        `Flag: ${pr.flag_status ?? '—'}`,
        pr.notional_cost != null ? `Cost: ${fmtCost(pr.notional_cost)}` : '',
        pr.runtime_minutes != null ? `Runtime: ${pr.runtime_minutes.toFixed(1)}m` : '',
        pr.efficiency_score != null ? `Efficiency: ${pr.efficiency_score.toFixed(1)}/10` : '',
        !hasRealTiming ? '(no session timing — width estimated from runtime)' : '',
      ]
        .filter(Boolean)
        .join('\n')}
    >
      <div
        className="h-full flex flex-col items-center justify-center px-1 overflow-hidden"
        style={{ color: isLifecycle ? 'var(--text-muted)' : colors.text, fontSize: '10px' }}
      >
        <span className="font-bold leading-tight">PR{pr.pr_number}</span>
        {pr.flag_status && (
          <span className="leading-tight opacity-80">{pr.flag_status}</span>
        )}
        {isExpensive && <span title="High cost">💸</span>}
        {isInefficient && <span title="Low efficiency">⚠</span>}
      </div>
    </div>
  );
}

// ── Failures panel (FR-015) ───────────────────────────────────────────────────

function FailuresPanel({
  failures,
  onSessionClick,
}: {
  failures: RunFailuresResponse;
  onSessionClick: (sessionId: string) => void;
}) {
  if (failures.failures.length === 0) return null;

  const { redflag_count, blocked_count } = failures.run_summary;
  const summaryParts: string[] = [];
  if (redflag_count > 0) summaryParts.push(`${redflag_count} red flag${redflag_count !== 1 ? 's' : ''}`);
  if (blocked_count > 0) summaryParts.push(`${blocked_count} blocked`);

  return (
    <div
      className="mb-6 rounded-lg border-2 overflow-hidden"
      style={{ borderColor: '#dc2626', background: '#fff8f8' }}
    >
      <div
        className="px-4 py-2 flex items-center justify-between"
        style={{ background: '#fee2e2', borderBottom: '1px solid #fca5a5' }}
      >
        <span className="font-semibold text-sm" style={{ color: '#991b1b' }}>
          Failures — {summaryParts.join(', ')}
        </span>
        <span className="text-xs" style={{ color: '#b91c1c' }}>
          Redflag-first &middot; click session to drill in
        </span>
      </div>
      <ul className="divide-y" style={{ borderColor: '#fecaca' }}>
        {failures.failures.map(f => (
          <li key={f.pr_number} className="px-4 py-3">
            <div className="flex items-start gap-3">
              <span
                className="mt-0.5 shrink-0 px-2 py-0.5 rounded font-bold text-xs"
                style={{ background: '#fee2e2', color: '#991b1b', border: '1px solid #dc2626' }}
              >
                PR{f.pr_number}
              </span>
              <div className="min-w-0 flex-1">
                <p className="text-sm font-medium" style={{ color: '#1e293b' }}>
                  {f.one_line_reason}
                </p>
                <p className="text-xs mt-1" style={{ color: '#64748b' }}>
                  <span className="font-semibold">Recommended action:</span>{' '}
                  {f.recommended_action}
                </p>
              </div>
              {f.session_id && (
                <button
                  className="shrink-0 text-xs px-2 py-1 rounded"
                  style={{ background: 'var(--accent-light)', color: 'var(--accent)' }}
                  onClick={() => onSessionClick(f.session_id!)}
                  title="View session prompts"
                >
                  Session →
                </button>
              )}
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

function TimelineChart({
  detail,
  onPrClick,
}: {
  detail: RunDetail;
  onPrClick: (pr: PrRun) => void;
}) {
  const { run, pr_runs, outcomes } = detail;
  const { minMs, maxMs } = computeSpan(run, pr_runs);
  const spanMs = maxMs - minMs;

  const hasSessionTiming = pr_runs.some(pr => pr.session_start_time != null);

  // Sort PRs by session_start_time if available, else by pr_number
  const sorted = [...pr_runs].sort((a, b) => {
    const at = toMs(a.session_start_time);
    const bt = toMs(b.session_start_time);
    if (at != null && bt != null) return at - bt;
    return a.pr_number - b.pr_number;
  });

  // For PRs without real timing, assign sequential positions
  const withPositions = sorted.map((pr, idx) => {
    if (toMs(pr.session_start_time) != null) return pr;
    // Fall back: estimate start from accumulated runtime of preceding PRs
    const prevRuntime = sorted
      .slice(0, idx)
      .reduce((sum, p) => sum + (p.runtime_minutes ?? 1) * 60_000, 0);
    return {
      ...pr,
      session_start_time: new Date(minMs + prevRuntime).toISOString(),
      session_end_time:
        pr.runtime_minutes != null
          ? new Date(minMs + prevRuntime + pr.runtime_minutes * 60_000).toISOString()
          : null,
    };
  });

  const totalMs = maxMs - minMs;
  const tickCount = 5;
  const ticks = Array.from({ length: tickCount + 1 }, (_, i) => ({
    pct: (i / tickCount) * 100,
    label: new Date(minMs + (totalMs * i) / tickCount).toLocaleTimeString([], {
      hour: '2-digit',
      minute: '2-digit',
    }),
  }));

  return (
    <div>
      <div className="flex items-center gap-6 mb-4 text-xs" style={{ color: 'var(--text-muted)' }}>
        <span>
          Success: <strong style={{ color: '#15803d' }}>{outcomes.counts.success}</strong>
        </span>
        <span>
          Red flag: <strong style={{ color: '#991b1b' }}>{outcomes.counts.redflag}</strong>
        </span>
        <span>
          Blocked: <strong style={{ color: '#854d0e' }}>{outcomes.counts.blocked}</strong>
        </span>
        <span>Unknown: <strong>{outcomes.counts.unknown}</strong></span>
        {outcomes.cost_per_successful_pr != null && (
          <span>Cost/success: <strong>{fmtCost(outcomes.cost_per_successful_pr)}</strong></span>
        )}
        {!hasSessionTiming && (
          <span className="italic opacity-70">
            (Session timing unavailable — widths estimated from runtime_minutes)
          </span>
        )}
      </div>

      {/* Legend */}
      <div className="flex flex-wrap gap-3 mb-4 text-xs" style={{ color: 'var(--text-muted)' }}>
        <span className="flex items-center gap-1">
          <span className="inline-block w-4 h-3 rounded border-2" style={{ background: '#dcfce7', borderColor: '#16a34a' }} />
          GREEN / done
        </span>
        <span className="flex items-center gap-1">
          <span className="inline-block w-4 h-3 rounded border-2" style={{ background: '#fee2e2', borderColor: '#dc2626' }} />
          RED / failed
        </span>
        <span className="flex items-center gap-1">
          <span className="inline-block w-4 h-3 rounded border-2" style={{ background: '#fef9c3', borderColor: '#ca8a04' }} />
          YELLOW / blocked
        </span>
        <span className="flex items-center gap-1">
          <span className="inline-block w-4 h-3 rounded border-2 border-dashed" style={{ background: 'var(--border)', borderColor: 'var(--text-muted)' }} />
          No session (lifecycle/empty)
        </span>
        <span className="flex items-center gap-1">
          <span className="inline-block w-4 h-3 rounded" style={{ border: '2px solid #f97316' }} />
          High cost / low efficiency
        </span>
      </div>

      {/* Gantt chart */}
      <div
        className="relative rounded-lg border overflow-hidden"
        style={{ background: 'var(--surface)', borderColor: 'var(--border)' }}
      >
        {/* Time axis */}
        <div className="relative h-6 border-b" style={{ borderColor: 'var(--border)' }}>
          {ticks.map(t => (
            <span
              key={t.pct}
              className="absolute top-1 text-xs"
              style={{
                left: `${t.pct}%`,
                transform: t.pct > 90 ? 'translateX(-100%)' : t.pct === 0 ? undefined : 'translateX(-50%)',
                color: 'var(--text-muted)',
                fontSize: '10px',
              }}
            >
              {t.label}
            </span>
          ))}
        </div>

        {/* PR bars area */}
        <div className="relative" style={{ height: `${Math.max(56, withPositions.length * 4 + 56)}px`, padding: '8px 0' }}>
          {/* Vertical grid lines */}
          {ticks.map(t => (
            <div
              key={t.pct}
              className="absolute top-0 bottom-0"
              style={{
                left: `${t.pct}%`,
                width: '1px',
                background: 'var(--border)',
                opacity: 0.5,
              }}
            />
          ))}

          {/* Single-row Gantt: all PRs on one track */}
          <div className="absolute inset-x-0" style={{ top: '8px', bottom: '8px' }}>
            {withPositions.map(pr => (
              <PrBar
                key={pr.pr_number}
                pr={pr}
                minMs={minMs}
                spanMs={spanMs}
                onClick={() => onPrClick(pr)}
              />
            ))}
          </div>
        </div>

        {/* Run start/end markers */}
        {run.start_time && (
          <div
            className="absolute top-6 bottom-0 border-l-2"
            style={{
              left: `${((toMs(run.start_time)! - minMs) / spanMs) * 100}%`,
              borderColor: 'var(--accent)',
              opacity: 0.4,
            }}
          />
        )}
      </div>

      {/* PR table */}
      <div
        className="mt-4 rounded-lg border overflow-auto"
        style={{ background: 'var(--surface)', borderColor: 'var(--border)' }}
      >
        <table className="w-full text-xs">
          <thead>
            <tr style={{ borderBottom: '1px solid var(--border)' }}>
              {['PR', 'Flag', 'Status', 'Cost', 'Tokens', 'Runtime', 'Loops', 'Efficiency', 'Session'].map(h => (
                <th key={h} className="px-3 py-2 text-left font-medium" style={{ color: 'var(--text-muted)' }}>
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {sorted.map(pr => {
              const colors = barColor(pr);
              const isGap = !pr.session_id;
              return (
                <tr
                  key={pr.pr_number}
                  className="cursor-pointer transition-colors"
                  style={{ borderBottom: '1px solid var(--border)', opacity: isGap ? 0.6 : 1 }}
                  onClick={() => onPrClick(pr)}
                  onMouseEnter={e => (e.currentTarget.style.background = 'var(--accent-light)')}
                  onMouseLeave={e => (e.currentTarget.style.background = '')}
                >
                  <td className="px-3 py-2 font-mono font-bold">PR{pr.pr_number}</td>
                  <td className="px-3 py-2">
                    {pr.flag_status ? (
                      <span
                        className="px-2 py-0.5 rounded font-semibold"
                        style={{ background: colors.bg, color: colors.text }}
                      >
                        {pr.flag_status}
                      </span>
                    ) : '—'}
                  </td>
                  <td className="px-3 py-2">
                    <span
                      className="px-2 py-0.5 rounded"
                      style={
                        pr.status
                          ? { background: colors.bg, color: colors.text }
                          : { color: 'var(--text-muted)' }
                      }
                    >
                      {pr.status ?? '—'}
                    </span>
                  </td>
                  <td className="px-3 py-2">
                    {pr.notional_cost != null ? (
                      <span style={pr.is_expensive ? { color: '#f97316', fontWeight: 700 } : {}}>
                        {fmtCost(pr.notional_cost)}
                        {pr.is_expensive && ' 💸'}
                      </span>
                    ) : '—'}
                  </td>
                  <td className="px-3 py-2" style={{ color: 'var(--text-muted)' }}>
                    {pr.total_tokens != null ? (pr.total_tokens >= 1000 ? `${(pr.total_tokens / 1000).toFixed(1)}K` : pr.total_tokens) : '—'}
                  </td>
                  <td className="px-3 py-2">
                    {pr.runtime_minutes != null ? `${pr.runtime_minutes.toFixed(1)}m` : '—'}
                  </td>
                  <td className="px-3 py-2" style={{ color: 'var(--text-muted)' }}>
                    {pr.loop_count ?? '—'}
                  </td>
                  <td className="px-3 py-2">
                    {pr.efficiency_score != null ? (
                      <span style={{
                        fontWeight: 600,
                        color: pr.efficiency_score >= 7 ? '#15803d' : pr.efficiency_score >= 4 ? '#854d0e' : '#991b1b',
                      }}>
                        {pr.efficiency_score.toFixed(1)}/10
                        {pr.is_inefficient ? ' ⚠' : ''}
                      </span>
                    ) : '—'}
                  </td>
                  <td className="px-3 py-2 font-mono" style={{ color: 'var(--text-muted)' }}>
                    {pr.session_id ? pr.session_id.slice(0, 8) + '…' : <span className="italic">no session</span>}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// ── Main page ─────────────────────────────────────────────────────────────────

export default function Timeline() {
  const navigate = useNavigate();
  const [runs, setRuns] = useState<OrchestratorRun[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<RunDetail | null>(null);
  const [failures, setFailures] = useState<RunFailuresResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getRuns()
      .then(data => {
        setRuns(data);
        if (data.length > 0) {
          setSelectedId(data[0].run_id);
        }
      })
      .catch(e => setError(String(e)))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    if (!selectedId) return;
    setDetailLoading(true);
    setDetail(null);
    setFailures(null);
    Promise.all([
      getRunDetail(selectedId),
      getRunFailures(selectedId),
    ])
      .then(([d, f]) => {
        setDetail(d);
        setFailures(f);
      })
      .catch(e => setError(String(e)))
      .finally(() => setDetailLoading(false));
  }, [selectedId]);

  const handlePrClick = (pr: PrRun) => {
    if (pr.session_id) {
      navigate(`/prompts?session_id=${encodeURIComponent(pr.session_id)}`);
    }
  };

  const selectedRun = runs.find(r => r.run_id === selectedId);

  return (
    <div className="max-w-7xl mx-auto px-4 py-6">
      <h1 className="text-2xl font-bold mb-1" style={{ color: 'var(--text)' }}>
        Run Timeline
      </h1>
      <p className="text-sm mb-6" style={{ color: 'var(--text-muted)' }}>
        Per-run Gantt view — bars show PR session timing, status colour, and efficiency. Click a PR to drill into its prompts.
      </p>

      {error && (
        <div className="mb-4 p-3 rounded text-sm" style={{ background: '#fee2e2', color: '#991b1b' }}>
          {error}
        </div>
      )}

      {loading ? (
        <p className="text-sm opacity-60">Loading runs…</p>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-4 gap-6">
          {/* Left: run list */}
          <div className="lg:col-span-1">
            <h2 className="text-sm font-semibold mb-3 uppercase tracking-wide" style={{ color: 'var(--text-muted)' }}>
              Runs ({runs.length})
            </h2>
            <RunSelector runs={runs} selectedId={selectedId} onSelect={setSelectedId} />
          </div>

          {/* Right: timeline */}
          <div className="lg:col-span-3">
            {selectedRun && (
              <div className="mb-4">
                <h2 className="text-lg font-semibold" style={{ color: 'var(--text)' }}>
                  {selectedRun.repo ?? selectedRun.run_id.slice(0, 16)}
                  {selectedRun.branch && (
                    <span className="ml-2 text-sm font-mono opacity-60">{selectedRun.branch}</span>
                  )}
                </h2>
                <div className="text-xs mt-1" style={{ color: 'var(--text-muted)' }}>
                  {fmtDate(selectedRun.start_time)} – {fmtDate(selectedRun.end_time)}
                  &ensp;·&ensp;{selectedRun.pr_count} PRs
                  &ensp;·&ensp;Total: {fmtCost(selectedRun.total_notional_cost)} (notional)
                </div>
              </div>
            )}

            {detailLoading && (
              <p className="text-sm opacity-60">Loading timeline…</p>
            )}

            {!detailLoading && failures && failures.failures.length > 0 && (
              <FailuresPanel
                failures={failures}
                onSessionClick={sid => navigate(`/prompts?session_id=${encodeURIComponent(sid)}`)}
              />
            )}

            {!detailLoading && detail && (
              <TimelineChart detail={detail} onPrClick={handlePrClick} />
            )}

            {!detailLoading && !detail && !loading && runs.length === 0 && (
              <p className="text-sm" style={{ color: 'var(--text-muted)' }}>
                No runs available. Seed via the orchestrator to see timeline data.
              </p>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
