'use client'
import { useTranslations } from 'next-intl'
import Link from 'next/link'
import { useState } from 'react'
import { api } from '@/lib/api'
import { useFormat } from '@/lib/format'
import { useCan, useDatasets, useRuns, useWorkspace, useWrite } from '@/lib/hooks'
import type { AreaSpec, Dataset, Run } from '@/lib/types'
import { RunView } from '../result'
import { PageHead } from '../shell'
import { AreaPicker } from '../workbench'
import { Button, Empty, ErrorNote, Load, Select } from '../ui'

function Compare({ sets }: { sets: Dataset[] }) {
  const t = useTranslations()
  const f = useFormat()
  const can = useCan()
  const [setId, setSetId] = useState((sets.find((d) => d.category === 'building') ?? sets[0]).id)
  const dataset = sets.find((d) => d.id === setId)!
  const dated = dataset.versions.filter((v) => v.observed_on).sort((a, b) => a.observed_on!.localeCompare(b.observed_on!))
  const [from, setFrom] = useState<string | null>(null)
  const [to, setTo] = useState<string | null>(null)
  const [area, setArea] = useState<AreaSpec>({ type: 'workspace' })
  const [chosen, setChosen] = useState<string | null>(null)
  const older = dated.find((v) => v.id === from) ?? dated[0], newer = dated.find((v) => v.id === to) ?? dated.at(-1)!
  const runs = useRuns('kind=temporal_change&limit=30')
  const mine = (runs.data?.items ?? []).filter((r) => r.params.dataset_id === setId)
  const start = useWrite<void, Run>((_, b) => api(`${b}/analyses`, { body: { kind: 'temporal_change', params: { dataset_id: setId, from_version: older.id, to_version: newer.id, area } } }), ['analyses', 'jobs'], (r) => setChosen(r.id))
  const id = chosen ?? mine[0]?.id ?? null
  const options = dated.map((v) => [v.id, `${f.day(v.observed_on)} (${f.number(v.feature_count)})`] as [string, string])
  return (
    <div className="cols form">
      <form className="panel stack" onSubmit={(e) => { e.preventDefault(); start.mutate() }}>
        <Select label={t('data.dataset')} options={sets.map((d) => [d.id, d.name])} value={setId} onChange={(e) => { setSetId(e.target.value); setFrom(null); setTo(null); setChosen(null) }} />
        <Select label={t('history.from')} options={options} value={older.id} onChange={(e) => setFrom(e.target.value)} />
        <Select label={t('history.to')} options={options} value={newer.id} onChange={(e) => setTo(e.target.value)} />
        <AreaPicker value={area} onChange={setArea} />
        <p className="small muted">{t('history.warning')}</p>
        <ErrorNote error={start.error} />
        {can('analysis.run') && <Button type="submit" tone="primary" disabled={start.isPending || older.id === newer.id}>{t('history.compare')}</Button>}
      </form>
      {id ? <RunView key={id} id={id} /> : <Empty title={t('history.none')}>{t('history.noneText')}</Empty>}
    </div>
  )
}

export function History() {
  const t = useTranslations()
  const ws = useWorkspace().data!
  const datasets = useDatasets()
  return (
    <div className="page">
      <PageHead title={t('nav.history')} text={t('history.text')} />
      <Load of={datasets} height={400}>
        {(d) => {
          const sets = d.items.filter((x) => new Set(x.versions.filter((v) => v.observed_on).map((v) => v.observed_on)).size > 1)
          return sets.length ? <Compare sets={sets} /> : <Empty title={t('history.noVersions')} action={<Link className="btn" href={`/w/${ws.id}/data`}>{t('nav.data')}</Link>}>{t('history.noVersionsText')}</Empty>
        }}
      </Load>
    </div>
  )
}
