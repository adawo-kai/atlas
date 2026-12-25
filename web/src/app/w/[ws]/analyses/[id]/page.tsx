import type { Metadata } from 'next'
import { getTranslations } from 'next-intl/server'
import { Suspense } from 'react'
import { AnalysisPage } from '@/components/screens/analysis'

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations())('nav.urban') }
}

export default function Page() {
  return <Suspense><AnalysisPage /></Suspense>
}
