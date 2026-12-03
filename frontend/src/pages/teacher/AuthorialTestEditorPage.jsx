import { useState, useEffect } from 'react'
import { useParams, useNavigate } from 'react-router-dom'
import { testsAPI } from '../../api'
import {
  QuestionReviewCard,
  ImageLightboxModal,
  getQuestionIssues,
} from '../../components/InlineQuestionEditor'
import { AlertTriangle, HelpCircle } from 'lucide-react'

export default function AuthorialTestEditorPage() {
  const { formId } = useParams()
  const navigate = useNavigate()
  const [testInfo, setTestInfo] = useState(null)
  const [questions, setQuestions] = useState([])
  const [loading, setLoading] = useState(true)
  const [editingId, setEditingId] = useState(null)
  const [onlyIssues, setOnlyIssues] = useState(false)
  const [savedNotes, setSavedNotes] = useState({})
  const [zoomImage, setZoomImage] = useState(null)

  useEffect(() => {
    setLoading(true)
    testsAPI.authorialTestQuestions(formId)
      .then(res => {
        setTestInfo({ subject: res.data.subject, topic: res.data.topic })
        setQuestions(res.data.questions || [])
      })
      .catch(() => alert('Ошибка загрузки'))
      .finally(() => setLoading(false))
  }, [formId])

  const flashSavedNote = (qId, note) => {
    setSavedNotes(prev => ({ ...prev, [qId]: note || 'Сохранено ✓' }))
    setTimeout(() => {
      setSavedNotes(prev => {
        if (!prev[qId]) return prev
        const next = { ...prev }
        delete next[qId]
        return next
      })
    }, 4000)
  }

  const handleSaved = (updated, opts = {}) => {
    setQuestions(prev => prev.map(q => (q.id === updated.id ? { ...q, ...updated } : q)))
    if (opts.message) flashSavedNote(updated.id, opts.message)
    if (!opts.keepOpen) setEditingId(null)
  }

  const handleDeleted = (qId) => {
    setQuestions(prev => prev.filter(q => q.id !== qId))
    if (editingId === qId) setEditingId(null)
  }

  if (loading) return <div className="text-center mt-8"><div className="spinner"></div></div>

  const visible = onlyIssues
    ? questions.filter(q => getQuestionIssues(q).length > 0)
    : questions

  return (
    <div>
      <div className="page-header" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <button className="btn btn-outline btn-sm" onClick={() => navigate(-1)}
            style={{ padding: '8px 14px', fontWeight: 700 }}>← Назад</button>
          <div>
            <h1 className="page-title" style={{ margin: 0 }}>Проверка и редактура теста</h1>
            {testInfo && (
              <p className="page-subtitle" style={{ margin: 0 }}>
                {testInfo.subject} — {testInfo.topic} ({questions.length} вопросов)
              </p>
            )}
          </div>
        </div>

        <button
          type="button"
          className={`q-filter-toggle ${onlyIssues ? 'is-active' : ''}`}
          onClick={() => setOnlyIssues(v => !v)}
        >
          <AlertTriangle size={14} />
          Только с проблемами
        </button>
      </div>

      {visible.length === 0 ? (
        <div className="card" style={{ textAlign: 'center', padding: 40, color: 'var(--text-secondary)' }}>
          <HelpCircle size={40} strokeWidth={1.5} style={{ opacity: 0.3, marginBottom: 12 }} />
          <p style={{ margin: 0 }}>
            {onlyIssues ? 'Проблемных вопросов в этом тесте не найдено!' : 'Вопросов не найдено.'}
          </p>
        </div>
      ) : (
        <div className="q-review-list">
          {visible.map(q => {
            const num = questions.findIndex(x => x.id === q.id) + 1
            return (
              <QuestionReviewCard
                key={q.id}
                question={q}
                indexNumber={num}
                isEditing={editingId === q.id}
                onToggleEdit={() => setEditingId(prev => (prev === q.id ? null : q.id))}
                onSaved={handleSaved}
                onDeleted={handleDeleted}
                onZoomImage={setZoomImage}
                savedNote={savedNotes[q.id] || ''}
              />
            )
          })}
        </div>
      )}

      <ImageLightboxModal src={zoomImage} onClose={() => setZoomImage(null)} />
    </div>
  )
}
