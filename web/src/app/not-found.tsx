import { getTranslations } from 'next-intl/server'
import Link from 'next/link'

export default async function NotFound() {
  const t = await getTranslations()
  return <main className="centre"><h1>{t('common.notFound')}</h1><p>{t('common.notFoundText')}</p><div><Link className="btn" href="/w">{t('nav.workspaces')}</Link></div></main>
}
