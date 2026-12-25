'use client'
import { useTranslations } from 'next-intl'
import { Button } from '@/components/ui'

export default function Failure({ reset }: { error: Error; reset: () => void }) {
  const t = useTranslations()
  return <main className="centre"><h1>{t('common.crashed')}</h1><p>{t('common.crashedText')}</p><div><Button tone="primary" onClick={reset}>{t('common.retry')}</Button></div></main>
}
