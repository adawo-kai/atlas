'use client'
import { useTranslations } from 'next-intl'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { useState } from 'react'
import { api } from '@/lib/api'
import { useFormat } from '@/lib/format'
import { useCan, useScenarios, useWorkspace, useWrite } from '@/lib/hooks'
import type { Scenario } from '@/lib/types'
import { PageHead } from '../shell'
import { Area, Button, Dialog, Empty, ErrorNote, Input, Load, Pill } from '../ui'

export function Scenarios() {
  const t = useTranslations()
  const f = useFormat()
  const can = useCan()
  const router = useRouter()
  const ws = useWorkspace().data!
  const list = useScenarios()
  const [creating, setCreating] = useState(false)
  const [name, setName] = useState('')
  const [text, setText] = useState('')
  const create = useWrite<void, Scenario>((_, b) => api(`${b}/scenarios`, { body: { name: name.trim(), description: text.trim() || null } }), ['scenarios'], (s) => router.push(`/w/${ws.id}/scenarios/${s.id}`))
  const button = can('scenario.edit') && <Button tone="primary" icon="plus" onClick={() => setCreating(true)}>{t('scenario.new')}</Button>
  return (
    <div className="page">
      <PageHead title={t('nav.scenarios')} text={t('scenario.text')}>{button}</PageHead>
      <Load of={list} height={280}>
        {(d) => d.items.length ? (
          <div className="table">
            <table>
              <thead><tr><th scope="col">{t('common.name')}</th><th scope="col">{t('scenario.version')}</th><th scope="col" className="right">{t('scenario.changes')}</th><th scope="col">{t('scenario.author')}</th><th scope="col">{t('scenario.updated')}</th></tr></thead>
              <tbody>{d.items.map((s) => { const v = s.versions[0]; return <tr key={s.id}><td><Link className="link" href={`/w/${ws.id}/scenarios/${s.id}`}>{s.name}</Link>{s.description && <div className="small muted">{s.description}</div>}</td><td style={{ whiteSpace: 'nowrap' }}>{v.number} {v.draft ? <Pill>{t('scenario.draft')}</Pill> : <Pill tone="positive">{t('scenario.saved')}</Pill>}</td><td className="right">{v.changes}</td><td>{s.created_by ?? '–'}</td><td style={{ whiteSpace: 'nowrap' }}>{f.time(s.updated_at)}</td></tr> })}</tbody>
            </table>
          </div>
        ) : <Empty title={t('scenario.none')} action={button}>{t('scenario.noneText')}</Empty>}
      </Load>
      {creating && (
        <Dialog title={t('scenario.new')} onClose={() => setCreating(false)}>
          <form className="stack" onSubmit={(e) => { e.preventDefault(); create.mutate() }}>
            <Input label={t('common.name')} required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} autoFocus />
            <Area label={t('scenario.goal')} hint={t('scenario.goalHint')} maxLength={4000} value={text} onChange={(e) => setText(e.target.value)} />
            <ErrorNote error={create.error} />
            <div className="foot"><Button onClick={() => setCreating(false)}>{t('common.cancel')}</Button><Button type="submit" tone="primary" disabled={!name.trim() || create.isPending}>{t('common.create')}</Button></div>
          </form>
        </Dialog>
      )}
    </div>
  )
}
