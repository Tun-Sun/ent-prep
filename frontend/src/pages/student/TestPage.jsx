import { useState, useEffect, useMemo, useCallback, useRef } from 'react'
import { useParams, useLocation, useNavigate } from 'react-router-dom'
import { testsAPI } from '../../api'
import Timer from '../../components/Timer'
import FormattedText from '../../components/FormattedText'
import { ExamCalculator, ExamReferenceSheet } from '../../components/ExamTools'
import {
  ChevronLeft,
  ChevronRight,
  Flag,
  CheckCircle,
  Grid3X3,
  X,
  AlertTriangle,
  Calculator,
  BookOpen,
  ZoomIn,
} from 'lucide-react'

const LETTERS = 'ABCDEFGH'

// Пробные варианты NUET/ЕНТ состоят из двух предметов по 30 вопросов. Сервер
// выдаёт их перемешанными — раскладываем по темам, чтобы в тесте были
// последовательные блоки с подписью предмета (как секции полной симуляции ЕНТ).
function splitIntoTopicBlocks(questions) {
  const groups = new Map()
  questions.forEach(q => {
    const key = q.topic || 'Предмет'
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key).push(q)
  })
  const sizes = [...groups.values()].map(g => g.length)
  if (groups.size < 2 || sizes.some(n => n < 10)) {
    return { questions, sections: [] }
  }
  let start = 1
  const sections = []
  const ordered = []
  for (const [topic, qs] of groups) {
    sections.push({ id: topic, label: topic, start, end: start + qs.length - 1 })
    ordered.push(...qs)
    start += qs.length
  }
  return { questions: ordered, sections }
}

function isQuestionAnswered(q, val) {
  if (!val) return false
  if (q.question_type === 'single_choice') return Boolean(val)
  if (q.question_type === 'multiple_choice') return Array.isArray(val) && val.length > 0
  if (q.question_type === 'short_answer') return typeof val === 'string' && val.trim().length > 0
  if (q.question_type === 'matching') return typeof val === 'object' && Object.keys(val).length > 0
  return false
}

export default function TestPage() {
  const { subjectId, duelId, sourceSessionId } = useParams()
  const location = useLocation()
  const navigate = useNavigate()
  const isEnt = location.pathname === '/test/ent'
  const isRush = location.pathname === '/test/rush'
  const isDuel = location.pathname.startsWith('/test/duel/')
  const isMistakes = location.pathname.startsWith('/test/mistakes/')
  const isTrialStart = !isEnt && !isRush && !isDuel && !isMistakes && Boolean(location.state?.trial)
  const wantsResume = !isEnt && !isRush && !isDuel && !isMistakes && Boolean(location.state?.resume)
  const entProfileIds = location.state || {}
  const topicIds = location.state?.topicIds || []

  const [questions, setQuestions] = useState([])
  const [sections, setSections] = useState([])
  const [sessionId, setSessionId] = useState(null)
  const [currentIdx, setCurrentIdx] = useState(0)
  const [answers, setAnswers] = useState({})
  const [flagged, setFlagged] = useState({})
  const [eliminated, setEliminated] = useState({})
  const [dirty, setDirty] = useState({})
  const [loading, setLoading] = useState(true)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')
  const [showConfirm, setShowConfirm] = useState(false)
  const [showExitConfirm, setShowExitConfirm] = useState(false)
  const [exiting, setExiting] = useState(false)
  const [isMobile, setIsMobile] = useState(() => (typeof window !== 'undefined' ? window.innerWidth <= 900 : false))
  const [showGrid, setShowGrid] = useState(() => (typeof window !== 'undefined' ? window.innerWidth > 900 : true))
  const [gridFilter, setGridFilter] = useState('all')
  const [timeLimit, setTimeLimit] = useState(600)
  const [expiresAt, setExpiresAt] = useState(null)
  const [serverNow, setServerNow] = useState(null)
  const [examTrack, setExamTrack] = useState('')
  const [subjectName, setSubjectName] = useState('')
  const [showCalc, setShowCalc] = useState(false)
  const [showRef, setShowRef] = useState(false)
  const [zoomImage, setZoomImage] = useState(null)
  const [showTrialModal, setShowTrialModal] = useState(false)
  const [trialMode, setTrialMode] = useState('full')
  const [trialOptions, setTrialOptions] = useState([])
  const [trialAllParts, setTrialAllParts] = useState([])
  const [trialPick, setTrialPick] = useState(['', ''])
  const [singleRole, setSingleRole] = useState('')
  const [onlyMandatory, setOnlyMandatory] = useState(false)
  const [trialError, setTrialError] = useState('')
  const [trialStarting, setTrialStarting] = useState(false)
  const [fiveMinBanner, setFiveMinBanner] = useState(false)

  const touchStartRef = useRef(null)

  useEffect(() => {
    const onResize = () => setIsMobile(window.innerWidth <= 900)
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [])

  const applyStart = (data) => {
    const incoming = data.questions || []
    const grouped = data.sections?.length
      ? { questions: incoming, sections: data.sections }
      : splitIntoTopicBlocks(incoming)
    setSessionId(data.session_id)
    setQuestions(grouped.questions)
    setSections(grouped.sections)
    setTimeLimit(data.time_limit || 600)
    setExpiresAt(data.expires_at || null)
    setServerNow(data.server_now || null)
    setExamTrack(data.exam_track || '')
    setSubjectName(data.subject_name || '')
    setFiveMinBanner(false)

    if (Array.isArray(data.flagged)) {
      const fl = {}
      data.flagged.forEach(qid => { fl[qid] = true })
      setFlagged(fl)
    } else {
      setFlagged({})
    }

    try {
      const savedElim = sessionStorage.getItem('ent_elim_' + data.session_id)
      setEliminated(savedElim ? JSON.parse(savedElim) : {})
    } catch {
      setEliminated({})
    }

    if (data.answer_map) {
      const restored = {}
      for (const q of grouped.questions) {
        const saved = data.answer_map[q.id]
        if (!saved) continue
        if (q.question_type === 'single_choice') restored[q.id] = saved.selected_answer
        else if (q.question_type === 'multiple_choice') restored[q.id] = saved.selected_answers || []
        else if (q.question_type === 'short_answer') restored[q.id] = saved.text_answer || ''
        else if (q.question_type === 'matching') restored[q.id] = saved.matching_pairs || {}
      }
      setAnswers(restored)
    } else {
      setAnswers({})
    }
  }

  const startTrial = async () => {
    if (trialMode === 'single') {
      if (!singleRole) {
        setTrialError('Выберите предмет')
        return
      }
      setTrialStarting(true)
      setTrialError('')
      try {
        const res = await testsAPI.startTrial({
          subject_id: parseInt(subjectId),
          single_role: singleRole,
        })
        applyStart(res.data)
        setShowTrialModal(false)
      } catch (err) {
        setTrialError(err.response?.data?.error || 'Не удалось начать пробный тест')
      } finally {
        setTrialStarting(false)
        setLoading(false)
      }
      return
    }
    const ids = onlyMandatory ? [] : trialPick.filter(Boolean).map(id => parseInt(id))
    if (new Set(ids).size !== ids.length) {
      setTrialError('Выберите разные профильные предметы')
      return
    }
    setTrialStarting(true)
    setTrialError('')
    try {
      const res = await testsAPI.startTrial({
        subject_id: parseInt(subjectId),
        profile_ids: ids,
      })
      applyStart(res.data)
      setShowTrialModal(false)
    } catch (err) {
      setTrialError(err.response?.data?.error || 'Не удалось начать пробный тест')
    } finally {
      setTrialStarting(false)
      setLoading(false)
    }
  }

  useEffect(() => {
    const bootstrap = async () => {
      try {
        if (wantsResume) {
          try {
            const saved = await testsAPI.resume(parseInt(subjectId))
            if (saved.data?.session_id) {
              applyStart(saved.data)
              return
            }
          } catch {
            // Нет незавершённой попытки — начинаем новую обычным путём.
          }
        }
        if (isTrialStart) {
          const res = await testsAPI.trialOptions(parseInt(subjectId), { include_all: 1 })
          const payload = res.data
          const options = Array.isArray(payload) ? payload : (payload?.profiles || [])
          const allParts = Array.isArray(payload) ? [] : (payload?.all_parts || [])
          setTrialOptions(options)
          setTrialAllParts(allParts)
          setTrialPick([
            options.find(o => o.available)?.id || '',
            options.filter(o => o.available)[1]?.id || '',
          ])
          const firstAvail = allParts.find(p => p.available && !p.completed_session_id) || allParts.find(p => p.available)
          setSingleRole(firstAvail?.role || '')
          setTrialMode('full')
          setOnlyMandatory(false)
          setShowTrialModal(true)
          return
        }
        let res
        if (isMistakes) {
          res = await testsAPI.retryMistakes(sourceSessionId)
        } else if (isEnt) {
          res = await testsAPI.startEnt({
            profile1_id: entProfileIds.profile1Id,
            profile2_id: entProfileIds.profile2Id,
          })
        } else if (isRush) {
          res = await testsAPI.start({ mode: 'rush' })
        } else if (isDuel) {
          res = await testsAPI.startDuel(duelId)
          if (res.data?.already_completed) {
            navigate('/duels', { replace: true })
            return
          }
        } else {
          const payload = { subject_id: parseInt(subjectId) }
          if (topicIds.length > 0) payload.topic_ids = topicIds
          res = await testsAPI.start(payload)
        }
        applyStart(res.data)
      } catch (err) {
        setError(err.response?.data?.error || 'Ошибка старта теста')
      } finally {
        setLoading(false)
      }
    }
    bootstrap()
  }, [subjectId, isEnt, isRush, isDuel, isMistakes, isTrialStart, wantsResume, duelId, sourceSessionId])

  // Случайный выход из теста: предупреждаем при закрытии вкладки и клике по внешним ссылкам.
  useEffect(() => {
    if (!sessionId) return undefined
    const onBeforeUnload = (event) => {
      event.preventDefault()
      event.returnValue = ''
    }
    const onClick = (event) => {
      const link = event.target?.closest?.('a[href]')
      if (!link) return
      const href = link.getAttribute('href')
      if (!href || href.startsWith('#') || href === window.location.pathname) return
      event.preventDefault()
      event.stopPropagation()
      setShowExitConfirm(true)
    }
    window.addEventListener('beforeunload', onBeforeUnload)
    document.addEventListener('click', onClick, true)
    return () => {
      window.removeEventListener('beforeunload', onBeforeUnload)
      document.removeEventListener('click', onClick, true)
    }
  }, [sessionId])

  const exitTest = async () => {
    if (!sessionId || exiting) return
    setExiting(true)
    try {
      await saveCurrentAnswers()
      await testsAPI.finish(sessionId)
      setShowExitConfirm(false)
      navigate('/subjects', { replace: true })
    } catch (err) {
      setError(err.response?.data?.error || 'Не удалось завершить тест')
      setShowExitConfirm(false)
    } finally {
      setExiting(false)
    }
  }

  const current = questions[currentIdx]

  const sectionForIdx = useCallback((idx) => {
    for (const s of sections) {
      if (idx + 1 >= s.start && idx + 1 <= s.end) return s
    }
    return null
  }, [sections])

  const currentSection = sectionForIdx(currentIdx)

  const answeredCount = useMemo(() => {
    let count = 0
    for (const q of questions) {
      if (isQuestionAnswered(q, answers[q.id])) count++
    }
    return count
  }, [questions, answers])

  const unansweredCount = questions.length - answeredCount
  const progressPct = questions.length > 0 ? (answeredCount / questions.length) * 100 : 0

  const saveCurrentAnswers = useCallback(async () => {
    if (!sessionId) return
    const bulk = []
    for (const qId of Object.keys(dirty)) {
      if (!dirty[qId]) continue
      const a = answers[qId]
      if (qId === undefined || a === undefined) continue
      const q = questions.find(x => x.id === parseInt(qId))
      if (!q) continue

      const payload = { question: parseInt(qId) }
      if (q.question_type === 'single_choice') {
        payload.selected_answer = a || null
        payload.selected_answers = a ? [a] : []
      } else if (!a) {
        continue
      } else if (q.question_type === 'multiple_choice') {
        payload.selected_answers = a
      } else if (q.question_type === 'short_answer') {
        payload.text_answer = a
      } else if (q.question_type === 'matching') {
        payload.matching_pairs = a
      }
      bulk.push(payload)
    }
    if (bulk.length === 0) return
    try {
      await testsAPI.answerBulk(sessionId, { answers: bulk })
      setDirty({})
    } catch (err) {
      if (err.response?.data?.error === 'Тест уже завершён') {
        setDirty({})
      } else if (err.response?.status === 401) {
        setError('Сессия входа истекла. Войдите заново в новой вкладке и не закрывайте тест.')
      } else {
        setError(err.response?.data?.error || 'Ошибка сохранения')
      }
    }
  }, [sessionId, answers, dirty, questions])

  useEffect(() => {
    const handle = setInterval(() => {
      if (Object.keys(dirty).length > 0) saveCurrentAnswers()
    }, 5000)
    return () => clearInterval(handle)
  }, [dirty, saveCurrentAnswers])

  const markDirty = useCallback((qId) => {
    setDirty(prev => ({ ...prev, [qId]: true }))
  }, [])

  const clearElimination = useCallback((questionId, answerId) => {
    setEliminated(prev => {
      if (!prev[questionId]?.[answerId]) return prev
      const qMap = { ...prev[questionId] }
      delete qMap[answerId]
      const next = { ...prev, [questionId]: qMap }
      if (sessionId) {
        try { sessionStorage.setItem('ent_elim_' + sessionId, JSON.stringify(next)) } catch { }
      }
      return next
    })
  }, [sessionId])

  const toggleEliminate = useCallback((questionId, answerId, e) => {
    if (e) {
      e.stopPropagation()
      e.preventDefault()
    }
    setEliminated(prev => {
      const qMap = { ...(prev[questionId] || {}) }
      if (qMap[answerId]) delete qMap[answerId]
      else qMap[answerId] = true
      const next = { ...prev, [questionId]: qMap }
      if (sessionId) {
        try { sessionStorage.setItem('ent_elim_' + sessionId, JSON.stringify(next)) } catch { }
      }
      return next
    })
  }, [sessionId])

  const selectSingle = useCallback((questionId, answerId) => {
    clearElimination(questionId, answerId)
    setAnswers(prev => ({ ...prev, [questionId]: prev[questionId] === answerId ? null : answerId }))
    markDirty(questionId)
  }, [clearElimination, markDirty])

  const toggleMultiple = useCallback((questionId, answerId) => {
    clearElimination(questionId, answerId)
    setAnswers(prev => {
      const curr = prev[questionId] || []
      if (!curr.includes(answerId) && curr.length >= 3) {
        setError('Можно выбрать максимум 3 варианта')
        return prev
      }
      const next = curr.includes(answerId)
        ? curr.filter(id => id !== answerId)
        : [...curr, answerId]
      return { ...prev, [questionId]: next }
    })
    markDirty(questionId)
  }, [clearElimination, markDirty])

  const setShortAnswer = (questionId, value) => {
    setAnswers(prev => ({ ...prev, [questionId]: value }))
    markDirty(questionId)
  }

  const setMatching = (questionId, leftId, rightText) => {
    setAnswers(prev => {
      const pairs = { ...(prev[questionId] || {}) }
      if (rightText) pairs[leftId] = rightText
      else delete pairs[leftId]
      return { ...prev, [questionId]: pairs }
    })
    markDirty(questionId)
  }

  const toggleFlag = useCallback((questionId) => {
    setFlagged(prev => {
      const nextVal = !prev[questionId]
      if (sessionId) {
        testsAPI.toggleFlag(sessionId, { question: questionId, flagged: nextVal }).catch(() => { })
      }
      return { ...prev, [questionId]: nextVal }
    })
  }, [sessionId])

  const goToQuestion = useCallback((idx) => {
    saveCurrentAnswers()
    setCurrentIdx(idx)
    if (isMobile) setShowGrid(false)
  }, [saveCurrentAnswers, isMobile])

  const finishTest = async () => {
    if (submitting) return
    setSubmitting(true)
    try {
      await saveCurrentAnswers()
      await testsAPI.finish(sessionId)
      if (isDuel) {
        navigate('/duels', { replace: true })
      } else {
        navigate(`/test/result/${sessionId}`)
      }
    } catch (err) {
      if (err.response?.status === 401) {
        setError('Сессия входа истекла. Войдите заново в новой вкладке (не закрывая эту) и нажмите «Завершить тест».')
      } else {
        setError(err.response?.data?.error || 'Ошибка завершения теста')
      }
    } finally {
      setSubmitting(false)
    }
  }

  const handleTimeout = () => finishTest()
  const handleFiveMinWarning = useCallback(() => setFiveMinBanner(true), [])

  const handleFinishClick = () => {
    if (unansweredCount > 0) {
      setShowConfirm(true)
    } else {
      finishTest()
    }
  }

  // Горячие клавиши на десктопе: ← / →, A–H / 1–8, F (флаг), G (сетка), Esc
  useEffect(() => {
    if (!sessionId || loading || showTrialModal) return undefined
    const onKeyDown = (e) => {
      if (e.key === 'Escape') {
        if (zoomImage) { setZoomImage(null); return }
        if (showCalc) { setShowCalc(false); return }
        if (showRef) { setShowRef(false); return }
        if (isMobile && showGrid) { setShowGrid(false); return }
        return
      }
      if (showConfirm || showExitConfirm || showCalc || showRef || zoomImage) return
      const tag = e.target?.tagName
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || e.target?.isContentEditable) return
      if (e.ctrlKey || e.metaKey || e.altKey) return

      if (e.key === 'ArrowLeft') {
        if (currentIdx > 0) {
          e.preventDefault()
          goToQuestion(currentIdx - 1)
        }
        return
      }
      if (e.key === 'ArrowRight') {
        if (currentIdx < questions.length - 1) {
          e.preventDefault()
          goToQuestion(currentIdx + 1)
        }
        return
      }
      if (e.code === 'KeyF' && current) {
        e.preventDefault()
        toggleFlag(current.id)
        return
      }
      if (e.code === 'KeyG') {
        e.preventDefault()
        setShowGrid(v => !v)
        return
      }

      if (current && (current.question_type === 'single_choice' || current.question_type === 'multiple_choice')) {
        let optIdx = -1
        if (e.code?.startsWith('Digit')) {
          optIdx = parseInt(e.code.slice(5), 10) - 1
        } else if (e.code?.startsWith('Key')) {
          const ch = e.code.slice(3)
          optIdx = LETTERS.indexOf(ch)
        }
        if (optIdx >= 0 && optIdx < current.answers.length) {
          e.preventDefault()
          const targetAns = current.answers[optIdx]
          if (current.question_type === 'single_choice') selectSingle(current.id, targetAns.id)
          else toggleMultiple(current.id, targetAns.id)
        }
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [
    sessionId, loading, showTrialModal, showConfirm, showExitConfirm,
    showCalc, showRef, zoomImage, isMobile, showGrid,
    currentIdx, questions.length, current,
    goToQuestion, toggleFlag, selectSingle, toggleMultiple,
  ])

  const dotStatus = (q, idx) => {
    if (flagged[q.id]) return 'flagged'
    if (isQuestionAnswered(q, answers[q.id])) return 'answered'
    if (idx === currentIdx) return 'current'
    return ''
  }

  const matchesGridFilter = (q) => {
    if (gridFilter === 'flagged') return Boolean(flagged[q.id])
    if (gridFilter === 'unanswered') return !isQuestionAnswered(q, answers[q.id])
    return true
  }

  const handleTouchStart = (e) => {
    if (e.target.closest('input, select, textarea, .formula-block')) return
    const t = e.touches?.[0]
    if (!t) return
    touchStartRef.current = { x: t.clientX, y: t.clientY }
  }

  const handleTouchEnd = (e) => {
    const start = touchStartRef.current
    touchStartRef.current = null
    if (!start) return
    const t = e.changedTouches?.[0]
    if (!t) return
    const dx = t.clientX - start.x
    const dy = t.clientY - start.y
    if (Math.abs(dx) >= 65 && Math.abs(dy) < 45) {
      if (dx < 0 && currentIdx < questions.length - 1) goToQuestion(currentIdx + 1)
      else if (dx > 0 && currentIdx > 0) goToQuestion(currentIdx - 1)
    }
  }

  const flaggedTotal = useMemo(
    () => questions.filter(q => flagged[q.id]).length,
    [questions, flagged]
  )

  const renderGridPanels = () => (
    <>
      <div className="exam-grid-filters">
        {[
          { id: 'all', label: `Все (${questions.length})` },
          { id: 'unanswered', label: `Пустые (${unansweredCount})` },
          { id: 'flagged', label: `Флаг (${flaggedTotal})` },
        ].map(f => (
          <button
            key={f.id}
            type="button"
            className={`exam-grid-filter-btn ${gridFilter === f.id ? 'is-active' : ''}`}
            onClick={() => setGridFilter(f.id)}
          >
            {f.label}
          </button>
        ))}
      </div>

      {sections.length > 0 && sections.map(sect => {
        const sectQs = questions.slice(sect.start - 1, sect.end)
        const sectAnswered = sectQs.filter(q => isQuestionAnswered(q, answers[q.id])).length
        const sectTotal = sect.end - sect.start + 1
        const visibleTiles = sectQs
          .map((q, i) => ({ q, i, idx: sect.start - 1 + i }))
          .filter(({ q }) => matchesGridFilter(q))
        if (visibleTiles.length === 0) return null
        return (
          <div key={sect.id} style={{
            background: 'var(--card)', borderRadius: 'var(--radius)',
            padding: 12, marginBottom: 10, boxShadow: 'var(--shadow)',
          }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
              <span style={{ fontSize: 13, fontWeight: 700, color: 'var(--text)' }}>{sect.label}</span>
              <span style={{ fontSize: 11, color: 'var(--text-secondary)', fontWeight: 600 }}>{sectAnswered}/{sectTotal}</span>
            </div>
            <div style={{ height: 2, background: 'var(--border)', borderRadius: 2, marginBottom: 10 }}>
              <div style={{
                width: `${(sectAnswered / sectTotal) * 100}%`, height: '100%',
                background: 'var(--primary)', borderRadius: 2, transition: 'width 0.3s',
              }} />
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(5, 1fr)', gap: 4 }}>
              {visibleTiles.map(({ q, i, idx }) => {
                const st = dotStatus(q, idx)
                return (
                  <div key={q.id} onClick={() => goToQuestion(idx)}
                    title={`Вопрос ${i + 1}`}
                    style={{
                      aspectRatio: '1', display: 'flex', alignItems: 'center', justifyContent: 'center',
                      fontSize: 11, fontWeight: 600, borderRadius: 6, cursor: 'pointer',
                      border: idx === currentIdx ? '2px solid var(--primary)' : '1px solid var(--border)',
                      background: st === 'answered' ? 'var(--success)' : st === 'flagged' ? 'var(--warning)' : 'var(--bg)',
                      color: st === 'answered' || st === 'flagged' ? '#fff' : 'var(--text)',
                      boxShadow: idx === currentIdx ? '0 0 0 2px rgba(36,59,130,0.16)' : 'none',
                      transition: 'all 0.15s',
                    }}
                  >
                    {st === 'answered' ? <CheckCircle size={12} strokeWidth={2} /> :
                     st === 'flagged' ? <Flag size={11} strokeWidth={2} /> :
                     i + 1}
                  </div>
                )
              })}
            </div>
          </div>
        )
      })}

      {sections.length === 0 && (
        <div style={{
          background: 'var(--card)', borderRadius: 'var(--radius)',
          padding: 12, marginBottom: 10, boxShadow: 'var(--shadow)',
        }}>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(5, 1fr)', gap: 4 }}>
            {questions
              .map((q, i) => ({ q, i }))
              .filter(({ q }) => matchesGridFilter(q))
              .map(({ q, i }) => {
                const st = dotStatus(q, i)
                return (
                  <div key={q.id} onClick={() => goToQuestion(i)}
                    style={{
                      aspectRatio: '1', display: 'flex', alignItems: 'center', justifyContent: 'center',
                      fontSize: 11, fontWeight: 600, borderRadius: 6, cursor: 'pointer',
                      border: i === currentIdx ? '2px solid var(--primary)' : '1px solid var(--border)',
                      background: st === 'answered' ? 'var(--success)' : st === 'flagged' ? 'var(--warning)' : 'var(--bg)',
                      color: st === 'answered' || st === 'flagged' ? '#fff' : 'var(--text)',
                      boxShadow: i === currentIdx ? '0 0 0 2px rgba(36,59,130,0.16)' : 'none',
                      transition: 'all 0.15s',
                    }}
                  >
                    {st === 'answered' ? <CheckCircle size={12} strokeWidth={2} /> :
                     st === 'flagged' ? <Flag size={11} strokeWidth={2} /> :
                     i + 1}
                  </div>
                )
              })}
          </div>
        </div>
      )}

      <div style={{
        display: 'flex', flexWrap: 'wrap', gap: 8, fontSize: 11,
        color: 'var(--text-secondary)', padding: 10,
        background: 'var(--card)', borderRadius: 'var(--radius)', boxShadow: 'var(--shadow)',
      }}>
        <span style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
          <span style={{ width: 10, height: 10, borderRadius: 3, background: 'var(--success)', display: 'inline-block' }} /> Отвечено
        </span>
        <span style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
          <span style={{ width: 10, height: 10, borderRadius: 3, background: 'var(--warning)', display: 'inline-block' }} /> Флаг
        </span>
        <span style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
          <span style={{ width: 10, height: 10, borderRadius: 3, border: '2px solid var(--primary)', display: 'inline-block' }} /> Текущий
        </span>
      </div>
    </>
  )

  if (showTrialModal) {
    return (
      <div className="modal-overlay">
        <div className="modal" style={{ maxWidth: 560, borderRadius: 'var(--radius)', boxShadow: 'var(--shadow-lg)', width: '100%' }}>
          <div className="modal-header">
            <h3 style={{ fontSize: 20, fontWeight: 800 }}>Начать ЕНТ пробный тест</h3>
          </div>
          <div style={{ padding: '0 24px 24px' }}>
            {trialAllParts.length > 0 && (
              <div style={{ display: 'flex', gap: 8, marginBottom: 16 }}>
                <button
                  type="button"
                  className={trialMode === 'full' ? 'btn btn-primary btn-sm' : 'btn btn-outline btn-sm'}
                  style={{ flex: 1, borderRadius: 10, padding: '9px 12px' }}
                  onClick={() => { setTrialMode('full'); setTrialError('') }}
                >
                  Полный пробный
                </button>
                <button
                  type="button"
                  className={trialMode === 'single' ? 'btn btn-primary btn-sm' : 'btn btn-outline btn-sm'}
                  style={{ flex: 1, borderRadius: 10, padding: '9px 12px' }}
                  onClick={() => { setTrialMode('single'); setTrialError('') }}
                >
                  Только 1 предмет
                </button>
              </div>
            )}

            {trialError && <div className="alert alert-error" style={{ marginBottom: 12 }}>{trialError}</div>}

            {trialMode === 'single' ? (
              <div>
                <p style={{ color: 'var(--text-secondary)', fontSize: 13, marginBottom: 12 }}>
                  Выберите один предмет из этого варианта — время и результат будут посчитаны только по нему. Позже вы сможете сдать и другие предметы.
                </p>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                  {trialAllParts.map(part => {
                    const active = singleRole === part.role
                    return (
                      <label
                        key={part.role}
                        style={{
                          display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10,
                          padding: '11px 14px', borderRadius: 12,
                          border: active ? '2px solid var(--primary)' : '1px solid var(--border)',
                          background: active ? 'rgba(99, 102, 241, 0.06)' : 'var(--bg-subtle, #fff)',
                          opacity: part.available ? 1 : 0.5,
                          cursor: part.available ? 'pointer' : 'not-allowed',
                        }}
                      >
                        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                          <input
                            type="radio"
                            name="single_role"
                            disabled={!part.available}
                            checked={active}
                            onChange={() => setSingleRole(part.role)}
                          />
                          <div>
                            <div style={{ fontWeight: 700, fontSize: 14 }}>{part.name}</div>
                            <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                              {part.available ? `${part.questions} вопросов · ${part.time_minutes} мин` : 'нет вопросов'}
                            </div>
                          </div>
                        </div>
                        {part.completed_session_id && (
                          <span className="badge badge-easy" style={{ fontSize: 11, whiteSpace: 'nowrap' }}>
                            Сдано · {part.best_score_percent}%
                          </span>
                        )}
                      </label>
                    )
                  })}
                </div>
              </div>
            ) : (
              <>
                <p style={{ color: 'var(--text-secondary)', fontSize: 14, marginBottom: 16 }}>
                  История Казахстана (20) и математическая грамотность (10) уже включены.
                  Профильные предметы выбирать необязательно: можно взять один, два
                  или ни одного. Время на пробник — 3 часа.
                </p>
                <label style={{
                  display: 'flex', alignItems: 'center', gap: 8, marginBottom: 14,
                  fontSize: 14, cursor: 'pointer',
                }}>
                  <input type="checkbox" checked={onlyMandatory}
                    onChange={e => setOnlyMandatory(e.target.checked)} />
                  Только обязательные части — без профильных предметов
                </label>
                {!onlyMandatory && [0, 1].map(index => (
                  <select key={index} className="form-select" value={trialPick[index]}
                    onChange={e => setTrialPick(prev => {
                      const next = [...prev]
                      next[index] = e.target.value
                      return next
                    })}
                    style={{ width: '100%', marginBottom: 10, padding: '12px 14px', borderRadius: 12,
                      border: '1px solid var(--border)', fontSize: 15, background: '#fff', cursor: 'pointer' }}>
                    <option value="">Не выбирать</option>
                    {trialOptions.map(o => (
                      <option key={o.id} value={o.id}
                        disabled={!o.available || trialPick[1 - index] === o.id}>
                        {o.name} — {o.available ? `${o.questions} вопросов` : 'скоро'}
                      </option>
                    ))}
                  </select>
                ))}
              </>
            )}
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10, marginTop: 20 }}>
              <button className="btn btn-outline" onClick={() => navigate(-1)}
                style={{ borderRadius: 12, padding: '10px 20px' }}>Отмена</button>
              <button className="btn btn-primary" onClick={startTrial} disabled={trialStarting}
                style={{ borderRadius: 12, padding: '10px 22px', opacity: trialStarting ? 0.6 : 1 }}>
                {trialStarting ? 'Начинаем…' : 'Начать тест'}
              </button>
            </div>
          </div>
        </div>
      </div>
    )
  }

  if (loading) return <div className="text-center mt-8"><div className="spinner"></div></div>
  if (error && !questions.length) return <div className="alert alert-error">{error}</div>
  if (!current) return <div className="alert alert-error">Нет вопросов</div>

  const allowEntTools = examTrack !== 'nuet'
  const headerTitle = isEnt
    ? 'ЕНТ симуляция'
    : isRush
      ? '⚡ Question Rush'
      : isDuel
        ? '⚔️ Дуэль'
        : isMistakes
          ? '🔁 Работа над ошибками'
          : (subjectName || 'Тренировка')

  return (
    <div className="ent-test-container">
      <div className="test-header exam-topbar" style={{ padding: '14px 20px', borderRadius: 'var(--radius)', marginBottom: 16 }}>
        <div className="test-header-left">
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
            <span style={{ fontSize: 15, fontWeight: 700, color: 'var(--text)' }}>
              {headerTitle}
            </span>
            <span style={{ fontSize: 12, color: 'var(--text-secondary)', fontWeight: 500 }}>
              {currentSection
                ? `Вопрос ${currentIdx + 2 - currentSection.start} из ${currentSection.end - currentSection.start + 1}`
                : `Вопрос ${currentIdx + 1} из ${questions.length}`}
            </span>
          </div>
          <div style={{ marginTop: 6, width: 200, maxWidth: '100%', height: 4, background: 'var(--border)', borderRadius: 4, overflow: 'hidden' }}>
            <div style={{ width: `${progressPct}%`, height: '100%', background: 'var(--primary)', borderRadius: 4, transition: 'width 0.3s' }} />
          </div>
        </div>

        <div className="test-header-right">
          {allowEntTools && (
            <>
              <button
                type="button"
                className={`btn btn-sm ${showCalc ? 'btn-primary' : 'btn-outline'}`}
                onClick={() => setShowCalc(v => !v)}
                style={{ borderRadius: 10, display: 'flex', alignItems: 'center', gap: 5 }}
                title="Калькулятор ЕНТ"
              >
                <Calculator size={14} strokeWidth={1.6} />
                <span className="exam-tool-lbl">Кальк.</span>
              </button>
              <button
                type="button"
                className={`btn btn-sm ${showRef ? 'btn-primary' : 'btn-outline'}`}
                onClick={() => setShowRef(true)}
                style={{ borderRadius: 10, display: 'flex', alignItems: 'center', gap: 5 }}
                title="Справочные таблицы"
              >
                <BookOpen size={14} strokeWidth={1.6} />
                <span className="exam-tool-lbl">Справка</span>
              </button>
            </>
          )}
          <button
            type="button"
            className={`btn btn-sm ${flagged[current.id] ? 'btn-warning' : 'btn-outline'}`}
            onClick={() => toggleFlag(current.id)}
            style={{ borderRadius: 10, display: 'flex', alignItems: 'center', gap: 5 }}
            title="Отметить флажком (F)"
          >
            <Flag size={14} strokeWidth={1.5} />
            <span className="exam-tool-lbl">{flagged[current.id] ? 'В флаге' : 'Флаг'}</span>
          </button>
          <Timer
            seconds={timeLimit}
            expiresAt={expiresAt}
            serverNow={serverNow}
            onTimeout={handleTimeout}
            onWarning={!isRush && !isDuel ? handleFiveMinWarning : undefined}
            isActive={!loading}
            sessionId={sessionId}
          />
          <button
            type="button"
            className={`btn btn-sm ${showGrid ? 'btn-primary' : 'btn-outline'}`}
            onClick={() => setShowGrid(!showGrid)}
            style={{ borderRadius: 10, display: 'flex', alignItems: 'center', gap: 5 }}
            title="Сетка вопросов (G)"
          >
            <Grid3X3 size={14} strokeWidth={1.5} />
            {isMobile && <span className="exam-tool-lbl">{answeredCount}/{questions.length}</span>}
          </button>
          <button
            type="button"
            className="btn btn-sm btn-outline"
            onClick={() => setShowExitConfirm(true)}
            style={{ borderRadius: 10, display: 'flex', alignItems: 'center', gap: 5 }}
            title="Выйти из теста"
          >
            <X size={14} strokeWidth={1.5} />
            <span className="exam-tool-lbl">Выйти</span>
          </button>
        </div>
      </div>

      {fiveMinBanner && (
        <div className="exam-time-banner" role="alert">
          <div className="exam-time-banner-body">
            <AlertTriangle size={16} strokeWidth={2} style={{ flexShrink: 0 }} />
            <span>
              <strong>Осталось менее 5 минут.</strong> Проверьте неотвеченные вопросы — по истечении времени тест завершится автоматически.
            </span>
          </div>
          <button
            type="button"
            className="exam-time-banner-close"
            onClick={() => setFiveMinBanner(false)}
            aria-label="Скрыть уведомление"
          >
            <X size={15} />
          </button>
        </div>
      )}

      <div className="ent-layout" style={{ gap: 16 }}>
        {!isMobile && showGrid && (
          <div className="ent-grid-sidebar" style={{ width: 280, minWidth: 280 }}>
            {renderGridPanels()}
          </div>
        )}

        <div className="ent-main-area" style={{ minWidth: 0, flex: 1 }}>
          {currentSection && sections.length > 0 && (
            <div style={{
              padding: '8px 14px', borderRadius: 'var(--radius)', marginBottom: 12,
              background: 'rgba(36,59,130,0.04)', display: 'flex', alignItems: 'center', gap: 10,
              fontSize: 13,
            }}>
              <span style={{ fontWeight: 700, color: 'var(--primary)' }}>{currentSection.label}</span>
              <span style={{ color: 'var(--text-secondary)' }}>·</span>
              <span style={{ color: 'var(--text-secondary)', fontSize: 12 }}>
                Вопросы 1–{currentSection.end - currentSection.start + 1}
              </span>
            </div>
          )}

          <div
            className="question-card"
            style={{ padding: '28px 32px' }}
            onTouchStart={handleTouchStart}
            onTouchEnd={handleTouchEnd}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 16, flexWrap: 'wrap' }}>
              <span style={{
                padding: '3px 10px', borderRadius: 100, fontSize: 11, fontWeight: 600,
                background: current.difficulty === 'easy' ? 'rgba(16,185,129,0.1)' :
                            current.difficulty === 'hard' ? 'rgba(239,68,68,0.1)' :
                            'rgba(245,158,11,0.1)',
                color: current.difficulty === 'easy' ? '#065F46' :
                       current.difficulty === 'hard' ? '#991B1B' : '#92400E',
              }}>
                {current.topic}
              </span>
              <span style={{
                padding: '3px 10px', borderRadius: 100, fontSize: 11, fontWeight: 600,
                background: 'rgba(99,102,241,0.08)', color: 'var(--primary)',
              }}>
                {current.points} балл{current.points > 1 ? 'а' : ''}
              </span>
              {flagged[current.id] && (
                <span style={{
                  padding: '3px 10px', borderRadius: 100, fontSize: 11, fontWeight: 700,
                  background: 'rgba(245,158,11,0.15)', color: '#B45309',
                }}>
                  🚩 На проверке
                </span>
              )}
            </div>

            <div className="question-text" style={{ fontSize: 17, marginBottom: 24, lineHeight: 1.55, color: 'var(--text)' }}>
              <FormattedText text={current.text} />
            </div>

            {current.image && (
              <div style={{ textAlign: 'center', margin: '12px 0 20px' }}>
                <button
                  type="button"
                  className="rv-item-img-btn"
                  onClick={() => setZoomImage(current.image)}
                  title="Увеличить изображение"
                >
                  <img src={current.image} alt="К задаче" className="question-image"
                    style={{ display: 'block', maxWidth: '100%', borderRadius: 10, maxHeight: 320, objectFit: 'contain' }} />
                  <span className="rv-img-zoom-hint"><ZoomIn size={14} /> Увеличить</span>
                </button>
              </div>
            )}

            {current.question_type === 'single_choice' && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                {current.answers.map((ans, i) => {
                  const sel = answers[current.id] === ans.id
                  const isElim = Boolean(eliminated[current.id]?.[ans.id])
                  return (
                    <div
                      key={ans.id}
                      className={`exam-opt ${sel ? 'is-selected' : ''} ${isElim ? 'exam-opt-eliminated' : ''}`}
                      onClick={() => selectSingle(current.id, ans.id)}
                      onContextMenu={(e) => toggleEliminate(current.id, ans.id, e)}
                    >
                      <div className="exam-opt-letter">{LETTERS[i]}</div>
                      <div className="exam-opt-body">
                        <FormattedText text={ans.text} />
                        {ans.image && (
                          <img
                            src={ans.image}
                            alt="Вариант"
                            className="answer-image"
                            onClick={(e) => { e.stopPropagation(); setZoomImage(ans.image) }}
                            style={{ maxWidth: '100%', borderRadius: 8, marginTop: 8, maxHeight: 150, objectFit: 'contain', cursor: 'zoom-in' }}
                          />
                        )}
                      </div>
                      <button
                        type="button"
                        className={`exam-opt-elim-btn ${isElim ? 'is-active' : ''}`}
                        onClick={(e) => toggleEliminate(current.id, ans.id, e)}
                        title={isElim ? 'Восстановить вариант' : 'Вычеркнуть вариант'}
                        aria-label={isElim ? 'Восстановить вариант' : 'Вычеркнуть вариант'}
                      >
                        ✕
                      </button>
                    </div>
                  )
                })}
              </div>
            )}

            {current.question_type === 'multiple_choice' && (
              <div>
                <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginBottom: 10, display: 'flex', alignItems: 'center', gap: 6 }}>
                  <AlertTriangle size={12} strokeWidth={1.5} />
                  Выберите от 1 до 3 вариантов
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                  {current.answers.map((ans) => {
                    const selected = (answers[current.id] || []).includes(ans.id)
                    const isElim = Boolean(eliminated[current.id]?.[ans.id])
                    return (
                      <div
                        key={ans.id}
                        className={`exam-opt ${selected ? 'is-selected' : ''} ${isElim ? 'exam-opt-eliminated' : ''}`}
                        onClick={() => toggleMultiple(current.id, ans.id)}
                        onContextMenu={(e) => toggleEliminate(current.id, ans.id, e)}
                      >
                        <div className="exam-opt-check">
                          {selected ? '✓' : ''}
                        </div>
                        <div className="exam-opt-body">
                          <FormattedText text={ans.text} />
                          {ans.image && (
                            <img
                              src={ans.image}
                              alt="Вариант"
                              className="answer-image"
                              onClick={(e) => { e.stopPropagation(); setZoomImage(ans.image) }}
                              style={{ maxWidth: '100%', borderRadius: 8, marginTop: 8, maxHeight: 150, objectFit: 'contain', cursor: 'zoom-in' }}
                            />
                          )}
                        </div>
                        <button
                          type="button"
                          className={`exam-opt-elim-btn ${isElim ? 'is-active' : ''}`}
                          onClick={(e) => toggleEliminate(current.id, ans.id, e)}
                          title={isElim ? 'Восстановить вариант' : 'Вычеркнуть вариант'}
                          aria-label={isElim ? 'Восстановить вариант' : 'Вычеркнуть вариант'}
                        >
                          ✕
                        </button>
                      </div>
                    )
                  })}
                </div>
              </div>
            )}

            {current.question_type === 'short_answer' && (
              <div>
                <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginBottom: 10, display: 'flex', alignItems: 'center', gap: 6 }}>
                  <AlertTriangle size={12} strokeWidth={1.5} />
                  Впишите ответ: числа, дробь или выражение — как в задании
                </div>
                <input
                  type="text"
                  value={answers[current.id] || ''}
                  onChange={e => setShortAnswer(current.id, e.target.value)}
                  placeholder="Ваш ответ"
                  autoComplete="off"
                  style={{
                    width: '100%', padding: '14px 18px', borderRadius: 12,
                    border: '1.5px solid var(--border)', fontSize: 16,
                    background: '#fff', outline: 'none',
                  }}
                />
              </div>
            )}

            {current.question_type === 'matching' && (
              <div>
                <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginBottom: 10, display: 'flex', alignItems: 'center', gap: 6 }}>
                  <AlertTriangle size={12} strokeWidth={1.5} />
                  Установите соответствие
                </div>
                <div style={{
                  border: '1px solid var(--border)', borderRadius: 'var(--radius)', padding: 16,
                }}>
                  {current.answers.map(left => (
                    <div key={left.id} style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '6px 0' }}>
                      <span style={{
                        flex: 1, fontSize: 14, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
                      }}>{left.text.split(' → ')[0]}</span>
                      <span style={{ color: 'var(--primary)', fontWeight: 700, flexShrink: 0 }}>→</span>
                      <select
                        value={(answers[current.id] || {})[left.id] || ''}
                        onChange={e => setMatching(current.id, left.id, e.target.value)}
                        style={{
                          flex: 1, padding: '8px 10px', borderRadius: 8, border: '1px solid var(--border)',
                          fontSize: 13, background: '#fff', cursor: 'pointer',
                        }}
                      >
                        <option value="">— Выберите —</option>
                        {(current.matching_options || []).map(right => (
                          <option key={right} value={right}>{right}</option>
                        ))}
                      </select>
                    </div>
                  ))}
                </div>

                {answers[current.id] && Object.keys(answers[current.id]).length > 0 && (
                  <div style={{ marginTop: 12, borderTop: '1px solid var(--border)', paddingTop: 12 }}>
                    <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-secondary)', marginBottom: 6 }}>Ваши пары:</div>
                    {Object.entries(answers[current.id]).map(([leftId, rightId]) => {
                      const leftAns = current.answers.find(a => a.id === parseInt(leftId))
                      if (!leftAns) return null
                      return (
                        <div key={leftId} style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '4px 0', fontSize: 13 }}>
                          <span style={{ flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                            {leftAns.text.substring(0, 40)}
                          </span>
                          <span style={{ color: 'var(--primary)', fontWeight: 700, flexShrink: 0 }}>→</span>
                          <span style={{ flex: 1, color: 'var(--primary)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                            {rightId.substring(0, 40)}
                          </span>
                          <button
                            type="button"
                            onClick={() => {
                              setAnswers(prev => {
                                const pairs = { ...(prev[current.id] || {}) }
                                delete pairs[leftId]
                                return { ...prev, [current.id]: pairs }
                              })
                              markDirty(current.id)
                            }}
                            style={{
                              background: 'none', border: 'none', cursor: 'pointer',
                              color: 'var(--text-secondary)', fontSize: 14, padding: 4,
                            }}
                          >
                            <X size={14} strokeWidth={1.5} />
                          </button>
                        </div>
                      )
                    })}
                  </div>
                )}
              </div>
            )}
          </div>

          <div className="test-nav" style={{
            display: 'flex', justifyContent: 'space-between', marginTop: 16,
          }}>
            <button
              type="button"
              className="btn btn-outline"
              disabled={currentIdx === 0}
              onClick={() => goToQuestion(currentIdx - 1)}
              style={{ borderRadius: 12, padding: '10px 20px', display: 'flex', alignItems: 'center', gap: 6 }}
            >
              <ChevronLeft size={16} strokeWidth={1.5} /> Назад
            </button>

            {currentIdx < questions.length - 1 ? (
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => goToQuestion(currentIdx + 1)}
                style={{ borderRadius: 12, padding: '10px 22px', display: 'flex', alignItems: 'center', gap: 6 }}
              >
                Далее <ChevronRight size={16} strokeWidth={1.5} />
              </button>
            ) : (
              <button
                type="button"
                className="btn btn-success"
                onClick={handleFinishClick}
                disabled={submitting}
                style={{ borderRadius: 12, padding: '10px 22px', opacity: submitting ? 0.6 : 1 }}
              >
                {submitting ? 'Завершение...' : 'Завершить тест'}
              </button>
            )}
          </div>

          {!isMobile && (
            <div className="exam-kbd-hint">
              ← → вопросы · A–E ответ · ✕ вычеркнуть · F флаг · G сетка
            </div>
          )}
        </div>
      </div>

      {/* Mobile Bottom Sheet navigator */}
      {isMobile && showGrid && (
        <div className="exam-sheet-overlay" onClick={() => setShowGrid(false)}>
          <div className="exam-sheet" onClick={e => e.stopPropagation()}>
            <div className="exam-sheet-head">
              <strong>Навигатор вопросов · {answeredCount}/{questions.length}</strong>
              <button type="button" className="exam-tool-close" onClick={() => setShowGrid(false)}>
                <X size={18} />
              </button>
            </div>
            <div className="exam-sheet-body">
              {renderGridPanels()}
            </div>
          </div>
        </div>
      )}

      {allowEntTools && (
        <>
          <ExamCalculator open={showCalc} onClose={() => setShowCalc(false)} />
          <ExamReferenceSheet open={showRef} onClose={() => setShowRef(false)} />
        </>
      )}

      {zoomImage && (
        <div className="modal-overlay" onClick={() => setZoomImage(null)}>
          <div className="rv-lightbox" onClick={e => e.stopPropagation()}>
            <button type="button" className="rv-lightbox-close" onClick={() => setZoomImage(null)}>
              <X size={20} />
            </button>
            <img src={zoomImage} alt="Увеличенное изображение" className="rv-lightbox-img" />
          </div>
        </div>
      )}

      {showConfirm && (
        <div className="modal-overlay" onClick={() => setShowConfirm(false)}>
          <div className="modal" onClick={e => e.stopPropagation()}
            style={{ borderRadius: 'var(--radius)', boxShadow: 'var(--shadow-lg)', maxWidth: 400 }}>
            <h3 style={{ fontSize: 18, fontWeight: 800, margin: 0 }}>Завершить тест?</h3>
            <p style={{ color: 'var(--text-secondary)', fontSize: 14, marginTop: 8 }}>
              Осталось неотвеченных вопросов: <strong style={{ color: 'var(--text)' }}>{unansweredCount}</strong>
            </p>
            <p style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
              Они будут засчитаны как неправильные.
            </p>
            <div style={{ display: 'flex', gap: 8, marginTop: 20 }}>
              <button className="btn btn-outline" onClick={() => setShowConfirm(false)}
                style={{ borderRadius: 12, padding: '10px 20px', flex: 1 }}>Продолжить</button>
              <button className="btn btn-success" onClick={() => { setShowConfirm(false); finishTest() }}
                style={{ borderRadius: 12, padding: '10px 20px', flex: 1 }}>Завершить</button>
            </div>
          </div>
        </div>
      )}

      {showExitConfirm && (
        <div className="modal-overlay" onClick={() => setShowExitConfirm(false)}>
          <div className="modal" onClick={e => e.stopPropagation()}
            style={{ borderRadius: 'var(--radius)', boxShadow: 'var(--shadow-lg)', maxWidth: 420 }}>
            <h3 style={{ fontSize: 18, fontWeight: 800, margin: 0 }}>Выйти из теста?</h3>
            <p style={{ color: 'var(--text-secondary)', fontSize: 14, marginTop: 8 }}>
              Все данные ответы сохранятся. Неотвеченные вопросы будут считаться
              неправильными, вернуться к тесту уже нельзя.
            </p>
            <div style={{ display: 'flex', gap: 8, marginTop: 20 }}>
              <button className="btn btn-primary" onClick={() => setShowExitConfirm(false)}
                style={{ borderRadius: 12, padding: '10px 20px', flex: 1 }}>Остаться</button>
              <button className="btn btn-outline" onClick={exitTest} disabled={exiting}
                style={{ borderRadius: 12, padding: '10px 20px', flex: 1 }}>
                {exiting ? 'Сохраняем...' : 'Завершить и выйти'}
              </button>
            </div>
          </div>
        </div>
      )}

      {error && (
        <div style={{
          position: 'fixed', bottom: 16, right: 16, zIndex: 1100,
          background: '#FEF2F2', border: '1px solid #FEE2E2',
          color: '#991B1B', borderRadius: 12,
          padding: '12px 18px', fontSize: 14, fontWeight: 500,
          boxShadow: '0 8px 24px rgba(0,0,0,0.1)',
          display: 'flex', alignItems: 'center', gap: 8,
        }}>
          <AlertTriangle size={16} strokeWidth={1.5} style={{ color: '#EF4444', flexShrink: 0 }} />
          {error}
          <button onClick={() => setError('')}
            style={{ background: 'none', border: 'none', cursor: 'pointer', color: '#991B1B', marginLeft: 8, padding: 4 }}>
            <X size={14} strokeWidth={1.5} />
          </button>
        </div>
      )}
    </div>
  )
}
