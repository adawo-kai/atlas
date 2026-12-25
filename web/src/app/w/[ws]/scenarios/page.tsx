import type { Metadata } from 'next'
import { getTranslations } from 'next-intl/server'
import { Suspense } from 'react'
import { Scenarios } from '@/components/screens/scenarios'

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations())('nav.scenarios') }
}

export default function Page() {
  return <Suspense><Scenarios /></Suspense>
}
