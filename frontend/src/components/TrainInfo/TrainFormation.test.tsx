import { render, screen } from '@testing-library/react';
import { NextIntlClientProvider } from 'next-intl';
import messages from '@/messages/en.json';
import type { ConsistSpec, Vehicle } from '@/types';
import { TrainFormation } from './TrainFormation';

const coach: Vehicle = {
  kind: 'seat',
  position: 3,
  bogey_name: 'บชส.',
  seats: 76,
  number: null,
  travel_class: '3',
  aircon: false,
  label_en: null,
  label_th: null,
};
const base = {
  locomotive_length_m: 20,
  car_length_m: 20,
  total_length_m: 160,
  car_count: 7,
};
function show(consist: ConsistSpec) {
  return render(
    <NextIntlClientProvider
      locale="en"
      timeZone="Asia/Bangkok"
      messages={messages}
    >
      <TrainFormation consist={consist} />
    </NextIntlClientProvider>
  );
}
it('shows the train 201 report and distinguishes positions from car numbers', () => {
  const service = { ...coach, travel_class: null, aircon: null, seats: null };
  show({
    ...base,
    formation: {
      source: 'tts',
      latest_station: 'พิษณุโลก',
      runhash: 'yc81zdxTNhoOHUio',
      vehicles: [
        { ...service, kind: 'locomotive', bogey_name: null, position: 1 },
        { ...service, kind: 'crew', bogey_name: 'บสพ.', position: 2 },
        ...Array.from({ length: 6 }, (_, i) => ({ ...coach, position: i + 3 })),
      ],
    },
  });
  expect(screen.getByText('TTS · 7 cars')).toBeTruthy();
  expect(screen.getByText('456 seats · Reported at พิษณุโลก')).toBeTruthy();
  expect(screen.getAllByRole('listitem')).toHaveLength(8);
  expect(screen.getAllByText('Class 3 · Fan')).toHaveLength(6);
  expect(screen.getAllByText('บชส. · 76 seats')).toHaveLength(6);
  expect(screen.getByText('Position 8')).toBeTruthy();
  expect(screen.getByRole('link').getAttribute('href')).toContain(
    'qParam=yc81zdxTNhoOHUio'
  );
});
it('omits incomplete capacity totals', () => {
  show({
    ...base,
    car_count: 2,
    total_length_m: 40,
    formation: {
      source: 'plan',
      latest_station: null,
      runhash: 'test',
      vehicles: [coach, { ...coach, position: 4, seats: null }],
    },
  });
  expect(screen.queryByText('76 seats')).toBeNull();
  expect(screen.getByText('TTS plan · 2 cars')).toBeTruthy();
});
