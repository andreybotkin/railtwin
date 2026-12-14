/** The floating label over the selected train: number, delay, next stop. */

import type { Trajectory } from '@/types';
import { getTrainTypeColor } from '@/lib/utils';

import { delayColor, nextStopText, type LabelText } from './map-data';

/** The label strings of the current locale. */
export function labelText(t: (key: string) => string): LabelText {
  return { minutes: t('minutesShort'), arriving: t('arriving') };
}

export function escapeHtml(text: string): string {
  return text.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
}

/** Inner HTML of the label; every text from the feed is escaped. */
export function labelHtml(
  trajectory: Trajectory,
  nowMs: number,
  locale: string,
  text: LabelText
): string {
  const { meta } = trajectory;
  const color = getTrainTypeColor(meta.train_type);
  const delay =
    meta.delay_minutes > 0
      ? `<span class="rt-label-delay" style="background:${delayColor(meta.delay_minutes)}">+${meta.delay_minutes}</span>`
      : '';
  const next = nextStopText(trajectory, nowMs, locale, text);
  const route = next
    ? `<span class="rt-label-next">${escapeHtml(next)}</span>`
    : '';
  return `<span class="rt-label-number" style="background:${color}">${escapeHtml(meta.train_number)}</span>${delay}${route}`;
}
