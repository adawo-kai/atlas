'use client'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslations } from 'next-intl'
import Link from 'next/link'
import { usePathname, useRouter } from 'next/navigation'
import { useEffect, type ReactNode } from 'react'
import { api, ApiError } from '@/lib/api'
import { useFormat } from '@/lib/format'
import { useMe, useWorkspace, useWs } from '@/lib/hooks'
import type { Job, List, Workspace } from '@/lib/types'
import { Icon, Mark, type IconName } from './icons'
import { Button, Empty, ErrorNote, Loading, Menu, Progress } from './ui'

const NAV: ([string, IconName] | null)[] = [['overview', 'overview'], ['map', 'map'], ['data', 'data'], null, ['urban', 'urban'], ['mobility', 'mobility'], ['environment', 'environment'], null, ['scenarios', 'scenarios'], ['history', 'history'], ['copilot', 'copilot'], ['reports', 'reports'], null, ['team', 'team'], ['settings', 'settings']]

export function setLocale(locale: string) {
  document.cookie = `locale=${locale}; path=/; max-age=31536000; samesite=lax${window.location.protocol === 'https:' ? '; secure' : ''}`
}

function Nav({ base, onGo }: { base: string; onGo?: () => void }) {
  const t = useTranslations()
  const path = usePathname()
  return NAV.map((item, i) => item === null ? <hr key={i} /> : (
    <Link key={item[0]} href={`${base}/${item[0]}`} className="nav" aria-current={path.startsWith(`${base}/${item[0]}`) ? 'page' : undefined} onClick={onGo}>
      <Icon name={item[1]} />{t(`nav.${item[0]}`)}
    </Link>
  ))
}

interface Note { id: string; code: string; data: Record<string, string>; read: boolean; workspace_id: string | null; created_at: string }
function Notifications({ unread }: { unread: number }) {
  const t = useTranslations()
  const f = useFormat()
  const client = useQueryClient()
  const list = useQuery({ queryKey: ['notifications', unread], queryFn: () => api<List<Note>>('/notifications') })
  const read = useMutation({ mutationFn: () => api('/notifications/read', { method: 'POST' }), onSuccess: () => client.invalidateQueries({ queryKey: ['me'] }) })
  const { mutate } = read
  useEffect(() => { if (unread) return () => mutate() }, [unread, mutate])
  if (!list.data) return <Loading height={60} />
  if (!list.data.items.length) return <p className="muted" style={{ padding: 10 }}>{t('notes.empty')}</p>
  return list.data.items.slice(0, 20).map((n) => {
    const text = t.has(`notes.${n.code}`) ? t(`notes.${n.code}`, { name: n.data.name ?? '', by: n.data.by ?? '' }) : n.code
    return n.workspace_id ? <Link key={n.id} className="item" href={`/w/${n.workspace_id}/overview`}><span>{text}<br /><span className="small muted">{f.time(n.created_at)}</span></span></Link> : <div key={n.id} className="item">{text}</div>
  })
}

export function UserMenu() {
  const t = useTranslations()
  const me = useMe()
  const router = useRouter()
  const client = useQueryClient()
  const out = useMutation({ mutationFn: () => api('/auth/logout', { method: 'POST' }), onSettled: () => { client.clear(); router.replace('/login') } })
  if (!me.data) return null
  return (
    <>
      <Menu label={t('notes.title')} icon="bell" align="right" badge={me.data.unread}>{() => <Notifications unread={me.data.unread} />}</Menu>
      <Menu label={me.data.user.name} icon="user" align="right">
        {(close) => (
          <>
            <div style={{ padding: '6px 10px 10px' }}><strong>{me.data.user.name}</strong><br /><span className="muted small">{me.data.user.email}</span></div>
            <Link className="item" href="/w" onClick={close}>{t('nav.workspaces')}</Link>
            <button className="item" onClick={() => out.mutate()}>{t('auth.logout')}</button>
          </>
        )}
      </Menu>
    </>
  )
}

function Running() {
  const t = useTranslations()
  const f = useFormat()
  const jobs = useWs<List<Job>>('/jobs?limit=12', { every: (d) => (d?.items.some((j) => j.status === 'queued' || j.status === 'running') ? 1500 : 20_000) })
  const active = jobs.data?.items.filter((j) => j.status === 'queued' || j.status === 'running') ?? []
  if (!active.length) return null
  return (
    <Menu label={t('jobs.running', { n: active.length })} text={<><span className="wide">{t('jobs.running', { n: active.length })}</span><span className="phone-only">{active.length}</span></>} align="right">
      {() => active.map((j) => (
        <div key={j.id} className="item" style={{ display: 'grid', gap: 6 }}>
          <span>{t.has(`jobs.${j.kind}`) ? t(`jobs.${j.kind}`) : j.kind}{j.kind !== 'analysis' && j.name ? `: ${j.name}` : ''} <span className="muted small">{f.time(j.created_at)}</span></span>
          <Progress value={j.progress} label={t(`status.${j.status}`)} />
        </div>
      ))}
    </Menu>
  )
}

export function Shell({ id, children }: { id: string; children: ReactNode }) {
  const t = useTranslations()
  const me = useMe()
  const ws = useWorkspace()
  const path = usePathname()
  const router = useRouter()
  const base = `/w/${id}`
  const signedOut = me.error instanceof ApiError && me.error.status === 401
  useEffect(() => { if (signedOut) router.replace(`/login?next=${encodeURIComponent(path)}`) }, [signedOut, router, path])
  const others = useQuery({ queryKey: ['workspaces', ws.data?.org_id], queryFn: () => api<{ items: Workspace[] }>(`/organizations/${ws.data!.org_id}/workspaces`), enabled: !!ws.data })
  const full = /\/(map|copilot)$/.test(path) || /\/scenarios\/[^/]+$/.test(path)
  const missing = ws.error instanceof ApiError && ws.error.status === 404
  return (
    <div className="app">
      <a className="skip" href="#content">{t('nav.skip')}</a>
      <Link className="brand" href="/w"><Mark />ATLAS</Link>
      <header className="topbar">
        <Menu label={t('nav.menu')} icon="menu" className="menu-button">{(close) => <nav aria-label={t('nav.menu')}><Nav base={base} onGo={close} /></nav>}</Menu>
        {ws.data && (
          <Menu label={t('nav.workspaces')} text={ws.data.name}>
            {(close) => (
              <>
                {others.data?.items.map((w) => <Link key={w.id} className="item" href={`/w/${w.id}/overview`} onClick={close} aria-current={w.id === id ? 'true' : undefined}><span className="clip">{w.name}</span>{w.id === id && <Icon name="check" />}</Link>)}
                <Link className="item muted" href="/w" onClick={close}>{t('nav.allWorkspaces')}</Link>
              </>
            )}
          </Menu>
        )}
        {ws.data?.is_demo && <span className="pill warning wide">{t('ws.demo')}</span>}
        <span className="grow" />
        <Running />
        <UserMenu />
      </header>
      <nav className="side" aria-label={t('nav.main')}><Nav base={base} /></nav>
      <main id="content" className={`sheet ${full ? 'full' : ''}`} tabIndex={-1}>
        {missing ? <div className="page"><Empty title={t('ws.missing')} action={<Link className="btn" href="/w">{t('nav.allWorkspaces')}</Link>}>{t('ws.missingText')}</Empty></div>
          : ws.error && !signedOut ? <div className="page"><ErrorNote error={ws.error} retry={() => void ws.refetch()} /></div>
            : ws.data && me.data ? children : <div className="page"><Loading height={28} /><Loading height={320} /></div>}
      </main>
    </div>
  )
}

export const PageHead = ({ title, text, children }: { title: string; text?: ReactNode; children?: ReactNode }) => (
  <header className="head">
    <div><h1>{title}</h1>{text && <p>{text}</p>}</div>
    {children && <div className="row wrap">{children}</div>}
  </header>
)
export { Button }
