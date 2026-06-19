import { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import { getPrompt, reviewPrompt } from '../api';
import type { PromptDetail, Review } from '../api';
import { fmtTokens, fmtCost, fmtDate, scoreBadgeClass } from '../utils';

export default function PromptDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [detail, setDetail] = useState<PromptDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [reviewing, setReviewing] = useState(false);
  const [reviewError, setReviewError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = () => {
    if (!id) return;
    setLoading(true);
    getPrompt(id)
      .then(setDetail)
      .catch(e => setError(String(e)))
      .finally(() => setLoading(false));
  };

  useEffect(() => { load(); }, [id]);

  const handleReview = async (model: string) => {
    if (!id) return;
    setReviewing(true);
    setReviewError(null);
    try {
      const rev = await reviewPrompt(id, model);
      setDetail(prev => prev ? { ...prev, review: rev } : prev);
    } catch (e: unknown) {
      const msg = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail ?? String(e);
      setReviewError(msg);
    } finally {
      setReviewing(false);
    }
  };

  if (loading) return <div className="p-8 text-center opacity-60">Loading prompt...</div>;
  if (error) return <div className="p-8 text-center" style={{ color: '#ef4444' }}>{error}</div>;
  if (!detail) return null;

  const { prompt, turns, cost_breakdown, review } = detail;
  const text = prompt.user_text ?? '';
  const previewLen = 800;
  const showToggle = text.length > previewLen;
  const displayText = expanded ? text : text.slice(0, previewLen);

  return (
    <div className="max-w-7xl mx-auto px-4 py-6">
      <h1 className="text-2xl font-bold mb-2" style={{ color: 'var(--text)' }}>Prompt Detail</h1>
      <p className="text-sm mb-6" style={{ color: 'var(--text-muted)' }}>
        {fmtDate(prompt.timestamp)} · {prompt.model ?? 'unknown model'}
      </p>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {/* LEFT PANEL */}
        <div className="space-y-5">
          {/* Prompt text */}
          <Card title="Prompt Text">
            <pre className="text-xs whitespace-pre-wrap break-words leading-relaxed" style={{ color: 'var(--text)' }}>
              {displayText || '(empty)'}
            </pre>
            {showToggle && (
              <button
                onClick={() => setExpanded(e => !e)}
                className="mt-2 text-xs font-medium"
                style={{ color: 'var(--accent)' }}
              >
                {expanded ? 'Collapse ↑' : `Show all (${text.length.toLocaleString()} chars) ↓`}
              </button>
            )}
          </Card>

          {/* Per-turn usage */}
          <Card title="Per-Turn Usage">
            <table className="w-full text-xs">
              <thead>
                <tr style={{ borderBottom: `1px solid var(--border)` }}>
                  {['Time', 'Role', 'Input', 'Output', 'Cache Read', 'Cost'].map(h => (
                    <th key={h} className="py-1 text-left pr-3" style={{ color: 'var(--text-muted)' }}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {turns.map(t => (
                  <tr key={t.uuid} style={{ borderBottom: `1px solid var(--border)` }}>
                    <td className="py-1.5 pr-3">{new Date(t.timestamp).toLocaleTimeString()}</td>
                    <td className="py-1.5 pr-3">{t.is_sidechain ? '🤖 sub' : 'asst'}</td>
                    <td className="py-1.5 pr-3">{fmtTokens(t.input_tokens)}</td>
                    <td className="py-1.5 pr-3">{fmtTokens(t.output_tokens)}</td>
                    <td className="py-1.5 pr-3">{fmtTokens(t.cache_read_input_tokens)}</td>
                    <td className="py-1.5">{fmtCost(t.notional_cost)}</td>
                  </tr>
                ))}
                {/* Subagent rollup row */}
                {(prompt.subagent_input_tokens > 0 || prompt.subagent_output_tokens > 0) && (
                  <tr className="font-medium" style={{ background: 'var(--accent-light)' }}>
                    <td className="py-1.5 pr-3" colSpan={2}>Subagent total</td>
                    <td className="py-1.5 pr-3">{fmtTokens(prompt.subagent_input_tokens)}</td>
                    <td className="py-1.5 pr-3">{fmtTokens(prompt.subagent_output_tokens)}</td>
                    <td className="py-1.5 pr-3">—</td>
                    <td className="py-1.5">—</td>
                  </tr>
                )}
                {turns.length === 0 && (
                  <tr><td colSpan={6} className="py-3" style={{ color: 'var(--text-muted)' }}>No assistant turns found.</td></tr>
                )}
              </tbody>
            </table>
          </Card>

          {/* Cost breakdown */}
          <Card title="Cost Formula Breakdown">
            {!cost_breakdown.model_known && cost_breakdown.model && (
              <div className="mb-3 text-xs px-2 py-1 rounded" style={{ background: '#fef3c7', color: '#92400e' }}>
                Unknown model "{cost_breakdown.model}" — cost cannot be computed
              </div>
            )}
            <div className="space-y-1.5">
              {Object.entries(cost_breakdown.components).map(([key, comp]) => (
                <div key={key} className="flex justify-between text-xs">
                  <span style={{ color: 'var(--text-muted)' }}>{key.replace(/_/g, ' ')}</span>
                  <span>
                    {fmtTokens(comp.tokens)} × {comp.rate_per_1m != null ? `$${comp.rate_per_1m}/1M` : '—'}
                    {' = '}
                    <strong>{comp.cost != null ? `$${comp.cost.toFixed(6)}` : '—'}</strong>
                  </span>
                </div>
              ))}
              <div className="flex justify-between text-sm font-semibold mt-2 pt-2" style={{ borderTop: `1px solid var(--border)` }}>
                <span>Total (notional)</span>
                <span>{fmtCost(cost_breakdown.total_notional_cost)}</span>
              </div>
            </div>
            <p className="mt-2 text-xs" style={{ color: 'var(--text-muted)' }}>{cost_breakdown.note}</p>
          </Card>
        </div>

        {/* RIGHT PANEL — AI Review */}
        <div>
          <Card title="AI Review">
            {review ? (
              <ReviewPanel review={review} />
            ) : (
              <p className="text-sm mb-4" style={{ color: 'var(--text-muted)' }}>
                No review yet. Click a button below to get an AI advisory score for this prompt.
              </p>
            )}

            {reviewError && (
              <div className="mb-3 text-sm px-3 py-2 rounded" style={{ background: '#fee2e2', color: '#991b1b' }}>
                {reviewError.includes('ANTHROPIC_API_KEY') || reviewError.includes('not configured')
                  ? 'API key not configured — add ANTHROPIC_API_KEY in Settings to enable reviews.'
                  : reviewError}
              </div>
            )}

            <div className="flex gap-2 mt-4">
              <button
                onClick={() => handleReview('claude-sonnet-4-6')}
                disabled={reviewing}
                className="px-3 py-2 rounded text-sm font-medium transition-opacity"
                style={{ background: 'var(--accent)', color: '#fff', opacity: reviewing ? 0.6 : 1 }}
              >
                {reviewing ? 'Reviewing...' : 'Review (Sonnet)'}
              </button>
              <button
                onClick={() => handleReview('claude-opus-4-8')}
                disabled={reviewing}
                className="px-3 py-2 rounded text-sm font-medium border transition-opacity"
                style={{ borderColor: 'var(--border)', color: 'var(--text)', opacity: reviewing ? 0.6 : 1 }}
              >
                Deep Review (Opus)
              </button>
            </div>
            <p className="mt-2 text-xs" style={{ color: 'var(--text-muted)' }}>
              AI review requires a funded pay-as-you-go API key (not covered by Pro/Max subscription).
            </p>
          </Card>
        </div>
      </div>
    </div>
  );
}

function ReviewPanel({ review }: { review: Review }) {
  const cls = scoreBadgeClass(review.score);
  return (
    <div>
      <div className="flex items-center gap-3 mb-4">
        <span className={`text-2xl font-bold px-3 py-1 rounded ${cls}`}>
          {review.score}/10
        </span>
        <p className="text-sm font-medium" style={{ color: 'var(--text)' }}>{review.verdict}</p>
      </div>

      {review.cost_efficiency && (
        <div className="mb-4">
          <h4 className="text-xs font-semibold mb-1" style={{ color: 'var(--text-muted)' }}>COST EFFICIENCY</h4>
          <p className="text-sm">{review.cost_efficiency}</p>
        </div>
      )}

      <Section title="Issues" items={review.issues} color="#ef4444" />
      <Section title="Rewrite Suggestions" items={review.rewrite_suggestions} color="#10b981" />
      <Section title="Claude Code Tips" items={review.claude_code_tips} color="var(--accent)" />
      <Section title="Syntax Hints" items={review.syntax_hints} color="#f59e0b" />

      {review.model_used && (
        <p className="text-xs mt-3" style={{ color: 'var(--text-muted)' }}>
          Reviewed by {review.model_used}
          {review.created_at ? ` · ${fmtDate(review.created_at)}` : ''}
        </p>
      )}
    </div>
  );
}

function Section({ title, items, color }: { title: string; items: string[]; color: string }) {
  if (!items?.length) return null;
  return (
    <div className="mb-3">
      <h4 className="text-xs font-semibold mb-1" style={{ color: 'var(--text-muted)' }}>{title.toUpperCase()}</h4>
      <ul className="space-y-1">
        {items.map((item, i) => (
          <li key={i} className="text-sm flex gap-2">
            <span style={{ color, flexShrink: 0 }}>•</span>
            <span>{item}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-lg border p-4" style={{ background: 'var(--surface)', borderColor: 'var(--border)' }}>
      <h3 className="text-base font-semibold mb-3" style={{ color: 'var(--text)' }}>{title}</h3>
      {children}
    </div>
  );
}
