import { useEffect, useState } from 'react';
import { getSettings, updateSettings } from '../api';
import type { AppSettings } from '../api';

export default function SettingsPage() {
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Form state
  const [dataDir, setDataDir] = useState('');
  const [tier, setTier] = useState('auto');
  const [cap5h, setCap5h] = useState('');
  const [apiKey, setApiKey] = useState('');

  useEffect(() => {
    getSettings()
      .then(s => {
        setSettings(s);
        setDataDir(s.claude_data_dir);
        setTier(s.plan_tier);
        setCap5h(s.cap_5h_tokens ? String(s.cap_5h_tokens) : '');
      })
      .catch(e => setError(String(e)))
      .finally(() => setLoading(false));
  }, []);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setSaved(false);
    setError(null);
    try {
      const payload: Parameters<typeof updateSettings>[0] = {
        claude_data_dir: dataDir,
        plan_tier: tier,
        cap_5h_tokens: cap5h ? parseInt(cap5h) : null,
      };
      if (apiKey.trim()) payload.anthropic_api_key = apiKey.trim();
      const updated = await updateSettings(payload);
      setSettings(updated as unknown as AppSettings);
      setSaved(true);
      setApiKey('');
    } catch (err: unknown) {
      setError(String(err));
    } finally {
      setSaving(false);
    }
  };

  if (loading) return <div className="p-8 text-center opacity-60">Loading settings...</div>;

  return (
    <div className="max-w-3xl mx-auto px-4 py-6">
      <h1 className="text-2xl font-bold mb-6" style={{ color: 'var(--text)' }}>Settings</h1>

      {error && (
        <div className="mb-4 p-3 rounded text-sm" style={{ background: '#fee2e2', color: '#991b1b' }}>
          {error}
        </div>
      )}
      {saved && (
        <div className="mb-4 p-3 rounded text-sm" style={{ background: '#d1fae5', color: '#065f46' }}>
          Settings saved (in-memory; restart server to reload from env).
        </div>
      )}

      <form onSubmit={handleSave} className="space-y-6">
        {/* Data dir */}
        <Field label="Claude Data Directory" hint="Default: ~/.claude">
          <input
            type="text"
            value={dataDir}
            onChange={e => setDataDir(e.target.value)}
            className="w-full px-3 py-2 rounded border text-sm font-mono"
            style={{ background: 'var(--surface)', borderColor: 'var(--border)', color: 'var(--text)' }}
          />
        </Field>

        {/* Plan tier */}
        <Field
          label="Plan Tier"
          hint={`Auto-detected: ${settings?.detected_tier ?? 'unknown'}`}
        >
          <select
            value={tier}
            onChange={e => setTier(e.target.value)}
            className="w-full px-3 py-2 rounded border text-sm"
            style={{ background: 'var(--surface)', borderColor: 'var(--border)', color: 'var(--text)' }}
          >
            <option value="auto">auto (use detected tier)</option>
            {settings?.known_tiers.map(t => (
              <option key={t} value={t}>{t}</option>
            ))}
          </select>
        </Field>

        {/* 5h cap override */}
        <Field
          label="5-Hour Window Cap Override (tokens)"
          hint="Leave blank to use tier defaults"
        >
          <input
            type="number"
            value={cap5h}
            onChange={e => setCap5h(e.target.value)}
            placeholder="e.g. 2000000"
            className="w-full px-3 py-2 rounded border text-sm"
            style={{ background: 'var(--surface)', borderColor: 'var(--border)', color: 'var(--text)' }}
          />
        </Field>

        {/* API key */}
        <Field
          label="Anthropic API Key"
          hint={settings?.has_api_key
            ? 'Status: configured (key hidden for security)'
            : 'Status: not configured — required for AI review'}
        >
          <input
            type="password"
            value={apiKey}
            onChange={e => setApiKey(e.target.value)}
            placeholder={settings?.has_api_key ? '(leave blank to keep current key)' : 'sk-ant-...'}
            className="w-full px-3 py-2 rounded border text-sm"
            style={{ background: 'var(--surface)', borderColor: 'var(--border)', color: 'var(--text)' }}
          />
          <div className="mt-1 flex items-center gap-2">
            <span
              className="text-xs px-2 py-0.5 rounded font-medium"
              style={
                settings?.has_api_key
                  ? { background: '#d1fae5', color: '#065f46' }
                  : { background: '#fee2e2', color: '#991b1b' }
              }
            >
              {settings?.has_api_key ? 'Configured' : 'Not configured'}
            </span>
            <span className="text-xs" style={{ color: 'var(--text-muted)' }}>
              Key value is never returned by the API.
            </span>
          </div>
        </Field>

        <button
          type="submit"
          disabled={saving}
          className="px-5 py-2 rounded font-medium transition-opacity"
          style={{ background: 'var(--accent)', color: '#fff', opacity: saving ? 0.6 : 1 }}
        >
          {saving ? 'Saving...' : 'Save Settings'}
        </button>
      </form>

      {/* Pricing table */}
      {settings?.pricing && (
        <div className="mt-10">
          <h2 className="text-lg font-semibold mb-3" style={{ color: 'var(--text)' }}>Pricing Rates (from pricing.json)</h2>
          <div className="rounded-lg border overflow-auto" style={{ background: 'var(--surface)', borderColor: 'var(--border)' }}>
            <table className="w-full text-sm">
              <thead>
                <tr style={{ borderBottom: `1px solid var(--border)` }}>
                  {['Model', 'Input /1M', 'Output /1M', 'Cache Write 5m /1M', 'Cache Write 1h /1M', 'Cache Read /1M'].map(h => (
                    <th key={h} className="px-4 py-2 text-left font-medium" style={{ color: 'var(--text-muted)' }}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {Object.entries(settings.pricing).map(([model, rates]) => (
                  <tr key={model} style={{ borderBottom: `1px solid var(--border)` }}>
                    <td className="px-4 py-2 font-mono text-xs">{model}</td>
                    <td className="px-4 py-2">${rates.input}</td>
                    <td className="px-4 py-2">${rates.output}</td>
                    <td className="px-4 py-2">${rates.cache_write_5m}</td>
                    <td className="px-4 py-2">${rates.cache_write_1h}</td>
                    <td className="px-4 py-2">${rates.cache_read}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-2 text-xs" style={{ color: 'var(--text-muted)' }}>
            Edit pricing.json to update rates. Cost figures are notional — you are on a Pro/Max subscription.
          </p>
        </div>
      )}
    </div>
  );
}

function Field({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <div>
      <label className="block text-sm font-medium mb-1" style={{ color: 'var(--text)' }}>{label}</label>
      {children}
      {hint && <p className="mt-1 text-xs" style={{ color: 'var(--text-muted)' }}>{hint}</p>}
    </div>
  );
}
