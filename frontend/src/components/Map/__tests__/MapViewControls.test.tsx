import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import { useRailwayStore } from '@/lib/stores/railway-store';
import { renderWithIntl } from '@/test/render';

import { MapViewControls } from '../MapViewControls';

describe('MapViewControls', () => {
  beforeEach(() => {
    localStorage.clear();
    useRailwayStore.setState({ viewSettings: { mode: '3d', buildings: true } });
  });

  it('marks the current view mode as pressed', () => {
    renderWithIntl(<MapViewControls />);

    expect(screen.getByRole('group', { name: 'Map view' })).toBeTruthy();
    expect(
      screen.getByRole('button', { name: '3D' }).getAttribute('aria-pressed')
    ).toBe('true');
    expect(
      screen.getByRole('button', { name: '2D' }).getAttribute('aria-pressed')
    ).toBe('false');
  });

  it('switches to 2D and remembers the choice', async () => {
    renderWithIntl(<MapViewControls />);

    await userEvent.click(screen.getByRole('button', { name: '2D' }));

    expect(useRailwayStore.getState().viewSettings.mode).toBe('2d');
    expect(
      screen.getByRole('button', { name: '2D' }).getAttribute('aria-pressed')
    ).toBe('true');
    expect(localStorage.getItem('rt-map-settings')).toContain('"2d"');
  });

  it('toggles the 3D buildings', async () => {
    renderWithIntl(<MapViewControls />);
    const toggle = screen.getByRole('button', { name: '3D buildings' });

    await userEvent.click(toggle);

    expect(useRailwayStore.getState().viewSettings.buildings).toBe(false);
    expect(toggle.getAttribute('aria-pressed')).toBe('false');
  });
});
