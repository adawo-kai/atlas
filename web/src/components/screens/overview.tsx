'use client'
import { useTranslations } from 'next-intl'
import Link from 'next/link'
import { useMemo, useState } from 'react'
import { api } from '@/lib/api'
import { useFormat } from '@/lib/format'
import { bboxOf, unite } from '@/lib/geo'
import { useCan, useLayers, useRun, useScenarios, useWorkspace, useWrite, useWs } from '@/lib/hooks'
import type { Activity, Geo, Job, Metric, MetricRef, Run, Source, Table } from '@/lib/types'
import { ActivityList } from '../activity'
import { CityMap } from '../map'
import { Legend, ResultTable, Sources, useTell } from '../result'
import { PageHead } from '../shell'
import { Button, Empty, ErrorNote, Load, Loading, Pill, Progress } from '../ui'

interface Latest { id: string; created_at: string; metrics: Metric[]; tables: Table[]; sources: Source[] }
interface OverviewData {
  counts: { datasets: number; scenarios: number; reports: number; analyses: number; features: number }; data_dates: [string | null, string | null]; latest: Record<string, Latest>; city: { id: string; name: string } | null
  running: { id: string; kind: string; status: Job['status']; progress: number; name: string | null }[]; activity: Activity[]
}
const PLACES_FOR = ['park', 'general_school', 'kindergarten', 'clinic', 'family_doctor']
interface Far { category: string; label: string; share: number; count: number; people: boolean }

/** What is far from home, the worst first: in residents where the city has a population grid, otherwise in buildings. */
function farFrom(data: Latest): Far[] {
  const table = data.tables.find((x) => x.key === 'access_by_category')
  if (!table) return []
  const at = (key: string) => table.columns.findIndex((c) => c.key === key)
  const all = data.metrics.find((m) => m.key === 'building_count')?.value ?? 0
  const people = at('people_without') > 0
  return table.rows.map((r) => {
    const kind = r[0] as MetricRef
    const share = 100 - Number(r[at(people ? 'people_share' : 'coverage_share')])
    return { category: kind.key, label: kind.label, share, count: people ? Number(r[at('people_without')]) : Math.round((all * share) / 100), people }
  }).sort((a, b) => b.share - a.share)
}

function Indicators({ data, city }: { data: Latest; city?: string }) {
  const t = useTranslations()
  const f = useFormat()
  const can = useCan()
  const ws = useWorkspace().data!
  const run = useRun(data.id)
  const layers = useLayers()
  const far = useMemo(() => farFrom(data), [data])
  const [chosen, choose] = useState(far[0]?.category)
  const shown = far.find((x) => x.category === chosen) ?? far[0]
  const minutes = data.metrics.find((m) => m.key === 'threshold_time')?.value ?? 10
  const backdrop = useMemo(() => (layers.data?.items ?? []).filter((l) => l.version_id && ['road', 'water', 'park', 'boundary'].includes(l.category ?? '')).map((l) => ({ ...l, visible: true, opacity: 0.45, filter: null, style: {} })), [layers.data])
  const geo = useMemo<Geo | null | undefined>(() => {
    const all = run.data?.geo, k = all?.kinds?.indexOf(shown?.category ?? '') ?? -1
    return !all || k < 0 ? all : { ...all, scale: 'share', unit: 'pct', title: 'far_share', features: all.features.map((x) => ({ ...x, properties: { value: x.properties.far![k], n: x.properties.n } })) }
  }, [run.data, shown])
  const tell = useTell(geo)
  const box = useMemo(() => unite((run.data?.geo?.features ?? []).map((x) => bboxOf(x.geometry))), [run.data])
  const base = `/w/${ws.id}`
  const title = shown ? t(`far.${shown.category}`) : t('overview.map')
  return (
    <>
      <div className="cols main">
        <figure className="stack tight">
          <h2>{title}</h2>
          <div className="framed" style={{ height: 480 }}>{run.isPending ? <Loading height={480} /> : <CityMap workspace={ws.id} bbox={box ?? ws.bbox} layers={backdrop} label={title} result={geo} tell={tell} />}</div>
          <figcaption className="stack tight">{geo && <Legend geo={geo} />}<span className="small muted">{geo?.title === 'far_share' ? t('overview.legend', { minutes }) : t('overview.map')}</span></figcaption>
        </figure>
        <section className="stack">
          <div className="stack tight"><h2>{t('overview.farTitle')}</h2><p className="muted">{t('overview.farText', { minutes })}</p></div>
          <ul className="choices">
            {far.map((x) => (
              <li key={x.category}><button type="button" aria-pressed={x.category === shown?.category} onClick={() => choose(x.category)}>
                <span>{t(`far.${x.category}`)}</span>
                <strong>{t(x.people ? 'overview.people' : 'overview.buildings', { n: f.number(x.count >= 10_000 ? Math.round(x.count / 1000) * 1000 : x.count) })}</strong>
                <i aria-hidden="true"><b style={{ width: `${x.share}%` }} /></i>
                <small>{t(x.people ? 'overview.ofPeople' : 'overview.ofBuildings', { share: f.quantity(Math.round(x.share), 'count') })}</small>
              </button></li>
            ))}
          </ul>
          {shown && PLACES_FOR.includes(shown.category) && can('analysis.run') && <Link className="btn" href={`${base}/mobility?kind=site_search&for=${shown.category}`}>{t(`overview.where_${shown.category}`)}</Link>}
        </section>
      </div>
      <details>
        <summary>{t('overview.allFigures')}</summary>
        <div className="stack" style={{ gap: 24 }}>
          {city && <p className="muted">{t('overview.within', { name: city })}</p>}
          <dl className="kpis">{data.metrics.filter((m) => m.value !== null && m.kind !== 'assumption').map((m) => { const [n, u] = f.parts(m.value!, m.unit); return <div className="kpi" key={m.key}><dt>{m.label}</dt><dd>{n}<small>{u}</small></dd></div> })}</dl>
          {data.tables.slice(0, 1).map((x) => <section key={x.key} className="stack tight"><h2>{x.title}</h2><ResultTable table={x} /></section>)}
          <section className="stack tight"><h2>{t('result.sources')}</h2><Sources sources={data.sources} /></section>
          <p><Link className="link" href={`${base}/analyses/${data.id}`}>{t('overview.openResult')}</Link></p>
        </div>
      </details>
    </>
  )
}

export function Overview() {
  const t = useTranslations()
  const f = useFormat()
  const can = useCan()
  const ws = useWorkspace().data!
  const base = `/w/${ws.id}`
  const data = useWs<OverviewData>('/overview', { every: (d) => (d?.running.length ? 1500 : false) })
  const scenarios = useScenarios()
  const run = useWrite<void, Run>((_, b) => api(`${b}/analyses`, { body: { kind: 'district_overview', } }), ['overview', 'jobs'])
  return (
    <div className="page">
      <PageHead title={ws.name} text={ws.description ?? f.place(ws)}>
        <Link className="btn" href={`${base}/map`}>{t('overview.openMap')}</Link>
        {can('scenario.edit') && <Link className="btn primary" href={`${base}/scenarios`}>{t('overview.plan')}</Link>}
      </PageHead>
      <Load of={data} height={480}>
        {(d) => (
          <>
            {d.counts.datasets === 0 && !d.running.length ? (
              <Empty title={t('overview.noData')} action={can('data.edit') && <Link className="btn primary" href={`${base}/data`}>{t('overview.addData')}</Link>}>{t('overview.noDataText')}</Empty>
            ) : d.latest.district_overview ? <Indicators key={d.latest.district_overview.id} data={d.latest.district_overview} city={d.city?.name} />
              : d.running.length ? <div className="panel stack" role="status"><h2>{t('overview.working')}</h2>{d.running.map((j) => <div key={j.id} className="stack tight"><span>{t(`jobs.${j.kind}`)}{j.kind !== 'analysis' && j.name ? `: ${j.name}` : ''}</span><Progress value={j.progress} label={t(`status.${j.status}`)} /></div>)}</div>
                : <Empty title={t('overview.notCalculated')} action={can('analysis.run') && <Button tone="primary" disabled={run.isPending} onClick={() => run.mutate()}>{t('overview.calculate')}</Button>}>{t('overview.notCalculatedText')}</Empty>}
            <ErrorNote error={run.error} />
            <div className="cols">
              <section className="stack">
                <div className="row between"><h2>{t('nav.scenarios')}</h2><Link className="link" href={`${base}/scenarios`}>{t('common.all')}</Link></div>
                {scenarios.data?.items.length ? (
                  <ul className="list">{scenarios.data.items.slice(0, 4).map((s) => <li key={s.id} className="row between"><Link className="link clip" href={`${base}/scenarios/${s.id}`}>{s.name}</Link><span className="row small muted">{s.versions[0].draft && <Pill>{t('scenario.draft')}</Pill>}{t('scenario.changesN', { n: s.versions[0].changes })}</span></li>)}</ul>
                ) : <p className="muted">{t('scenario.none')}</p>}
                <p className="small muted">{t('overview.size', { datasets: d.counts.datasets, features: d.counts.features })}{d.data_dates[1] && ` ${t(d.data_dates[0] === d.data_dates[1] ? 'overview.date' : 'overview.dates', { from: f.day(d.data_dates[0]), to: f.day(d.data_dates[1]) })}`}</p>
              </section>
              <section className="stack"><h2>{t('activity.title')}</h2><ActivityList items={d.activity} /></section>
            </div>
          </>
        )}
      </Load>
    </div>
  )
}
