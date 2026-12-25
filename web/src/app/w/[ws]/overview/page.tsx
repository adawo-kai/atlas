import type { Metadata } from 'next'
import { getTranslations } from 'next-intl/server'
import { Suspense } from 'react'
import { Overview } from '@/components/screens/overview'

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations())('nav.overview') }
}

export default function Page() {
  return <Suspense><Overview /></Suspense>
}
