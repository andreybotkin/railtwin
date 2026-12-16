/** The 3D / 2D switch and the 3D buildings toggle over the map. */

'use client';

import { Box, Building2, Square } from 'lucide-react';
import { useTranslations } from 'next-intl';

import { useRailwayStore } from '@/lib/stores/railway-store';

export function MapViewControls() {
  const t = useTranslations('map');
  const viewSettings = useRailwayStore((s) => s.viewSettings);
  const updateViewSettings = useRailwayStore((s) => s.updateViewSettings);

  return (
    <div
      className="rt-map-controls"
      role="group"
      aria-label={t('viewModeLabel')}
    >
      <div className="rt-segmented">
        {(['3d', '2d'] as const).map((mode) => (
          <button
            key={mode}
            type="button"
            aria-pressed={viewSettings.mode === mode}
            onClick={() => updateViewSettings({ mode })}
            title={t(mode === '3d' ? 'view3d' : 'view2d')}
          >
            {mode === '3d' ? (
              <Box className="h-3.5 w-3.5" aria-hidden="true" />
            ) : (
              <Square className="h-3.5 w-3.5" aria-hidden="true" />
            )}
            {t(mode === '3d' ? 'view3d' : 'view2d')}
          </button>
        ))}
      </div>
      <button
        type="button"
        className="rt-round"
        aria-pressed={viewSettings.buildings}
        onClick={() =>
          updateViewSettings({ buildings: !viewSettings.buildings })
        }
        title={t('buildings3d')}
        aria-label={t('buildings3d')}
      >
        <Building2 className="h-4 w-4" aria-hidden="true" />
      </button>
    </div>
  );
}
