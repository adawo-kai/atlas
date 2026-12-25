'use client'
import { useQuery } from '@tanstack/react-query'
import { useTranslations } from 'next-intl'
import Link from 'next/link'
import { api } from '@/lib/api'
import { useFormat } from '@/lib/format'
import { useMe } from '@/lib/hooks'
import type { Org, Workspace } from '@/lib/types'
import { Empty, Load, Pill } from '../ui'
import { OuterFrame } from './start'

function OrgCities({ org }: { org: Org }) {
  const t = useTranslations()
  const f = useFormat()
  const list = useQuery({ queryKey: ['workspaces', org.id], queryFn: () => api<{ items: Workspace[] }>(`/organizations/${org.id}/workspaces`), refetchInterval: (q) => (q.state.data?.items.some((w) => w.loading_job) ? 2000 : false) })
  const add = org.permissions.includes('workspace.create') && <Link className="btn" href={`/start?org=${org.id}`}>{t('cities.add')}</Link>
  return (
    <section className="stack">
      <div className="row between wrap"><h2>{org.name} <span className="muted" style={{ fontWeight: 400 }}>{t(`role.${org.role}`)}</span></h2>{add}</div>
      <Load of={list} height={140}>
        {(d) => d.items.length ? (
          <div className="cards">{d.items.map((w) => <Link key={w.id} href={`/w/${w.id}/overview`} className="panel"><div className="row between"><h3>{w.name}</h3>{w.is_demo && <Pill tone="warning">{t('ws.demo')}</Pill>}</div><p className="muted">{f.place(w)}</p><p className="small muted">{w.loading_job ? t('cities.loading') : t('overview.size', { datasets: w.datasets ?? 0, features: w.features ?? 0 })}</p><p className="small muted">{t('cities.created', { date: f.day(w.created_at) })}</p></Link>)}</div>
        ) : <Empty title={t('cities.none')} action={add}>{t('cities.noneText')}</Empty>}
      </Load>
    </section>
  )
}

function List() {
  const t = useTranslations()
  const me = useMe().data!
  return (
    <>
      <div className="row between wrap"><h1 style={{ fontSize: 28, lineHeight: '34px', fontWeight: 600 }}>{t('nav.workspaces')}</h1><Link className="link" href="/start?org=new">{t('cities.newOrg')}</Link></div>
      {me.organizations.length ? me.organizations.map((o) => <OrgCities key={o.id} org={o} />) : <Empty title={t('cities.noOrg')} action={<Link className="btn primary" href="/start">{t('start.org')}</Link>}>{t('cities.noOrgText')}</Empty>}
    </>
  )
}
export const Cities = () => <OuterFrame><List /></OuterFrame>
