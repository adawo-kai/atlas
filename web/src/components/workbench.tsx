'use client'
import type { Geometry } from 'geojson'
import { useTranslations } from 'next-intl'
import { useSearchParams } from 'next/navigation'
import { useMemo, useState } from 'react'
import { api } from '@/lib/api'
import { useFormat } from '@/lib/format'
import { useAreas, useCan, useLayers, useRuns, useWorkspace, useWrite, useWs } from '@/lib/hooks'
import { readPoints } from '@/lib/points'
import type { Analysis, AreaSpec, Run } from '@/lib/types'
import { CityMap, type DrawMode } from './map'
import { RunView } from './result'
import { PageHead } from './shell'
import { Area, Button, Dialog, Empty, ErrorNote, Input, JobPill, Load, Select } from './ui'

export const FACILITIES = ['general_school', 'kindergarten', 'clinic', 'family_doctor', 'pharmacy', 'park', 'transit_stop', 'public_space', 'public_facility'] as const
/** What a calculation asks about when nobody has chosen, as on the server. */
export const DAILY = ['general_school', 'clinic', 'park', 'transit_stop']
type FieldName = 'area' | 'minutes' | 'speed_kmh' | 'category' | 'mode' | 'distance_m' | 'categories' | 'cell_m' | 'min_park_ha' | 'point' | 'start' | 'end' | 'areas' | 'object_category' | 'measure' | 'missing' | 'new_service' | 'places' | 'among' | 'bus_kmh' | 'wait_min'
/** Which questions a calculation asks. Everything else keeps the default of the server. */
const FORMS: Record<string, FieldName[]> = {
  district_overview: ['area', 'categories', 'minutes'], building_density: ['area', 'cell_m'], land_use: ['area'], spatial_distribution: ['area', 'object_category'], area_comparison: ['areas'], green_space: ['area', 'min_park_ha'],
  district_profile: ['area', 'measure', 'categories', 'minutes'], underserved: ['area', 'categories', 'missing', 'minutes', 'speed_kmh'], detour: ['area', 'category', 'minutes', 'speed_kmh'],
  facility_coverage: ['area', 'category', 'mode', 'minutes', 'distance_m', 'speed_kmh'], accessibility: ['area', 'categories', 'minutes', 'speed_kmh'], catchment: ['point', 'speed_kmh'], site_search: ['area', 'new_service', 'among', 'places', 'minutes', 'speed_kmh'], transit_reach: ['point', 'minutes', 'wait_min', 'bus_kmh', 'speed_kmh'], route: ['start', 'end', 'speed_kmh'], school_load: ['area'], network_check: ['area'],
}

export function DrawOnMap({ mode, title, onDone, onClose }: { mode: DrawMode; title: string; onDone: (g: Geometry) => void; onClose: () => void }) {
  const ws = useWorkspace()
  const layers = useLayers()
  const visible = useMemo(() => (layers.data?.items ?? []).filter((l) => l.version_id).map((l) => ({ ...l, visible: ['building', 'road', 'path', 'park', 'water', 'boundary'].includes(l.category ?? '') })), [layers.data])
  return <Dialog title={title} onClose={onClose} wide><div style={{ height: 'min(56dvh, 520px)', borderRadius: 8, overflow: 'hidden' }}>{ws.data && <CityMap workspace={ws.data.id} bbox={ws.data.bbox} layers={visible} label={title} draw={mode} onDraw={(g) => g && onDone(g)} />}</div></Dialog>
}

export function AreaPicker({ value, onChange }: { value: AreaSpec; onChange: (a: AreaSpec) => void }) {
  const t = useTranslations()
  const areas = useAreas()
  const [drawing, setDrawing] = useState(false)
  const options: [string, string][] = [['workspace', t('area.workspace')], ...(areas.data?.items ?? []).map((a) => [a.id, a.name] as [string, string]), ['draw', value.type === 'polygon' ? t('area.drawnAgain') : t('area.draw')]]
  return (
    <>
      <Select label={t('area.label')} options={options} value={value.type === 'feature' ? value.id : value.type === 'polygon' ? 'draw' : 'workspace'}
        onChange={(e) => (e.target.value === 'draw' ? setDrawing(true) : onChange(e.target.value === 'workspace' ? { type: 'workspace' } : { type: 'feature', id: e.target.value }))} />
      {value.type === 'polygon' && <button type="button" className="link small" onClick={() => setDrawing(true)}>{t('area.redraw')}</button>}
      {drawing && <DrawOnMap mode="polygon" title={t('area.draw')} onClose={() => setDrawing(false)} onDone={(geometry) => { onChange({ type: 'polygon', geometry }); setDrawing(false) }} />}
    </>
  )
}

export function Facilities({ value, onChange }: { value: string[]; onChange: (v: string[]) => void }) {
  const t = useTranslations()
  return (
    <fieldset className="field"><legend className="label" style={{ fontWeight: 500, marginBottom: 6 }}>{t('form.services')}</legend>
      {FACILITIES.map((c) => <label key={c} className="check"><input type="checkbox" checked={value.includes(c)} onChange={(e) => onChange(e.target.checked ? [...value, c] : value.filter((x) => x !== c))} />{t(`category.${c}`)}</label>)}
    </fieldset>
  )
}

type Values = Record<string, unknown> & { area: AreaSpec }
const START: Values = { area: { type: 'workspace' }, minutes: 10, speed_kmh: 4.8, category: 'park', mode: 'network', distance_m: 800, categories: DAILY, cell_m: 250, min_park_ha: 0, areas: [], object_category: 'general_school', measure: 'building_coverage', missing: 2, new_service: 'park', places: 5, among: '', wait_min: 7, bus_kmh: 17 }

const NEW_SERVICES = ['park', 'general_school', 'kindergarten', 'clinic', 'family_doctor'] as const

function RunForm({ kind, onStarted }: { kind: string; onStarted: (r: Run) => void }) {
  const t = useTranslations()
  const ws = useWorkspace()
  const areas = useAreas()
  const search = useSearchParams()
  const [v, setV] = useState<Values>(() => ({ ...START, minutes: kind === 'transit_reach' ? 30 : START.minutes, new_service: NEW_SERVICES.find((c) => c === search.get('for')) ?? START.new_service }))
  const [placing, setPlacing] = useState<'point' | 'start' | 'end' | null>(null)
  const set = (k: string, x: unknown) => setV((old) => ({ ...old, [k]: x }))
  const fields = FORMS[kind] ?? ['area']
  const has = (x: FieldName) => fields.includes(x)
  const start = useWrite<Record<string, unknown>, Run>((params, base) => api(`${base}/analyses`, { body: { kind, params } }), ['analyses', 'jobs'], onStarted)
  const chosen = v.areas as string[]
  const given = useMemo(() => readPoints(String(v.among), ws.data?.bbox ?? [-180, -90, 180, 90]), [v.among, ws.data])
  const wrong = given.bad.length ? t('form.amongBad', { lines: given.bad.join(', ') }) : given.points.length > 60 ? t('form.amongMany', { n: given.points.length }) : undefined
  const ready = !wrong && (!has('areas') || chosen.length >= 2) && (['point', 'start', 'end'] as const).every((p) => !has(p) || v[p]) && (!has('categories') || (v.categories as string[]).length > 0) && (!has('missing') || Number(v.missing) <= (v.categories as string[]).length)
  const submit = () => {
    const p: Record<string, unknown> = {}
    for (const k of fields) {
      if (k === 'areas') p.areas = chosen.map((id) => ({ type: 'feature', id }))
      else if (k === 'object_category' || k === 'new_service') p.category = v[k]
      else if (k === 'among') { if (given.points.length) p.among = given.points }
      else if (k === 'distance_m') { if (v.mode === 'straight') p.distance_m = Number(v.distance_m) } else p[k] = ['minutes', 'speed_kmh', 'cell_m', 'min_park_ha', 'missing', 'places', 'wait_min', 'bus_kmh'].includes(k) ? Number(v[k]) : v[k]
    }
    start.mutate(p)
  }
  const place = (k: 'point' | 'start' | 'end') => {
    const at = v[k] as number[] | undefined
    return <div className="field" key={k}><span className="label">{t(`form.${k}`)}</span><div className="row"><Button icon="target" onClick={() => setPlacing(k)}>{t(at ? 'form.move' : 'form.place')}</Button>{at && <span className="small muted num">{at[1].toFixed(5)}, {at[0].toFixed(5)}</span>}</div></div>
  }
  return (
    <form className="stack" onSubmit={(e) => { e.preventDefault(); submit() }}>
      {has('area') && <AreaPicker value={v.area} onChange={(a) => set('area', a)} />}
      {has('areas') && (
        <fieldset className="field"><legend style={{ fontWeight: 500, marginBottom: 6 }}>{t('form.areas')}</legend>
          {areas.data?.items.length ? areas.data.items.map((a) => <label key={a.id} className="check"><input type="checkbox" checked={chosen.includes(a.id)} disabled={!chosen.includes(a.id) && chosen.length >= 8} onChange={(e) => set('areas', e.target.checked ? [...chosen, a.id] : chosen.filter((x) => x !== a.id))} />{a.name}</label>) : <p className="muted">{t('form.noAreas')}</p>}
        </fieldset>
      )}
      {(['point', 'start', 'end'] as const).filter(has).map(place)}
      {has('category') && <Select label={t('form.service')} options={FACILITIES.map((c) => [c, t(`category.${c}`)])} value={String(v.category)} onChange={(e) => set('category', e.target.value)} />}
      {has('new_service') && <Select label={t('form.newService')} options={NEW_SERVICES.map((c) => [c, t(`form.new_${c}`)])} value={String(v.new_service)} onChange={(e) => set('new_service', e.target.value)} />}
      {has('among') && <Area label={t('form.among')} hint={t('form.amongHint')} error={wrong} rows={3} placeholder="42.8556, 74.6325" value={String(v.among)} onChange={(e) => set('among', e.target.value)} />}
      {has('places') && <Input label={t('form.places')} type="number" min={1} max={10} required value={String(v.places)} onChange={(e) => set('places', e.target.value)} />}
      {has('object_category') && <Select label={t('form.objects')} options={[...FACILITIES, 'building'].map((c) => [c, t(`category.${c}`)])} value={String(v.object_category)} onChange={(e) => set('object_category', e.target.value)} />}
      {has('categories') && <Facilities value={v.categories as string[]} onChange={(x) => set('categories', x)} />}
      {has('measure') && <Select label={t('form.measure')} options={(['building_coverage', 'green_share', 'access_all_share'] as const).map((k) => [k, t(`measure.${k}`)])} value={String(v.measure)} onChange={(e) => set('measure', e.target.value)} />}
      {has('missing') && <Input label={t('form.missing')} hint={t('form.missingHint')} type="number" min={1} max={Math.max(1, (v.categories as string[]).length)} required value={String(v.missing)} onChange={(e) => set('missing', e.target.value)} />}
      {has('mode') && <Select label={t('form.mode')} options={[['network', t('form.network')], ['straight', t('form.straight')]]} value={String(v.mode)} onChange={(e) => set('mode', e.target.value)} />}
      {has('minutes') && v.mode === 'network' && <Input label={t(kind === 'transit_reach' ? 'form.tripMinutes' : 'form.minutes')} type="number" min={kind === 'transit_reach' ? 10 : 3} max={kind === 'transit_reach' ? 60 : 45} required value={String(v.minutes)} onChange={(e) => set('minutes', e.target.value)} />}
      {has('distance_m') && v.mode === 'straight' && <Input label={t('form.distance')} type="number" min={50} max={5000} required value={String(v.distance_m)} onChange={(e) => set('distance_m', e.target.value)} />}
      {has('speed_kmh') && v.mode === 'network' && <Input label={t('form.speed')} hint={t('form.speedHint')} type="number" min={2} max={7} step={0.1} required value={String(v.speed_kmh)} onChange={(e) => set('speed_kmh', e.target.value)} />}
      {has('wait_min') && <Input label={t('form.wait')} hint={t('form.waitHint')} type="number" min={0} max={30} required value={String(v.wait_min)} onChange={(e) => set('wait_min', e.target.value)} />}
      {has('bus_kmh') && <Input label={t('form.busSpeed')} type="number" min={8} max={50} required value={String(v.bus_kmh)} onChange={(e) => set('bus_kmh', e.target.value)} />}
      {has('cell_m') && <Select label={t('form.cell')} options={[['100', '100 m'], ['250', '250 m'], ['500', '500 m']]} value={String(v.cell_m)} onChange={(e) => set('cell_m', e.target.value)} />}
      {has('min_park_ha') && <Input label={t('form.minPark')} type="number" min={0} max={20} step={0.1} required value={String(v.min_park_ha)} onChange={(e) => set('min_park_ha', e.target.value)} />}
      <ErrorNote error={start.error} />
      <Button type="submit" tone="primary" disabled={!ready || start.isPending}>{t('form.calculate')}</Button>
      {placing && <DrawOnMap mode="point" title={t(`form.${placing}`)} onClose={() => setPlacing(null)} onDone={(g) => { set(placing, (g as { coordinates: number[] }).coordinates); setPlacing(null) }} />}
    </form>
  )
}

/** A page of one group of calculations: choose the question, set it, read the result, return to earlier ones. */
export function Workbench({ group }: { group: 'urban' | 'mobility' | 'environment' }) {
  const t = useTranslations()
  const f = useFormat()
  const search = useSearchParams()
  const can = useCan()
  const catalog = useWs<{ items: Analysis[] }>('/analyses/catalog')
  const extra = group === 'environment' ? ['facility_coverage'] : []
  const items = (catalog.data?.items ?? []).filter((a) => a.group === group || extra.includes(a.kind))
  const kind = search.get('kind') ?? items[0]?.kind ?? ''
  const current = items.find((a) => a.kind === kind) ?? items[0]
  const runs = useRuns(`limit=12&kind=${current?.kind ?? 'none'}`)
  const mine = (runs.data?.items ?? []).filter((r) => !r.scenario)
  const chosen = search.get('run') ?? mine[0]?.id ?? null
  const open = (k: string, run?: string) => window.history.replaceState(null, '', `?${new URLSearchParams({ kind: k, ...(run ? { run } : {}) })}`) // at once, without asking the server for the page again
  return (
    <div className="page">
      <PageHead title={t(`nav.${group}`)} text={t(`${group}.text`)} />
      <Load of={catalog} height={36}>
        {() => <nav className="tabs" aria-label={t(`nav.${group}`)}>{items.map((a) => <button key={a.kind} aria-current={a.kind === current?.kind ? 'page' : undefined} onClick={() => open(a.kind)}>{a.title}</button>)}</nav>}
      </Load>
      {current && (
        <div className="cols form">
          <div className="stack" style={{ gap: 24 }}>
            <div className="panel stack">
              <div><h2>{current.title}</h2><p className="muted" style={{ marginTop: 4 }}>{current.question}</p></div>
              {can('analysis.run') ? <RunForm key={current.kind} kind={current.kind} onStarted={(r) => open(current.kind, r.id)} /> : <p className="muted">{t('common.readOnly')}</p>}
            </div>
            {mine.length > 1 && (
              <section className="stack tight"><h2>{t('result.earlier')}</h2>
                <ul className="list">{mine.map((r) => <li key={r.id} className="row between"><button className="link clip" aria-current={r.id === chosen ? 'true' : undefined} style={r.id === chosen ? { fontWeight: 600 } : undefined} onClick={() => open(current.kind, r.id)}>{r.area ?? t((r.params.area as AreaSpec | undefined)?.type === 'polygon' ? 'area.drawn' : 'area.workspace')}</button><span className="small muted">{r.status === 'succeeded' ? f.time(r.created_at) : <JobPill status={r.status} />}</span></li>)}</ul>
              </section>
            )}
          </div>
          {chosen ? <RunView key={chosen} id={chosen} onDeleted={() => open(current.kind)} /> : runs.data && <Empty title={t('result.none')}>{t('result.noneText')}</Empty>}
        </div>
      )}
    </div>
  )
}
