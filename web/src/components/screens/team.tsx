'use client'
import { useTranslations } from 'next-intl'
import Link from 'next/link'
import { useState } from 'react'
import { api } from '@/lib/api'
import { useErrorText, useWorkspace, useWrite, useWs } from '@/lib/hooks'
import type { Activity, List, Member } from '@/lib/types'
import { ActivityList } from '../activity'
import { Comments } from '../comments'
import { PageHead } from '../shell'
import { Button, Load, Tabs, useToast } from '../ui'

export const ROLES = ['admin', 'planner', 'analyst', 'editor', 'viewer'] as const

function Members() {
  const t = useTranslations()
  const say = useToast()
  const text = useErrorText()
  const ws = useWorkspace().data!
  const manage = ws.role === 'owner' || ws.role === 'admin'
  const members = useWs<{ visibility: string; items: Member[] }>('/members')
  const set = useWrite<{ id: string; role: string }>(({ id, role }, b) => role ? api(`${b}/members/${id}`, { method: 'PUT', body: { role } }) : api(`${b}/members/${id}`, { method: 'DELETE' }), ['members', 'activity'])
  return (
    <Load of={members} height={240}>
      {(d) => (
        <div className="stack">
          <p className="muted">{t(d.visibility === 'org' ? 'team.open' : 'team.restricted')} {manage && <Link className="link" href={`/w/${ws.id}/settings?tab=members`}>{t('team.invite')}</Link>}</p>
          <div className="table">
            <table>
              <thead><tr><th scope="col">{t('common.person')}</th><th scope="col">{t('team.role')}</th><th scope="col">{t('team.may')}</th></tr></thead>
              <tbody>
                {d.items.map((m) => (
                  <tr key={m.user_id}>
                    <td>{m.name}{m.you && <span className="muted"> ({t('team.you')})</span>}</td>
                    <td>{manage && !m.fixed ? (
                      <select className="input" style={{ width: 'auto' }} aria-label={t('team.roleOf', { name: m.name })} value={m.own_role ?? ''} onChange={(e) => set.mutate({ id: m.user_id, role: e.target.value }, { onError: (x) => say(text(x), true) })}>
                        <option value="">{m.access || d.visibility === 'org' ? t('team.asOrg', { role: t(`role.${m.role}`) }) : t('team.noAccess')}</option>
                        {ROLES.map((r) => <option key={r} value={r}>{t(`role.${r}`)}</option>)}
                      </select>
                    ) : t(`role.${m.role}`)}</td>
                    <td className="muted">{m.access === false ? t('team.noAccess') : t(`role.${m.role}_may`)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </Load>
  )
}

function History() {
  const t = useTranslations()
  const [limit, setLimit] = useState(30)
  const list = useWs<List<Activity>>(`/activity?limit=${limit}`)
  return <Load of={list} height={300}>{(d) => <div className="stack"><ActivityList items={d.items} />{d.total > d.items.length && limit < 100 && <div><Button onClick={() => setLimit(100)}>{t('common.showMore')}</Button></div>}</div>}</Load>
}

export function Team() {
  const t = useTranslations()
  const ws = useWorkspace().data!
  const [tab, setTab] = useState<'members' | 'activity' | 'comments'>('members')
  return (
    <div className="page">
      <PageHead title={t('nav.team')} text={t('team.text')} />
      <Tabs label={t('nav.team')} value={tab} onChange={setTab} items={[['members', t('team.members')], ['activity', t('activity.title')], ['comments', t('comments.title')]]} />
      {tab === 'members' ? <Members /> : tab === 'activity' ? <History /> : <Comments type="workspace" id={ws.id} all />}
    </div>
  )
}
