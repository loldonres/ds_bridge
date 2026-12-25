import { useCallback, useEffect, useState } from 'react';
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { api, getErrorMessage } from '../api/client';
import StatCard from '../components/StatCard';
import StatusBadge from '../components/StatusBadge';
import { useI18n } from '../i18n';
import type { EventOut, MetricsSummary, TimeseriesResponse } from '../types';

const RANGES = ['1h', '24h', '7d', '30d'] as const;
const MODE_COLORS: Record<string, string> = {
  chat: 'bg-primary',
  reasoner: 'bg-sky-600',
  web: 'bg-amber-600',
};

function formatTs(ts: string, range: string, locale: string): string {
  const date = new Date(ts);
  if (range === '1h' || range === '24h') {
    return date.toLocaleTimeString(locale, { hour: '2-digit', minute: '2-digit' });
  }
  return date.toLocaleDateString(locale, { day: '2-digit', month: '2-digit' });
}

export default function OverviewPage() {
  const { t, locale } = useI18n();
  const [range, setRange] = useState<string>('24h');
  const [summary, setSummary] = useState<MetricsSummary | null>(null);
  const [series, setSeries] = useState<TimeseriesResponse | null>(null);
  const [events, setEvents] = useState<EventOut[]>([]);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [summaryRes, seriesRes, eventsRes] = await Promise.all([
        api.get<MetricsSummary>('/api/admin/metrics/summary', { params: { range } }),
        api.get<TimeseriesResponse>('/api/admin/metrics/timeseries', { params: { range } }),
        api.get<EventOut[]>('/api/admin/events', { params: { limit: 15 } }),
      ]);
      setSummary(summaryRes.data);
      setSeries(seriesRes.data);
      setEvents(eventsRes.data);
      setError(null);
    } catch (err) {
      setError(getErrorMessage(err));
    }
  }, [range]);

  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(), 10000);
    return () => window.clearInterval(timer);
  }, [load]);

  const chartData = (series?.points ?? []).map((point) => ({
    label: formatTs(point.ts, range, locale),
    requests: point.requests,
    errors: point.errors,
    latency: point.avg_latency_ms ?? 0,
    queue: point.avg_queue_wait_ms ?? 0,
  }));

  const modes = Object.entries(summary?.modes ?? {});
  const modesTotal = modes.reduce((sum, [, count]) => sum + count, 0) || 1;

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <h1 className="text-[22px] font-semibold tracking-tight">{t('overview_title')}</h1>
        <div className="flex gap-5 border-b border-line">
          {RANGES.map((r) => (
            <button
              key={r}
              onClick={() => setRange(r)}
              className={`-mb-px border-b-2 px-0.5 pb-2 text-[13px] font-medium transition-colors duration-150 ${
                range === r
                  ? 'border-primary text-primary'
                  : 'border-transparent text-muted hover:text-ink'
              }`}
            >
              {r}
            </button>
          ))}
        </div>
      </header>

      {error ? <div className="alert-error">{error}</div> : null}

      <section className="panel grid grid-cols-2 divide-x divide-y divide-line lg:grid-cols-4 lg:divide-y-0">
        <StatCard
          title={t('stat_requests')}
          value={summary?.total_requests ?? 0}
          hint={t('stat_errors', { count: summary?.errors ?? 0 })}
        />
        <StatCard
          title={t('stat_success')}
          value={`${summary?.success_rate ?? 0}%`}
          hint={t('stat_range', { range })}
        />
        <StatCard
          title={t('stat_ttft')}
          value={
            summary
              ? `${summary.avg_ttft_ms !== null ? Math.round(summary.avg_ttft_ms) : '—'} / ${Math.round(summary.avg_latency_ms)} ${t('ms')}`
              : '—'
          }
          hint={t('stat_ttft_hint')}
        />
        <StatCard
          title={t('stat_queue')}
          value={`${summary ? Math.round(summary.avg_queue_wait_ms) : 0} ${t('ms')}`}
          hint={t('stat_queue_hint')}
        />
      </section>

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-3">
        <section className="panel xl:col-span-2">
          <div className="panel-head">
            <h2 className="panel-title">{t('chart_requests_errors')}</h2>
          </div>
          <div className="h-72 p-4">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={chartData} margin={{ top: 5, right: 10, left: -12, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
                <XAxis dataKey="label" tick={{ fontSize: 11, fill: '#64748b' }} minTickGap={24} tickLine={false} />
                <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: '#64748b' }} tickLine={false} axisLine={false} />
                <Tooltip />
                <Legend wrapperStyle={{ fontSize: 12 }} />
                <Line type="monotone" dataKey="requests" name={t('series_requests')} stroke="#0f766e" strokeWidth={2} dot={false} />
                <Line type="monotone" dataKey="errors" name={t('series_errors')} stroke="#e11d48" strokeWidth={2} dot={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </section>

        <section className="panel">
          <div className="panel-head">
            <h2 className="panel-title">{t('modes_title')}</h2>
          </div>
          <div className="space-y-4 p-5">
            {modes.length === 0 ? (
              <div className="text-[13px] text-muted">{t('no_requests')}</div>
            ) : (
              modes.map(([name, count]) => (
                <div key={name}>
                  <div className="mb-1.5 flex items-center justify-between text-[13px]">
                    <span className="font-medium text-ink">{name}</span>
                    <span className="text-muted">{count}</span>
                  </div>
                  <div className="h-1.5 w-full overflow-hidden rounded-sm bg-slate-100">
                    <div
                      className={`h-full rounded-sm ${MODE_COLORS[name] ?? 'bg-slate-500'}`}
                      style={{ width: `${Math.round((count / modesTotal) * 100)}%` }}
                    />
                  </div>
                </div>
              ))
            )}
          </div>
        </section>
      </div>

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-2">
        <section className="panel">
          <div className="panel-head">
            <h2 className="panel-title">{t('latencies_title')}</h2>
            <span className="text-[12px] text-muted">{t('milliseconds')}</span>
          </div>
          <div className="h-64 p-4">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={chartData} margin={{ top: 5, right: 10, left: -12, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
                <XAxis dataKey="label" tick={{ fontSize: 11, fill: '#64748b' }} minTickGap={24} tickLine={false} />
                <YAxis tick={{ fontSize: 11, fill: '#64748b' }} tickLine={false} axisLine={false} />
                <Tooltip />
                <Legend wrapperStyle={{ fontSize: 12 }} />
                <Line type="monotone" dataKey="latency" name={t('series_full')} stroke="#0f766e" strokeWidth={2} dot={false} />
                <Line type="monotone" dataKey="queue" name={t('series_queue')} stroke="#64748b" strokeWidth={2} dot={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </section>

        <section className="panel">
          <div className="panel-head">
            <h2 className="panel-title">{t('events_title')}</h2>
            <span className="text-[12px] text-muted">{t('latest_15')}</span>
          </div>
          <div className="max-h-64 divide-y divide-line overflow-auto">
            {events.length === 0 ? (
              <div className="p-5 text-[13px] text-muted">{t('no_events')}</div>
            ) : (
              events.map((event) => (
                <div
                  key={event.id}
                  className={`px-5 py-3 text-[13px] ${['warning', 'error'].includes(event.level) ? 'bg-amber-50/60' : ''}`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <StatusBadge status={event.level} label={event.event_type} />
                    <span className="text-[12px] text-muted">
                      {new Date(event.created_at).toLocaleString(locale)}
                    </span>
                  </div>
                  <div className="mt-1 text-slate-700">{event.message}</div>
                </div>
              ))
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
