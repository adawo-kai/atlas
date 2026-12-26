import type { FeatureCollection, Geometry } from 'geojson'
import type { ExpressionSpecification, FilterSpecification, LayerSpecification, StyleSpecification } from 'maplibre-gl'
import { CATEGORY, scaleOf } from '@/lib/scale'
import type { Change, Geo, Layer } from '@/lib/types'

export type Basemap = 'atlas' | 'none' | 'positron' | 'osm'
export const BASEMAPS: Basemap[] = ['atlas', 'positron', 'osm', 'none']

const SHAPES: Record<string, 'fill' | 'line' | 'point'> = { building: 'fill', park: 'fill', green: 'fill', water: 'fill', landuse: 'fill', public_space: 'fill', road: 'line', transit_route: 'line', population: 'fill', path: 'line', boundary: 'line' }
const FONT = ['IBM Plex Sans']
export const EMPTY: FeatureCollection = { type: 'FeatureCollection', features: [] }
const at = (z1: number, v1: number, z2: number, v2: number): ExpressionSpecification => ['interpolate', ['exponential', 1.6], ['zoom'], z1, v1, z2, v2]

/** Map layers of one data layer: areas, lines and points of the category, whichever it holds. */
function dataLayers(l: Layer): LayerSpecification[] {
  const source = `d-${l.id}`, cat = l.category ?? 'custom'
  const color = l.style.color ?? CATEGORY[cat] ?? CATEGORY.custom
  const base = { source, 'source-layer': 'data' }
  const kinds: FilterSpecification[] = []
  if (l.filter?.kinds?.length) kinds.push(['in', ['coalesce', ['get', 'kind'], ''], ['literal', l.filter.kinds]] as FilterSpecification)
  if (l.filter?.name) kinds.push(['in', l.filter.name.toLowerCase(), ['downcase', ['coalesce', ['get', 'name'], '']]] as FilterSpecification)
  const when = (type: string): FilterSpecification => ['all', ['==', ['geometry-type'], type], ...kinds] as FilterSpecification
  const main = SHAPES[cat] ?? 'point'
  const out: LayerSpecification[] = []
  const id = (part: string) => `data:${l.id}:${part}`
  if (main !== 'line') {
    out.push({ ...base, id: id('fill'), type: 'fill', filter: when('Polygon'), paint: { 'fill-color': color, 'fill-opacity': l.opacity * (main === 'fill' ? 1 : 0.35), 'fill-outline-color': l.style.outline ?? (cat === 'building' ? '#b3a48f' : color) } })
    if (l.style.outline) out.push({ ...base, id: id('edge'), type: 'line', filter: when('Polygon'), paint: { 'line-color': l.style.outline, 'line-width': l.style.width ?? 1, 'line-opacity': l.opacity } })
  }
  if (cat === 'boundary') out.push({ ...base, id: id('line'), type: 'line', filter: ['any', ['==', ['geometry-type'], 'Polygon'], ['==', ['geometry-type'], 'LineString']], paint: { 'line-color': color, 'line-width': l.style.width ?? 1.6, 'line-dasharray': [4, 2], 'line-opacity': l.opacity } })
  else out.push({ ...base, id: id('line'), type: 'line', filter: when('LineString'), layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': color, 'line-opacity': l.opacity, 'line-width': l.style.width ? l.style.width : cat === 'road' ? ['interpolate', ['exponential', 1.6], ['zoom'], 11, ['match', ['get', 'kind'], ['trunk', 'primary', 'secondary'], 1.2, 0.4], 18, ['match', ['get', 'kind'], ['trunk', 'primary'], 18, ['secondary', 'tertiary'], 13, 7]] : at(12, 0.4, 18, 2.5) } })
  out.push({ ...base, id: id('point'), type: 'circle', filter: when('Point'), paint: { 'circle-color': color, 'circle-opacity': l.opacity, 'circle-stroke-color': '#ffffff', 'circle-stroke-width': at(12, 0.5, 17, 1.5), 'circle-stroke-opacity': l.opacity, 'circle-radius': l.style.radius ? l.style.radius : at(11, 1.6, 17, 6) } })
  if (l.style.extrude && cat === 'building') out.push({ ...base, id: id('3d'), type: 'fill-extrusion', minzoom: 13, filter: ['all', ['has', 'levels'], ...kinds] as FilterSpecification, paint: { 'fill-extrusion-color': color, 'fill-extrusion-height': ['*', ['get', 'levels'], 3.2], 'fill-extrusion-opacity': 0.9 } })
  if (l.style.label ?? ['park', 'boundary', 'road'].includes(cat)) out.push({ ...base, id: id('label'), type: 'symbol', minzoom: cat === 'boundary' ? 9 : cat === 'park' ? 13 : 15, filter: ['all', ['has', cat === 'park' || cat === 'boundary' ? 'label' : 'name'], ...kinds] as FilterSpecification, layout: { 'text-field': ['get', 'name'], 'text-font': FONT, 'text-size': cat === 'boundary' ? 13 : 11, 'symbol-placement': cat === 'road' ? 'line' : 'point', 'text-max-width': 8, 'text-padding': 6, ...(main === 'point' ? { 'text-offset': [0, 1], 'text-anchor': 'top' } : {}) }, paint: { 'text-color': cat === 'park' ? '#2c5a38' : '#3d4043', 'text-halo-color': '#ffffff', 'text-halo-width': 1.4 } })
  if (l.style.dash) for (const x of out) if (x.type === 'line') x.paint = { ...x.paint, 'line-dasharray': [3, 2] }
  // The range of zoom levels of the layer narrows what each part already has.
  return out.map((x) => ({ ...x, ...(l.min_zoom > 0 ? { minzoom: Math.max(l.min_zoom, x.minzoom ?? 0) } : {}), ...(l.max_zoom < 24 ? { maxzoom: l.max_zoom } : {}) }) as LayerSpecification)
}

const CHANGE = { add: '#1e7b4f', modify: '#a86f0c', remove: '#c4242a' }
const polygonOrLine = (type: string): FilterSpecification => ['==', ['geometry-type'], type]

export interface Drawing { points: [number, number][]; closed: boolean }
export interface Scene { origin: string; workspace: string; layers: Layer[]; basemap: Basemap; outside?: StyleSpecification | null; result?: Geo | null; resultOpacity?: number; changes?: Change[]; before?: FeatureCollection | null; selected?: Geometry | null; outline?: Geometry | null; drawing?: Drawing | null }

const middle = (g: Geometry) => { const ring = g.type === 'Polygon' ? g.coordinates[0].slice(1) : []; return [0, 1].map((k) => ring.reduce((sum, p) => sum + p[k], 0) / ring.length) }

/** The whole map as one description. MapLibre compares it with the previous one and changes only the difference. */
export function buildStyle(s: Scene): StyleSpecification {
  const outside = s.outside ?? null
  const style: StyleSpecification = {
    version: 8, ...(outside?.glyphs ? { glyphs: outside.glyphs } : {}), ...(outside?.sprite ? { sprite: outside.sprite } : {}),
    sources: { ...(outside?.sources ?? {}) },
    layers: outside ? [...outside.layers] : [{ id: 'ground', type: 'background', paint: { 'background-color': s.basemap === 'none' ? '#ffffff' : '#f3f4f2' } }],
  }
  if (s.basemap === 'osm') {
    style.sources.osm = { type: 'raster', tiles: ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'], tileSize: 256, maxzoom: 19, attribution: '© OpenStreetMap contributors' }
    style.layers.push({ id: 'osm', type: 'raster', source: 'osm', paint: { 'raster-saturation': -0.6, 'raster-opacity': 0.8 } })
  }
  const data = s.layers.filter((l) => l.visible && l.version_id && l.category)
  for (const l of data) style.sources[`d-${l.id}`] = { type: 'vector', tiles: [`${s.origin}/api/v1/workspaces/${s.workspace}/tiles/${l.version_id}/${l.category}/{z}/{x}/{y}`], minzoom: 9, maxzoom: 16, ...(l.source?.attribution ? { attribution: l.source.attribution.replace(/[<>&"]/g, '') } : {}) }
  const drawn = data.flatMap(dataLayers)
  const label = (x: LayerSpecification) => x.type === 'symbol'
  const geojson = (id: string, value: FeatureCollection) => { style.sources[id] = { type: 'geojson', data: value } }
  style.layers.push(...drawn.filter((x) => !label(x)))
  if (s.result) {
    const { color } = scaleOf(s.result)
    const o = s.resultOpacity ?? 0.75
    geojson('result', { type: 'FeatureCollection', features: s.result.features.map((f, i) => ({ ...f, id: i, properties: { ...f.properties, _c: color(f.properties.value) } })) })
    style.layers.push(
      { id: 'result-fill', type: 'fill', source: 'result', filter: polygonOrLine('Polygon'), paint: { 'fill-color': ['get', '_c'], 'fill-opacity': s.result.scale === 'areas' ? o * 0.5 : o } },
      { id: 'result-line', type: 'line', source: 'result', filter: ['!=', ['geometry-type'], 'Point'], paint: { 'line-color': ['get', '_c'], 'line-width': ['match', ['geometry-type'], ['LineString', 'MultiLineString'], 3.5, s.result.scale === 'change' ? 1.4 : 0.3] } },
      { id: 'result-point', type: 'circle', source: 'result', filter: polygonOrLine('Point'), paint: { 'circle-color': ['get', '_c'], 'circle-radius': 5, 'circle-stroke-color': '#fff', 'circle-stroke-width': 1 } },
    )
  }
  if (s.before?.features.length) {
    geojson('before', s.before)
    style.layers.push({ id: 'before-fill', type: 'fill', source: 'before', paint: { 'fill-color': CHANGE.remove, 'fill-opacity': 0.25 } }, { id: 'before-line', type: 'line', source: 'before', paint: { 'line-color': CHANGE.remove, 'line-width': 1.6, 'line-dasharray': [2, 1.5] } })
  }
  const proposed = (s.changes ?? []).filter((c) => c.geometry)
  if (proposed.length) {
    geojson('changes-far', { type: 'FeatureCollection', features: proposed.filter((c) => c.geometry!.type === 'Polygon').map((c) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: middle(c.geometry!) }, properties: { _c: CHANGE[c.op] } })) })
    geojson('changes', { type: 'FeatureCollection', features: proposed.map((c) => ({ type: 'Feature', geometry: c.geometry!, properties: { id: c.id, name: c.name, _c: CHANGE[c.op] } })) })
    style.layers.push(
      { id: 'change-fill', type: 'fill', source: 'changes', filter: polygonOrLine('Polygon'), paint: { 'fill-color': ['get', '_c'], 'fill-opacity': 0.4 } },
      { id: 'change-line', type: 'line', source: 'changes', paint: { 'line-color': ['get', '_c'], 'line-width': 2.4 } },
      { id: 'change-point', type: 'circle', source: 'changes', filter: polygonOrLine('Point'), paint: { 'circle-color': ['get', '_c'], 'circle-radius': 7, 'circle-stroke-color': '#fff', 'circle-stroke-width': 2 } },
      // A plot of a hundred metres cannot be seen on a map of a whole city, so from afar it is a dot.
      { id: 'change-far', type: 'circle', source: 'changes-far', maxzoom: 14, paint: { 'circle-color': ['get', '_c'], 'circle-radius': 7, 'circle-stroke-color': '#fff', 'circle-stroke-width': 2 } },
    )
  }
  if (s.outline) {
    geojson('outline', { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: s.outline, properties: {} }] })
    style.layers.push({ id: 'outline', type: 'line', source: 'outline', paint: { 'line-color': '#131416', 'line-width': 1.6, 'line-dasharray': [3, 2] } })
  }
  style.layers.push(...drawn.filter(label))
  if (s.selected) {
    geojson('selected', { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: s.selected, properties: {} }] })
    style.layers.push(
      { id: 'selected-fill', type: 'fill', source: 'selected', filter: polygonOrLine('Polygon'), paint: { 'fill-color': '#1b6c80', 'fill-opacity': 0.25 } },
      { id: 'selected-line', type: 'line', source: 'selected', paint: { 'line-color': '#1b6c80', 'line-width': 3 } },
      { id: 'selected-point', type: 'circle', source: 'selected', filter: polygonOrLine('Point'), paint: { 'circle-color': '#1b6c80', 'circle-radius': 8, 'circle-stroke-color': '#fff', 'circle-stroke-width': 2 } },
    )
  }
  if (s.result?.sites?.length) {
    // On a map of a whole city a found place is a few pixels wide, so its number from the table marks it.
    geojson('sites', { type: 'FeatureCollection', features: s.result.sites.filter((g) => g.type === 'Polygon').map((g, i) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: middle(g) }, properties: { n: String(i + 1) } })) })
    style.layers.push(
      { id: 'site-point', type: 'circle', source: 'sites', maxzoom: 16, paint: { 'circle-color': '#131416', 'circle-radius': 11, 'circle-stroke-color': '#fff', 'circle-stroke-width': 2 } },
      { id: 'site-number', type: 'symbol', source: 'sites', maxzoom: 16, layout: { 'text-field': ['get', 'n'], 'text-font': FONT, 'text-size': 13, 'text-allow-overlap': true, 'text-ignore-placement': true }, paint: { 'text-color': '#ffffff' } },
    )
  }
  if (s.drawing) {
    const p = s.drawing.points
    const shape: Geometry | null = p.length > 2 && s.drawing.closed ? { type: 'Polygon', coordinates: [[...p, p[0]]] } : p.length > 1 ? { type: 'LineString', coordinates: p } : null
    geojson('drawing', { type: 'FeatureCollection', features: [...(shape ? [{ type: 'Feature' as const, geometry: shape, properties: {} }] : []), ...p.map((c) => ({ type: 'Feature' as const, geometry: { type: 'Point' as const, coordinates: c }, properties: {} }))] })
    style.layers.push(
      { id: 'drawing-fill', type: 'fill', source: 'drawing', filter: polygonOrLine('Polygon'), paint: { 'fill-color': '#131416', 'fill-opacity': 0.12 } },
      { id: 'drawing-line', type: 'line', source: 'drawing', paint: { 'line-color': '#131416', 'line-width': 2 } },
      { id: 'drawing-point', type: 'circle', source: 'drawing', filter: polygonOrLine('Point'), paint: { 'circle-color': '#ffffff', 'circle-radius': 4.5, 'circle-stroke-color': '#131416', 'circle-stroke-width': 2 } },
    )
  }
  return style
}
