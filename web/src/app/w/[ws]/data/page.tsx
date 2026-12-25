import type { Metadata } from 'next'
import { getTranslations } from 'next-intl/server'
import { Suspense } from 'react'
import { DataCenter } from '@/components/screens/data'

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations())('nav.data') }
}

export default function Page() {
  return <Suspense><DataCenter /></Suspense>
}
