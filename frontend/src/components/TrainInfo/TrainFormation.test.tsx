import { fireEvent, render, screen } from '@testing-library/react';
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
  changed: false,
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
      notice_en: null,
      snapshot: null,
      notice_th: null,
      runhash: 'yc81zdxTNhoOHUio',
      vehicles: [
        { ...service, kind: 'locomotive', bogey_name: null, position: 1 },
        { ...service, kind: 'crew', bogey_name: 'บสพ.', position: 2 },
        ...Array.from({ length: 6 }, (_, i) => ({ ...coach, position: i + 3 })),
      ],
    },
  });
  expect(screen.getByText('TTS · 7 cars')).toBeTruthy();
  expect(
    screen.getByText('≈ 160 m · 456 seats · Reported at พิษณุโลก')
  ).toBeTruthy();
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
      notice_en: null,
      snapshot: null,
      notice_th: null,
      runhash: 'test',
      vehicles: [coach, { ...coach, position: 4, seats: null }],
    },
  });
  expect(screen.queryByText('76 seats')).toBeNull();
  expect(screen.getByText('TTS plan · 2 cars')).toBeTruthy();
});

it('renders curated formations without runhash link, shows change notices, and inspects clicked cars', () => {
  show({
    locomotive_length_m: 20,
    car_length_m: 24,
    total_length_m: 68,
    car_count: 2,
    formation: {
      source: 'curated',
      latest_station: null,
      notice_en: 'Car 2: 2nd Class A/C Sleeper → 2nd Class Fan Seat',
      snapshot: null,
      notice_th: null,
      runhash: null,
      vehicles: [
        {
          kind: 'locomotive',
          position: 1,
          bogey_name: null,
          seats: null,
          number: null,
          travel_class: null,
          aircon: null,
          label_en: null,
          label_th: null,
          changed: false,
        },
        {
          kind: 'sleeper',
          position: 2,
          bogey_name: null,
          seats: null,
          number: '1',
          travel_class: '1',
          aircon: true,
          label_en: null,
          label_th: null,
          changed: false,
        },
        {
          kind: 'seat',
          position: 3,
          bogey_name: null,
          seats: null,
          number: '2',
          travel_class: '2',
          aircon: false,
          label_en: null,
          label_th: null,
          changed: true,
        },
      ],
    },
  });
  expect(screen.getByText('SRT formation · 2 cars')).toBeTruthy();
  expect(screen.queryByRole('link')).toBeNull();
  expect(
    screen.getByText('Car 2: 2nd Class A/C Sleeper → 2nd Class Fan Seat')
  ).toBeTruthy();
  expect(screen.getByText('Changed')).toBeTruthy();

  const items = screen.getAllByRole('listitem');
  fireEvent.click(items[1]);
  expect(
    screen.getByText('#1 · Sleeper · Class 1 · A/C · ≈ 24 m')
  ).toBeTruthy();
});
