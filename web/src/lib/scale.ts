import type { Geo } from './types'

/** Colours of results. The same values are used by the server for the maps in reports (backend/atlas/reports/svgmap.py). */
export const SEQUENCE = ['#e4eef0', '#b9d4d9', '#84b3bc', '#4c8e9c', '#1b6c80', '#0c4453']
export const DIVERGING = ['#a4501a', '#d99a5b', '#f3f1ea', '#7fb8a4', '#1e7b4f']
export const AREAS = ['#1b6c80', '#a86f0c', '#2f70bb', '#1e7b4f', '#b0485e', '#5d5f60', '#7a8f1f', '#8a5a34']
export const KINDS: Record<string, string> = {
  residential: '#d9cfc0', industrial: '#b7a9bd', commercial: '#d8b0a4', retail: '#e0b9ad', construction: '#cfc9a8', cemetery: '#a9bda5', military: '#c6b3a5', garages: '#bfc3c8', religious: '#c9b8d6',
  park: '#7fb58a', green: '#b3d3a8', water: '#8fbfdc', added: '#1e7b4f', removed: '#c4242a', reshaped: '#a86f0c', on_foot: '#1b6c80', by_transit: '#b9d4d9', enough: '#7fb8a4', full: '#e6bd6d', crowded: '#cf7430', overcrowded: '#8f1f22',
}
export interface LegendEntry { color: string; label: string; key?: boolean }

const ramp = (t: number) => SEQUENCE[Math.min(5, Math.max(0, Math.floor(t * 6)))]

export function scaleOf(geo: Geo): { legend: LegendEntry[]; color: (v: number | string) => string } {
  const numbers = geo.features.map((f) => f.properties.value).filter((v): v is number => typeof v === 'number')
  const max = numbers.reduce((a, b) => Math.max(a, Math.abs(b)), 0)
  if (geo.scale === 'share' || geo.scale === 'count') {
    const share = geo.scale === 'share'
    const top = share ? (['coverage_share', 'far_share'].includes(geo.title) ? 100 : Math.max(10, Math.min(100, Math.ceil(max / 10) * 10))) : geo.max || max || 1
    const digits = share || top >= 12 ? 0 : 1
    return { legend: SEQUENCE.map((color, i) => ({ color, label: `${((top * i) / 6).toFixed(digits)}–${((top * (i + 1)) / 6).toFixed(digits)}${share ? '%' : ''}` })), color: (v) => ramp(Number(v) / top) }
  }
  if (geo.scale === 'diverging') {
    const top = max || 1, shown = Number(top.toFixed(2))
    return {
      legend: [{ color: DIVERGING[0], label: `−${shown}` }, { color: DIVERGING[2], label: '0' }, { color: DIVERGING[4], label: `+${shown}` }],
      color: (v) => { const n = Number(v); return n < -top / 3 ? DIVERGING[0] : n < 0 ? DIVERGING[1] : n > top / 3 ? DIVERGING[4] : DIVERGING[3] },
    }
  }
  if (geo.scale === 'steps') {
    const steps = geo.steps ?? []
    const at = (s: number) => SEQUENCE[steps.indexOf(s) < 3 ? 4 - 2 * steps.indexOf(s) : 0] ?? SEQUENCE[0]
    return { legend: steps.map((s) => ({ color: at(s), label: String(s) })), color: (v) => at(Number(v)) }
  }
  if (geo.scale === 'areas') return { legend: geo.features.map((f, i) => ({ color: AREAS[i % 8], label: f.properties.name ?? String(i + 1) })), color: (v) => AREAS[Number(v) % 8] }
  if (geo.scale === 'category' || geo.scale === 'change') {
    const seen = [...new Set(geo.features.map((f) => String(f.properties.value)))].slice(0, 12)
    return { legend: seen.map((k) => ({ color: KINDS[k] ?? '#c9ccd1', label: k, key: true })), color: (v) => KINDS[String(v)] ?? '#c9ccd1' }
  }
  return { legend: [], color: () => '#1b6c80' }
}

export const CATEGORY: Record<string, string> = {
  building: '#cdbfae', road: '#a7acb1', path: '#c3b48f', park: '#7fb58a', green: '#b3d3a8', water: '#8fbfdc', landuse: '#e3dccf', transit_stop: '#2f70bb', school: '#a86f0c', healthcare: '#c4242a', public_facility: '#5d5f60',
  public_space: '#a9cdb9', boundary: '#1b6c80', tree: '#5f9a62', custom: '#b0485e', population: '#8a5a34', transit_route: '#2f70bb',
}
