'use client'
import { useTranslations } from 'next-intl'
import Link from 'next/link'
import { useMemo } from 'react'
import { api } from '@/lib/api'
import { useFormat } from '@/lib/format'
import { useCan, useLayers, useRun, useScenarios, useWorkspace, useWrite, useWs } from '@/lib/hooks'
import type { Activity, Job, Metric, Run, Source, Table } from '@/lib/types'
import { ActivityList } from '../activity'
import { CityMap } from '../map'
import { Legend, ResultTable, Sources } from '../result'
import { PageHead } from '../shell'
import { Button, Empty, ErrorNote, Load, Pill, Progress } from '../ui'

interface Latest { id: string; created_at: string; metrics: Metric[]; tables: Table[]; sources: Source[] }
interface OverviewData {
  counts: { datasets: number; scenarios: number; reports: number; analyses: number; features: number }; data_dates: [string | null, string | null]; latest: Record<string, Latest>; city: { id: string; name: string } | null
  running: { id: string; kind: string; status: Job['status']; progress: number; name: string | null }[]; activity: Activity[]
}
const SHOWN = ['access_all_share', 'green_share', 'building_coverage', 'building_count', 'park_count', 'classified_share']

function Indicators({ data, city }: { data: Latest; city?: string }) {
  const t = useTranslations()
  const f = useFormat()
  const ws = useWorkspace().data!
  const run = useRun(data.id)
  const layers = useLayers()
  const backdrop = useMemo(() => (layers.data?.items ?? []).filter((l) => l.version_id && ['road', 'water', 'park'].includes(l.category ?? '')).map((l) => ({ ...l, visible: true, opacity: 0.45, filter: null, style: {} })), [layers.data])
  const metrics = SHOWN.map((k) => data.metrics.find((m) => m.key === k)).filter((m): m is Metric => !!m && m.value !== null)
  const base = `/w/${ws.id}`
  const first = run.data?.statements?.[0]
  return (
    <>
      {first && <p className="finding"><strong>{first.text}</strong></p>}
      {city && <p className="muted">{t('overview.within', { name: city })}</p>}
      <dl className="kpis">{metrics.map((m) => { const [n, u] = f.parts(m.value!, m.unit); return <div className="kpi" key={m.key}><dt>{m.label}</dt><dd>{n}<small>{u}</small></dd></div> })}</dl>
      <div className="cols main">
        <figure className="stack tight">
          <h2>{t('overview.map')}</h2>
          <div className="framed" style={{ height: 420 }}><CityMap workspace={ws.id} bbox={ws.bbox} layers={backdrop} label={t('overview.map')} result={run.data?.geo} /></div>
          <figcaption className="row between wrap">{run.data?.geo && <Legend geo={run.data.geo} />}<Link className="link" href={`${base}/analyses/${data.id}`}>{t('overview.openResult')}</Link></figcaption>
        </figure>
        <div className="stack" style={{ gap: 24 }}>
          {data.tables.slice(0, 1).map((x) => <section key={x.key} className="stack tight"><h2>{x.title}</h2><ResultTable table={{ ...x, columns: x.columns.slice(0, 3), rows: x.rows.map((r) => r.slice(0, 3)) }} /></section>)}
          <section className="stack tight"><h2>{t('result.sources')}</h2><Sources sources={data.sources.slice(0, 4)} />{data.sources.length > 4 && <Link className="link" href={`${base}/data`}>{t('overview.allData')}</Link>}</section>
        </div>
      </div>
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
  const run = useWrite<void, Run>((_, b) => api(`${b}/analyses`, { body: { kind: 'district_overview', ...(data.data?.city && { params: { area: { type: 'feature', id: data.data.city.id } } }) } }), ['overview', 'jobs'])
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
