import type { Metadata } from 'next'
import { getTranslations } from 'next-intl/server'
import { Suspense } from 'react'
import { Explorer } from '@/components/screens/explorer'

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations())('nav.map') }
}

export default function Page() {
  return <Suspense><Explorer /></Suspense>
}
