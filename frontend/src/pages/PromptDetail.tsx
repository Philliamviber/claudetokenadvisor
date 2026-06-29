import { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import { getPrompt, reviewPrompt, getPromptFanout, getPromptSafety, getPromptQuality } from '../api';
import type { PromptDetail, Review, PromptFanout, FanoutTreeNode, InitialPromptShare, PromptSafety, PromptQuality } from '../api';
import { fmtTokens, fmtCost, fmtDate, scoreBadgeClass } from '../utils';

export default function PromptDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [detail, setDetail] = useState<PromptDetail | null>(null);
  const [fanout, setFanout] = useState<PromptFanout | null>(null);
  const [loading, setLoading] = useState(true);
  const [reviewing, setReviewing] = useState(false);
  const [reviewError, setReviewError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState(false);
  const [hideText, setHideText] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [safety, setSafety] = useState<PromptSafety | null>(null);
  const [safetyLoading, setSafetyLoading] = useState(false);
  const [quality, setQuality] = useState<PromptQuality | null>(null);
  const [qualityLoading, setQualityLoading] = useState(false);

  const load = () => {
    if (!id) return;
    setLoading(true);
    Promise.all([
      getPrompt(id),
      getPromptFanout(id).catch(() => null),
    ])
      .then(([d, f]) => { setDetail(d); setFanout(f); })
      .catch(e => setError(String(e)))
      .finally(() => setLoading(false));
  };

  useEffect(() => { load(); }, [id]);

  const handleSafetyScan = async () => {
    if (!id) return;
    setSafetyLoading(true);
    try {
      const s = await getPromptSafety(id);
      setSafety(s);
    } catch {
      // non-fatal
    } finally {
      setSafetyLoading(false);
    }
  };

  const handleQualityScan = async () => {
    if (!id) return;
    setQualityLoading(true);
    try {
      const q = await getPromptQuality(id);
      setQuality(q);
    } catch {
      // non-fatal
    } finally {
      setQualityLoading(false);
    }
  };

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

  const { prompt, turns, cost_breakdown, initial_prompt_share, review } = detail;
  const hasFanout = fanout?.has_subagents;
  const text = prompt.user_text ?? '';
  const previewLen = 800;
  const showToggle = text.length > previewLen;
  const displayText = expanded ? text : text.slice(0, previewLen);
  const modelUnknown = !cost_breakdown.model_known && !!prompt.model;

  return (
    <div className="max-w-7xl mx-auto px-4 py-6">
      <div className="flex items-center justify-between mb-2 gap-3 flex-wrap">
        <h1 className="text-2xl font-bold" style={{ color: 'var(--text)' }}>Prompt Detail</h1>
        <button
          onClick={() => setHideText(h => !h)}
          className="px-3 py-1.5 rounded border text-sm"
          style={{ background: 'var(--surface)', borderColor: 'var(--border)', color: 'var(--text-muted)' }}
          title="Toggle prompt text visibility (privacy)"
        >
          {hideText ? 'Show text' : 'Hide text'}
        </button>
      </div>
      <p className="text-sm mb-6" style={{ color: 'var(--text-muted)' }}>
        {fmtDate(prompt.timestamp)} · {prompt.model ?? 'unknown model'}
        {modelUnknown && (
          <span
            className="ml-2 px-1.5 py-0.5 rounded text-xs font-semibold"
            style={{ background: '#fef3c7', color: '#92400e' }}
            title="Model not in pricing table — cost unavailable"
          >
            unknown model
          </span>
        )}
      </p>

      {/* Fan-out panel — full width, only shown when subagents present */}
      {hasFanout && fanout && (
        <div className="mb-6">
          <FanoutPanel fanout={fanout} />
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {/* LEFT PANEL */}
        <div className="space-y-5">
          {/* Prompt text */}
          <Card title="Prompt Text">
            {hideText ? (
              <p className="text-xs italic py-2" style={{ color: 'var(--text-muted)' }}>
                Text hidden — click "Show text" to reveal.
              </p>
            ) : (
              <>
                <HighlightedPromptText
                  text={displayText || '(empty)'}
                  safety={safety}
                />
                {showToggle && (
                  <button
                    onClick={() => setExpanded(e => !e)}
                    className="mt-2 text-xs font-medium"
                    style={{ color: 'var(--accent)' }}
                  >
                    {expanded ? 'Collapse ↑' : `Show all (${text.length.toLocaleString()} chars) ↓`}
                  </button>
                )}
              </>
            )}
          </Card>

          {/* Safety scan */}
          <Card title="Encoding & Truncation Safety">
            {safety ? (
              <SafetyPanel safety={safety} />
            ) : (
              <div className="flex items-center gap-3">
                <p className="text-sm flex-1" style={{ color: 'var(--text-muted)' }}>
                  Scan for encoding corruption and truncation artifacts.
                </p>
                <button
                  onClick={handleSafetyScan}
                  disabled={safetyLoading}
                  className="px-3 py-1.5 rounded text-xs font-medium"
                  style={{ background: 'var(--accent)', color: '#fff', opacity: safetyLoading ? 0.6 : 1 }}
                >
                  {safetyLoading ? 'Scanning…' : 'Run scan'}
                </button>
              </div>
            )}
          </Card>

          {/* Quality check */}
          <Card title="Prompt Quality">
            {quality ? (
              <QualityPanel quality={quality} />
            ) : (
              <div className="flex items-center gap-3">
                <p className="text-sm flex-1" style={{ color: 'var(--text-muted)' }}>
                  Deterministic quality checks: scope, acceptance criteria, gate, stop condition, loop budget.
                </p>
                <button
                  onClick={handleQualityScan}
                  disabled={qualityLoading}
                  className="px-3 py-1.5 rounded text-xs font-medium"
                  style={{ background: 'var(--accent)', color: '#fff', opacity: qualityLoading ? 0.6 : 1 }}
                >
                  {qualityLoading ? 'Checking…' : 'Run check'}
                </button>
              </div>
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

          {/* Initial prompt share */}
          {initial_prompt_share && (
            <InitialPromptSharePanel share={initial_prompt_share} />
          )}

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

// ── Fan-out Panel (PR14) ───────────────────────────────────────────────────

function FanoutPanel({ fanout }: { fanout: PromptFanout }) {
  const [treeOpen, setTreeOpen] = useState(false);

  const multiplierColor =
    fanout.multiplier === null ? 'var(--text-muted)'
    : fanout.multiplier >= 3.0 ? '#ef4444'
    : fanout.multiplier >= 2.0 ? '#f59e0b'
    : '#10b981';

  const warningBg = (level: 'medium' | 'high') =>
    level === 'high' ? '#fee2e2' : '#fef3c7';
  const warningColor = (level: 'medium' | 'high') =>
    level === 'high' ? '#991b1b' : '#92400e';

  return (
    <Card title="Subagent Fan-out">
      {/* Warnings */}
      {fanout.warnings.map((w, i) => (
        <div key={i} className="mb-3 text-xs px-3 py-2 rounded"
          style={{ background: warningBg(w.level), color: warningColor(w.level) }}>
          {w.level === 'high' ? '⚠ ' : 'ℹ '}{w.message}
        </div>
      ))}

      {/* Summary row */}
      <div className="flex flex-wrap gap-6 mb-4">
        <div className="text-center">
          <div className="text-2xl font-bold" style={{ color: multiplierColor }}>
            {fanout.multiplier != null ? `${fanout.multiplier.toFixed(2)}×` : 'n/a'}
          </div>
          <div className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>multiplier</div>
        </div>
        <div className="text-center">
          <div className="text-2xl font-bold" style={{ color: 'var(--text)' }}>
            {fanout.fanout_count}
          </div>
          <div className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>subagents</div>
        </div>
        <div className="text-center">
          <div className="text-sm font-semibold" style={{ color: 'var(--text)' }}>
            {fmtCost(fanout.total_cost)}
          </div>
          <div className="text-xs" style={{ color: 'var(--text-muted)' }}>total</div>
        </div>
        <div className="text-center">
          <div className="text-sm font-semibold" style={{ color: 'var(--text)' }}>
            {fmtCost(fanout.parent_only_cost)}
          </div>
          <div className="text-xs" style={{ color: 'var(--text-muted)' }}>parent only</div>
        </div>
        <div className="text-center">
          <div className="text-sm font-semibold" style={{ color: 'var(--text)' }}>
            {fmtCost(fanout.subagent_total_cost)}
          </div>
          <div className="text-xs" style={{ color: 'var(--text-muted)' }}>subagent total</div>
        </div>
      </div>

      {/* Per-subagent cost bars */}
      {fanout.per_subagent.length > 0 && (
        <div className="mb-4">
          <div className="text-xs font-semibold mb-2" style={{ color: 'var(--text-muted)' }}>
            PER-SUBAGENT COST
          </div>
          <div className="space-y-2">
            {fanout.per_subagent.map(s => (
              <div key={s.sub_session_id}>
                <div className="flex justify-between text-xs mb-0.5">
                  <span style={{ color: 'var(--text)' }}>{s.label}</span>
                  <span style={{ color: 'var(--text-muted)' }}>
                    {fmtCost(s.notional_cost)} · {s.cost_pct.toFixed(1)}% ·
                    {' '}{fmtTokens(s.input_tokens + s.output_tokens)} tok · {s.turn_count} turn{s.turn_count !== 1 ? 's' : ''}
                  </span>
                </div>
                <div className="rounded-full h-2" style={{ background: 'var(--border)' }}>
                  <div
                    className="h-2 rounded-full"
                    style={{ width: `${Math.min(s.cost_pct, 100)}%`, background: 'var(--accent)' }}
                  />
                </div>
              </div>
            ))}
            {/* Parent-only bar */}
            {fanout.total_cost > 0 && (
              <div>
                <div className="flex justify-between text-xs mb-0.5">
                  <span style={{ color: 'var(--text-muted)' }}>Parent (direct)</span>
                  <span style={{ color: 'var(--text-muted)' }}>
                    {fmtCost(fanout.parent_only_cost)} · {fanout.total_cost > 0
                      ? (fanout.parent_only_cost / fanout.total_cost * 100).toFixed(1)
                      : '0'}%
                  </span>
                </div>
                <div className="rounded-full h-2" style={{ background: 'var(--border)' }}>
                  <div
                    className="h-2 rounded-full"
                    style={{
                      width: `${Math.min(fanout.parent_only_cost / fanout.total_cost * 100, 100)}%`,
                      background: '#94a3b8',
                    }}
                  />
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Fan-out tree (collapsible) */}
      {fanout.tree.children && fanout.tree.children.length > 0 && (
        <div>
          <button
            onClick={() => setTreeOpen(o => !o)}
            className="text-xs font-medium"
            style={{ color: 'var(--accent)' }}
          >
            {treeOpen ? 'Hide tree ↑' : 'Show fan-out tree ↓'}
          </button>
          {treeOpen && (
            <div className="mt-2 pl-2 border-l-2" style={{ borderColor: 'var(--border)' }}>
              <FanoutTreeView node={fanout.tree} depth={0} />
            </div>
          )}
        </div>
      )}
    </Card>
  );
}

function FanoutTreeView({ node, depth }: { node: FanoutTreeNode; depth: number }) {
  const indent = depth * 16;
  return (
    <div style={{ paddingLeft: indent }}>
      <div className="flex items-center gap-2 py-1 text-xs">
        <span style={{ color: depth === 0 ? 'var(--text)' : 'var(--accent)' }}>
          {depth === 0 ? '◈' : '└─'} {node.label}
        </span>
        <span style={{ color: 'var(--text-muted)' }}>
          {fmtCost(node.notional_cost)}
          {node.cost_pct != null ? ` · ${node.cost_pct.toFixed(1)}%` : ''}
          {node.turn_count != null ? ` · ${node.turn_count} turn${node.turn_count !== 1 ? 's' : ''}` : ''}
        </span>
      </div>
      {node.children?.map(child => (
        <FanoutTreeView key={child.id} node={child} depth={depth + 1} />
      ))}
    </div>
  );
}

// ── Initial Prompt Share Panel (PR4 / FR-003) ─────────────────────────────

function InitialPromptSharePanel({ share }: { share: InitialPromptShare }) {
  const pct = share.pct_of_session;
  const pctColor =
    pct == null ? 'var(--text-muted)'
    : pct < 10   ? '#ef4444'
    : pct < 30   ? '#f59e0b'
    : '#10b981';

  return (
    <Card title="Prompt vs Session Cost">
      <div className="flex flex-wrap gap-6 mb-3">
        <div className="text-center">
          <div className="text-lg font-bold" style={{ color: 'var(--text)' }}>
            {fmtCost(share.prompt_notional_cost)}
          </div>
          <div className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>this prompt</div>
        </div>
        <div className="text-center">
          <div className="text-lg font-bold" style={{ color: 'var(--text)' }}>
            {fmtCost(share.session_notional_cost)}
          </div>
          <div className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>session total</div>
        </div>
        <div className="text-center">
          <div className="text-2xl font-bold" style={{ color: pctColor }}>
            {pct != null ? `${pct.toFixed(1)}%` : '—'}
          </div>
          <div className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>of session</div>
        </div>
      </div>
      {share.flag_optimize_loop && (
        <div className="text-xs px-2 py-1.5 rounded" style={{ background: '#fee2e2', color: '#991b1b' }}>
          ⚠ Loop overhead flag: this prompt is under 10% of session cost — subsequent turns
          are dominating. Consider /compact or reducing loop iterations.
        </div>
      )}
    </Card>
  );
}

// ── Safety Panel (FR-004 / FR-005) ───────────────────────────────────────────

function HighlightedPromptText({ text, safety }: { text: string; safety: PromptSafety | null }) {
  if (!safety || safety.encoding.encoding_warning_count === 0) {
    return (
      <pre className="text-xs whitespace-pre-wrap break-words leading-relaxed" style={{ color: 'var(--text)' }}>
        {text}
      </pre>
    );
  }

  // Build set of corrupt positions for O(1) lookup
  const corruptPositions = new Set(safety.encoding.locations.map(l => l.pos));
  const parts: React.ReactNode[] = [];
  let i = 0;
  while (i < text.length) {
    if (corruptPositions.has(i)) {
      parts.push(
        <mark key={i} title={safety.encoding.locations.find(l => l.pos === i)?.kind}
          style={{ background: '#fef08a', color: '#78350f', borderRadius: 2 }}>
          {text[i]}
        </mark>
      );
      i++;
    } else {
      let j = i + 1;
      while (j < text.length && !corruptPositions.has(j)) j++;
      parts.push(<span key={i}>{text.slice(i, j)}</span>);
      i = j;
    }
  }

  return (
    <pre className="text-xs whitespace-pre-wrap break-words leading-relaxed" style={{ color: 'var(--text)' }}>
      {parts}
    </pre>
  );
}

function SafetyPanel({ safety }: { safety: PromptSafety }) {
  const { encoding, truncation, would_block } = safety;
  const blockBg = would_block ? '#fee2e2' : '#f0fdf4';
  const blockColor = would_block ? '#991b1b' : '#166534';
  const blockLabel = would_block ? 'Would block' : 'Clean';

  return (
    <div className="space-y-3">
      {/* Overall verdict */}
      <div className="flex items-center gap-2 px-2 py-1.5 rounded text-xs font-semibold"
        style={{ background: blockBg, color: blockColor }}>
        {would_block ? '⚠ ' : '✓ '}{blockLabel}
        {would_block && ' — advisory flag (not enforced)'}
      </div>

      {/* Encoding */}
      <div>
        <div className="text-xs font-semibold mb-1" style={{ color: 'var(--text-muted)' }}>
          ENCODING ({encoding.encoding_warning_count} warning{encoding.encoding_warning_count !== 1 ? 's' : ''})
        </div>
        {encoding.encoding_warning_count > 0 ? (
          <div className="space-y-1">
            {encoding.locations.slice(0, 5).map((loc, i) => (
              <div key={i} className="text-xs px-2 py-1 rounded font-mono"
                style={{ background: '#fef3c7', color: '#92400e' }}>
                pos {loc.pos} — {loc.kind}
                {loc.preview && <span className="ml-2 opacity-70">"{loc.preview}"</span>}
              </div>
            ))}
            {encoding.locations.length > 5 && (
              <div className="text-xs" style={{ color: 'var(--text-muted)' }}>
                …and {encoding.locations.length - 5} more
              </div>
            )}
            {encoding.ascii_safe_preview && (
              <div className="text-xs mt-1" style={{ color: 'var(--text-muted)' }}>
                Suggested fix: replace corrupted bytes with ASCII-safe equivalents
              </div>
            )}
          </div>
        ) : (
          <p className="text-xs" style={{ color: '#16a34a' }}>No encoding issues</p>
        )}
      </div>

      {/* Truncation */}
      <div>
        <div className="text-xs font-semibold mb-1" style={{ color: 'var(--text-muted)' }}>
          TRUNCATION (score {truncation.truncation_score.toFixed(2)})
        </div>
        {truncation.truncation_score > 0 ? (
          <div className="space-y-1">
            {truncation.blocking_reason && (
              <div className="text-xs px-2 py-1 rounded"
                style={{ background: '#fef3c7', color: '#92400e' }}>
                {truncation.blocking_reason}
              </div>
            )}
            {truncation.suspicious_line && (
              <div className="text-xs font-mono px-2 py-1 rounded"
                style={{ background: '#f1f5f9', color: 'var(--text)' }}>
                Last line: "{truncation.suspicious_line}"
              </div>
            )}
          </div>
        ) : (
          <p className="text-xs" style={{ color: '#16a34a' }}>No truncation detected</p>
        )}
      </div>
    </div>
  );
}

// ── Quality Panel (FR-010) ────────────────────────────────────────────────────

const _QUALITY_CHECK_LABELS: Record<string, { label: string; positive: boolean }> = {
  has_single_pr_scope:      { label: 'Single PR scope defined',     positive: true },
  has_acceptance_criteria:  { label: 'Acceptance criteria present',  positive: true },
  has_gate_or_precondition: { label: 'Gate / precondition present',  positive: true },
  has_stop_condition:       { label: 'Stop condition / handoff',     positive: true },
  has_loop_budget:          { label: 'Loop budget defined',          positive: true },
  has_encoding_artifacts:   { label: 'No encoding artifacts',        positive: false },
  has_truncation_risk:      { label: 'No truncation risk',           positive: false },
  has_repeated_boilerplate: { label: 'No repeated boilerplate',      positive: false },
};

function QualityPanel({ quality }: { quality: PromptQuality }) {
  const { checks, score, suggestions } = quality;

  const scoreColor =
    score >= 8 ? '#10b981'
    : score >= 5 ? '#f59e0b'
    : '#ef4444';

  return (
    <div className="space-y-3">
      {/* Score badge */}
      <div className="flex items-center gap-3">
        <span
          className="text-2xl font-bold px-3 py-1 rounded"
          style={{ background: `${scoreColor}22`, color: scoreColor }}
        >
          {score}/10
        </span>
        <span className="text-sm font-medium" style={{ color: 'var(--text)' }}>
          Deterministic quality score
        </span>
      </div>

      {/* Check list */}
      <div className="space-y-1">
        {Object.entries(_QUALITY_CHECK_LABELS).map(([key, meta]) => {
          const raw = checks[key as keyof typeof checks];
          const pass = meta.positive ? raw : !raw;
          return (
            <div key={key} className="flex items-center gap-2 text-xs">
              <span style={{ color: pass ? '#10b981' : '#ef4444', flexShrink: 0 }}>
                {pass ? '✓' : '✗'}
              </span>
              <span style={{ color: pass ? 'var(--text)' : 'var(--text-muted)' }}>
                {meta.label}
              </span>
            </div>
          );
        })}
      </div>

      {/* Suggestions */}
      {suggestions.length > 0 && (
        <div className="mt-2">
          <div className="text-xs font-semibold mb-1" style={{ color: 'var(--text-muted)' }}>
            SUGGESTIONS
          </div>
          <ul className="space-y-1">
            {suggestions.map((s, i) => (
              <li key={i} className="text-xs flex gap-2">
                <span style={{ color: '#f59e0b', flexShrink: 0 }}>→</span>
                <span style={{ color: 'var(--text)' }}>{s}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
        Deterministic only — no API key required.
      </p>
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
