'use client'
import { useLocale, useTranslations } from 'next-intl'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { useMemo, useRef, useState, type ReactNode, type RefObject } from 'react'
import { api, download } from '@/lib/api'
import { useFormat } from '@/lib/format'
import { bboxOf, roomy, unite } from '@/lib/geo'
import { useCan, useErrorText, useLayers, useRun, useWorkspace, useWrite, useWsId } from '@/lib/hooks'
import { scaleOf } from '@/lib/scale'
import type { Cell, Change, Geo, MetricRef, Run, Scenario, Source, Table } from '@/lib/types'
import { CityMap, type MapHandle } from './map'
import { Button, Empty, ErrorNote, Loading, Menu, Pill, Progress, useToast } from './ui'

const NUMERIC = new Set(['m2', 'm', 'pct', 'pp', 'count', 'degree', 'min', 'per_ha', 'ratio', 'count_of', 'km', 'ha'])
const isRef = (c: Cell): c is MetricRef => typeof c === 'object' && c !== null

/** `onShow` is given when the rows of a table are also places on the map; it says which of them are. */
export function ResultTable({ table, limit, onShow, shown }: { table: Table; limit?: number; onShow?: (name: string) => void; shown?: (name: string) => boolean }) {
  const t = useTranslations()
  const f = useFormat()
  const byRow = table.columns.some((c) => c.unit === 'metric' || c.unit === 'value')
  const rows = limit ? table.rows.slice(0, limit) : table.rows
  return (
    <div className="table">
      <table className="compact">
        <caption className="vh">{table.title}</caption>
        <thead><tr>{table.columns.map((c, i) => <th key={c.key} scope="col" className={i && (NUMERIC.has(c.unit) || byRow) ? 'right' : ''}>{c.label}</th>)}</tr></thead>
        <tbody>
          {rows.map((row, i) => {
            const own = isRef(row[0]) ? row[0].unit ?? null : null
            return (
              <tr key={i}>
                {row.map((cell, j) => {
                  const column = table.columns[j]
                  if (!j && onShow && !isRef(cell) && cell !== null && shown?.(String(cell))) return <td key={j}><button type="button" className="link" title={t('result.showOnMap')} onClick={() => onShow(String(cell))}>{cell}<span className="vh">, {t('result.showOnMap')}</span></button></td>
                  if (isRef(cell)) return <td key={j}>{cell.label}</td>
                  if (typeof cell !== 'number') return <td key={j} className={j && byRow ? 'right' : ''}>{cell === null ? '–' : column.unit === 'date' ? f.day(cell) : cell}</td>
                  const difference = column.key === 'difference'
                  const unit = column.unit === 'pct' && column.key !== 'share' && own ? 'pct' : own && !NUMERIC.has(column.unit) ? (difference && own === 'pct' ? 'pp' : own) : column.unit
                  const signed = difference || (own !== null && column.unit === 'pct')
                  return <td key={j} className="right">{f.quantity(cell, unit, signed)}</td>
                })}
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

export function Legend({ geo }: { geo: Geo }) {
  const t = useTranslations(), locale = useLocale()
  const { legend } = useMemo(() => scaleOf(geo), [geo])
  if (!legend.length) return null
  const unit = geo.scale === 'steps' ? 'min' : ''
  return <div className="legend">{legend.map((e) => <span key={e.label}><i style={{ background: e.color }} />{e.key && t.has(`kinds.${e.label}`) ? t(`kinds.${e.label}`) : locale === 'ru' ? e.label.replace(/(\d)\.(\d)/g, '$1,$2') : e.label}{unit && ` ${t('units.min')}`}</span>)}</div>
}

export function Sources({ sources }: { sources: Source[] }) {
  const t = useTranslations()
  const f = useFormat()
  const id = useWsId()
  return (
    <ul className="list">
      {sources.map((s) => (
        <li key={s.version_id}>
          <Link className="link" href={`/w/${id}/data/${s.dataset_id}`}>{s.name}</Link>{s.synthetic && <> <Pill tone="warning">{t('data.synthetic')}</Pill></>}
          <div className="small muted">{[s.provider, s.observed_on ? t('data.asOf', { date: f.day(s.observed_on) }) : t('data.noDate'), t('data.versionN', { n: s.version }), s.license, t('data.objects', { n: s.features_used })].filter(Boolean).join(' · ')}</div>
        </li>
      ))}
    </ul>
  )
}

/** Where a result comes from: data, method, assumptions, limits. Shown with every result. */
export function Basis({ run }: { run: Run }) {
  const t = useTranslations()
  const r = run.result!
  return (
    <section className="panel stack" aria-label={t('result.basis')}>
      <div className="stack tight"><h2>{t('result.sources')}</h2><Sources sources={run.sources ?? []} /></div>
      <div className="stack tight"><h3>{t('result.method')}</h3><p>{run.method?.method}</p></div>
      {r.assumptions.length > 0 && <div className="stack tight"><h3>{t('result.assumptions')}</h3><ul className="bullets">{r.assumptions.map((a) => <li key={a.text}>{a.text}</li>)}</ul></div>}
      {r.completeness.length > 0 && (
        <div className="stack tight"><h3>{t('result.completeness')}</h3>
          <ul className="bars">{r.completeness.map((c) => <li key={c.key}><span>{c.label}</span><span className="num">{Math.round(c.share * 100)}%</span><div><i style={{ width: `${c.share * 100}%` }} /></div></li>)}</ul>
        </div>
      )}
      <div className="stack tight"><h3>{t('result.limitations')}</h3><ul className="bullets">{r.limitations.map((a) => <li key={a.text}>{a.text}</li>)}</ul></div>
    </section>
  )
}

const BACKDROP = ['road', 'water', 'park', 'boundary']

/** What the map says about the place under the pointer. */
export function useTell(geo: Geo | null | undefined, title?: string) {
  const t = useTranslations()
  const f = useFormat()
  return useMemo(() => geo ? (p: Geo['features'][number]['properties']) => {
    if (p.pupils && p.places) return `${p.name}\n${t('tip.pupils', { pupils: f.number(p.pupils), places: f.number(p.places), load: f.number(Math.round((p.pupils / p.places) * 100)) })}`
    if (geo.title === 'far_share') return t('tip.far', { share: f.number(Number(p.value)), n: f.number(p.n ?? 0) })
    if (geo.sites?.length && geo.title !== 'sites_cells_gain') return t(geo.title === 'sites_people_gain' ? 'tip.site' : 'tip.siteBuildings', { n: p.name ?? '', gain: f.number(Number(p.value)) })
    const value = typeof p.value === 'number' ? (geo.scale === 'areas' ? '' : f.quantity(p.value, geo.unit || 'count', geo.scale === 'diverging')) : t.has(`kinds.${p.value}`) ? t(`kinds.${p.value}`) : String(p.value)
    return [p.name && !/^\d+$/.test(p.name) ? p.name : null, [title, value].filter(Boolean).join(': ')].filter(Boolean).join('\n') || null
  } : undefined, [geo, title, t, f])
}

export function RunMap({ run, changes, handle: outer }: { run: Run; changes?: Change[]; handle?: RefObject<MapHandle | null> }) {
  const ws = useWorkspace()
  const layers = useLayers()
  const own = useRef<MapHandle | null>(null)
  const handle = outer ?? own
  const t = useTranslations()
  const tell = useTell(run.geo)
  const quiet = useMemo(() => (layers.data?.items ?? []).filter((l) => l.category && (BACKDROP.includes(l.category) || (l.category === 'transit_route' && run.kind === 'transit_reach')) && l.version_id).map((l) => ({ ...l, visible: true, opacity: l.category === 'road' ? 0.5 : 0.45, filter: null, style: { label: l.category === 'boundary' } })), [layers.data, run.kind])
  // The map opens on the result itself: a walk from one house is lost on a map of a whole city.
  const box = useMemo(() => roomy(unite((run.geo?.features ?? []).map((x) => bboxOf(x.geometry)))), [run.geo])
  if (!ws.data || !run.geo?.features.length) return null
  const area = run.params.area as { type?: string } | undefined
  return (
    <figure className="stack tight">
      <div className="framed"><CityMap workspace={ws.data.id} bbox={box ?? ws.data.bbox} layers={quiet} label={t('result.mapOf', { title: run.title })} result={run.geo} tell={tell} changes={changes} selected={run.geo.sites?.length ? { type: 'GeometryCollection', geometries: run.geo.sites } : null} outline={run.result!.area.name || (area?.type && area.type !== 'workspace') ? run.result!.area.outline : null} handle={handle} /></div>
      <figcaption className="row between wrap"><Legend geo={run.geo} />{box && <Button tone="quiet" onClick={() => handle.current?.fit(box)}>{t('map.whole')}</Button>}</figcaption>
    </figure>
  )
}

export function RunActions({ run, onDeleted }: { run: Run; onDeleted?: () => void }) {
  const t = useTranslations()
  const say = useToast()
  const text = useErrorText()
  const can = useCan()
  const id = useWsId()
  const fail = (e: unknown) => say(text(e), true)
  const layer = useWrite<void>((_, base) => api(`${base}/layers`, { body: { name: run.title, run_id: run.id } }), ['layers'], () => say(t('result.layerAdded')))
  const remove = useWrite<void>((_, base) => api(`${base}/analyses/${run.id}`, { method: 'DELETE' }), ['analyses', 'layers'], onDeleted)
  const save = (fmt: string) => download(`/workspaces/${id}/analyses/${run.id}/export/${fmt}`, `atlas.${fmt}`).catch(fail)
  return (
    <div className="row wrap">
      {can('map.edit') && run.geo?.features.length ? <Button icon="layers" disabled={layer.isPending} onClick={() => layer.mutate(undefined, { onError: fail })}>{t('result.toMap')}</Button> : null}
      <Menu label={t('common.more')} icon="more" align="right">
        {(close) => (
          <>
            <button className="item" onClick={() => { close(); void save('csv') }}>{t('result.csv')}</button>
            <button className="item" onClick={() => { close(); void save('geojson') }}>{t('result.geojson')}</button>
            {can('analysis.run') && onDeleted && <button className="item down" onClick={() => { close(); remove.mutate(undefined, { onError: fail }) }}>{t('common.delete')}</button>}
          </>
        )}
      </Menu>
    </div>
  )
}

/** A new place is an object of the data: its category and its kind. */
const NEW_OBJECT: Record<string, [string, string]> = { general_school: ['school', 'school'], kindergarten: ['school', 'kindergarten'], clinic: ['healthcare', 'clinic'], family_doctor: ['healthcare', 'family_medicine'] }

/** The found places become a scenario, so that they can be moved, compared and reported like any other plan. */
function PlanFromSites({ run }: { run: Run }) {
  const t = useTranslations()
  const router = useRouter()
  const id = useWsId()
  const can = useCan()
  const sites = run.geo?.sites ?? [], category = String(run.params.category), [base, kind] = NEW_OBJECT[category] ?? [category, null]
  const make = useWrite<void, Scenario>(async (_, path) => {
    const plan = await api<Scenario>(`${path}/scenarios`, { body: { name: t(`plan.${category}`), description: t('plan.about') } })
    for (const [i, geometry] of sites.entries()) await api(`${path}/scenarios/${plan.id}/changes`, { body: { op: 'add', category: base, kind, name: t('plan.place', { n: i + 1 }), geometry } })
    return plan
  }, ['scenarios', 'overview'], (plan) => router.push(`/w/${id}/scenarios/${plan.id}`))
  if (!sites.length || !can('scenario.edit')) return null
  return <div className="stack tight"><div><Button tone="primary" disabled={make.isPending} onClick={() => make.mutate()}>{t('plan.make', { n: sites.length })}</Button></div><ErrorNote error={make.error} /></div>
}

/** Only a person knows that a found place is somebody's yard. Marked places are left out and the search runs again. */
function OtherPlaces({ run }: { run: Run }) {
  const t = useTranslations()
  const router = useRouter()
  const id = useWsId()
  const can = useCan()
  const [no, setNo] = useState<number[]>([])
  const table = run.result!.tables.find((x) => x.key === 'sites')
  const at = (key: string) => table?.columns.findIndex((c) => c.key === key) ?? -1
  const again = useWrite<void, Run>((_, path) => {
    const points = no.map((i) => [table!.rows[i][at('lon')], table!.rows[i][at('lat')]])
    return api(`${path}/analyses`, { body: { kind: run.kind, params: { ...run.params, avoid: [...((run.params.avoid as unknown[]) ?? []), ...points] } } })
  }, ['analyses'], (next) => router.push(`/w/${id}/analyses/${next.id}`))
  // A scenario adds objects of its own, and a search inside one is started from it.
  if (!table?.rows.length || run.scenario || !can('analysis.run')) return null
  return (
    <fieldset className="stack tight refuse">
      <legend><strong>{t('refuse.title')}</strong></legend>
      <p className="muted small">{t('refuse.text')}</p>
      <div className="row wrap">{table.rows.map((row, i) => <label key={i} className="check"><input type="checkbox" checked={no.includes(i)} onChange={(e) => setNo(e.target.checked ? [...no, i] : no.filter((x) => x !== i))} />{t('plan.place', { n: Number(row[0]) })}</label>)}</div>
      <div><Button disabled={!no.length || again.isPending} onClick={() => again.mutate()}>{t('refuse.again')}</Button></div>
      <ErrorNote error={again.error} />
    </fieldset>
  )
}

/** A finished calculation: what was found, the figures, the map, the tables, and what it rests on. */
export function RunView({ id, onDeleted, changes, head = true, extra }: { id: string; onDeleted?: () => void; changes?: Change[]; head?: boolean; extra?: ReactNode }) {
  const t = useTranslations()
  const f = useFormat()
  const run = useRun(id)
  const r = run.data
  const map = useRef<MapHandle | null>(null), frame = useRef<HTMLDivElement>(null)
  const places = useMemo(() => new Map((r?.geo?.features ?? []).filter((x) => x.properties.name).map((x) => [x.properties.name!, x])), [r])
  const show = (name: string) => {
    const at = places.get(name)
    if (!at) return
    frame.current?.scrollIntoView({ block: 'center', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' })
    map.current?.fit(roomy(bboxOf(at.geometry))!, 15.5)
  }
  if (run.error) return <ErrorNote error={run.error} />
  if (!r) return <Loading height={320} />
  if (r.status === 'queued' || r.status === 'running') return <div className="panel stack" role="status"><h2>{t('result.running', { title: r.title })}</h2><Progress value={r.status === 'running' ? 45 : 10} label={t('status.running')} /><p className="muted">{t('result.runningText')}</p></div>
  if (r.status === 'failed') return <Empty title={t('result.failed', { title: r.title })}>{r.error_code && t.has(`errors.${r.error_code}`) ? t(`errors.${r.error_code}`) : r.error}</Empty>
  const hypothetical = !!r.scenario
  const known = r.result!.metrics.filter((m) => m.value !== null)
  // What was assumed is one line: tiles are for what was found, and the map should not slide below them.
  const main = known.filter((m) => m.kind !== 'assumption'), given = known.filter((m) => m.kind === 'assumption')
  const [first, ...rest] = r.statements ?? []
  return (
    <div className="stack" style={{ gap: 24 }} data-testid="run" data-kind={r.kind}>
      {head && (
        <div className="head">
          <div><h2>{r.title}</h2><p className="small">{[r.area ?? t(((r.params.area as { type?: string })?.type ?? 'workspace') === 'workspace' ? 'area.workspace' : 'area.drawn'), f.time(r.created_at), r.created_by].filter(Boolean).join(' · ')}</p></div>
          <RunActions run={r} onDeleted={onDeleted} />
        </div>
      )}
      {hypothetical && <p className="note warning">{t('result.hypothetical')}</p>}
      {first && <div className="stack tight"><p className="finding"><strong>{first.text}</strong></p>{rest.length > 0 && <ul className="bullets">{rest.map((s) => <li key={s.text}>{s.text}</li>)}</ul>}</div>}
      {main.length > 0 && <dl className="kpis">{main.slice(0, 8).map((m) => { const [n, u] = f.parts(m.value!, m.unit); return <div key={m.key + m.label} className="kpi"><dt>{m.label}</dt><dd>{n}<small>{u}</small></dd><p>{t(`kind.${m.kind}`)}</p></div> })}</dl>}
      {given.length > 0 && <p className="muted small">{t('kind.assumption')}: {given.map((m) => { const [n, u] = f.parts(m.value!, m.unit); return `${m.label.toLowerCase()} ${n} ${u}`.trim() }).join(', ')}</p>}
      {r.kind === 'site_search' && <PlanFromSites run={r} />}
      {extra}
      <div ref={frame}><RunMap run={r} changes={changes} handle={map} /></div>
      {r.result!.tables.filter((x) => x.rows.length).map((x) => <section key={x.key} className="stack tight"><h2>{x.title}</h2><ResultTable table={x} onShow={show} shown={(name) => places.has(name)} /></section>)}
      {r.kind === 'site_search' && <OtherPlaces key={r.id} run={r} />}
      <Basis run={r} />
    </div>
  )
}
