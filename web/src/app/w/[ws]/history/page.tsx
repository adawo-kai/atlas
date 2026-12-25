import type { Metadata } from 'next'
import { getTranslations } from 'next-intl/server'
import { Suspense } from 'react'
import { History } from '@/components/screens/history'

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations())('nav.history') }
}

export default function Page() {
  return <Suspense><History /></Suspense>
}
