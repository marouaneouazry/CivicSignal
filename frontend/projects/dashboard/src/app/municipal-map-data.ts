import type { Coordinates } from 'shared';
import { statusLabel } from './dashboard-api';

export interface MapBounds { west: number; south: number; east: number; north: number }

export interface ReportMapPoint {
  reportId: string;
  latitude: number;
  longitude: number;
  status: string;
  categoryCode?: string | null;
  priority?: string | null;
}

export const mapStatuses = Object.keys(statusLabel);
export const categorySymbols = [
  { code: 'POTHOLE', label: 'Voirie', icon: 'construction' },
  { code: 'WASTE', label: 'Propreté', icon: 'delete_outline' },
  { code: 'STREETLIGHT', label: 'Éclairage public', icon: 'lightbulb' },
] as const;

export function coordinate(latitude: unknown, longitude: unknown): Coordinates | null {
  return typeof latitude === 'number' && Number.isFinite(latitude) && Math.abs(latitude) <= 90
    && typeof longitude === 'number' && Number.isFinite(longitude) && Math.abs(longitude) <= 180
    ? { lat: latitude, lng: longitude } : null;
}

export function reportCoordinate(point: ReportMapPoint): Coordinates | null {
  return coordinate(point.latitude, point.longitude);
}

export function statusClass(status: string): string {
  return mapStatuses.includes(status) ? 'marker-' + status.toLowerCase() : 'marker-submitted';
}

export function clusterReports(points: readonly ReportMapPoint[], project: (point: Coordinates) => { x: number; y: number }): ReportMapPoint[][] {
  const groups = new Map<string, ReportMapPoint[]>();
  for (const report of points) {
    const point = reportCoordinate(report);
    if (!point) continue;
    const { x, y } = project(point);
    const key = `${Math.floor(x / 52)}:${Math.floor(y / 52)}`;
    const group = groups.get(key);
    if (group) group.push(report);
    else groups.set(key, [report]);
  }
  return [...groups.values()];
}

export function itinerary(point: Coordinates): string {
  const url = new URL('https://www.google.com/maps/dir/');
  url.search = new URLSearchParams({ api: '1', destination: `${point.lat},${point.lng}` }).toString();
  return url.href;
}
