import type { Metadata } from 'next'
import { getTranslations } from 'next-intl/server'
import { Suspense } from 'react'
import { Settings } from '@/components/screens/settings'

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations())('nav.settings') }
}

export default function Page() {
  return <Suspense><Settings /></Suspense>
}
