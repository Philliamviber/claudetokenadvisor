import { useEffect, useState } from 'react';
import {
  BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer,
} from 'recharts';
import {
  getRecommendationFeed,
  acknowledgeRecommendation,
  getWeeklyForecast,
  getCostByTask,
  getCostByRepo,
  getExportUrl,
  getRuns,
  getRunEfficiency,
  getRunModelRecs,
  getBoilerplate,
  scoreDraft,
} from '../api';
import type {
  Recommendation,
  WeeklyForecast,
  CostByTaskRow,
  CostByRepoRow,
  OrchestratorRun,
  RunEfficiency,
  EfficiencyRankedPr,
  RunModelRecsResponse,
  PrModelRec,
  BoilerplateSection,
  BoilerplateResponse,
  ScoreDraftResult,
} from '../api';
import { fmtCost, fmtTokens, fmtDate, fmtDuration } from '../utils';

// ── Severity helpers ────────────────────────────────────────────────────────

const SEV_COLORS: Record<string, { bg: string; text: string; border: string }> = {
  critical: { bg: '#fee2e2', text: '#991b1b', border: '#fca5a5' },
  warning:  { bg: '#fef3c7', text: '#92400e', border: '#fde68a' },
  info:     { bg: '#e0e7ff', text: '#3730a3', border: '#a5b4fc' },
  ok:       { bg: '#d1fae5', text: '#065f46', border: '#6ee7b7' },
};

function sevColor(sev: string) {
  return SEV_COLORS[sev] ?? SEV_COLORS.info;
}

// ── Evidence display ────────────────────────────────────────────────────────

function EvidenceBlock({ raw }: { raw: string }) {
  const [open, setOpen] = useState(false);
  let parsed: Record<string, unknown> | null = null;
  try { parsed = JSON.parse(raw); } catch { /* not JSON */ }

  if (!parsed) {
    return <span className="text-xs font-mono opacity-70">{raw}</span>;
  }

  return (
    <div>
      <button
        onClick={() => setOpen(o => !o)}
        className="text-xs underline opacity-60 hover:opacity-100"
        style={{ color: 'var(--accent)' }}
      >
        {open ? 'hide evidence' : 'show evidence'}
      </button>
      {open && (
        <dl className="mt-1 grid grid-cols-2 gap-x-4 gap-y-0.5 text-xs">
          {Object.entries(parsed).map(([k, v]) => (
            <div key={k} className="contents">
              <dt className="opacity-60">{k}</dt>
              <dd className="font-mono">{v == null ? '—' : String(v)}</dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  );
}

// ── Recommendation card ─────────────────────────────────────────────────────

function RecCard({
  rec,
  onAck,
}: {
  rec: Recommendation;
  onAck: (id: number) => void;
}) {
  const c = sevColor(rec.severity);
  const [acking, setAcking] = useState(false);

  const handleAck = async () => {
    setAcking(true);
    try {
      await acknowledgeRecommendation(rec.id);
      onAck(rec.id);
    } finally {
      setAcking(false);
    }
  };

  return (
    <div
      className="rounded-lg border p-4 mb-3"
      style={{ background: 'var(--surface)', borderColor: c.border }}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex-1 min-w-0">
          {/* Header row */}
          <div className="flex items-center gap-2 mb-1 flex-wrap">
            <span
              className="px-2 py-0.5 rounded text-xs font-semibold uppercase"
              style={{ background: c.bg, color: c.text }}
            >
              {rec.severity}
            </span>
            <span className="text-xs font-mono opacity-60">{rec.type}</span>
            {rec.session_id && (
              <span className="text-xs opacity-50 truncate max-w-[180px]">
                session: {rec.session_id.slice(0, 12)}…
              </span>
            )}
          </div>

          {/* Message */}
          <p className="text-sm font-medium mb-1" style={{ color: 'var(--text)' }}>
            {rec.message}
          </p>

          {/* Reason */}
          <p className="text-xs mb-2 opacity-70" style={{ color: 'var(--text)' }}>
            {rec.reason}
          </p>

          {/* Evidence */}
          <div className="mb-2">
            <EvidenceBlock raw={rec.evidence} />
          </div>

          {/* Action */}
          <div
            className="text-xs font-semibold px-2 py-1 rounded inline-block mb-1"
            style={{ background: c.bg, color: c.text }}
          >
            Action: {rec.suggested_action}
          </div>

          {/* Benefit + timestamp */}
          <div className="flex items-center gap-3 text-xs opacity-50 mt-1">
            {rec.estimated_benefit && <span>Benefit: {rec.estimated_benefit}</span>}
            <span>{fmtDate(rec.created_at)}</span>
          </div>
        </div>

        {/* Acknowledge button */}
        <button
          onClick={handleAck}
          disabled={acking}
          className="shrink-0 px-3 py-1.5 rounded text-xs font-medium border transition-opacity"
          style={{
            borderColor: 'var(--border)',
            color: 'var(--text-muted)',
            opacity: acking ? 0.5 : 1,
          }}
        >
          {acking ? '…' : 'Dismiss'}
        </button>
      </div>
    </div>
  );
}

// ── Forecast card ───────────────────────────────────────────────────────────

function ForecastCard({ forecast }: { forecast: WeeklyForecast }) {
  const c = sevColor(forecast.severity);
  return (
    <div
      className="rounded-lg border p-5"
      style={{ background: 'var(--surface)', borderColor: 'var(--border)' }}
    >
      <div className="flex items-center gap-2 mb-3">
        <h2 className="text-base font-semibold" style={{ color: 'var(--text)' }}>
          Weekly Burn Forecast
        </h2>
        <span
          className="px-2 py-0.5 rounded text-xs font-semibold uppercase"
          style={{ background: c.bg, color: c.text }}
        >
          {forecast.severity}
        </span>
      </div>

      <p className="text-sm mb-3 opacity-80" style={{ color: 'var(--text)' }}>
        {forecast.advice}
      </p>

      <div className="grid grid-cols-2 gap-4 sm:grid-cols-4 text-sm">
        <Stat label="Weekly tokens" value={fmtTokens(forecast.aggregate.weekly_tokens)} />
        <Stat label="Rate (tokens/h)" value={fmtTokens(forecast.aggregate.rate_per_hour)} />
        <Stat
          label="Projected total"
          value={fmtTokens(forecast.aggregate.projected_total_tokens)}
        />
        <Stat
          label="Worst projected %"
          value={
            forecast.worst_projected_pct != null
              ? `${forecast.worst_projected_pct.toFixed(0)}%`
              : '—'
          }
        />
      </div>

      <p className="mt-3 text-xs opacity-50" style={{ color: 'var(--text)' }}>
        Resets in {fmtDuration(Math.round(forecast.hours_to_reset * 3600))} ·{' '}
        {fmtDate(forecast.reset_at)}
        {!forecast.caps_known && ' · Cap unknown — configure plan tier for % projections'}
      </p>

      {/* Per-model table */}
      {forecast.by_model.length > 0 && (
        <div className="mt-4 overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr style={{ borderBottom: '1px solid var(--border)' }}>
                {['Model', 'Weekly', 'Cap', 'Current %', 'Projected %'].map(h => (
                  <th key={h} className="text-left py-1 pr-3 opacity-60 font-medium">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {forecast.by_model.map(m => (
                <tr key={m.model} style={{ borderBottom: '1px solid var(--border)' }}>
                  <td className="py-1 pr-3 font-mono">{m.model}</td>
                  <td className="py-1 pr-3">{fmtTokens(m.weekly_tokens)}</td>
                  <td className="py-1 pr-3">{m.weekly_cap ? fmtTokens(m.weekly_cap) : '—'}</td>
                  <td className="py-1 pr-3">{m.weekly_pct != null ? `${m.weekly_pct}%` : '—'}</td>
                  <td className="py-1 pr-3">
                    {m.projected_pct != null ? (
                      <span
                        className="px-1.5 py-0.5 rounded font-semibold"
                        style={
                          m.projected_pct >= 95
                            ? { background: '#fee2e2', color: '#991b1b' }
                            : m.projected_pct >= 80
                            ? { background: '#fef3c7', color: '#92400e' }
                            : { background: '#d1fae5', color: '#065f46' }
                        }
                      >
                        {m.projected_pct}%
                      </span>
                    ) : (
                      '—'
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

// ── Chart card ──────────────────────────────────────────────────────────────

function ChartCard({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div
      className="rounded-lg border p-5"
      style={{ background: 'var(--surface)', borderColor: 'var(--border)' }}
    >
      <h2 className="text-base font-semibold mb-4" style={{ color: 'var(--text)' }}>
        {title}
      </h2>
      {children}
    </div>
  );
}

function Empty() {
  return (
    <p className="text-sm py-8 text-center" style={{ color: 'var(--text-muted)' }}>
      No data available.
    </p>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <div className="text-xs mb-0.5 opacity-60" style={{ color: 'var(--text)' }}>
        {label}
      </div>
      <div className="text-base font-semibold" style={{ color: 'var(--text)' }}>
        {value}
      </div>
    </div>
  );
}

// ── Efficiency score badge ──────────────────────────────────────────────────

function ScoreBadge({ score }: { score: number }) {
  const bg =
    score >= 7.5 ? '#d1fae5' :
    score >= 5.0 ? '#fef3c7' :
    '#fee2e2';
  const text =
    score >= 7.5 ? '#065f46' :
    score >= 5.0 ? '#92400e' :
    '#991b1b';
  return (
    <span
      className="inline-block px-2 py-0.5 rounded font-semibold text-xs"
      style={{ background: bg, color: text }}
    >
      {score.toFixed(1)}
    </span>
  );
}

// ── Model recommendations panel (FR-013) ────────────────────────────────────

const _MODEL_SHORT: Record<string, string> = {
  'claude-opus-4-8':   'Opus',
  'claude-sonnet-4-6': 'Sonnet',
  'claude-haiku-4-5':  'Haiku',
  'claude-fable-5':    'Fable',
};
const _modelLabel = (m: string | null) =>
  m ? (_MODEL_SHORT[m] ?? m.replace('claude-', '')) : '—';

function ModelRecsPanel({ runId }: { runId: string }) {
  const [data, setData] = useState<RunModelRecsResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!runId) return;
    setLoading(true);
    setError(null);
    getRunModelRecs(runId)
      .then(d => setData(d))
      .catch(e => setError(String(e)))
      .finally(() => setLoading(false));
  }, [runId]);

  if (!runId) return null;

  return (
    <div
      className="mt-4 rounded-lg border p-4"
      style={{ background: 'var(--bg)', borderColor: 'var(--border)' }}
    >
      <div className="flex items-center justify-between mb-2">
        <h3 className="text-sm font-semibold" style={{ color: 'var(--text)' }}>
          Model Recommendations
        </h3>
        {data && data.potential_savings_usd > 0 && (
          <span
            className="text-xs px-2 py-0.5 rounded font-medium"
            style={{ background: '#fef3c7', color: '#92400e' }}
          >
            Est. savings: ${data.potential_savings_usd.toFixed(4)}
          </span>
        )}
      </div>

      {loading && (
        <p className="text-xs opacity-60 py-2" style={{ color: 'var(--text-muted)' }}>
          Loading model recommendations…
        </p>
      )}
      {error && (
        <p className="text-xs py-2" style={{ color: '#991b1b' }}>{error}</p>
      )}

      {!loading && data && data.per_pr.length === 0 && (
        <p className="text-xs opacity-60 py-2" style={{ color: 'var(--text-muted)' }}>
          No PR data for this run.
        </p>
      )}

      {!loading && data && data.per_pr.length > 0 && (
        <>
          <table className="w-full text-xs mt-1">
            <thead>
              <tr style={{ borderBottom: '1px solid var(--border)' }}>
                {['PR', 'Task', 'Recommended', 'Actual', 'Mismatch', 'Est. Savings'].map(h => (
                  <th key={h} className="text-left py-1 pr-3 opacity-60 font-medium">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.per_pr.map((pr: PrModelRec) => (
                <tr key={pr.pr_number} style={{ borderBottom: '1px solid var(--border)' }}>
                  <td className="py-1.5 pr-3 font-mono">PR{pr.pr_number}</td>
                  <td className="py-1.5 pr-3">{pr.task_type}</td>
                  <td className="py-1.5 pr-3 font-mono">{_modelLabel(pr.recommended_model)}</td>
                  <td className="py-1.5 pr-3 font-mono">{_modelLabel(pr.actual_model)}</td>
                  <td className="py-1.5 pr-3">
                    {pr.has_mismatch ? (
                      <span className="px-1.5 py-0.5 rounded text-xs" style={{ background: '#fee2e2', color: '#991b1b' }}>
                        yes
                      </span>
                    ) : (
                      <span className="text-xs opacity-40">—</span>
                    )}
                  </td>
                  <td className="py-1.5 pr-3">
                    {pr.potential_savings_usd > 0
                      ? `$${pr.potential_savings_usd.toFixed(4)}`
                      : <span className="opacity-40">—</span>
                    }
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-2 text-xs opacity-40" style={{ color: 'var(--text)' }}>
            {data.advisory_note}
          </p>
        </>
      )}
    </div>
  );
}


// ── Efficiency rankings panel ───────────────────────────────────────────────

function EfficiencyPanel() {
  const [runs, setRuns] = useState<OrchestratorRun[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string>('');
  const [efficiency, setEfficiency] = useState<RunEfficiency | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getRuns()
      .then(r => {
        setRuns(r);
        if (r.length > 0) setSelectedRunId(r[0].run_id);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (!selectedRunId) return;
    setLoading(true);
    setError(null);
    getRunEfficiency(selectedRunId)
      .then(d => { setEfficiency(d); })
      .catch(e => { setError(String(e)); })
      .finally(() => setLoading(false));
  }, [selectedRunId]);

  const flagLabel = (pr: EfficiencyRankedPr) => {
    const f = pr.flag_status || pr.status || '—';
    const color =
      f === 'GREEN' || f === 'success' ? '#065f46' :
      f === 'RED'   || f === 'redflag' ? '#991b1b' :
      '#92400e';
    return <span style={{ color }} className="font-mono text-xs">{f}</span>;
  };

  return (
    <div
      className="rounded-lg border p-5"
      style={{ background: 'var(--surface)', borderColor: 'var(--border)' }}
    >
      <div className="flex items-center justify-between mb-4 flex-wrap gap-2">
        <h2 className="text-base font-semibold" style={{ color: 'var(--text)' }}>
          Run Efficiency Rankings
        </h2>
        {runs.length > 0 && (
          <select
            value={selectedRunId}
            onChange={e => setSelectedRunId(e.target.value)}
            className="px-2 py-1 rounded border text-xs"
            style={{
              background: 'var(--surface)',
              borderColor: 'var(--border)',
              color: 'var(--text)',
            }}
          >
            {runs.slice(0, 20).map(r => (
              <option key={r.run_id} value={r.run_id}>
                {r.repo ?? r.run_id.slice(0, 12)} — {r.start_time?.slice(0, 10) ?? '?'}
              </option>
            ))}
          </select>
        )}
      </div>

      {error && (
        <p className="text-sm py-2" style={{ color: '#991b1b' }}>{error}</p>
      )}
      {loading && (
        <p className="text-sm opacity-60 py-4" style={{ color: 'var(--text-muted)' }}>
          Loading efficiency data…
        </p>
      )}

      {!loading && efficiency && efficiency.ranked.length === 0 && (
        <p className="text-sm opacity-60 py-4" style={{ color: 'var(--text-muted)' }}>
          No PR data for this run.
        </p>
      )}

      {!loading && efficiency && efficiency.ranked.length > 0 && (
        <>
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr style={{ borderBottom: '1px solid var(--border)' }}>
                  {['PR', 'Score', 'Cost', 'Tokens', 'Runtime', 'Loops', 'Cache%', 'Flag', 'Flags'].map(h => (
                    <th key={h} className="text-left py-1 pr-3 opacity-60 font-medium">{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {efficiency.ranked.map(pr => (
                  <tr
                    key={pr.pr_number}
                    style={{ borderBottom: '1px solid var(--border)' }}
                  >
                    <td className="py-1.5 pr-3 font-mono">PR{pr.pr_number}</td>
                    <td className="py-1.5 pr-3"><ScoreBadge score={pr.efficiency_score} /></td>
                    <td className="py-1.5 pr-3">{pr.notional_cost != null ? `$${pr.notional_cost.toFixed(4)}` : '—'}</td>
                    <td className="py-1.5 pr-3">{pr.total_tokens != null ? pr.total_tokens.toLocaleString() : '—'}</td>
                    <td className="py-1.5 pr-3">{pr.runtime_minutes != null ? `${pr.runtime_minutes.toFixed(1)}m` : '—'}</td>
                    <td className="py-1.5 pr-3">{pr.loop_count ?? '—'}</td>
                    <td className="py-1.5 pr-3">{pr.cache_hit_ratio != null ? `${(pr.cache_hit_ratio * 100).toFixed(0)}%` : '—'}</td>
                    <td className="py-1.5 pr-3">{flagLabel(pr)}</td>
                    <td className="py-1.5 pr-3">
                      {pr.is_expensive && (
                        <span className="mr-1 px-1 rounded text-xs" style={{ background: '#fee2e2', color: '#991b1b' }}>$$</span>
                      )}
                      {pr.is_inefficient && (
                        <span className="px-1 rounded text-xs" style={{ background: '#fef3c7', color: '#92400e' }}>low</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {/* Rationale for bottom-scorers */}
          {efficiency.ranked
            .filter(pr => pr.efficiency_score < 5.0 || pr.is_expensive || pr.is_inefficient)
            .slice(0, 3)
            .map(pr => (
              <div
                key={pr.pr_number}
                className="mt-3 p-3 rounded text-xs"
                style={{ background: 'var(--bg)', borderLeft: '3px solid #fde68a', color: 'var(--text)' }}
              >
                <span className="font-semibold">PR{pr.pr_number}</span>{' '}
                <ScoreBadge score={pr.efficiency_score} />{' '}
                <span className="opacity-70 ml-2">{pr.rationale}</span>
              </div>
            ))
          }

          <p className="mt-3 text-xs opacity-40" style={{ color: 'var(--text)' }}>
            {efficiency.note}
          </p>
        </>
      )}

      {selectedRunId && <ModelRecsPanel runId={selectedRunId} />}
    </div>
  );
}

// ── Boilerplate dedup panel (FR-014) ────────────────────────────────────────

function BoilerplatePanel() {
  const [data, setData] = useState<BoilerplateResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<string | null>(null);

  useEffect(() => {
    setLoading(true);
    getBoilerplate(2)
      .then(d => setData(d))
      .catch(e => setError(String(e)))
      .finally(() => setLoading(false));
  }, []);

  return (
    <div
      className="rounded-lg border p-5"
      style={{ background: 'var(--surface)', borderColor: 'var(--border)' }}
    >
      <div className="flex items-center justify-between mb-3 flex-wrap gap-2">
        <h2 className="text-base font-semibold" style={{ color: 'var(--text)' }}>
          Prompt Boilerplate Advisor
        </h2>
        {data && data.total_estimated_saving_tokens > 0 && (
          <span
            className="text-xs px-2 py-0.5 rounded font-medium"
            style={{ background: '#fef3c7', color: '#92400e' }}
          >
            Est. saving: {data.total_estimated_saving_tokens.toLocaleString()} tokens
            {data.total_estimated_saving_usd > 0 && ` / $${data.total_estimated_saving_usd.toFixed(4)}`}
          </span>
        )}
      </div>

      {loading && (
        <p className="text-sm opacity-60 py-4" style={{ color: 'var(--text-muted)' }}>
          Scanning prompts for repeated boilerplate…
        </p>
      )}
      {error && (
        <p className="text-sm py-2" style={{ color: '#991b1b' }}>{error}</p>
      )}

      {!loading && data && data.sections.length === 0 && (
        <p className="text-sm opacity-60 py-4" style={{ color: 'var(--text-muted)' }}>
          No repeated boilerplate detected (sections repeated ≥ 2×).
        </p>
      )}

      {!loading && data && data.sections.length > 0 && (
        <>
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr style={{ borderBottom: '1px solid var(--border)' }}>
                  {['Occurrences', 'Tokens (total)', 'Saving (tokens)', 'Est. saving', 'Move to', ''].map(h => (
                    <th key={h} className="text-left py-1 pr-3 opacity-60 font-medium">{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.sections.map((sec: BoilerplateSection) => (
                  <>
                    <tr
                      key={sec.hash}
                      style={{ borderBottom: '1px solid var(--border)' }}
                    >
                      <td className="py-1.5 pr-3 font-mono">{sec.occurrences}×</td>
                      <td className="py-1.5 pr-3">{fmtTokens(sec.repeated_token_count)}</td>
                      <td className="py-1.5 pr-3">
                        <span
                          className="px-1.5 py-0.5 rounded font-semibold"
                          style={{ background: '#fef3c7', color: '#92400e' }}
                        >
                          {fmtTokens(sec.estimated_saving_tokens)}
                        </span>
                      </td>
                      <td className="py-1.5 pr-3">
                        {sec.estimated_saving_usd > 0
                          ? `$${sec.estimated_saving_usd.toFixed(4)}`
                          : <span className="opacity-40">—</span>
                        }
                      </td>
                      <td className="py-1.5 pr-3">
                        <span
                          className="px-1.5 py-0.5 rounded text-xs"
                          style={{ background: '#e0e7ff', color: '#3730a3' }}
                        >
                          {sec.move_to}
                        </span>
                      </td>
                      <td className="py-1.5">
                        <button
                          onClick={() => setExpanded(expanded === sec.hash ? null : sec.hash)}
                          className="text-xs underline opacity-60 hover:opacity-100"
                          style={{ color: 'var(--accent)' }}
                        >
                          {expanded === sec.hash ? 'hide' : 'preview'}
                        </button>
                      </td>
                    </tr>
                    {expanded === sec.hash && (
                      <tr key={`${sec.hash}-preview`}>
                        <td colSpan={6} className="pb-2 pt-1">
                          <pre
                            className="text-xs rounded p-2 whitespace-pre-wrap break-all"
                            style={{
                              background: 'var(--bg)',
                              color: 'var(--text)',
                              borderLeft: '3px solid #a5b4fc',
                              maxHeight: '120px',
                              overflow: 'auto',
                            }}
                          >
                            {sec.sample_text}
                          </pre>
                        </td>
                      </tr>
                    )}
                  </>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-3 text-xs opacity-40" style={{ color: 'var(--text)' }}>
            {data.note}
          </p>
        </>
      )}
    </div>
  );
}

// ── Score a Draft card ──────────────────────────────────────────────────────

const CHECK_LABELS: Record<string, string> = {
  has_single_pr_scope:      'Single scope',
  has_acceptance_criteria:  'Acceptance criteria',
  has_gate_or_precondition: 'Gate / precondition',
  has_stop_condition:       'Stop condition',
  has_loop_budget:          'Loop budget',
  has_encoding_artifacts:   'Encoding artifacts',
  has_truncation_risk:      'Truncation risk',
  has_repeated_boilerplate: 'Repeated boilerplate',
};

const NEGATIVE_CHECKS = new Set([
  'has_encoding_artifacts',
  'has_truncation_risk',
  'has_repeated_boilerplate',
]);

function ScoreDraftCard() {
  const [text, setText] = useState('');
  const [model, setModel] = useState('claude-sonnet-4-6');
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<ScoreDraftResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  const handleScore = async () => {
    if (!text.trim()) return;
    setLoading(true);
    setError(null);
    setResult(null);
    try {
      const res = await scoreDraft(text, model);
      setResult(res);
    } catch (e: unknown) {
      const msg = (e as { response?: { data?: { detail?: string } }; message?: string })
        ?.response?.data?.detail ?? String(e);
      setError(msg);
    } finally {
      setLoading(false);
    }
  };

  const scoreColor = (s: number) => {
    if (s >= 8) return '#065f46';
    if (s >= 5) return '#92400e';
    return '#991b1b';
  };

  const scoreBg = (s: number) => {
    if (s >= 8) return '#d1fae5';
    if (s >= 5) return '#fef3c7';
    return '#fee2e2';
  };

  return (
    <div
      className="rounded-lg border p-5 mb-8"
      style={{ background: 'var(--surface)', borderColor: 'var(--border)' }}
    >
      <h2 className="text-lg font-semibold mb-1" style={{ color: 'var(--text)' }}>
        Score a Draft Prompt
      </h2>
      <p className="text-xs mb-4 opacity-60" style={{ color: 'var(--text-muted)' }}>
        Paste a prompt to get deterministic quality checks + AI score (if API key is configured).
        Text is not saved.
      </p>

      <textarea
        value={text}
        onChange={e => setText(e.target.value)}
        rows={8}
        placeholder="Paste your Claude Code prompt here…"
        className="w-full rounded border p-3 text-sm font-mono mb-3 resize-y"
        style={{
          background: 'var(--bg)',
          borderColor: 'var(--border)',
          color: 'var(--text)',
        }}
      />

      <div className="flex items-center gap-3 mb-4 flex-wrap">
        <label className="flex items-center gap-2 text-sm" style={{ color: 'var(--text-muted)' }}>
          Model
          <select
            value={model}
            onChange={e => setModel(e.target.value)}
            className="px-2 py-1 rounded border text-sm"
            style={{
              background: 'var(--surface)',
              borderColor: 'var(--border)',
              color: 'var(--text)',
            }}
          >
            <option value="claude-sonnet-4-6">Sonnet 4.6</option>
            <option value="claude-opus-4-8">Opus 4.8</option>
            <option value="claude-haiku-4-5">Haiku 4.5</option>
          </select>
        </label>

        <button
          onClick={handleScore}
          disabled={loading || !text.trim()}
          className="px-4 py-1.5 rounded text-sm font-medium transition-opacity"
          style={{
            background: 'var(--accent)',
            color: '#fff',
            opacity: (loading || !text.trim()) ? 0.5 : 1,
            cursor: (loading || !text.trim()) ? 'not-allowed' : 'pointer',
          }}
        >
          {loading ? 'Scoring…' : 'Score'}
        </button>
      </div>

      {error && (
        <div className="mb-4 p-3 rounded text-sm" style={{ background: '#fee2e2', color: '#991b1b' }}>
          {error}
        </div>
      )}

      {result && (
        <div className="space-y-4">
          {/* Score row */}
          <div className="flex items-center gap-4 flex-wrap">
            <div
              className="px-4 py-2 rounded-lg text-center font-bold text-2xl"
              style={{ background: scoreBg(result.deterministic_score), color: scoreColor(result.deterministic_score), minWidth: '72px' }}
            >
              {result.deterministic_score}/10
            </div>
            <div className="text-sm" style={{ color: 'var(--text-muted)' }}>
              Deterministic score
            </div>
            {result.ai_review && (
              <>
                <div
                  className="px-4 py-2 rounded-lg text-center font-bold text-2xl"
                  style={{ background: scoreBg(result.ai_review.score), color: scoreColor(result.ai_review.score), minWidth: '72px' }}
                >
                  {result.ai_review.score}/10
                </div>
                <div className="text-sm" style={{ color: 'var(--text-muted)' }}>
                  AI score
                </div>
              </>
            )}
          </div>

          {/* AI verdict */}
          {result.ai_review?.verdict && (
            <p className="text-sm italic" style={{ color: 'var(--text)' }}>
              "{result.ai_review.verdict}"
            </p>
          )}

          {/* Check map */}
          <div className="grid grid-cols-2 gap-1 sm:grid-cols-4">
            {Object.entries(result.checks).map(([k, v]) => {
              const isNeg = NEGATIVE_CHECKS.has(k);
              const pass = isNeg ? !v : v;
              return (
                <div
                  key={k}
                  className="flex items-center gap-1.5 px-2 py-1 rounded text-xs"
                  style={{ background: pass ? '#d1fae5' : '#fee2e2', color: pass ? '#065f46' : '#991b1b' }}
                >
                  <span>{pass ? '✓' : '✗'}</span>
                  <span>{CHECK_LABELS[k] ?? k}</span>
                </div>
              );
            })}
          </div>

          {/* Issues (AI) */}
          {result.ai_review?.issues && result.ai_review.issues.length > 0 && (
            <div>
              <p className="text-xs font-semibold mb-1 uppercase opacity-60" style={{ color: 'var(--text-muted)' }}>
                Issues
              </p>
              <ul className="list-disc list-inside space-y-0.5">
                {result.ai_review.issues.map((iss, i) => (
                  <li key={i} className="text-sm" style={{ color: 'var(--text)' }}>{iss}</li>
                ))}
              </ul>
            </div>
          )}

          {/* Suggested rewrite */}
          {result.suggested_rewrite && (
            <div>
              <p className="text-xs font-semibold mb-1 uppercase opacity-60" style={{ color: 'var(--text-muted)' }}>
                Suggested rewrite
              </p>
              <div
                className="rounded p-3 text-sm"
                style={{ background: 'var(--bg)', borderLeft: '3px solid var(--accent)', color: 'var(--text)' }}
              >
                {result.suggested_rewrite}
              </div>
            </div>
          )}

          {/* Deterministic suggestions (when no AI) */}
          {!result.ai_review && result.suggestions.length > 0 && (
            <div>
              <p className="text-xs font-semibold mb-1 uppercase opacity-60" style={{ color: 'var(--text-muted)' }}>
                Suggestions
              </p>
              <ul className="list-disc list-inside space-y-0.5">
                {result.suggestions.map((s, i) => (
                  <li key={i} className="text-sm" style={{ color: 'var(--text)' }}>{s}</li>
                ))}
              </ul>
            </div>
          )}

          <p className="text-xs opacity-40" style={{ color: 'var(--text-muted)' }}>{result.note}</p>
        </div>
      )}
    </div>
  );
}

// ── Main page ───────────────────────────────────────────────────────────────

export default function Advisor() {
  const [feed, setFeed] = useState<Recommendation[]>([]);
  const [feedLoading, setFeedLoading] = useState(true);
  const [feedError, setFeedError] = useState<string | null>(null);
  const [windowHours, setWindowHours] = useState(24);
  const [showAcknowledged, setShowAcknowledged] = useState(false);

  const [forecast, setForecast] = useState<WeeklyForecast | null>(null);
  const [byTask, setByTask] = useState<CostByTaskRow[]>([]);
  const [byRepo, setByRepo] = useState<CostByRepoRow[]>([]);
  const [chartsLoading, setChartsLoading] = useState(true);
  const [chartsError, setChartsError] = useState<string | null>(null);

  const loadFeed = async () => {
    setFeedLoading(true);
    setFeedError(null);
    try {
      const res = await getRecommendationFeed({
        window_hours: windowHours,
        include_acknowledged: showAcknowledged,
      });
      setFeed(res.feed);
    } catch (e) {
      setFeedError(String(e));
    } finally {
      setFeedLoading(false);
    }
  };

  const loadCharts = async () => {
    setChartsLoading(true);
    setChartsError(null);
    try {
      const [f, t, r] = await Promise.all([
        getWeeklyForecast(false),
        getCostByTask(7),
        getCostByRepo(7),
      ]);
      setForecast(f);
      setByTask(t.by_task);
      setByRepo(r.by_repo);
    } catch (e) {
      setChartsError(String(e));
    } finally {
      setChartsLoading(false);
    }
  };

  useEffect(() => { loadFeed(); }, [windowHours, showAcknowledged]);
  useEffect(() => { loadCharts(); }, []);

  const handleAck = (id: number) => {
    if (!showAcknowledged) {
      setFeed(f => f.filter(r => r.id !== id));
    }
  };

  // Prepare chart data
  const taskChartData = byTask
    .slice(0, 10)
    .map(r => ({ name: r.task_type, cost: r.total_cost }));

  const repoChartData = byRepo
    .slice(0, 10)
    .map(r => ({
      name: r.repo_name.length > 20 ? r.repo_name.slice(-20) : r.repo_name,
      cost: r.total_cost,
    }));

  return (
    <div className="max-w-7xl mx-auto px-4 py-6">
      <h1 className="text-2xl font-bold mb-6" style={{ color: 'var(--text)' }}>
        Advisor
      </h1>

      {/* ── Score a Draft ── */}
      <ScoreDraftCard />

      {/* ── Recommendation feed ── */}
      <section className="mb-8">
        <div className="flex items-center justify-between mb-3 flex-wrap gap-2">
          <h2 className="text-lg font-semibold" style={{ color: 'var(--text)' }}>
            Recommendations
            {feed.length > 0 && (
              <span
                className="ml-2 px-2 py-0.5 rounded text-xs font-medium"
                style={{ background: 'var(--accent-light)', color: 'var(--accent)' }}
              >
                {feed.length}
              </span>
            )}
          </h2>
          <div className="flex items-center gap-3">
            <label className="flex items-center gap-1.5 text-sm" style={{ color: 'var(--text-muted)' }}>
              Window
              <select
                value={windowHours}
                onChange={e => setWindowHours(Number(e.target.value))}
                className="px-2 py-1 rounded border text-sm"
                style={{
                  background: 'var(--surface)',
                  borderColor: 'var(--border)',
                  color: 'var(--text)',
                }}
              >
                <option value={6}>6h</option>
                <option value={24}>24h</option>
                <option value={72}>72h</option>
                <option value={0}>All time</option>
              </select>
            </label>
            <label className="flex items-center gap-1.5 text-sm cursor-pointer" style={{ color: 'var(--text-muted)' }}>
              <input
                type="checkbox"
                checked={showAcknowledged}
                onChange={e => setShowAcknowledged(e.target.checked)}
                className="rounded"
              />
              Show dismissed
            </label>
          </div>
        </div>

        {feedError && (
          <div className="mb-3 p-3 rounded text-sm" style={{ background: '#fee2e2', color: '#991b1b' }}>
            {feedError}
          </div>
        )}

        {feedLoading ? (
          <p className="text-sm opacity-60 py-4" style={{ color: 'var(--text-muted)' }}>
            Loading recommendations…
          </p>
        ) : feed.length === 0 ? (
          <div
            className="rounded-lg border p-6 text-center text-sm"
            style={{ background: 'var(--surface)', borderColor: 'var(--border)', color: 'var(--text-muted)' }}
          >
            No active recommendations in this window.
          </div>
        ) : (
          feed.map(rec => (
            <RecCard key={rec.id} rec={rec} onAck={handleAck} />
          ))
        )}
      </section>

      {/* ── Export ── */}
      <section className="mb-8">
        <h2 className="text-lg font-semibold mb-3" style={{ color: 'var(--text)' }}>
          Export CSV
        </h2>
        <div className="flex flex-wrap gap-2">
          {([
            ['cost_by_repo', 'Cost by Repo'],
            ['cost_by_branch', 'Cost by Branch'],
            ['cost_by_task', 'Cost by Task'],
            ['recommendations', 'Recommendations'],
            ['risk_history', 'Risk History'],
          ] as const).map(([scope, label]) => (
            <a
              key={scope}
              href={getExportUrl(scope, { days: 7 })}
              download
              className="px-3 py-1.5 rounded border text-sm font-medium"
              style={{
                background: 'var(--surface)',
                borderColor: 'var(--border)',
                color: 'var(--text)',
                textDecoration: 'none',
              }}
            >
              {label} ↓
            </a>
          ))}
        </div>
      </section>

      {/* ── Advisor insights ── */}
      <section>
        <h2 className="text-lg font-semibold mb-4" style={{ color: 'var(--text)' }}>
          Advisor Insights
        </h2>

        {chartsError && (
          <div className="mb-4 p-3 rounded text-sm" style={{ background: '#fee2e2', color: '#991b1b' }}>
            {chartsError}
          </div>
        )}

        {chartsLoading ? (
          <p className="text-sm opacity-60 py-4" style={{ color: 'var(--text-muted)' }}>
            Loading insights…
          </p>
        ) : (
          <div className="space-y-6">
            {/* Weekly forecast */}
            {forecast && <ForecastCard forecast={forecast} />}

            {/* Cost by task */}
            <ChartCard title="Cost by Task Type (last 7 days)">
              {taskChartData.length > 0 ? (
                <ResponsiveContainer width="100%" height={240}>
                  <BarChart
                    data={taskChartData}
                    layout="vertical"
                    margin={{ left: 24, right: 16, top: 4, bottom: 4 }}
                  >
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                    <XAxis
                      type="number"
                      tickFormatter={(v: unknown) => fmtCost(v as number)}
                      tick={{ fontSize: 10 }}
                    />
                    <YAxis type="category" dataKey="name" tick={{ fontSize: 10 }} width={100} />
                    <Tooltip formatter={(v: unknown) => fmtCost(v as number)} />
                    <Bar dataKey="cost" fill="#6366f1" name="Cost" />
                  </BarChart>
                </ResponsiveContainer>
              ) : (
                <Empty />
              )}
            </ChartCard>

            {/* Cost by repo */}
            <ChartCard title="Cost by Repo (last 7 days)">
              {repoChartData.length > 0 ? (
                <ResponsiveContainer width="100%" height={240}>
                  <BarChart
                    data={repoChartData}
                    layout="vertical"
                    margin={{ left: 24, right: 16, top: 4, bottom: 4 }}
                  >
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                    <XAxis
                      type="number"
                      tickFormatter={(v: unknown) => fmtCost(v as number)}
                      tick={{ fontSize: 10 }}
                    />
                    <YAxis type="category" dataKey="name" tick={{ fontSize: 10 }} width={100} />
                    <Tooltip formatter={(v: unknown) => fmtCost(v as number)} />
                    <Bar dataKey="cost" fill="#10b981" name="Cost" />
                  </BarChart>
                </ResponsiveContainer>
              ) : (
                <Empty />
              )}
            </ChartCard>

            {/* Efficiency rankings */}
            <EfficiencyPanel />

            {/* Boilerplate dedup advisor */}
            <BoilerplatePanel />
          </div>
        )}
      </section>
    </div>
  );
}
