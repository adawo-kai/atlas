'use client'
import type { Geometry } from 'geojson'
import { useTranslations } from 'next-intl'
import Link from 'next/link'
import { useDeferredValue, useEffect, useMemo, useRef, useState } from 'react'
import { api, query } from '@/lib/api'
import { useFormat } from '@/lib/format'
import { useCan, useErrorText, useLayers, useRun, useWorkspace, useWrite, useWs } from '@/lib/hooks'
import { CATEGORY } from '@/lib/scale'
import type { Hit, Layer, LayerStyle, List, MapObject } from '@/lib/types'
import { BASEMAPS, CityMap, type Basemap, type DrawMode, type MapHandle, type Picked, type View } from '../map'
import { Legend } from '../result'
import { Button, Confirm, Dialog, ErrorNote, Input, Load, Loading, Menu, Pill, Select, useToast } from '../ui'

export function Search({ onChoose }: { onChoose: (h: Hit) => void }) {
  const t = useTranslations()
  const [text, setText] = useState('')
  const [open, setOpen] = useState(false)
  const q = useDeferredValue(text.trim())
  const found = useWs<{ items: Hit[] }>(q.length > 1 ? `/features/search${query({ q, limit: 12 })}` : null)
  return (
    <div className="search" onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false) }} onKeyDown={(e) => e.key === 'Escape' && setOpen(false)}>
      <input className="input" type="search" placeholder={t('map.search')} aria-label={t('map.search')} value={text} onFocus={() => setOpen(true)} onChange={(e) => { setText(e.target.value); setOpen(true) }} />
      {open && q.length > 1 && (
        <ul>
          {found.data?.items.map((h) => <li key={h.id}><button type="button" onClick={() => { onChoose(h); setOpen(false) }}>{h.name ?? h.kind}<br /><span className="small muted">{t(`category.${h.category}`)} · {h.dataset}</span></button></li>)}
          {found.data && !found.data.items.length && <li className="muted" style={{ padding: 10 }}>{t('map.nothingFound')}</li>}
          {!found.data && <li style={{ padding: 10 }}><Loading height={40} /></li>}
        </ul>
      )}
    </div>
  )
}

export function MeasureList({ m }: { m: MapObject['measures'] }) {
  const t = useTranslations()
  const f = useFormat()
  return (
    <>
      {m.area_m2 !== undefined && <><dt>{t('object.area')}</dt><dd className="num">{f.quantity(m.area_m2, 'm2')}</dd></>}
      {m.perimeter_m !== undefined && <><dt>{t('object.perimeter')}</dt><dd className="num">{f.quantity(m.perimeter_m, 'm')}</dd></>}
      {m.length_m !== undefined && <><dt>{t('object.length')}</dt><dd className="num">{f.quantity(m.length_m, 'm')}</dd></>}
      <dt>{t('object.position')}</dt><dd className="num">{m.lat.toFixed(5)}, {m.lon.toFixed(5)}</dd>
    </>
  )
}

function ObjectPanel({ id, others, onPick, onClose, onGeometry }: { id: string; others: Picked[]; onPick: (id: string) => void; onClose: () => void; onGeometry: (g: Geometry | null) => void }) {
  const t = useTranslations()
  const f = useFormat()
  const can = useCan()
  const ws = useWorkspace().data!
  const object = useWs<MapObject>(`/features/${id}`)
  const [deleting, setDeleting] = useState(false)
  const remove = useWrite<void>((_, b) => api(`${b}/features/${id}`, { method: 'DELETE' }), ['layers', 'datasets', 'features'], onClose)
  const o = object.data
  useEffect(() => { onGeometry(o?.geometry ?? null) }, [o, onGeometry])
  const hidden = new Set(['name', 'building', 'highway', 'landuse', 'leisure'])
  const props = Object.entries(o?.props ?? {}).filter(([k, v]) => (!hidden.has(k) || (k === 'name' && v !== o?.name)) && v !== null && v !== '')
  return (
    <aside aria-label={t('object.title')}>
      <div className="stack">
        <div className="row between top"><h2 style={{ overflowWrap: 'anywhere' }}>{o ? o.name ?? t(`category.${o.category}`) : t('object.title')}</h2><Button icon="close" tone="quiet" aria-label={t('common.close')} onClick={onClose} /></div>
        <Load of={object} height={220}>
          {(x) => (
            <>
              <dl className="facts">
                <dt>{t('object.category')}</dt><dd>{t(`category.${x.category}`)}{x.kind && x.kind !== 'yes' && <span className="muted"> · {t.has(`kinds.${x.kind}`) ? t(`kinds.${x.kind}`) : x.kind.replaceAll('_', ' ')}</span>}</dd>
                <MeasureList m={x.measures} />
              </dl>
              {props.length > 0 && <details open={props.length < 7}><summary>{t('object.attributes')}</summary><dl className="facts">{props.map(([k, v]) => <div key={k} style={{ display: 'contents' }}><dt className="mono" style={{ overflowWrap: 'anywhere' }}>{k}</dt><dd>{String(v)}</dd></div>)}</dl></details>}
              <section className="well stack tight">
                <h3>{t('object.source')}</h3>
                <p><Link className="link" href={`/w/${ws.id}/data/${x.dataset.id}`}>{x.dataset.name}</Link>{x.dataset.synthetic && <> <Pill tone="warning">{t('data.synthetic')}</Pill></>}</p>
                <p className="small muted">{[x.dataset.provider, x.version.observed_on ? t('data.asOf', { date: f.day(x.version.observed_on) }) : t('data.noDate'), x.dataset.license, x.source_ref && t('object.sourceId', { id: x.source_ref })].filter(Boolean).join(' · ')}</p>
                {x.created_by && <p className="small muted">{t('object.drawnBy', { name: x.created_by, date: f.time(x.created_at) })}</p>}
                {x.dataset.scale_note && <p className="small muted">{x.dataset.scale_note}</p>}
              </section>
              {can('data.edit') && x.origin === 'manual' && <Button icon="trash" tone="danger" onClick={() => setDeleting(true)}>{t('object.delete')}</Button>}
              {deleting && <Confirm title={t('object.delete')} text={t('object.deleteText')} action={t('common.delete')} pending={remove.isPending} error={remove.error} onConfirm={() => remove.mutate()} onClose={() => setDeleting(false)} />}
            </>
          )}
        </Load>
        {others.length > 1 && <section className="stack tight"><h3>{t('object.alsoHere')}</h3><ul className="stack tight">{others.filter((x) => x.id !== id).map((x) => <li key={x.id}><button className="link" onClick={() => onPick(x.id)}>{x.name ?? t(`category.${x.category}`)}</button> <span className="muted small">{x.name && t(`category.${x.category}`)}</span></li>)}</ul></section>}
      </div>
    </aside>
  )
}

function LayerSettings({ layer, onChange, onClose }: { layer: Layer; onChange: (p: Partial<Layer>, save?: boolean) => void; onClose: () => void }) {
  const t = useTranslations()
  const can = useCan()
  const [name, setName] = useState(layer.name)
  const color = layer.style.color ?? CATEGORY[layer.category ?? 'custom'] ?? CATEGORY.custom
  const style = (p: LayerStyle) => onChange({ style: { ...layer.style, ...p } }, true)
  const kinds = layer.filter?.kinds ?? []
  const filter = (p: { kinds?: string[]; name?: string }) => onChange({ filter: { kinds, name: layer.filter?.name ?? '', ...p } }, true)
  const remove = useWrite<void>((_, b) => api(`${b}/layers/${layer.id}`, { method: 'DELETE' }), ['layers'], onClose)
  const named = layer.kinds.filter((k) => k.kind)
  return (
    <Dialog title={layer.name} onClose={onClose}>
      <div className="stack">
        {can('map.edit') && <Input label={t('layers.name')} value={name} maxLength={160} onChange={(e) => setName(e.target.value)} onBlur={() => name.trim() && name !== layer.name && onChange({ name: name.trim() }, true)} />}
        <label className="field"><span className="label">{t('layers.opacity', { n: Math.round(layer.opacity * 100) })}</span><input type="range" min={0.1} max={1} step={0.05} value={layer.opacity} onChange={(e) => onChange({ opacity: Number(e.target.value) })} onPointerUp={(e) => onChange({ opacity: Number(e.currentTarget.value) }, true)} onKeyUp={(e) => onChange({ opacity: Number(e.currentTarget.value) }, true)} /></label>
        {!layer.run_id && <label className="check"><input type="color" value={color} onChange={(e) => onChange({ style: { ...layer.style, color: e.target.value } })} onBlur={() => style({})} />{t('layers.color')}</label>}
        {!layer.run_id && <label className="check"><input type="checkbox" checked={layer.style.label ?? ['park', 'boundary', 'road'].includes(layer.category ?? '')} onChange={(e) => style({ label: e.target.checked })} />{t('layers.labels')}</label>}
        {named.length > 1 && (
          <fieldset className="field"><legend style={{ fontWeight: 500, marginBottom: 6 }}>{t('layers.kinds')}</legend>
            <div style={{ maxHeight: 220, overflow: 'auto' }}>
              {named.map((k) => { const on = !kinds.length || kinds.includes(k.kind!); return <label key={k.kind} className="check"><input type="checkbox" checked={on} onChange={(e) => { const all = named.map((x) => x.kind!); const next = e.target.checked ? [...kinds, k.kind!] : (kinds.length ? kinds : all).filter((x) => x !== k.kind); filter({ kinds: next.length === all.length ? [] : next }) }} /><span className="clip">{t.has(`kinds.${k.kind}`) ? t(`kinds.${k.kind}`) : k.kind!.replaceAll('_', ' ')}</span><span className="muted small num">{k.count}</span></label> })}
            </div>
          </fieldset>
        )}
        {layer.source && <p className="small muted">{[layer.source.dataset, layer.source.provider, layer.source.license].filter(Boolean).join(' · ')}</p>}
        {!can('map.edit') && <p className="note">{t('layers.localOnly')}</p>}
        <ErrorNote error={remove.error} />
        <div className="foot">{can('map.edit') && <Button tone="danger" disabled={remove.isPending} onClick={() => remove.mutate()}>{t('layers.remove')}</Button>}<Button tone="primary" onClick={onClose}>{t('common.done')}</Button></div>
      </div>
    </Dialog>
  )
}

interface SavedView { id: string; name: string; state: View & { basemap: Basemap; visible: string[] }; created_by?: string | null }

function SavedViews({ capture, open }: { capture: () => SavedView['state'] | null; open: (s: SavedView['state']) => void }) {
  const t = useTranslations()
  const can = useCan()
  const views = useWs<List<SavedView>>('/views?limit=50')
  const [name, setName] = useState('')
  const save = useWrite<void>((_, b) => api(`${b}/views`, { body: { name: name.trim(), state: capture() } }), ['views'], () => setName(''))
  const remove = useWrite<string>((id, b) => api(`${b}/views/${id}`, { method: 'DELETE' }), ['views'])
  return (
    <div className="stack tight" style={{ padding: 6, width: 280 }}>
      {views.data?.items.length ? views.data.items.map((v) => <div key={v.id} className="row between"><button className="item clip" onClick={() => open(v.state)}>{v.name}</button><Button icon="trash" tone="quiet" aria-label={t('views.delete', { name: v.name })} onClick={() => remove.mutate(v.id)} /></div>) : <p className="muted">{t('views.none')}</p>}
      {can('comment') && <form className="row" onSubmit={(e) => { e.preventDefault(); if (name.trim()) save.mutate() }}><input className="input" value={name} maxLength={120} onChange={(e) => setName(e.target.value)} placeholder={t('views.name')} aria-label={t('views.name')} /><Button type="submit" disabled={!name.trim() || save.isPending}>{t('common.save')}</Button></form>}
      <ErrorNote error={save.error ?? remove.error} />
    </div>
  )
}

function NewObject({ geometry, onClose }: { geometry: Geometry; onClose: () => void }) {
  const t = useTranslations()
  const say = useToast()
  const kinds = geometry.type === 'Point' ? ['transit_stop', 'tree', 'school', 'healthcare', 'public_facility', 'custom'] : geometry.type === 'LineString' ? ['path', 'road', 'custom'] : ['building', 'park', 'green', 'water', 'landuse', 'public_space', 'custom']
  const [category, setCategory] = useState(kinds[0])
  const [name, setName] = useState('')
  const [note, setNote] = useState('')
  const save = useWrite<void>((_, b) => api(`${b}/features`, { body: { category, name: name.trim() || null, note: note.trim() || null, geometry } }), ['layers', 'datasets', 'features', 'areas'], () => { say(t('object.added')); onClose() })
  return (
    <Dialog title={t('object.new')} onClose={onClose}>
      <form className="stack" onSubmit={(e) => { e.preventDefault(); save.mutate() }}>
        <p className="muted">{t('object.newText')}</p>
        <Select label={t('object.category')} options={kinds.map((k) => [k, t(`category.${k}`)])} value={category} onChange={(e) => setCategory(e.target.value)} />
        <Input label={t('common.name')} value={name} maxLength={300} onChange={(e) => setName(e.target.value)} />
        <Input label={t('common.note')} value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} />
        <ErrorNote error={save.error} />
        <div className="foot"><Button onClick={onClose}>{t('common.cancel')}</Button><Button type="submit" tone="primary" disabled={save.isPending}>{t('common.save')}</Button></div>
      </form>
    </Dialog>
  )
}

export function Explorer() {
  const t = useTranslations()
  const can = useCan()
  const say = useToast()
  const text = useErrorText()
  const ws = useWorkspace().data!
  const server = useLayers()
  const [local, setLocal] = useState<Record<string, Partial<Layer>>>({})
  const [basemap, setBasemap] = useState<Basemap>('atlas')
  const [picked, setPicked] = useState<{ hits: Picked[]; id: string } | null>(null)
  const [geometry, setGeometry] = useState<Geometry | null>(null)
  const [tool, setTool] = useState<{ mode: DrawMode; measure: boolean } | null>(null)
  const [drawn, setDrawn] = useState<Geometry | null>(null)
  const [settings, setSettings] = useState<string | null>(null)
  const [panel, setPanel] = useState(false)
  const handle = useRef<MapHandle | null>(null)
  const layers = useMemo(() => (server.data?.items ?? []).map((l) => ({ ...l, ...local[l.id] })), [server.data, local])
  const patch = useWrite<{ id: string; p: Partial<Layer> }>(({ id, p }, b) => api(`${b}/layers/${id}`, { method: 'PATCH', body: p }))
  const order = useWrite<string[]>((ids, b) => api(`${b}/layers/order`, { method: 'PUT', body: { ids } }), ['layers'])
  const change = (id: string, p: Partial<Layer>, save = false) => {
    setLocal((x) => ({ ...x, [id]: { ...x[id], ...p } }))
    // People who may not edit the shared map change only what they see themselves.
    if (save && can('map.edit')) patch.mutate({ id, p }, { onError: (e) => say(text(e), true) })
  }
  const move = (id: string, step: number) => {
    const ids = layers.map((l) => l.id), i = ids.indexOf(id), j = i + step
    if (j < 0 || j >= ids.length) return
    ;[ids[i], ids[j]] = [ids[j], ids[i]]
    order.mutate(ids, { onError: (e) => say(text(e), true) })
  }
  const resultLayer = layers.find((l) => l.run_id && l.visible)
  const result = useRun(resultLayer?.run_id ?? null)
  const threeD = layers.some((l) => l.category === 'building' && l.style.extrude)
  const toggle = (mode: DrawMode, measure: boolean) => { setDrawn(null); setTool((x) => (x?.mode === mode && x.measure === measure ? null : { mode, measure })) }
  const pressed = (mode: DrawMode, measure: boolean) => tool?.mode === mode && tool.measure === measure
  const attribution = [...new Set(layers.filter((l) => l.visible).map((l) => l.source?.attribution).filter(Boolean))]
  // Drawn from bottom to top on the map, listed from top to bottom in the panel.
  const listed = [...layers].reverse()
  return (
    <div className="explorer">
      <aside className={panel ? 'open' : ''} aria-label={t('layers.title')}>
        <div className="stack">
          <Search onChoose={(h) => { setPicked({ hits: [], id: h.id }); setPanel(false); handle.current?.fit(h.bbox) }} />
          <div className="row between"><h2>{t('layers.title')}</h2><span className="phone-only"><Button icon="close" tone="quiet" aria-label={t('common.close')} onClick={() => setPanel(false)} /></span></div>
          <Load of={server} height={320}>
            {() => layers.length ? (
              <ul>
                {listed.map((l) => (
                  <li key={l.id} className="layer">
                    <input type="checkbox" id={`l-${l.id}`} checked={l.visible} onChange={(e) => change(l.id, { visible: e.target.checked }, true)} />
                    <span className="swatch" style={{ background: l.run_id ? 'linear-gradient(90deg, #b9d4d9 50%, #1b6c80 50%)' : l.style.color ?? CATEGORY[l.category ?? 'custom'], opacity: l.visible ? 1 : 0.4 }} />{/* taste-skill-ignore: two flat halves mark a calculated layer */}
                    <label htmlFor={`l-${l.id}`} className="clip" title={l.name}>{l.name} {l.count !== null && <span className="muted small num">{l.count.toLocaleString()}</span>}</label>
                    <Menu label={t('layers.actions', { name: l.name })} icon="more" align="right">
                      {(close) => (
                        <>
                          <button className="item" onClick={() => { close(); setSettings(l.id) }}>{t('layers.settings')}</button>
                          {can('map.edit') && <button className="item" onClick={() => { close(); move(l.id, 1) }}>{t('layers.up')}</button>}
                          {can('map.edit') && <button className="item" onClick={() => { close(); move(l.id, -1) }}>{t('layers.down')}</button>}
                          {l.dataset_id && <Link className="item" href={`/w/${ws.id}/data/${l.dataset_id}`}>{t('layers.dataset')}</Link>}
                          {l.run_id && <Link className="item" href={`/w/${ws.id}/analyses/${l.run_id}`}>{t('overview.openResult')}</Link>}
                        </>
                      )}
                    </Menu>
                  </li>
                ))}
              </ul>
            ) : <p className="muted">{t('layers.none')} <Link className="link" href={`/w/${ws.id}/data`}>{t('overview.addData')}</Link></p>}
          </Load>
          {resultLayer && result.data?.geo && <section className="stack tight"><h3>{resultLayer.name}</h3><Legend geo={result.data.geo} /></section>}
          <Select label={t('map.basemap')} options={BASEMAPS.map((b) => [b, t(`map.base_${b}`)])} value={basemap} onChange={(e) => setBasemap(e.target.value as Basemap)} hint={basemap === 'positron' || basemap === 'osm' ? t('map.outside') : undefined} />
          {attribution.length > 0 && <p className="small muted">{attribution.join(' · ')}</p>}
        </div>
      </aside>
      <div className="mapcol">
        <div className="tools" role="toolbar" aria-label={t('map.tools')}>
          <span className="phone-only"><Button icon="layers" aria-label={t('layers.title')} onClick={() => setPanel((x) => !x)} /></span>
          <Button icon="ruler" tone="quiet" aria-pressed={pressed('line', true)} onClick={() => toggle('line', true)}>{t('map.measureLine')}</Button>
          <Button icon="area" tone="quiet" aria-pressed={pressed('polygon', true)} onClick={() => toggle('polygon', true)}>{t('map.measureArea')}</Button>
          <Button icon="cube" tone="quiet" aria-pressed={threeD} onClick={() => { layers.filter((l) => l.category === 'building').forEach((l) => change(l.id, { style: { ...l.style, extrude: !threeD } })); const v = handle.current?.view(); if (v) handle.current?.go({ ...v, pitch: threeD ? 0 : 55, zoom: threeD ? v.zoom : Math.max(v.zoom, 15) }) }}>{t('map.threeD')}</Button>
          <Menu label={t('views.title')} icon="save" text={t('views.title')}>{(close) => <SavedViews capture={() => { const v = handle.current?.view(); return v ? { ...v, basemap, visible: layers.filter((l) => l.visible).map((l) => l.id) } : null }} open={(s) => { close(); handle.current?.go(s); setBasemap(s.basemap); setLocal((x) => Object.fromEntries(layers.map((l) => [l.id, { ...x[l.id], visible: s.visible.includes(l.id) }]))) }} />}</Menu>
          {can('data.edit') && (
            <Menu label={t('map.add')} icon="plus" text={t('map.add')}>
              {(close) => (['point', 'line', 'polygon'] as const).map((m) => <button key={m} className="item" onClick={() => { close(); setDrawn(null); setTool({ mode: m, measure: false }) }}>{t(`map.add_${m}`)}</button>)}
            </Menu>
          )}
          {tool && <Button tone="quiet" icon="close" onClick={() => setTool(null)}>{t('common.cancel')}</Button>}
        </div>
        <CityMap workspace={ws.id} bbox={ws.bbox} layers={layers} label={t('map.of', { name: ws.name })} basemap={basemap} handle={handle} coords
          result={resultLayer ? result.data?.geo : null} resultOpacity={resultLayer?.opacity} selected={geometry ?? drawn} draw={tool?.mode ?? null} measure={tool?.measure}
          onDraw={(g) => { if (!g) return setTool(null); if (!tool?.measure) { setDrawn(g); setTool(null) } }}
          onPick={(hits) => { setPicked(hits.length ? { hits, id: hits[0].id } : null); if (!hits.length) setGeometry(null) }} />
      </div>
      {picked && <ObjectPanel key={picked.id} id={picked.id} others={picked.hits} onPick={(id) => setPicked({ ...picked, id })} onClose={() => { setPicked(null); setGeometry(null) }} onGeometry={setGeometry} />}
      {settings && layers.some((l) => l.id === settings) && <LayerSettings layer={layers.find((l) => l.id === settings)!} onChange={(p, save) => change(settings, p, save)} onClose={() => setSettings(null)} />}
      {drawn && <NewObject geometry={drawn} onClose={() => { setDrawn(null); setTool(null) }} />}
    </div>
  )
}
