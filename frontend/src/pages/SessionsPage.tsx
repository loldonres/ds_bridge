import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { Camera, KeyRound, Play, Plus, RefreshCw, Square, Trash2, Upload } from 'lucide-react';
import { api, getErrorMessage } from '../api/client';
import Modal from '../components/Modal';
import StatusBadge from '../components/StatusBadge';
import { useI18n } from '../i18n';
import type { SessionActionResponse, SessionListResponse, SessionOut } from '../types';

export default function SessionsPage() {
  const { t } = useI18n();
  const [data, setData] = useState<SessionListResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [newSlug, setNewSlug] = useState('');
  const [newName, setNewName] = useState('');
  const [screenshotUrl, setScreenshotUrl] = useState<string | null>(null);
  const [importTarget, setImportTarget] = useState<SessionOut | null>(null);
  const [importText, setImportText] = useState('');

  const load = useCallback(async () => {
    try {
      const response = await api.get<SessionListResponse>('/api/admin/sessions');
      setData(response.data);
    } catch (err) {
      setError(getErrorMessage(err));
    }
  }, []);

  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(), 5000);
    return () => window.clearInterval(timer);
  }, [load]);

  const run = async (id: string, action: () => Promise<unknown>) => {
    setBusyId(id);
    setNotice(null);
    setError(null);
    try {
      await action();
      await load();
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setBusyId(null);
    }
  };

  const createSession = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    setNotice(null);
    try {
      await api.post('/api/admin/sessions', { slug: newSlug.trim(), display_name: newName.trim() || newSlug.trim() });
      setNewSlug('');
      setNewName('');
      await load();
    } catch (err) {
      setError(getErrorMessage(err));
    }
  };

  const start = (session: SessionOut) =>
    run(session.id, async () => {
      const response = await api.post<SessionActionResponse>(`/api/admin/sessions/${session.id}/start`);
      if (!response.data.ok) {
        setNotice(t('failed_start', { detail: response.data.detail ?? t('unknown_error') }));
      }
    });

  const stop = (session: SessionOut) =>
    run(session.id, async () => {
      await api.post(`/api/admin/sessions/${session.id}/stop`);
    });

  const check = (session: SessionOut) =>
    run(session.id, async () => {
      const response = await api.post<SessionActionResponse>(`/api/admin/sessions/${session.id}/check`);
      setNotice(
        response.data.ok
          ? t('check_ready', { slug: session.slug })
          : t('check_result', { detail: response.data.detail ?? t('check_attention') }),
      );
    });

  const patch = (session: SessionOut, payload: Record<string, unknown>) =>
    run(session.id, async () => {
      await api.patch(`/api/admin/sessions/${session.id}`, payload);
    });

  const remove = (session: SessionOut) =>
    run(session.id, async () => {
      if (!window.confirm(t('delete_session_confirm', { slug: session.slug }))) return;
      await api.delete(`/api/admin/sessions/${session.id}`);
    });

  const screenshot = (session: SessionOut) =>
    run(session.id, async () => {
      const response = await api.get(`/api/admin/sessions/${session.id}/screenshot`, { responseType: 'blob' });
      const url = URL.createObjectURL(response.data as Blob);
      setScreenshotUrl(url);
    });

  const manual = (session: SessionOut) =>
    run(session.id, async () => {
      const response = await api.post<SessionActionResponse>(`/api/admin/sessions/${session.id}/manual`);
      setNotice(response.data.detail ?? t('manual_opened'));
    });

  const submitImport = async () => {
    if (!importTarget) return;
    setError(null);
    try {
      const parsed = JSON.parse(importText);
      await api.post(`/api/admin/sessions/${importTarget.id}/import-state`, { storage_state: parsed });
      setImportTarget(null);
      setImportText('');
      setNotice(t('storage_saved'));
      await load();
    } catch (err) {
      setError(err instanceof SyntaxError ? t('invalid_json') : getErrorMessage(err));
    }
  };

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <h1 className="text-[22px] font-semibold tracking-tight">{t('sessions_title')}</h1>
        <span className="text-[13px] text-muted">
          {t('queue_of', { current: data?.queue_size ?? 0, total: data?.max_queue_size ?? 0 })}
        </span>
      </header>

      {error ? <div className="alert-error">{error}</div> : null}
      {notice ? <div className="alert-info">{notice}</div> : null}

      <form onSubmit={createSession} className="panel flex flex-wrap items-end gap-3 p-4">
        <div className="w-48">
          <label className="label" htmlFor="new-slug">{t('slug')}</label>
          <input id="new-slug" className="input" value={newSlug} onChange={(e) => setNewSlug(e.target.value)} placeholder="ds-backup" required />
        </div>
        <div className="w-64">
          <label className="label" htmlFor="new-name">{t('name')}</label>
          <input id="new-name" className="input" value={newName} onChange={(e) => setNewName(e.target.value)} placeholder={t('name_placeholder')} />
        </div>
        <button type="submit" className="btn-primary">
          <Plus size={16} /> {t('create_session')}
        </button>
      </form>

      <section className="panel divide-y divide-line">
        {(data?.items ?? []).map((session) => (
          <div key={session.id} className="space-y-3 p-5">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                <div className="text-[15px] font-semibold text-ink">{session.display_name}</div>
                <div className="text-[12px] text-muted">slug: {session.slug}</div>
              </div>
              <StatusBadge status={session.status} />
            </div>

            {session.status_reason ? (
              <div className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-[13px] text-amber-800">
                {t('reason', { reason: session.status_reason })}
              </div>
            ) : null}

            <div className="flex flex-wrap gap-x-8 gap-y-2 text-[13px]">
              <div>
                <span className="text-muted">{t('requests_count')}</span>
                <span className="font-medium">{session.total_requests}</span>
              </div>
              <div>
                <span className="text-muted">{t('consecutive_errors')}</span>
                <span className="font-medium">{session.consecutive_errors}</span>
              </div>
              <div>
                <span className="text-muted">{t('worker')}</span>
                <span className="font-medium">{session.worker_running ? t('running') : t('stopped')}</span>
              </div>
              <div>
                <span className="text-muted">{t('storage_state')}</span>
                <span className="font-medium">{session.has_storage_state ? t('imported') : t('none')}</span>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-4">
              <div className="flex items-center gap-2">
                <label className="text-[13px] text-muted" htmlFor={`cd-${session.id}`}>{t('cooldown_sec')}</label>
                <input
                  id={`cd-${session.id}`}
                  className="input w-20 py-1"
                  type="number"
                  min={0}
                  step={0.5}
                  defaultValue={session.cooldown_seconds}
                  onBlur={(e) => {
                    const value = Number(e.target.value);
                    if (!Number.isNaN(value) && value !== session.cooldown_seconds) {
                      void patch(session, { cooldown_seconds: value });
                    }
                  }}
                />
              </div>
              <label className="flex items-center gap-2 text-[13px] text-ink">
                <input
                  type="checkbox"
                  checked={session.is_enabled}
                  onChange={(e) => void patch(session, { is_enabled: e.target.checked })}
                />
                {t('included_pool')}
              </label>
            </div>

            <div className="flex flex-wrap gap-2 pt-1">
              <button className="btn-primary" disabled={busyId === session.id || session.worker_running} onClick={() => void start(session)}>
                <Play size={14} /> {t('btn_start')}
              </button>
              <button className="btn-secondary" disabled={busyId === session.id || !session.worker_running} onClick={() => void stop(session)}>
                <Square size={14} /> {t('btn_stop')}
              </button>
              <button className="btn-secondary" disabled={busyId === session.id} onClick={() => void check(session)}>
                <RefreshCw size={14} /> {t('btn_check')}
              </button>
              <button className="btn-secondary" disabled={busyId === session.id} onClick={() => void manual(session)}>
                <KeyRound size={14} /> {t('btn_manual')}
              </button>
              <button className="btn-secondary" disabled={busyId === session.id || !session.worker_running} onClick={() => void screenshot(session)}>
                <Camera size={14} /> {t('btn_screenshot')}
              </button>
              <button className="btn-secondary" onClick={() => { setImportTarget(session); setImportText(''); }}>
                <Upload size={14} /> {t('btn_import')}
              </button>
              <button className="btn-danger" disabled={busyId === session.id} onClick={() => void remove(session)}>
                <Trash2 size={14} /> {t('btn_delete')}
              </button>
            </div>
          </div>
        ))}
        {(data?.items ?? []).length === 0 ? (
          <div className="p-6 text-center text-[13px] text-muted">{t('no_sessions')}</div>
        ) : null}
      </section>

      <Modal open={screenshotUrl !== null} title={t('screenshot_modal_title')} onClose={() => { if (screenshotUrl) URL.revokeObjectURL(screenshotUrl); setScreenshotUrl(null); }} wide>
        {screenshotUrl ? <img src={screenshotUrl} alt={t('screenshot_alt')} className="w-full rounded-md border border-line" /> : null}
      </Modal>

      <Modal open={importTarget !== null} title={t('import_modal_title', { slug: importTarget?.slug ?? '' })} onClose={() => setImportTarget(null)}>
        <div className="space-y-3">
          <p className="text-[13px] text-muted">
            {t('import_hint')}
          </p>
          <textarea
            className="input h-64 font-mono text-[12px]"
            value={importText}
            onChange={(e) => setImportText(e.target.value)}
            placeholder='{"cookies": [], "origins": []}'
          />
          <div className="flex justify-end gap-2">
            <button className="btn-secondary" onClick={() => setImportTarget(null)}>{t('cancel')}</button>
            <button className="btn-primary" onClick={() => void submitImport()}>{t('save')}</button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
