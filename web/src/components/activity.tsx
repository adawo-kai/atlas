'use client'
import { useTranslations } from 'next-intl'
import { useFormat } from '@/lib/format'
import type { Activity } from '@/lib/types'

export function ActivityList({ items }: { items: Activity[] }) {
  const t = useTranslations()
  const f = useFormat()
  if (!items.length) return <p className="muted">{t('activity.empty')}</p>
  return (
    <ul className="list">
      {items.map((a) => {
        const key = a.action.replaceAll('.', '_')
        const kind = String(a.data.kind ?? '')
        const name = String(a.data.name ?? a.data.email ?? '') || (t.has(`analysis.${kind}`) ? t(`analysis.${kind}`) : '')
        return <li key={a.id} className="row between top"><span><strong style={{ fontWeight: 500 }}>{a.user ?? t('activity.system')}</strong> {t.has(`activity.${key}`) ? t(`activity.${key}`) : a.action}{name && <> <span className="muted">{name}</span></>}</span><time className="small muted" style={{ whiteSpace: 'nowrap' }} dateTime={a.created_at}>{f.time(a.created_at)}</time></li>
      })}
    </ul>
  )
}
