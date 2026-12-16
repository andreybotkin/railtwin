import { createRef } from 'react';
import { fireEvent, screen } from '@testing-library/react';

import { renderWithIntl } from '@/test/render';

import { InfoSheet } from '../InfoSheet';

function renderSheet(onClose = jest.fn()) {
  renderWithIntl(
    <InfoSheet
      type="train"
      label="Train 7"
      onClose={onClose}
      widthClass="sm:w-96"
      snap1Ref={createRef()}
      snap2Ref={createRef()}
    >
      <p>Body</p>
    </InfoSheet>
  );
  return onClose;
}

describe('InfoSheet', () => {
  afterEach(() => {
    document.body.innerHTML = '';
  });

  it('is a dialog named after what it shows, with a resize handle', () => {
    renderSheet();

    const dialog = screen.getByRole('dialog', { name: 'Train 7' });
    expect(dialog.textContent).toContain('Body');
    const handle = screen.getByRole('separator', { name: 'Resize panel' });
    expect(handle.getAttribute('tabindex')).toBe('0');
  });

  it('closes on Escape', () => {
    const onClose = renderSheet();

    fireEvent.keyDown(window, { key: 'Escape' });

    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('ignores other keys and an Escape someone already handled', () => {
    const onClose = renderSheet();

    fireEvent.keyDown(window, { key: 'Enter' });
    const handled = new KeyboardEvent('keydown', {
      key: 'Escape',
      cancelable: true,
    });
    handled.preventDefault();
    window.dispatchEvent(handled);

    expect(onClose).not.toHaveBeenCalled();
  });

  it('leaves Escape to a modal dialog open above it', () => {
    const onClose = renderSheet();
    const modal = document.createElement('div');
    modal.setAttribute('aria-modal', 'true');
    document.body.appendChild(modal);

    fireEvent.keyDown(window, { key: 'Escape' });

    expect(onClose).not.toHaveBeenCalled();
  });

  it('calls the latest onClose after a re-render', () => {
    const first = jest.fn();
    const second = jest.fn();
    const props = {
      type: 'station' as const,
      label: 'Ayutthaya',
      widthClass: 'sm:w-96',
      snap1Ref: createRef<HTMLDivElement>(),
      snap2Ref: createRef<HTMLDivElement>(),
    };
    const { rerender } = renderWithIntl(
      <InfoSheet {...props} onClose={first}>
        x
      </InfoSheet>
    );
    rerender(
      <InfoSheet {...props} onClose={second}>
        x
      </InfoSheet>
    );

    fireEvent.keyDown(window, { key: 'Escape' });

    expect(first).not.toHaveBeenCalled();
    expect(second).toHaveBeenCalledTimes(1);
  });
});
