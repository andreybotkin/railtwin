/** Small building blocks of the station board. */

'use client';

import type { ReactNode } from 'react';
import { useTranslations } from 'next-intl';

import type { BoardService } from '@/lib/station-board';
import { formatClock } from '@/lib/time';
import { cn, getTrainTypeColor } from '@/lib/utils';

export const panelInner = {
  background: 'var(--panel-inner)',
  boxShadow: '0 0 0 1px var(--panel-inner-ring)',
} as const;

export const serviceColor = (service: BoardService): string =>
  service.trainType ? getTrainTypeColor(service.trainType) : '#2196F3';

export function Notice({ children }: { children: ReactNode }) {
  return (
    <div
      className="mt-3 rounded-2xl p-3 text-xs"
      style={{ ...panelInner, color: 'var(--panel-subtext)' }}
    >
      {children}
    </div>
  );
}

export function TrainChip({ service }: { service: BoardService }) {
  return (
    <span
      className="inline-flex h-7 min-w-[2.75rem] shrink-0 items-center justify-center rounded-full px-2 text-[11px] font-semibold text-white tabular-nums"
      style={{ backgroundColor: serviceColor(service) }}
    >
      {service.trainNumber}
    </span>
  );
}

/** Expected time; the timetable time struck through when they differ. */
export function ClockTime({
  service,
  large = false,
}: {
  service: BoardService;
  large?: boolean;
}) {
  const expected = formatClock(service.expectedMin);
  const scheduled = formatClock(service.scheduledMin);
  return (
    <span className="inline-flex items-baseline gap-1 tabular-nums">
      {expected !== scheduled ? (
        <s className="text-[10px] font-normal" style={{ opacity: 0.55 }}>
          {scheduled}
        </s>
      ) : null}
      <span className={cn('font-semibold', large && 'text-sm')}>
        {expected}
      </span>
    </span>
  );
}

/**
 * Live or estimated, and how late. On the accent card the text keeps the
 * card's own colour (only the dot is coloured), so it stays readable on any
 * theme's accent.
 */
export function ServiceBadges({
  service,
  compact = false,
  onAccent = false,
}: {
  service: BoardService;
  /** Say nothing for estimated services. */
  compact?: boolean;
  onAccent?: boolean;
}) {
  const t = useTranslations('schedule');
  if (!service.live) {
    return compact ? null : (
      <span
        className="rounded-full px-1.5 text-[10px]"
        style={{ boxShadow: '0 0 0 1px currentColor', opacity: 0.6 }}
      >
        {t('estimated')}
      </span>
    );
  }
  const late = service.delayMinutes >= 1;
  return (
    <span className="inline-flex items-center gap-1 text-[10px] font-semibold whitespace-nowrap">
      <span
        className="inline-block h-1.5 w-1.5 animate-pulse rounded-full"
        style={{ background: late ? '#ef4444' : '#22c55e' }}
        aria-hidden="true"
      />
      <span className="sr-only">{t('live')}</span>
      <span
        style={
          onAccent
            ? undefined
            : { color: late ? 'var(--status-late)' : 'var(--status-ok)' }
        }
      >
        {late
          ? t('late', { m: Math.round(service.delayMinutes) })
          : t('onTime')}
      </span>
    </span>
  );
}
