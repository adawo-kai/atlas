'use client'
import { useTranslations } from 'next-intl'
import Link from 'next/link'
import { useParams, useRouter } from 'next/navigation'
import { useState } from 'react'
import { api, download } from '@/lib/api'
import { useFormat } from '@/lib/format'
import { useCan, useErrorText, useWorkspace, useWrite, useWs } from '@/lib/hooks'
import type { Report, ReportView } from '@/lib/types'
import { Comments } from '../comments'
import { PageHead } from '../shell'
import { Button, Confirm, Dialog, ErrorNote, Input, Load, Menu, Pill, Progress, useToast } from '../ui'

function Paper({ v }: { v: ReportView }) {
  const t = useTranslations()
  const ws = useWorkspace().data!
  return (
    <article className="paper" data-testid="report">
      <section className="stack tight">
        <p className="muted">{[v.workspace, v.area, v.area_size, v.generated].filter(Boolean).join(' · ')}</p>
        {v.scenario && <p className="note warning"><strong>{v.scenario_text}.</strong> {t('result.hypothetical')}</p>}
        {v.summary.length > 0 && <><h2>{t('report.summary')}</h2><ul className="bullets finding">{v.summary.map((x) => <li key={x}>{x}</li>)}</ul></>}
      </section>
      {v.sections.map((s) => (
        <section key={s.run_id ?? s.title} className="stack">
          <div><h2>{s.title}</h2><p className="muted">{s.question}</p></div>
          {s.metrics.length > 0 && <div className="table"><table className="compact"><tbody>{s.metrics.map((m) => <tr key={m.label}><td>{m.label}</td><td className="right">{m.value}</td><td className="right muted small">{m.kind}</td></tr>)}</tbody></table></div>}
          {s.map && (
            <figure className="stack tight">
              {/* An SVG inside <img> cannot run scripts or load anything. */}
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img alt={s.map.title} src={`data:image/svg+xml;charset=utf-8,${encodeURIComponent(s.map.svg)}`} />
              <figcaption className="legend">{s.map.legend.map(([color, label]) => <span key={label}><i style={{ background: color }} />{label}</span>)}</figcaption>
            </figure>
          )}
          {s.charts.map((c) => <figure key={c.title} className="stack tight"><figcaption><h3>{c.title}</h3></figcaption><ul className="bars">{c.rows.map((x) => <li key={x.label}><span>{x.label}</span><span className="num">{x.text}</span><div><i style={{ width: `${x.share}%` }} /></div></li>)}</ul></figure>)}
          {s.tables.map((x) => <div key={x.title} className="stack tight"><h3>{x.title}</h3><div className="table"><table className="compact"><thead><tr>{x.columns.map((c) => <th key={c.label} scope="col" className={c.number ? 'right' : ''}>{c.label}</th>)}</tr></thead><tbody>{x.rows.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j} className={x.columns[j].number ? 'right' : ''}>{c}</td>)}</tr>)}</tbody></table></div></div>)}
          <details><summary>{t('result.method')}</summary>
            <div className="stack tight"><p>{s.method}</p>
              {s.assumptions.length > 0 && <><h3>{t('result.assumptions')}</h3><ul className="bullets">{s.assumptions.map((a) => <li key={a}>{a}</li>)}</ul></>}
              {s.completeness.length > 0 && <><h3>{t('result.completeness')}</h3><ul className="bullets">{s.completeness.map((c) => <li key={c}>{c}</li>)}</ul></>}
              {s.run_id ? <Link className="link" href={`/w/${ws.id}/analyses/${s.run_id}`}>{t('overview.openResult')}</Link> : <Link className="link" href={`/w/${ws.id}/data?tab=quality`}>{t('quality.title')}</Link>}
            </div>
          </details>
        </section>
      ))}
      {v.skipped.length > 0 && <section className="stack tight"><h2>{t('report.skipped')}</h2><ul className="bullets">{v.skipped.map((x) => <li key={x}>{x}</li>)}</ul></section>}
      <section className="stack tight"><h2>{t('result.limitations')}</h2><ul className="bullets">{v.limitations.map((x) => <li key={x}>{x}</li>)}</ul></section>
      <section className="stack tight"><h2>{t('result.sources')}</h2><ul className="list">{v.sources.map((s) => <li key={`${s.name}${s.version}`}><strong style={{ fontWeight: 500 }}>{s.name}</strong>{s.synthetic && <> <Pill tone="warning">{t('data.synthetic')}</Pill></>}<div className="small muted">{[s.provider, s.date, t('data.versionN', { n: s.version }), s.license, s.objects, s.attribution].filter(Boolean).join(' · ')}</div></li>)}</ul></section>
    </article>
  )
}

export function ReportPage() {
  const t = useTranslations()
  const f = useFormat()
  const can = useCan()
  const say = useToast()
  const text = useErrorText()
  const router = useRouter()
  const ws = useWorkspace().data!
  const { id } = useParams<{ id: string }>()
  const [open, setOpen] = useState<'rename' | 'delete' | null>(null)
  const report = useWs<Report & { view: ReportView | null }>(`/reports/${id}`, { every: (r) => (r && (r.status === 'queued' || r.status === 'running') ? 1000 : false) })
  const rename = useWrite<string>((title, b) => api(`${b}/reports/${id}`, { method: 'PATCH', body: { title } }), ['reports'], () => setOpen(null))
  const remove = useWrite<void>((_, b) => api(`${b}/reports/${id}`, { method: 'DELETE' }), ['reports'], () => router.replace(`/w/${ws.id}/reports`))
  const save = (fmt: string) => download(`/workspaces/${ws.id}/reports/${id}/export/${fmt}`, `atlas-report.${fmt}`).catch((e) => say(text(e), true))
  return (
    <div className="page">
      <Load of={report} height={600}>
        {(r) => (
          <>
            <PageHead title={r.title} text={[t(`report.${r.kind}`), r.created_by, f.time(r.created_at)].filter(Boolean).join(' · ')}>
              {r.view && <><Button tone="primary" icon="download" onClick={() => void save('pdf')}>PDF</Button><Menu label={t('report.formats')} text={t('report.formats')} align="right">{(close) => (r.kind === 'data_quality' ? (['html', 'csv'] as const) : (['html', 'csv', 'geojson'] as const)).map((x) => <button key={x} className="item" onClick={() => { close(); void save(x) }}>{t(`report.as_${x}`)}</button>)}</Menu></>}
              {can('report.write') && <Menu label={t('common.more')} icon="more" align="right">{(close) => <><button className="item" onClick={() => { close(); setOpen('rename') }}>{t('scenario.rename')}</button><button className="item down" onClick={() => { close(); setOpen('delete') }}>{t('report.delete')}</button></>}</Menu>}
            </PageHead>
            {(r.status === 'queued' || r.status === 'running') && <div className="panel stack" role="status"><h2>{t('report.building')}</h2><Progress value={r.progress ?? 5} label={t('status.running')} /><p className="muted">{r.step && t.has(`analysis.${r.step}`) ? t(`analysis.${r.step}`) : t('report.buildingText')}</p></div>}
            {r.status === 'failed' && <div className="note negative" role="alert">{r.error}</div>}
            {r.view && <Paper v={r.view} />}
            {r.view && <div className="paper"><Comments type="report" id={id} /></div>}
            {open === 'rename' && <Dialog title={t('scenario.rename')} onClose={() => setOpen(null)}><form className="stack" onSubmit={(e) => { e.preventDefault(); rename.mutate(String(new FormData(e.currentTarget).get('title')).trim()) }}><Input label={t('report.title')} name="title" required maxLength={200} defaultValue={r.title} autoFocus /><ErrorNote error={rename.error} /><div className="foot"><Button onClick={() => setOpen(null)}>{t('common.cancel')}</Button><Button type="submit" tone="primary" disabled={rename.isPending}>{t('common.save')}</Button></div></form></Dialog>}
            {open === 'delete' && <Confirm title={t('report.delete')} text={t('report.deleteText')} action={t('common.delete')} pending={remove.isPending} error={remove.error} onConfirm={() => remove.mutate()} onClose={() => setOpen(null)} />}
          </>
        )}
      </Load>
    </div>
  )
}
