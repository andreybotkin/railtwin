'use client';

import { useState } from 'react';
import { useLocale, useTranslations } from 'next-intl';
import { vehicleColors } from '@/lib/consist-layout';
import type { ConsistSpec, Vehicle } from '@/types';

function vehicleLengthM(vehicle: Vehicle, consist: ConsistSpec): number {
  return Math.round(
    vehicle.kind === 'locomotive'
      ? consist.locomotive_length_m
      : consist.car_length_m
  );
}

export function TrainFormation({ consist }: { consist: ConsistSpec }) {
  const locale = useLocale();
  const t = useTranslations();
  const formation = consist.formation;
  const snapshot = formation?.snapshot;
  const vehicles = formation?.vehicles ?? [];
  const [selectedIndex, setSelectedIndex] = useState<number | null>(null);

  const passengers = vehicles.filter((v) =>
    ['seat', 'sleeper', 'passenger', 'mixed'].includes(v.kind)
  );
  const capacity =
    passengers.length && passengers.every((v) => v.seats != null)
      ? passengers.reduce((sum, v) => sum + (v.seats ?? 0), 0)
      : null;

  const activeIndex =
    selectedIndex !== null && selectedIndex < vehicles.length
      ? selectedIndex
      : null;
  const activeVehicle = activeIndex !== null ? vehicles[activeIndex] : null;
  const notice =
    locale === 'th'
      ? formation?.notice_th || formation?.notice_en
      : formation?.notice_en || formation?.notice_th;

  const describeVehicle = (car: Vehicle): string => {
    const label = locale === 'th' ? car.label_th : car.label_en;
    return (
      label ||
      [
        car.travel_class && t('formation.class', { value: car.travel_class }),
        car.aircon === null
          ? null
          : t(car.aircon ? 'formation.ac' : 'formation.fan'),
      ]
        .filter(Boolean)
        .join(' · ')
    );
  };

  return (
    <section className="mt-4 text-xs" style={{ color: 'var(--panel-text)' }}>
      <div className="flex items-center justify-between gap-2">
        <strong>
          {t('formation.' + (formation?.source ?? 'estimate'), {
            count: consist.car_count,
          })}
        </strong>
        {formation?.runhash && (
          <a
            className="shrink-0 underline underline-offset-2"
            target="_blank"
            rel="noreferrer"
            href={
              'https://ttsview.railway.co.th/v3/search/?qType=21&qParam=' +
              encodeURIComponent(formation.runhash)
            }
          >
            TTS View ↗
          </a>
        )}
      </div>
      <div className="mt-1" style={{ color: 'var(--panel-subtext)' }}>
        {[
          t('formation.lengthMetres', {
            count: Math.round(consist.total_length_m),
          }),
          capacity !== null && t('formation.seats', { count: capacity }),
          formation?.latest_station &&
            t('formation.station', { station: formation.latest_station }),
        ]
          .filter(Boolean)
          .join(' · ')}
      </div>
      {snapshot && (
        <div
          className="mt-1 text-[11px]"
          style={{ color: 'var(--panel-subtext)' }}
        >
          {t('formation.saved', {
            date: new Intl.DateTimeFormat(locale, {
              timeZone: 'Asia/Bangkok',
              dateStyle: 'medium',
            }).format(new Date(snapshot.collected_at)),
          })}
          {snapshot.service_date &&
            ' · ' + t('formation.departure', { date: snapshot.service_date })}
        </div>
      )}
      {notice && (
        <div
          className="mt-2 rounded-lg border px-2.5 py-1.5 text-[11px]"
          style={{
            borderColor: '#f59e0b',
            background: 'rgba(245, 158, 11, 0.12)',
          }}
        >
          {notice}
        </div>
      )}
      {!!vehicles.length && (
        <>
          <div
            className="mt-2 flex items-center justify-between text-[10px] tracking-wide uppercase"
            style={{ color: 'var(--panel-subtext)' }}
          >
            <span>{t('formation.front')}</span>
            <span className="mx-2 h-px flex-1 bg-current opacity-20" />
            <span>{t('formation.rear')}</span>
          </div>
          <ol className="mt-1.5 flex gap-1.5 overflow-x-auto pb-2">
            {vehicles.map((car, i) => {
              const isSelected = i === activeIndex;
              const details = describeVehicle(car);
              return (
                <li
                  key={i}
                  onClick={() =>
                    setSelectedIndex((prev) => (prev === i ? null : i))
                  }
                  className="w-28 shrink-0 cursor-pointer rounded-md border-t-4 px-2 py-1.5 transition"
                  style={{
                    borderColor: vehicleColors[car.kind],
                    background: 'var(--panel-inner-ring)',
                    outline: isSelected
                      ? `2px solid ${vehicleColors[car.kind]}`
                      : car.changed
                        ? '2px solid #f59e0b'
                        : undefined,
                  }}
                >
                  <div className="flex items-center justify-between gap-1">
                    {car.position != null && (
                      <span
                        className="text-[10px] tracking-wide uppercase"
                        style={{ color: 'var(--panel-subtext)' }}
                      >
                        {t('formation.position', { value: car.position })}
                      </span>
                    )}
                    {car.changed && (
                      <span className="rounded bg-amber-500/20 px-1 text-[9px] font-semibold text-amber-700 dark:text-amber-300">
                        {t('formation.changed')}
                      </span>
                    )}
                  </div>
                  <div className="font-semibold">
                    {car.number && '#' + car.number + ' · '}
                    {t('formation.' + car.kind)}
                  </div>
                  {details && <div className="mt-1">{details}</div>}
                  <div className="mt-1 font-medium">
                    {[
                      car.bogey_name,
                      car.seats != null &&
                        t('formation.seats', { count: car.seats }),
                    ]
                      .filter(Boolean)
                      .join(' · ')}
                  </div>
                </li>
              );
            })}
          </ol>
          {activeVehicle && (
            <div
              className="mt-1 rounded-lg px-2.5 py-1.5 text-[11px]"
              style={{ background: 'var(--panel-inner)' }}
            >
              {[
                activeVehicle.number
                  ? `#${activeVehicle.number}`
                  : activeVehicle.position != null
                    ? t('formation.position', { value: activeVehicle.position })
                    : null,
                t('formation.' + activeVehicle.kind),
                describeVehicle(activeVehicle),
                t('formation.lengthMetres', {
                  count: vehicleLengthM(activeVehicle, consist),
                }),
              ]
                .filter(Boolean)
                .join(' · ')}
            </div>
          )}
        </>
      )}
    </section>
  );
}
