import { useI18n, type TranslationKey } from '../i18n';

const STATUS_CLASSES: Record<string, string> = {
  ready: 'bg-emerald-50 text-emerald-800 border-emerald-200',
  busy: 'bg-sky-50 text-sky-800 border-sky-200',
  cooldown: 'bg-amber-50 text-amber-800 border-amber-200',
  needs_attention: 'bg-red-50 text-red-800 border-red-200',
  stopped: 'bg-slate-100 text-slate-600 border-slate-200',
  starting: 'bg-indigo-50 text-indigo-800 border-indigo-200',
  error: 'bg-red-50 text-red-800 border-red-200',
  ok: 'bg-emerald-50 text-emerald-800 border-emerald-200',
  info: 'bg-sky-50 text-sky-800 border-sky-200',
  warning: 'bg-amber-50 text-amber-800 border-amber-200',
};

const STATUS_KEYS: Record<string, TranslationKey> = {
  ready: 'status_ready',
  busy: 'status_busy',
  cooldown: 'status_cooldown',
  needs_attention: 'status_needs_attention',
  stopped: 'status_stopped',
  starting: 'status_starting',
  error: 'status_error',
  ok: 'status_ok',
  info: 'status_info',
  warning: 'status_warning',
};

export default function StatusBadge({ status, label }: { status: string; label?: string }) {
  const { t } = useI18n();
  const cls = STATUS_CLASSES[status] ?? 'bg-slate-100 text-slate-700 border-slate-200';
  const text = label ?? (STATUS_KEYS[status] ? t(STATUS_KEYS[status]) : status);
  return (
    <span className={`inline-flex items-center rounded-md border px-2 py-0.5 text-[12px] font-medium ${cls}`}>
      {text}
    </span>
  );
}
