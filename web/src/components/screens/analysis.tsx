'use client'
import { useParams, useRouter } from 'next/navigation'
import { RunView } from '../result'

export function AnalysisPage() {
  const { id, ws } = useParams<{ id: string; ws: string }>()
  const router = useRouter()
  return <div className="page"><RunView id={id} onDeleted={() => router.replace(`/w/${ws}/urban`)} /></div>
}
