import type { ReactNode } from 'react';

interface StatCardProps {
  title: string;
  value: ReactNode;
  hint?: string;
}

export default function StatCard({ title, value, hint }: StatCardProps) {
  return (
    <div className="px-5 py-4">
      <div className="text-[12px] font-medium text-muted">{title}</div>
      <div className="mt-1.5 text-[22px] font-semibold leading-tight text-ink">{value}</div>
      {hint ? <div className="mt-1 text-[12px] text-muted">{hint}</div> : null}
    </div>
  );
}
