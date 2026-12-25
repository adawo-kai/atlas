import type { Metadata } from 'next'
import { getTranslations } from 'next-intl/server'
import { Suspense } from 'react'
import { Copilot } from '@/components/screens/copilot'

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations())('nav.copilot') }
}

export default function Page() {
  return <Suspense><Copilot /></Suspense>
}
