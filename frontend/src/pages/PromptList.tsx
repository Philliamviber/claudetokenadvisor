import { useEffect, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { getPrompts, getWindows } from '../api';
import type { Prompt, Window5h } from '../api';
import { fmtTokens, fmtCost, fmtDate, scoreBadgeClass } from '../utils';

function isUnknownModel(p: Prompt): boolean {
  return p.model !== null && p.notional_cost === null;
}

export default function PromptList() {
  const [prompts, setPrompts] = useState<Prompt[]>([]);
  const [windows, setWindows] = useState<Window5h[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [hideText, setHideText] = useState(false);
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();

  const windowId = searchParams.get('window_id') ?? undefined;
  const sessionId = searchParams.get('session_id') ?? undefined;

  useEffect(() => {
    setLoading(true);
    Promise.all([
      getPrompts({ window_id: windowId, session_id: sessionId }),
      getWindows(),
    ])
      .then(([p, w]) => { setPrompts(p); setWindows(w); })
      .catch(e => setError(String(e)))
      .finally(() => setLoading(false));
  }, [windowId, sessionId]);

  const setFilter = (key: 'window_id' | 'session_id', val: string) => {
    const p = new URLSearchParams();
    if (val) p.set(key, val);
    setSearchParams(p);
  };

  if (loading) return <div className="p-8 text-center opacity-60">Loading prompts...</div>;

  return (
    <div className="max-w-7xl mx-auto px-4 py-6">
      <div className="flex flex-wrap items-center gap-3 mb-6">
        <h1 className="text-2xl font-bold" style={{ color: 'var(--text)' }}>
          Prompts ({prompts.length})
        </h1>
        <div className="flex items-center gap-2 ml-auto">
          <button
            onClick={() => setHideText(h => !h)}
            className="px-3 py-1.5 rounded border text-sm"
            style={{ background: 'var(--surface)', borderColor: 'var(--border)', color: 'var(--text-muted)' }}
            title="Toggle prompt text visibility (privacy)"
          >
            {hideText ? 'Show text' : 'Hide text'}
          </button>
          <select
            className="px-3 py-1.5 rounded border text-sm"
            style={{ background: 'var(--surface)', borderColor: 'var(--border)', color: 'var(--text)' }}
            value={windowId ?? ''}
            onChange={e => setFilter('window_id', e.target.value)}
          >
            <option value="">All windows</option>
            {windows.map(w => (
              <option key={w.window_id} value={w.window_id}>
                {new Date(w.start_time).toLocaleString()} ({w.prompt_count} prompts)
              </option>
            ))}
          </select>
          {sessionId && (
            <button
              className="px-3 py-1.5 rounded border text-sm"
              style={{ background: 'var(--surface)', borderColor: 'var(--border)', color: 'var(--text)' }}
              onClick={() => setSearchParams(new URLSearchParams())}
            >
              Clear filter ×
            </button>
          )}
        </div>
      </div>

      {sessionId && (
        <div className="mb-4 text-sm px-3 py-2 rounded" style={{ background: 'var(--accent-light)', color: 'var(--accent)' }}>
          Filtered by session: <code>{sessionId.slice(0, 20)}...</code>
        </div>
      )}

      {error && (
        <div className="mb-4 p-3 rounded text-sm" style={{ background: '#fee2e2', color: '#991b1b' }}>
          {error}
        </div>
      )}

      <div className="rounded-lg border overflow-auto" style={{ background: 'var(--surface)', borderColor: 'var(--border)' }}>
        <table className="w-full text-sm">
          <thead>
            <tr style={{ borderBottom: `1px solid var(--border)` }}>
              <Th>Timestamp</Th>
              <Th>Model</Th>
              <Th>Input</Th>
              <Th>Output</Th>
              <Th>Cache Read</Th>
              <Th>Notional Cost</Th>
              <Th>Score</Th>
              <Th>Preview</Th>
            </tr>
          </thead>
          <tbody>
            {prompts.map(p => (
              <tr
                key={p.prompt_uuid}
                onClick={() => navigate(`/prompts/${encodeURIComponent(p.prompt_uuid)}`)}
                className="cursor-pointer transition-colors"
                style={{ borderBottom: `1px solid var(--border)` }}
                onMouseEnter={e => (e.currentTarget.style.background = 'var(--accent-light)')}
                onMouseLeave={e => (e.currentTarget.style.background = '')}
              >
                <td className="px-4 py-3 text-xs whitespace-nowrap">{fmtDate(p.timestamp)}</td>
                <td className="px-4 py-3 font-mono text-xs">
                  {p.model ? p.model.replace('claude-', '') : '—'}
                  {isUnknownModel(p) && (
                    <span
                      className="ml-1.5 px-1.5 py-0.5 rounded text-xs font-semibold"
                      style={{ background: '#fef3c7', color: '#92400e' }}
                      title="Model not in pricing table — cost unavailable"
                    >
                      ?
                    </span>
                  )}
                </td>
                <td className="px-4 py-3">{fmtTokens(p.total_input_tokens)}</td>
                <td className="px-4 py-3">{fmtTokens(p.total_output_tokens)}</td>
                <td className="px-4 py-3">{fmtTokens(p.total_cache_read_tokens)}</td>
                <td className="px-4 py-3 opacity-60">{fmtCost(p.notional_cost)}</td>
                <td className="px-4 py-3">
                  {p.review_score != null ? (
                    <span className={`px-2 py-0.5 rounded text-xs font-bold ${scoreBadgeClass(p.review_score)}`}>
                      {p.review_score}/10
                    </span>
                  ) : (
                    <span style={{ color: 'var(--text-muted)' }}>—</span>
                  )}
                </td>
                <td className="px-4 py-3 max-w-64 truncate text-xs" style={{ color: 'var(--text-muted)' }}>
                  {hideText ? <span className="italic opacity-50">hidden</span> : (p.user_text ?? '(no text)')}
                </td>
              </tr>
            ))}
            {prompts.length === 0 && (
              <tr>
                <td colSpan={8} className="px-4 py-8 text-center" style={{ color: 'var(--text-muted)' }}>
                  No prompts found. Try a different filter or run an ingest.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function Th({ children }: { children: React.ReactNode }) {
  return (
    <th className="px-4 py-3 text-left font-medium" style={{ color: 'var(--text-muted)' }}>
      {children}
    </th>
  );
}
