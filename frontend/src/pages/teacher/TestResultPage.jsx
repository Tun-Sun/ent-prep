import { useState, useEffect } from 'react'
import { useParams } from 'react-router-dom'
import { testsAPI } from '../../api'
import ResultView from '../../components/ResultView'

export default function TestResultPage() {
  const { sessionId } = useParams()
  const [result, setResult] = useState(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    setLoading(true)
    testsAPI.teacherResult(sessionId)
      .then(res => setResult(res.data))
      .catch(() => {})
      .finally(() => setLoading(false))
  }, [sessionId])

  if (loading) return <div className="text-center mt-8"><div className="spinner"></div></div>
  if (!result) return <div className="alert alert-error">Не удалось загрузить результат</div>

  return <ResultView result={result} sessionId={sessionId} viewerRole="teacher" />
}
