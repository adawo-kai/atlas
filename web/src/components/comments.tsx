'use client'
import { useTranslations } from 'next-intl'
import { useState } from 'react'
import { api, query } from '@/lib/api'
import { useFormat } from '@/lib/format'
import { useCan, useWrite, useWs } from '@/lib/hooks'
import type { Comment, List } from '@/lib/types'
import { Area, Button, ErrorNote, Load } from './ui'

export function Comments({ type, id, all }: { type: string; id: string; all?: boolean }) {
  const t = useTranslations()
  const f = useFormat()
  const can = useCan()
  const [text, setText] = useState('')
  const list = useWs<List<Comment>>(`/comments${all ? '?limit=100' : query({ subject_type: type, subject_id: id })}`)
  const add = useWrite<void>((_, b) => api(`${b}/comments`, { body: { subject_type: type, subject_id: id, body: text } }), ['comments', 'activity'], () => setText(''))
  const remove = useWrite<string>((x, b) => api(`${b}/comments/${x}`, { method: 'DELETE' }), ['comments'])
  return (
    <section className="stack">
      <h2>{t('comments.title')}</h2>
      {can('comment') && (
        <form className="stack tight" onSubmit={(e) => { e.preventDefault(); if (text.trim()) add.mutate() }}>
          <Area label={t('comments.new')} value={text} maxLength={4000} onChange={(e) => setText(e.target.value)} />
          <div><Button type="submit" disabled={!text.trim() || add.isPending}>{t('comments.send')}</Button></div>
          <ErrorNote error={add.error ?? remove.error} />
        </form>
      )}
      <Load of={list} height={80}>
        {(d) => d.items.length ? <ul className="list">{d.items.map((c) => <li key={c.id}><div className="row between small muted"><span>{c.author ?? t('activity.system')}{all && c.subject_type !== 'workspace' ? ` · ${t(`comments.on_${c.subject_type}`)}` : ''} · {f.time(c.created_at)}</span>{(c.mine || can('workspace.manage')) && <button className="link small" onClick={() => remove.mutate(c.id)}>{t('common.delete')}</button>}</div><p className="prewrap">{c.body}</p></li>)}</ul> : <p className="muted">{t('comments.none')}</p>}
      </Load>
    </section>
  )
}
