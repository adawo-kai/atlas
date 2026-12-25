import type { Metadata } from 'next'
import { getTranslations } from 'next-intl/server'
import { Suspense } from 'react'
import { Start } from '@/components/screens/start'

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations())('start.title') }
}

export default function Page() {
  return <Suspense><Start /></Suspense>
}
