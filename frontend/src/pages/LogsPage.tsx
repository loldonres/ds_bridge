import { useCallback, useEffect, useState } from 'react';
import { Download, RefreshCw } from 'lucide-react';
import { api, getErrorMessage } from '../api/client';
import StatusBadge from '../components/StatusBadge';
import { useI18n } from '../i18n';
import type { LogsPage as LogsPageType } from '../types';

const PAGE_SIZE = 50;

export default function LogsPage() {
  const { t, locale } = useI18n();
  const [data, setData] = useState<LogsPageType | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [page, setPage] = useState(0);
  const [sessionId, setSessionId] = useState('');
  const [statusCode, setStatusCode] = useState('');
  const [mode, setMode] = useState('');
  const [captureSource, setCaptureSource] = useState('');
  const [errorType, setErrorType] = useState('');

  const params = useCallback(() => {
    const p: Record<string, string | number> = { limit: PAGE_SIZE, offset: page * PAGE_SIZE };
    if (sessionId.trim()) p.session_id = sessionId.trim();
    if (statusCode.trim()) p.status_code = Number(statusCode);
    if (mode) p.mode = mode;
    if (captureSource) p.capture_source = captureSource;
    if (errorType.trim()) p.error_type = errorType.trim();
    return p;
  }, [page, sessionId, statusCode, mode, captureSource, errorType]);

  const load = useCallback(async () => {
    try {
      const response = await api.get<LogsPageType>('/api/admin/logs', { params: params() });
      setData(response.data);
      setError(null);
    } catch (err) {
      setError(getErrorMessage(err));
    }
  }, [params]);

  useEffect(() => {
    void load();
  }, [load]);

  const exportCsv = async () => {
    try {
      const p = params();
      delete p.limit;
      delete p.offset;
      const response = await api.get('/api/admin/logs/export.csv', { params: p, responseType: 'blob' });
      const url = URL.createObjectURL(response.data as Blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'request_logs.csv';
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(getErrorMessage(err));
    }
  };

  const total = data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-[22px] font-semibold tracking-tight">{t('logs_title')}</h1>
          <p className="mt-1 text-[13px] text-muted">{t('total_records', { total })}</p>
        </div>
        <div className="flex gap-2">
          <button className="btn-secondary" onClick={() => void load()}>
            <RefreshCw size={14} /> {t('refresh')}
          </button>
          <button className="btn-primary" onClick={() => void exportCsv()}>
            <Download size={14} /> {t('export_csv')}
          </button>
        </div>
      </header>

      {error ? <div className="alert-error">{error}</div> : null}

      <div className="panel flex flex-wrap items-end gap-3 p-4">
        <div className="w-52">
          <label className="label" htmlFor="f-session">{t('f_session')}</label>
          <input id="f-session" className="input" value={sessionId} onChange={(e) => { setSessionId(e.target.value); setPage(0); }} placeholder="uuid" />
        </div>
        <div className="w-24">
          <label className="label" htmlFor="f-status">{t('f_status')}</label>
          <input id="f-status" className="input" value={statusCode} onChange={(e) => { setStatusCode(e.target.value); setPage(0); }} placeholder="200" />
        </div>
        <div className="w-36">
          <label className="label" htmlFor="f-mode">{t('f_mode')}</label>
          <select id="f-mode" className="input" value={mode} onChange={(e) => { setMode(e.target.value); setPage(0); }}>
            <option value="">{t('all')}</option>
            <option value="chat">chat</option>
            <option value="reasoner">reasoner</option>
            <option value="web">web</option>
          </select>
        </div>
        <div className="w-40">
          <label className="label" htmlFor="f-source">{t('f_source')}</label>
          <select id="f-source" className="input" value={captureSource} onChange={(e) => { setCaptureSource(e.target.value); setPage(0); }}>
            <option value="">{t('all')}</option>
            <option value="network_sse">network_sse</option>
            <option value="dom_fallback">dom_fallback</option>
          </select>
        </div>
        <div className="w-40">
          <label className="label" htmlFor="f-error">{t('f_error')}</label>
          <input id="f-error" className="input" value={errorType} onChange={(e) => { setErrorType(e.target.value); setPage(0); }} placeholder="queue_timeout" />
        </div>
      </div>

      <section className="panel overflow-x-auto">
        <table className="w-full text-[12px]">
          <thead className="table-head">
            <tr>
              <th className="px-3 py-2.5 font-semibold">{t('col_time')}</th>
              <th className="px-3 py-2.5 font-semibold">{t('col_model')}</th>
              <th className="px-3 py-2.5 font-semibold">{t('col_mode')}</th>
              <th className="px-3 py-2.5 font-semibold">{t('col_status')}</th>
              <th className="px-3 py-2.5 font-semibold">{t('col_source')}</th>
              <th className="px-3 py-2.5 font-semibold">{t('col_stream')}</th>
              <th className="px-3 py-2.5 font-semibold">{t('col_queue_ms')}</th>
              <th className="px-3 py-2.5 font-semibold">{t('col_ttft_ms')}</th>
              <th className="px-3 py-2.5 font-semibold">{t('col_latency_ms')}</th>
              <th className="px-3 py-2.5 font-semibold">{t('col_chars')}</th>
              <th className="px-3 py-2.5 font-semibold">{t('col_error')}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {(data?.items ?? []).map((log) => (
              <tr key={log.id} className={`${log.status_code >= 400 ? 'bg-red-50/50' : 'hover:bg-slate-50'}`}>
                <td className="whitespace-nowrap px-3 py-2.5 text-muted">{new Date(log.created_at).toLocaleString(locale)}</td>
                <td className="px-3 py-2.5 text-slate-700">{log.requested_model}</td>
                <td className="px-3 py-2.5 text-slate-700">{log.mode}</td>
                <td className="px-3 py-2.5">
                  <StatusBadge status={log.status_code < 400 ? 'ok' : 'error'} label={String(log.status_code)} />
                </td>
                <td className="px-3 py-2.5 text-slate-600">{log.capture_source ?? '—'}</td>
                <td className="px-3 py-2.5 text-slate-600">{log.is_stream ? t('yes') : t('no')}</td>
                <td className="px-3 py-2.5 text-slate-600">{log.queue_wait_ms}</td>
                <td className="px-3 py-2.5 text-slate-600">{log.ttft_ms ?? '—'}</td>
                <td className="px-3 py-2.5 text-slate-600">{log.latency_ms}</td>
                <td className="px-3 py-2.5 text-slate-600">{log.prompt_chars} / {log.completion_chars}</td>
                <td className="px-3 py-2.5 text-red-700" title={log.error_message ?? ''}>{log.error_type ?? ''}</td>
              </tr>
            ))}
            {(data?.items ?? []).length === 0 ? (
              <tr>
                <td colSpan={11} className="px-4 py-6 text-center text-muted">{t('no_records')}</td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </section>

      <div className="flex items-center justify-between text-[13px] text-slate-600">
        <button className="btn-secondary" disabled={page <= 0} onClick={() => setPage((p) => Math.max(0, p - 1))}>
          {t('prev')}
        </button>
        <span>{t('page_of', { page: page + 1, pages })}</span>
        <button className="btn-secondary" disabled={page + 1 >= pages} onClick={() => setPage((p) => p + 1)}>
          {t('next')}
        </button>
      </div>
    </div>
  );
}
