/**
 * The shell shared by the train and station panels: a bottom sheet with a
 * drag handle on phones, a floating card on wider screens.
 *
 * It is a non-modal dialog: the map stays usable behind it, Escape closes
 * it (unless a modal dialog such as search is open above it), and the drag
 * handle can be moved with the keyboard.
 */

'use client';

import { useEffect, useRef, type CSSProperties, type ReactNode } from 'react';
import { useTranslations } from 'next-intl';

import {
  useBottomSheetDrag,
  type SheetType,
} from '@/lib/hooks/useBottomSheetDrag';
import { cn } from '@/lib/utils';

interface InfoSheetProps {
  type: SheetType;
  /** The dialog's accessible name: the train or station shown. */
  label: string;
  onClose: () => void;
  /** Desktop card width, a Tailwind class. */
  widthClass: string;
  /** Zero-height markers where the sheet's first two snaps stop. */
  snap1Ref: React.RefObject<HTMLDivElement | null>;
  snap2Ref: React.RefObject<HTMLDivElement | null>;
  style?: CSSProperties;
  children: ReactNode;
}

export function InfoSheet({
  type,
  label,
  onClose,
  widthClass,
  snap1Ref,
  snap2Ref,
  style,
  children,
}: InfoSheetProps) {
  const t = useTranslations('common');
  const innerRef = useRef<HTMLDivElement>(null);
  const { sheetStyle, handleBarProps } = useBottomSheetDrag(type, {
    innerRef,
    snap1Ref,
    snap2Ref,
  });

  const onCloseRef = useRef(onClose);
  useEffect(() => {
    onCloseRef.current = onClose;
  });
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented) return;
      if (document.querySelector('[aria-modal="true"]')) return;
      onCloseRef.current();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  return (
    <div
      role="dialog"
      aria-label={label}
      className={cn(
        'info-sheet pointer-events-auto fixed z-[1000] text-zinc-900',
        // Mobile: bottom sheet spanning the viewport.
        'inset-x-2 bottom-[max(0.5rem,env(safe-area-inset-bottom))] rounded-3xl',
        // Desktop: floating card.
        'sm:inset-x-auto sm:right-4 sm:bottom-4 sm:rounded-3xl',
        widthClass,
        'backdrop-blur-xl',
        // overflow-hidden so an explicit height clips; the inner div scrolls.
        'flex flex-col overflow-hidden',
        'sm:max-h-[80dvh]'
      )}
      style={{
        background: 'var(--panel-bg-strong)',
        border: '1px solid var(--panel-border)',
        boxShadow: 'var(--panel-shadow-up)',
        color: 'var(--panel-text)',
        ...style,
        ...sheetStyle,
      }}
    >
      {/* Drag handle — mobile only. Always visible above scrollable content. */}
      <div
        {...handleBarProps}
        aria-label={t('resizePanel')}
        className="mx-auto mt-2 h-1.5 w-10 flex-shrink-0 rounded-full focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:outline-none sm:hidden"
        style={{
          background: 'var(--panel-inner-ring)',
          ...handleBarProps.style,
        }}
      />

      <div
        ref={innerRef}
        className="relative flex-1 overflow-y-auto overscroll-contain p-3 pb-4 sm:p-5"
      >
        {children}
      </div>
    </div>
  );
}
