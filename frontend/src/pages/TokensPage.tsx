import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { Copy, Plus, Trash2 } from 'lucide-react';
import { api, getErrorMessage } from '../api/client';
import Modal from '../components/Modal';
import StatusBadge from '../components/StatusBadge';
import { useI18n } from '../i18n';
import type { TokenCreated, TokenOut } from '../types';

const ALL_MODELS = ['deepseek-chat', 'deepseek-reasoner', 'deepseek-web'];

function buildSnippets(token: string, sample: string): { curl: string; python: string } {
  const base = `${window.location.origin}/v1`;
  const curl = `curl ${base}/chat/completions \\
  -H "Content-Type: application/json" \\
  -H "Authorization: Bearer ${token}" \\
  -d '{
    "model": "deepseek-chat",
    "messages": [{"role": "user", "content": "${sample}"}],
    "stream": false
  }'`;
  const python = `from openai import OpenAI

client = OpenAI(
    base_url="${base}",
    api_key="${token}",
)

completion = client.chat.completions.create(
    model="deepseek-chat",
    messages=[{"role": "user", "content": "${sample}"}],
)
print(completion.choices[0].message.content)`;
  return { curl, python };
}

export default function TokensPage() {
  const { t, locale } = useI18n();
  const [tokens, setTokens] = useState<TokenOut[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [name, setName] = useState('');
  const [rpm, setRpm] = useState(10);
  const [rpd, setRpd] = useState(200);
  const [models, setModels] = useState<string[]>([]);
  const [created, setCreated] = useState<TokenCreated | null>(null);
  const [copied, setCopied] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const response = await api.get<TokenOut[]>('/api/admin/tokens');
      setTokens(response.data);
    } catch (err) {
      setError(getErrorMessage(err));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const toggleModel = (model: string) => {
    setModels((prev) => (prev.includes(model) ? prev.filter((m) => m !== model) : [...prev, model]));
  };

  const create = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    setNotice(null);
    try {
      const response = await api.post<TokenCreated>('/api/admin/tokens', {
        name: name.trim(),
        rpm_limit: rpm,
        rpd_limit: rpd,
        allowed_models: models.length > 0 ? models : null,
      });
      setCreated(response.data);
      setName('');
      setModels([]);
      await load();
    } catch (err) {
      setError(getErrorMessage(err));
    }
  };

  const toggleActive = async (token: TokenOut) => {
    try {
      await api.patch(`/api/admin/tokens/${token.id}`, { is_active: !token.is_active });
      await load();
    } catch (err) {
      setError(getErrorMessage(err));
    }
  };

  const remove = async (token: TokenOut) => {
    if (!window.confirm(t('delete_token_confirm', { name: token.name }))) return;
    try {
      await api.delete(`/api/admin/tokens/${token.id}`);
      await load();
    } catch (err) {
      setError(getErrorMessage(err));
    }
  };

  const copy = async (label: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(label);
      window.setTimeout(() => setCopied(null), 1500);
    } catch {
      setNotice(t('copy_failed'));
    }
  };

  const snippets = created ? buildSnippets(created.token, t('sample_prompt')) : null;

  return (
    <div className="space-y-5">
      <header>
        <h1 className="text-[22px] font-semibold tracking-tight">{t('tokens_title')}</h1>
        <p className="mt-1 text-[13px] text-muted">{t('tokens_subtitle')}</p>
      </header>

      {error ? <div className="alert-error">{error}</div> : null}
      {notice ? <div className="alert-info">{notice}</div> : null}

      <form onSubmit={create} className="panel flex flex-wrap items-end gap-3 p-4">
        <div className="w-52">
          <label className="label" htmlFor="tok-name">{t('token_name')}</label>
          <input id="tok-name" className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="my-bot" required />
        </div>
        <div className="w-28">
          <label className="label" htmlFor="tok-rpm">{t('token_rpm')}</label>
          <input id="tok-rpm" className="input" type="number" min={1} max={600} value={rpm} onChange={(e) => setRpm(Number(e.target.value))} />
        </div>
        <div className="w-28">
          <label className="label" htmlFor="tok-rpd">{t('token_rpd')}</label>
          <input id="tok-rpd" className="input" type="number" min={1} value={rpd} onChange={(e) => setRpd(Number(e.target.value))} />
        </div>
        <div className="min-w-64 flex-1">
          <div className="label">{t('allowed_models')}</div>
          <div className="flex flex-wrap gap-x-4 gap-y-1 pt-1">
            {ALL_MODELS.map((model) => (
              <label key={model} className="flex items-center gap-1.5 text-[13px] text-ink">
                <input type="checkbox" checked={models.includes(model)} onChange={() => toggleModel(model)} />
                {model}
              </label>
            ))}
          </div>
        </div>
        <button type="submit" className="btn-primary">
          <Plus size={16} /> {t('release_token')}
        </button>
      </form>

      <section className="panel overflow-x-auto">
        <table className="w-full text-[13px]">
          <thead className="table-head">
            <tr>
              <th className="px-3 py-3 font-semibold">{t('col_name')}</th>
              <th className="px-3 py-3 font-semibold">{t('col_prefix')}</th>
              <th className="px-3 py-3 font-semibold">{t('col_status')}</th>
              <th className="px-3 py-3 font-semibold">{t('col_limits')}</th>
              <th className="px-3 py-3 font-semibold">{t('col_models')}</th>
              <th className="px-3 py-3 font-semibold">{t('col_requests')}</th>
              <th className="px-3 py-3 font-semibold">{t('col_last_used')}</th>
              <th className="px-3 py-3" />
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {tokens.map((token) => (
              <tr key={token.id} className="hover:bg-slate-50">
                <td className="px-3 py-3 font-medium text-ink">{token.name}</td>
                <td className="px-3 py-3 font-mono text-[12px] text-muted">{token.token_prefix}…</td>
                <td className="px-3 py-3">
                  <StatusBadge status={token.is_active ? 'ok' : 'stopped'} label={token.is_active ? t('token_active') : t('token_disabled')} />
                </td>
                <td className="whitespace-nowrap px-3 py-3 text-slate-600">{token.rpm_limit} / {token.rpd_limit}</td>
                <td className="px-3 py-3 text-slate-600">
                  {token.allowed_models ? token.allowed_models.join(', ') : t('all_models')}
                </td>
                <td className="px-3 py-3 text-slate-600">{token.total_requests}</td>
                <td className="px-3 py-3 text-muted">
                  {token.last_used_at ? new Date(token.last_used_at).toLocaleString(locale) : '—'}
                </td>
                <td className="px-3 py-3">
                  <div className="flex justify-end gap-2">
                    <button className="btn-secondary px-2.5 py-1" onClick={() => void toggleActive(token)}>
                      {token.is_active ? t('btn_disable') : t('btn_enable')}
                    </button>
                    <button className="btn-danger px-2.5 py-1" onClick={() => void remove(token)} aria-label={t('delete_token_aria')}>
                      <Trash2 size={14} />
                    </button>
                  </div>
                </td>
              </tr>
            ))}
            {tokens.length === 0 ? (
              <tr>
                <td colSpan={8} className="px-4 py-6 text-center text-muted">{t('no_tokens')}</td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </section>

      <Modal open={created !== null} title={t('token_created')} onClose={() => setCreated(null)} wide>
        {created && snippets ? (
          <div className="space-y-4">
            <div className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-[13px] text-amber-800">
              {t('token_once_warning')}
            </div>
            <div className="flex items-center gap-2">
              <code className="flex-1 break-all rounded-xl bg-inversesurface px-3 py-2.5 text-[12px] text-inverseonsurface">{created.token}</code>
              <button className="btn-secondary" onClick={() => void copy('token', created.token)}>
                <Copy size={14} /> {copied === 'token' ? t('copied') : t('copy')}
              </button>
            </div>
            <div>
              <div className="mb-1 flex items-center justify-between">
                <span className="label mb-0">Python (openai SDK)</span>
                <button className="btn-ghost px-2 py-1" onClick={() => void copy('python', snippets.python)}>
                  <Copy size={14} /> {copied === 'python' ? t('copied') : t('copy')}
                </button>
              </div>
              <pre className="overflow-auto rounded-xl bg-inversesurface p-3 text-[12px] text-inverseonsurface">{snippets.python}</pre>
            </div>
            <div>
              <div className="mb-1 flex items-center justify-between">
                <span className="label mb-0">curl</span>
                <button className="btn-ghost px-2 py-1" onClick={() => void copy('curl', snippets.curl)}>
                  <Copy size={14} /> {copied === 'curl' ? t('copied') : t('copy')}
                </button>
              </div>
              <pre className="overflow-auto rounded-xl bg-inversesurface p-3 text-[12px] text-inverseonsurface">{snippets.curl}</pre>
            </div>
          </div>
        ) : null}
      </Modal>
    </div>
  );
}
