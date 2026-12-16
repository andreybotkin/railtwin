/**
 * Component-test helper: render inside the providers the app wraps every
 * page in, with the real English messages so tests read like the UI.
 * The providers are a `wrapper`, so `rerender` keeps them.
 */

import type { ReactElement, ReactNode } from 'react';
import { render, type RenderResult } from '@testing-library/react';
import { NextIntlClientProvider } from 'next-intl';

import messages from '@/messages/en.json';

function Providers({ children }: { children: ReactNode }) {
  return (
    <NextIntlClientProvider
      locale="en"
      messages={messages}
      timeZone="Asia/Bangkok"
    >
      {children}
    </NextIntlClientProvider>
  );
}

export function renderWithIntl(ui: ReactElement): RenderResult {
  return render(ui, { wrapper: Providers });
}
