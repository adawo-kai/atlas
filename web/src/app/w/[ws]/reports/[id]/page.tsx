import type { Metadata } from 'next'
import { getTranslations } from 'next-intl/server'
import { Suspense } from 'react'
import { ReportPage } from '@/components/screens/report'

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations())('nav.reports') }
}

export default function Page() {
  return <Suspense><ReportPage /></Suspense>
}
