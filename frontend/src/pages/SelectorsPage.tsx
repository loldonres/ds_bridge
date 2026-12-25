import { useCallback, useEffect, useState } from 'react';
import { RefreshCw, Save } from 'lucide-react';
import { api, getErrorMessage } from '../api/client';
import { useI18n } from '../i18n';
import type { SelectorsResponse } from '../types';

export default function SelectorsPage() {
  const { t } = useI18n();
  const [yaml, setYaml] = useState('');
  const [path, setPath] = useState('');
  const [version, setVersion] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    try {
      const response = await api.get<SelectorsResponse>('/api/admin/selectors');
      setYaml(response.data.yaml);
      setPath(response.data.path);
      setVersion(response.data.version);
      setError(null);
    } catch (err) {
      setError(getErrorMessage(err));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const save = async () => {
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const response = await api.put<SelectorsResponse>('/api/admin/selectors', { yaml });
      setYaml(response.data.yaml);
      setVersion(response.data.version);
      setNotice(t('selectors_saved'));
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-[22px] font-semibold tracking-tight">{t('selectors_title')}</h1>
          <p className="mt-1 break-all text-[12px] text-muted">
            {path}{version !== null ? t('version_suffix', { version }) : ''}
          </p>
        </div>
        <div className="flex gap-2">
          <button className="btn-secondary" onClick={() => void load()}>
            <RefreshCw size={14} /> {t('reload')}
          </button>
          <button className="btn-primary" disabled={saving} onClick={() => void save()}>
            <Save size={16} /> {saving ? t('saving') : t('save_apply')}
          </button>
        </div>
      </header>

      {error ? <div className="alert-error whitespace-pre-wrap">{error}</div> : null}
      {notice ? <div className="alert-info">{notice}</div> : null}

      <div className="overflow-hidden rounded-2xl border border-outlines bg-inversesurface">
        <textarea
          className="h-[68vh] w-full resize-none bg-inversesurface p-4 font-mono text-[12px] leading-relaxed text-inverseonsurface focus:outline-none"
          spellCheck={false}
          value={yaml}
          onChange={(e) => setYaml(e.target.value)}
        />
      </div>
      <p className="text-[12px] text-muted">
        {t('selectors_hint')}
      </p>
    </div>
  );
}
