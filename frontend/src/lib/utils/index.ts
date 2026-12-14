/**
 * Utility functions for the application.
 */

import { clsx, type ClassValue } from 'clsx';
import { twMerge } from 'tailwind-merge';

/**
 * Merge Tailwind CSS classes with clsx.
 */
export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}

/**
 * Format time string (HH:MM:SS) to display format (HH:MM).
 */
export function formatTime(time: string | null): string {
  if (!time) return '--:--';
  return time.slice(0, 5);
}

/**
 * Format speed to display string.
 */
export function formatSpeed(speed: number | null, locale = 'en'): string {
  const unit = locale.startsWith('th') ? 'กม./ชม.' : 'km/h';
  if (speed === null) return `-- ${unit}`;
  return `${Math.round(speed)} ${unit}`;
}

/**
 * Format delay to display string.
 */
export function formatDelay(minutes: number, locale = 'en'): string {
  const unit = locale.startsWith('th') ? 'นาที' : 'min';
  if (minutes === 0) return `0 ${unit}`;
  return `${minutes > 0 ? '+' : ''}${minutes} ${unit}`;
}

/**
 * Brand colour for a train type. Mirrors the palette in
 * ``simulation/app/services/trajectory_service.py`` so badges on the map and
 * in info panels match the colour of the vehicle marker on the map.
 */
export function getTrainTypeColor(type: string | null | undefined): string {
  switch ((type ?? '').trim().toLowerCase()) {
    case 'special_express':
      return '#E53935';
    case 'express':
      return '#EF6C00';
    case 'rapid':
      return '#1E88E5';
    case 'ordinary':
      return '#43A047';
    case 'commuter':
      return '#8E24AA';
    default:
      return '#2196F3';
  }
}

/**
 * Get train type display name.
 */
export function getTrainTypeName(type: string): string {
  switch (type) {
    case 'special_express':
      return 'Special Express';
    case 'rapid':
      return 'Rapid';
    case 'ordinary':
      return 'Ordinary';
    default:
      return type;
  }
}

/**
 * Get route color.
 */
export function getRouteColor(type: string): string {
  switch (type) {
    case 'northern':
      return '#E53935';
    case 'northeastern':
      return '#1E88E5';
    case 'southern':
      return '#FB8C00';
    case 'eastern':
      return '#8E24AA';
    default:
      return '#666666';
  }
}
