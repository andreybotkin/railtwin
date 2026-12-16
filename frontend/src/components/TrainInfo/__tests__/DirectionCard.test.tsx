import { screen } from '@testing-library/react';

import type { BoardService } from '@/lib/station-board';
import { renderWithIntl } from '@/test/render';

import { DirectionCard } from '../station/DirectionCard';
import { ServiceBadges } from '../station/parts';

const CHIANG_MAI = { id: 2, name: 'Chiang Mai', code: 'CMI' };
const LAMPHUN = { id: 3, name: 'Lamphun', code: 'LPN' };

function service(overrides: Partial<BoardService> = {}): BoardService {
  return {
    scheduleId: 1,
    trainId: 1,
    trainNumber: '7',
    trainType: 'Express',
    origin: null,
    destination: CHIANG_MAI,
    previousStop: null,
    nextStop: null,
    travelBearing: 0,
    terminates: false,
    originates: false,
    scheduledMin: 8 * 60 + 30,
    expectedMin: 8 * 60 + 30,
    minutesUntil: 12,
    arrivalMinutesUntil: 12,
    delayMinutes: 0,
    live: true,
    status: 'upcoming',
    platform: null,
    ...overrides,
  };
}

function renderCard(
  services: BoardService[],
  overrides: Partial<Parameters<typeof DirectionCard>[0]> = {}
) {
  return renderWithIntl(
    <DirectionCard
      title="To Chiang Mai"
      via="via Lamphun"
      last="Last train 22:00"
      services={services}
      manyPlaces={false}
      primary
      countdown={(s) => `${s.minutesUntil} min`}
      typeName={(type) => type ?? 'Train'}
      destinationName={(s) => s.destination?.name ?? null}
      originName={() => null}
      {...overrides}
    />
  );
}

describe('DirectionCard', () => {
  it('renders nothing without services', () => {
    const { container } = renderCard([]);

    expect(container.innerHTML).toBe('');
  });

  it('shows the next train large and the later ones in a row', () => {
    renderCard([
      service(),
      service({ scheduleId: 2, trainNumber: '9', minutesUntil: 95 }),
    ]);

    expect(screen.getByRole('heading').textContent).toBe(
      'To Chiang Mai· via Lamphun'
    );
    expect(screen.getByText('12 min')).toBeTruthy();
    expect(screen.getByText('#9')).toBeTruthy();
    expect(screen.getByText('· 95 min')).toBeTruthy();
    expect(screen.getByText('Last train 22:00')).toBeTruthy();
    expect(screen.queryByText(/→/)).toBeNull();
  });

  it('names each train’s destination when they go to different places', () => {
    renderCard(
      [
        service(),
        service({ scheduleId: 2, trainNumber: '9', destination: LAMPHUN }),
      ],
      { manyPlaces: true }
    );

    expect(screen.getByText('→ Chiang Mai')).toBeTruthy();
    expect(screen.getByText('#9 → Lamphun')).toBeTruthy();
  });

  it('strikes the timetable time through when the train runs late', () => {
    renderCard([service({ expectedMin: 8 * 60 + 41, delayMinutes: 11 })]);

    expect(screen.getByText('08:30').tagName).toBe('S');
    expect(screen.getByText('08:41')).toBeTruthy();
    expect(screen.getByText('+11 min')).toBeTruthy();
  });
});

describe('ServiceBadges', () => {
  it('says a live train is on time', () => {
    renderWithIntl(<ServiceBadges service={service()} />);

    expect(screen.getByText('Live')).toBeTruthy();
    expect(screen.getByText('on time')).toBeTruthy();
  });

  it('labels a timetable-only service, or says nothing when compact', () => {
    const estimated = service({ live: false });
    const { rerender } = renderWithIntl(<ServiceBadges service={estimated} />);
    expect(screen.getByText('Timetable')).toBeTruthy();

    rerender(<ServiceBadges service={estimated} compact />);
    expect(screen.queryByText('Timetable')).toBeNull();
  });
});
