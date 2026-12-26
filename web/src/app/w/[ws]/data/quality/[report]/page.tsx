import type { Metadata } from 'next'
import { getTranslations } from 'next-intl/server'
import { Suspense } from 'react'
import { QualityReportPage } from '@/components/screens/quality'

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations())('quality.title') }
}

export default function Page() {
  return <Suspense><QualityReportPage /></Suspense>
}
