import { useState, useEffect, useMemo } from 'react'
import { useParams, Link } from 'react-router-dom'
import { Printer, ArrowLeft, CheckCircle2, XCircle } from 'lucide-react'
import { testsAPI } from '../../api'
import FormattedText from '../../components/FormattedText'

export default function TestResultPage() {
  const { sessionId } = useParams()
  const [result, setResult] = useState(null)
  const [loading, setLoading] = useState(true)
  useEffect(() => {
    testsAPI.teacherResult(sessionId)
      .then(res => setResult(res.data))
      .catch(() => {})
      .finally(() => setLoading(false))
  }, [sessionId])

  const answerBlocks = useMemo(() => {
    const answers = result?.answers || []
    const sections = result?.sections || []
    if (!sections.length) {
      return [{
        label: 'Все вопросы',
        answers: [...answers].sort((a, b) => (a.position || 0) - (b.position || 0))
          .map((a, i) => ({ ans: a, num: i + 1 })),
        total: answers.length,
        correct: answers.filter(a => a.is_correct).length,
        earned: answers.reduce((sum, a) => sum + (a.points_earned || 0), 0),
        max: answers.reduce((sum, a) => sum + (a.points_max || 0), 0),
      }]
    }
    const grouped = {}
    answers.forEach(a => {
      const key = a.section || '__none__'
      ;(grouped[key] || (grouped[key] = [])).push(a)
    })
    const hasSections = answers.some(a => a.section)
    let fallbackCursor = 0
    return sections.map(section => {
      let items
      if (hasSections) {
        items = (grouped[section.section] || [])
          .slice()
          .sort((a, b) => (a.position || 0) - (b.position || 0))
          .map((a, i) => ({ ans: a, num: i + 1 }))
      } else {
        const count = section.total_questions || 0
        items = answers.slice(fallbackCursor, fallbackCursor + count)
          .map((a, i) => ({ ans: a, num: i + 1 }))
        fallbackCursor += count
      }
      return {
        label: section.label || section.section_display,
        answers: items,
        total: section.total_questions,
        correct: section.correct_answers,
        earned: section.points_earned,
        max: section.points_max,
      }
    })
  }, [result])

  if (loading) return <div className="text-center mt-8"><div className="spinner"></div></div>
  if (!result) return <div className="alert alert-error">Не удалось загрузить результат</div>

  const scoreClass = result.score_percent >= 70 ? '#16a34a' : result.score_percent >= 40 ? '#d97706' : '#dc2626'
  const wrongCount = result.total_questions - result.correct_answers
  const gradeText = result.score_percent >= 90 ? 'Превосходно!' : result.score_percent >= 70 ? 'Отлично!' : result.score_percent >= 50 ? 'Неплохо' : result.score_percent >= 30 ? 'Можно лучше' : 'Нужно подтянуть'
  const dateText = result.completed_at
    ? new Date(result.completed_at).toLocaleDateString('ru-RU')
    : ''

  return (
    <div className="test-result-page" style={{ maxWidth: 680, margin: '0 auto' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: 24 }}>
        <div>
          <h1 style={{ fontSize: 28, fontWeight: 800, color: 'var(--text)', margin: 0 }}>Результаты теста</h1>
          <p style={{ fontSize: 14, color: 'var(--text-secondary)', marginTop: 4 }}>
            {result.student_name || result.student_username} — {result.subject_name}
          </p>
        </div>
        <button className="btn btn-outline" onClick={() => window.print()}
          style={{ borderRadius: 12, display: 'flex', alignItems: 'center', gap: 6, padding: '10px 18px' }}>
          <Printer size={16} strokeWidth={1.5} />
          PDF
        </button>
      </div>

      <div className="result-card">
        <div className="result-card-accent" style={{ background: scoreClass }} />
        <div className="result-card-body" style={{ padding: '32px 36px' }}>
          <div className="result-card-top">
            <div className="result-card-score" style={{ color: scoreClass }}>
              {result.score_percent}<span className="result-card-score-pct">%</span>
            </div>
            <div className="result-card-labels">
              <div className="result-card-label" style={{ fontSize: 20 }}>{gradeText}</div>
              <div className="result-card-sub">{result.subject_name}</div>
            </div>
          </div>
          <div className="result-card-divider" />
          <div className="result-card-stats">
            <div className="result-card-stat">
              <div className="result-card-stat-value" style={{ color: '#16a34a' }}>{result.correct_answers}</div>
              <div className="result-card-stat-label">Правильных</div>
            </div>
            <div className="result-card-stat">
              <div className="result-card-stat-value" style={{ color: '#dc2626' }}>{wrongCount}</div>
              <div className="result-card-stat-label">Неправильных</div>
            </div>
            <div className="result-card-stat">
              <div className="result-card-stat-value" style={{ color: 'var(--text)' }}>{result.total_questions}</div>
              <div className="result-card-stat-label">Всего</div>
            </div>
          </div>
        </div>
      </div>

      <div className="card mt-4">
        <div className="card-header" style={{ fontSize: 13, fontWeight: 700, letterSpacing: '0.05em', textTransform: 'uppercase' }}>
          {wrongCount > 0 ? `Разбор ответов (${wrongCount} ошибок)` : 'Разбор ответов'}
        </div>
        {answerBlocks.map((block, blockIndex) => (
          <div key={blockIndex} style={{ borderBottom: '1px solid var(--border)' }}>
            <div style={{
              display: 'flex', justifyContent: 'space-between', alignItems: 'center',
              gap: 12, padding: '14px 20px', background: 'rgba(36,59,130,0.05)',
              flexWrap: 'wrap',
            }}>
              <strong style={{ fontSize: 15, color: 'var(--text)' }}>{block.label}</strong>
              <div style={{ display: 'flex', gap: 14, fontSize: 13, fontWeight: 700 }}>
                <span style={{ color: '#059669' }}>{block.correct}/{block.total} верно</span>
                <span style={{ color: 'var(--text-secondary)', fontWeight: 600 }}>{dateText}</span>
              </div>
            </div>
            {block.answers.map(({ ans, num }) => {
          const Icon = ans.is_correct ? CheckCircle2 : XCircle
          const iconColor = ans.is_correct ? '#16a34a' : '#dc2626'
          return (
            <div key={ans.id} className="review-item" style={{
              padding: '18px 20px', borderBottom: '1px solid var(--border)',
            }}>
              <div className="review-question" style={{
                display: 'flex', alignItems: 'flex-start', gap: 10, fontWeight: 600, marginBottom: 10,
              }}>
                <Icon size={18} strokeWidth={2} style={{ color: iconColor, marginTop: 2, flexShrink: 0 }} />
                <span style={{ flex: 1, fontSize: 14 }}>
                  <span style={{ color: 'var(--text-secondary)', fontWeight: 500, marginRight: 6 }}>{num}.</span>
                  <FormattedText text={ans.question_text} />
                </span>
              </div>
              {ans.question_image && (
                <div style={{ textAlign: 'center', margin: '8px 0 12px', marginLeft: 28 }}>
                  <img src={ans.question_image} alt="К задаче"
                    style={{ maxWidth: '100%', borderRadius: 10, maxHeight: 200, objectFit: 'contain' }} />
                </div>
              )}
              <div style={{ marginLeft: 28, fontSize: 14 }}>
                {ans.is_correct ? (
                  <div style={{ color: '#16a34a', fontWeight: 600 }}>
                    <CheckCircle2 size={14} strokeWidth={2} style={{ display: 'inline', marginRight: 6 }} />
                    <FormattedText text={ans.selected_answer_text} />
                  </div>
                ) : (
                  <div>
                    <div style={{ color: '#dc2626', fontWeight: 600, marginBottom: 4 }}>
                      <XCircle size={14} strokeWidth={2} style={{ display: 'inline', marginRight: 6 }} />
                      Ответ ученика: <FormattedText text={ans.selected_answer_text} />
                    </div>
                    <div style={{ color: '#16a34a', fontWeight: 600 }}>
                      <CheckCircle2 size={14} strokeWidth={2} style={{ display: 'inline', marginRight: 6 }} />
                      Правильный ответ: <FormattedText text={ans.correct_answer_text} />
                    </div>
                  </div>
                )}
              </div>
            </div>
            )
          })}
          <div style={{
            padding: '12px 20px', fontSize: 13, fontWeight: 700,
            display: 'flex', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap',
            color: 'var(--text-secondary)',
          }}>
            <span>Итого по предмету</span>
            <span>
              {block.correct}/{block.total} верно · {block.total ? Math.round((block.correct / block.total) * 100) : 0}%
            </span>
          </div>
          </div>
        ))}
      </div>

      <div style={{ textAlign: 'center', marginTop: 28, marginBottom: 40 }}>
        <Link to="/teacher/tests" className="btn btn-primary"
          style={{ borderRadius: 12, padding: '10px 24px', fontWeight: 600 }}>
          К списку тестов
        </Link>
      </div>

      <style>{`
        @media print {
          .sidebar, .mobile-tabbar, .btn, .mt-8 a { display: none !important; }
          .test-result-page { padding: 0 !important; }
          .card { box-shadow: none !important; border: 1px solid #ddd !important; break-inside: avoid; }
          .review-item { break-inside: avoid; }
          body { background: #fff !important; }
        }
      `}</style>
    </div>
  )
}
