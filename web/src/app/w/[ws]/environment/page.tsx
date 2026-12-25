import type { Metadata } from 'next'
import { getTranslations } from 'next-intl/server'
import { Suspense } from 'react'
import { Workbench } from '@/components/workbench'

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations())('nav.environment') }
}

export default function Page() {
  return <Suspense><Workbench group="environment" /></Suspense>
}
