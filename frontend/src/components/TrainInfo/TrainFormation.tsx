import { useLocale, useTranslations } from 'next-intl';
import { vehicleColors } from '@/lib/consist-layout';
import type { ConsistSpec } from '@/types';

export function TrainFormation({ consist }: { consist: ConsistSpec }) {
  const locale = useLocale();
  const t = useTranslations();
  const formation = consist.formation;
  const passengers = formation?.vehicles.filter((v) =>
    ['seat', 'sleeper', 'passenger', 'mixed'].includes(v.kind)
  );
  const capacity =
    passengers?.length && passengers.every((v) => v.seats != null)
      ? passengers.reduce((sum, v) => sum + (v.seats ?? 0), 0)
      : null;
  return (
    <section className="mt-4 text-xs" style={{ color: 'var(--panel-text)' }}>
      <div className="flex items-center justify-between gap-2">
        <strong>
          {t('formation.' + (formation?.source ?? 'estimate'), {
            count: consist.car_count,
          })}
        </strong>
        {formation && (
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
          capacity !== null && t('formation.seats', { count: capacity }),
          formation?.latest_station &&
            t('formation.station', { station: formation.latest_station }),
        ]
          .filter(Boolean)
          .join(' · ')}
      </div>
      {!!formation?.vehicles.length && (
        <ol className="mt-2 flex gap-1.5 overflow-x-auto pb-2">
          {formation.vehicles.map((car, i) => {
            const label = locale === 'th' ? car.label_th : car.label_en;
            return (
              <li
                key={i}
                className="w-28 shrink-0 rounded-md border-t-4 px-2 py-1.5"
                style={{
                  borderColor: vehicleColors[car.kind],
                  background: 'var(--panel-inner-ring)',
                }}
              >
                {car.position != null && (
                  <div
                    className="mb-1 text-[10px] tracking-wide uppercase"
                    style={{ color: 'var(--panel-subtext)' }}
                  >
                    {t('formation.position', { value: car.position })}
                  </div>
                )}
                <div className="font-semibold">
                  {car.number && '#' + car.number + ' · '}
                  {t('formation.' + car.kind)}
                </div>
                <div className="mt-1">
                  {label ||
                    [
                      car.travel_class &&
                        t('formation.class', { value: car.travel_class }),
                      car.aircon === null
                        ? null
                        : t(car.aircon ? 'formation.ac' : 'formation.fan'),
                    ]
                      .filter(Boolean)
                      .join(' · ')}
                </div>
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
      )}
    </section>
  );
}
