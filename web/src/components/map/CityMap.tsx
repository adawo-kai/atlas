'use client'
import type { FeatureCollection, Geometry } from 'geojson'
import { AttributionControl, FullscreenControl, Map as GLMap, NavigationControl, ScaleControl, setWorkerUrl, type MapMouseEvent, type StyleSpecification } from 'maplibre-gl'
import { useLocale, useTranslations } from 'next-intl'
import { useEffect, useImperativeHandle, useMemo, useRef, useState, type RefObject } from 'react'
import { areaOf, crossesItself, lengthOf } from '@/lib/geo'
import { useFormat } from '@/lib/format'
import type { BBox, Change, Geo, Layer } from '@/lib/types'
import { buildStyle, type Basemap } from './style'

setWorkerUrl(new URL('maplibre-gl/dist/maplibre-gl-worker.mjs', import.meta.url).toString())

export type DrawMode = 'point' | 'line' | 'polygon'
export interface Picked { id: string; name: string | null; category: string; layerId: string }
export interface View { center: [number, number]; zoom: number; bearing: number; pitch: number }
export interface MapHandle { fit: (box: BBox, maxZoom?: number) => void; view: () => View | null; go: (v: View) => void }

interface Props {
  workspace: string; bbox: BBox; layers: Layer[]; label: string; basemap?: Basemap; result?: Geo | null; resultOpacity?: number; changes?: Change[]; before?: FeatureCollection | null; selected?: Geometry | null; outline?: Geometry | null
  /** While a mode is set, clicks place points. `measure` shows the running length or area. */
  draw?: DrawMode | null; measure?: boolean; hint?: string; onDraw?: (g: Geometry | null) => void
  onPick?: (hits: Picked[], at: [number, number]) => void
  handle?: RefObject<MapHandle | null>; coords?: boolean
  /** What to say about a cell or an object of the result under the pointer. */
  tell?: (p: Geo['features'][number]['properties']) => string | null
}

export function CityMap(props: Props) {
  const { workspace, bbox, layers, label, basemap = 'atlas', result, resultOpacity, changes, before, selected, outline, draw = null, measure, hint, handle, coords } = props
  const t = useTranslations()
  const locale = useLocale()
  const f = useFormat()
  const box = useRef<HTMLDivElement>(null)
  const map = useRef<GLMap | null>(null)
  const [failed, setFailed] = useState<'webgl' | 'basemap' | null>(null)
  const [outside, setOutside] = useState<StyleSpecification | null>(null)
  const [points, setPoints] = useState<[number, number][]>([])
  const [tip, setTip] = useState<{ x: number; y: number; text: string } | null>(null)
  const [cursor, setCursor] = useState<[number, number] | null>(null)
  const live = useRef({ props, points })
  useEffect(() => { live.current = { props, points } })

  const finish = () => {
    const { props: p, points: pts } = live.current
    if (p.draw === 'polygon' && pts.length > 2 && !crossesItself(pts)) p.onDraw?.({ type: 'Polygon', coordinates: [[...pts, pts[0]]] })
    else if (p.draw === 'line' && pts.length > 1) p.onDraw?.({ type: 'LineString', coordinates: pts })
    else return
    if (!p.measure) setPoints([])
  }

  const ready = useRef(false)
  // A new mode starts with an empty drawing.
  const [mode, setMode] = useState(draw)
  if (mode !== draw) { setMode(draw); setPoints([]) }

  useEffect(() => {
    if (basemap !== 'positron') return
    let gone = false
    fetch('https://tiles.openfreemap.org/styles/positron').then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status))))).then((s) => { if (!gone) { setOutside(s); setFailed(null) } }).catch(() => { if (!gone) setFailed('basemap') })
    return () => { gone = true }
  }, [basemap])

  const style = useMemo(
    () => typeof window === 'undefined' ? null : buildStyle({ origin: window.location.origin, workspace, layers, basemap, outside: basemap === 'positron' ? outside : null, result, resultOpacity, changes, before, selected, outline, drawing: points.length ? { points, closed: draw === 'polygon' } : null }),
    [workspace, layers, basemap, outside, result, resultOpacity, changes, before, selected, outline, points, draw],
  )

  const wanted = useRef(style)

  useEffect(() => {
    if (!box.current) return
    let m: GLMap
    try {
      m = new GLMap({
        container: box.current, style: { version: 8, sources: {}, layers: [] }, bounds: bbox, fitBoundsOptions: { padding: 24 }, attributionControl: false, maxPitch: 70, minZoom: 2, maxZoom: 20,
        locale: { 'FullscreenControl.Enter': t('map.fullscreen'), 'FullscreenControl.Exit': t('map.fullscreenOff'), 'NavigationControl.ZoomIn': t('map.zoomIn'), 'NavigationControl.ZoomOut': t('map.zoomOut'), 'NavigationControl.ResetBearing': t('map.north'), 'Map.Title': label, ...(locale === 'ru' && { 'ScaleControl.Meters': 'м', 'ScaleControl.Kilometers': 'км', 'ScaleControl.Feet': 'фут', 'ScaleControl.Miles': 'ми' }) },
      })
    } catch {
      queueMicrotask(() => setFailed('webgl'))
      return
    }
    map.current = m
    ready.current = false
    m.once('style.load', () => { ready.current = true; if (wanted.current) m.setStyle(wanted.current, { diff: true }) })
    ;(box.current as HTMLDivElement & { atlasMap?: GLMap }).atlasMap = m
    m.addControl(new NavigationControl({ visualizePitch: true }), 'top-right')
    m.addControl(new FullscreenControl({ container: box.current!.parentElement! }), 'top-right')
    m.addControl(new ScaleControl({ maxWidth: 120, unit: f.units }), 'bottom-left')
    m.addControl(new AttributionControl({ compact: true }), 'bottom-right')
    const pick = (e: MapMouseEvent) => {
      const { props: p } = live.current
      const here: [number, number] = [Number(e.lngLat.lng.toFixed(7)), Number(e.lngLat.lat.toFixed(7))]
      if (p.draw === 'point') return p.onDraw?.({ type: 'Point', coordinates: here })
      if (p.draw) return setPoints((x) => { const last = x.at(-1); return last && last[0] === here[0] && last[1] === here[1] ? x : [...x, here] })
      if (!p.onPick) return
      const d = 5, ids = m.getStyle().layers.filter((l) => l.id.startsWith('data:') && !l.id.endsWith(':label')).map((l) => l.id)
      const seen = new Set<string>()
      const hits: Picked[] = []
      const order = (type: string) => (type === 'circle' ? 0 : type === 'line' ? 1 : 2)
      const found = m.queryRenderedFeatures([[e.point.x - d, e.point.y - d], [e.point.x + d, e.point.y + d]], { layers: ids }).sort((a, b) => order(a.layer.type) - order(b.layer.type))
      for (const x of found) {
        if (!x.properties.id) continue // from far away objects are only a picture
        const id = String(x.properties.id), layerId = x.layer.id.split(':')[1]
        if (seen.has(id)) continue
        seen.add(id)
        hits.push({ id, name: x.properties.name ?? null, category: p.layers.find((l) => l.id === layerId)?.category ?? 'custom', layerId })
      }
      // The smallest thing is meant first: a stop before the district it stands in.
      hits.sort((a, b) => Number(['boundary', 'landuse'].includes(a.category)) - Number(['boundary', 'landuse'].includes(b.category)))
      p.onPick(hits.slice(0, 12), here)
    }
    m.on('click', pick)
    m.on('dblclick', (e) => { if (live.current.props.draw && live.current.props.draw !== 'point') { e.preventDefault(); finish() } })
    // What is under the pointer: the value of the result, or else the name of an object. On a touch screen a tap does the same.
    let waiting = 0
    const look = (e: MapMouseEvent) => {
      cancelAnimationFrame(waiting)
      waiting = requestAnimationFrame(() => {
        const { props: p } = live.current
        if (!ready.current || p.draw) return setTip(null)
        const layers = m.getLayersOrder()
        const own = p.tell ? m.queryRenderedFeatures(e.point, { layers: layers.filter((l) => l === 'result-fill' || l === 'result-point' || l === 'result-line') })[0] : undefined
        const props = own && live.current.props.result?.features[Number(own.id)]?.properties
        const named = props ? undefined : m.queryRenderedFeatures(e.point, { layers: layers.filter((l) => l.startsWith('data:') && !l.endsWith(':label')) }).find((x) => x.properties.name && !['boundary', 'landuse'].includes(p.layers.find((l) => l.id === x.layer.id.split(':')[1])?.category ?? ''))
        const text = props ? p.tell!(props) : named ? String(named.properties.name) : null
        setTip(text ? { x: e.point.x, y: e.point.y, text } : null)
      })
    }
    m.on('mousemove', look)
    m.on('click', look)
    m.on('mouseout', () => { cancelAnimationFrame(waiting); setTip(null) })
    m.on('movestart', () => setTip(null))
    m.on('mousemove', (e) => live.current.props.coords && setCursor([e.lngLat.lng, e.lngLat.lat]))
    const resize = new ResizeObserver(() => m.resize())
    resize.observe(box.current)
    return () => { cancelAnimationFrame(waiting); resize.disconnect(); m.remove(); map.current = null }
    // The map is made once per workspace and language; everything else reaches it through the style.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workspace, locale, f.units])

  // A style can be changed step by step only after the first one has loaded, so earlier changes wait and only the last is used.
  useEffect(() => {
    wanted.current = style
    if (style && ready.current) map.current?.setStyle(style, { diff: true })
  }, [style, locale, f.units])
  useEffect(() => { const c = map.current?.getCanvas(); if (c) c.style.cursor = draw ? 'crosshair' : props.onPick ? 'pointer' : '' }, [draw, props.onPick])

  useImperativeHandle(handle, () => ({
    fit: (b, maxZoom = 17) => { map.current?.fitBounds(b, { padding: 48, maxZoom, duration: 600 }) },
    view: () => { const m = map.current; return m ? { center: [m.getCenter().lng, m.getCenter().lat], zoom: m.getZoom(), bearing: m.getBearing(), pitch: m.getPitch() } : null },
    go: (v) => { map.current?.flyTo({ ...v, duration: 800 }) },
  }), [])

  useEffect(() => {
    if (!draw || draw === 'point') return
    const key = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).closest('input, textarea, select, dialog')) return
      if (e.key === 'Enter') finish()
      else if (e.key === 'Backspace') setPoints((x) => x.slice(0, -1))
      else if (e.key === 'Escape') { setPoints([]); live.current.props.onDraw?.(null) } else return
      e.preventDefault()
    }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [draw])

  const crossed = draw === 'polygon' && points.length > 3 && crossesItself(points)
  const size = measure && points.length > 1 ? (draw === 'polygon' && points.length > 2 ? `${f.quantity(areaOf(points), 'm2')} · ${f.quantity(lengthOf([...points, points[0]]), 'm')}` : f.quantity(lengthOf(points), 'm')) : null
  const guide = draw === 'point' ? hint ?? t('map.drawPoint') : draw ? (crossed ? t('map.crossed') : points.length === 0 ? hint ?? t('map.drawStart') : size ?? t(draw === 'polygon' ? 'map.drawArea' : 'map.drawLine')) : null

  return (
    <div className="map" role="region" aria-label={label}>
      <div className="gl" ref={box} data-testid="map" />
      {coords && cursor && <div className="coords" aria-hidden="true">{cursor[1].toFixed(5)}, {cursor[0].toFixed(5)}</div>}
      {tip && <div className="tip" style={{ left: tip.x, top: tip.y }}><span data-testid="tip">{tip.text}</span></div>}
      {guide && (
        <div className="hint row" role="status">
          <span>{guide}</span>
          {draw !== 'point' && points.length > (draw === 'polygon' ? 2 : 1) && !crossed && !measure && <button className="link" style={{ color: '#fff', textDecoration: 'underline' }} onClick={finish}>{t('map.finish')}</button>}
          {points.length > 0 && <button className="link" style={{ color: '#fff', textDecoration: 'underline' }} onClick={() => setPoints((x) => x.slice(0, -1))}>{t('map.undo')}</button>}
        </div>
      )}
      {failed && <div className="note warning" style={{ position: 'absolute', left: 12, right: 12, bottom: 40 }} role="alert">{t(failed === 'webgl' ? 'map.noWebgl' : 'map.noBasemap')}</div>}
    </div>
  )
}
