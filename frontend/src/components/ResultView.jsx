import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import {
  ArrowLeft,
  CheckCircle2,
  XCircle,
  MinusCircle,
  Printer,
  Share2,
  Sparkles,
  Lightbulb,
  Flame,
  Clock,
  TrendingUp,
  Award,
  ZoomIn,
  X,
  ChevronRight,
  RotateCcw,
  Download,
  Send,
} from 'lucide-react'
import { testsAPI } from '../api'
import { useAuth } from '../context/AuthContext'
import FormattedText from './FormattedText'
import ProgressRing from './ProgressRing'
import ConfettiBurst from './ConfettiBurst'
import ShareResultCard from './ShareResultCard'

function useCountUp(target, duration = 950) {
  const numeric = Number(target) || 0
  const [value, setValue] = useState(0)

  useEffect(() => {
    if (
      typeof window !== 'undefined' &&
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    ) {
      setValue(numeric)
      return
    }
    let raf = 0
    const start = performance.now()
    const step = (now) => {
      const progress = Math.min(1, (now - start) / duration)
      const eased = 1 - Math.pow(1 - progress, 3)
      setValue(Math.round(numeric * eased))
      if (progress < 1) {
        raf = requestAnimationFrame(step)
      }
    }
    raf = requestAnimationFrame(step)
    return () => cancelAnimationFrame(raf)
  }, [numeric, duration])

  return value
}

function formatDuration(seconds) {
  if (seconds == null) return '—'
  const total = Math.max(0, Math.round(seconds))
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = total % 60
  if (h > 0) return `${h}ч ${m}м`
  if (m > 0) return `${m}м ${s}с`
  return `${s}с`
}

function cleanExplanation(text) {
  if (!text) return ''
  return String(text)
    .replace(/^\s*Импортировано из Google Forms:[^\r\n]*$/gim, '')
    .replace(/\n{3,}/g, '\n\n')
    .trim()
}

function fmtPts(val) {
  const n = Math.round((Number(val) || 0) * 10) / 10
  return Number.isInteger(n) ? String(n) : String(n)
}

function pluralErrors(n) {
  const mod100 = n % 100
  const mod10 = n % 10
  if (mod100 >= 11 && mod100 <= 14) return 'ошибок'
  if (mod10 === 1) return 'ошибку'
  if (mod10 >= 2 && mod10 <= 4) return 'ошибки'
  return 'ошибок'
}

function normalizeLegacyItem(a, idx) {
  return {
    id: a.id,
    answer_record_id: a.id,
    question_id: a.question_id ?? a.id,
    position: a.position || idx + 1,
    section: a.section || '',
    topic_name: a.topic_name || '',
    subtopic: a.subtopic || '',
    task_type: a.task_type || '',
    difficulty: a.difficulty || '',
    question_text: a.question_text,
    question_type: a.question_type,
    question_image: a.question_image,
    is_answered: true,
    is_skipped: false,
    is_correct: Boolean(a.is_correct),
    points_earned: a.points_earned || 0,
    points_max: a.points_max || 0,
    selected_answer_text: a.selected_answer_text || '—',
    correct_answer_text: a.correct_answer_text || '—',
    selected_answers: a.selected_answers || [],
    matching_pairs: a.matching_pairs || {},
    text_answer: a.text_answer || '',
    explanation: a.explanation || '',
    ai_explanation: a.ai_explanation || '',
    is_flagged: Boolean(a.is_flagged),
  }
}

function MiniSparkline({ trend }) {
  if (!trend || trend.length < 2) return null
  const W = 92
  const H = 26
  const pad = 3
  const stepX = (W - pad * 2) / Math.max(1, trend.length - 1)
  const pts = trend.map((pt, i) => {
    const x = pad + i * stepX
    const y = H - pad - ((Math.max(0, Math.min(100, pt.score)) / 100) * (H - pad * 2))
    return { x, y, isCurrent: pt.is_current }
  })
  const d = pts.map((p, i) => `${i === 0 ? 'M' : 'L'}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ')
  const last = pts[pts.length - 1]
  return (
    <svg width={W} height={H} className="rv-sparkline" aria-hidden="true">
      <path d={d} fill="none" stroke="var(--primary)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
      {pts.map((p, i) => (
        <circle
          key={i}
          cx={p.x}
          cy={p.y}
          r={p.isCurrent ? 3.5 : 2}
          fill={p.isCurrent ? 'var(--primary)' : '#94A3B8'}
        />
      ))}
      <circle cx={last.x} cy={last.y} r="6" fill="var(--primary)" opacity="0.16" />
    </svg>
  )
}

export default function ResultView({ result, sessionId, viewerRole = 'student' }) {
  const navigate = useNavigate()
  const { user } = useAuth()
  const [filter, setFilter] = useState('all')
  const [topicFilter, setTopicFilter] = useState(null)
  const [diagTab, setDiagTab] = useState('all')
  const [highlightId, setHighlightId] = useState(null)
  const [shareOpen, setShareOpen] = useState(false)
  const [zoomImage, setZoomImage] = useState(null)
  const [aiState, setAiState] = useState({})
  const [pdfLoading, setPdfLoading] = useState(false)
  const [tgState, setTgState] = useState({ sending: false, text: '', error: '' })

  const items = useMemo(() => {
    if (Array.isArray(result?.items) && result.items.length > 0) {
      return result.items
    }
    const raw = result?.answers || []
    return [...raw]
      .sort((a, b) => (a.position || 0) - (b.position || 0))
      .map(normalizeLegacyItem)
  }, [result])

  const analytics = result?.analytics || {}
  const examKind = analytics.exam_kind || (result?.is_ent ? 'ent_sim' : 'standard')
  const topicBreakdown = analytics.topic_breakdown || []
  const recommendations = analytics.recommendations || []
  const strongTopics = analytics.strong_topics || []

  const diagSections = useMemo(() => {
    const seen = new Map()
    topicBreakdown.forEach((t) => {
      const k = t.section || '__all__'
      if (!seen.has(k)) {
        seen.set(k, { key: k, label: t.section_label || result?.subject_name || 'Раздел' })
      }
    })
    return Array.from(seen.values())
  }, [topicBreakdown, result?.subject_name])

  const filteredRecs = useMemo(() => {
    if (diagTab === 'all') return recommendations
    return recommendations.filter((r) => (r.section || '__all__') === diagTab)
  }, [recommendations, diagTab])

  const filteredTopics = useMemo(() => {
    if (diagTab === 'all') return topicBreakdown
    return topicBreakdown.filter((t) => (t.section || '__all__') === diagTab)
  }, [topicBreakdown, diagTab])

  const hasWeightedPoints = Boolean(
    result?.total_points > 0 && Math.abs(result.total_points - result.total_questions) > 0.01
  )

  const scorePercent = useMemo(() => {
    if (!result) return 0
    if (hasWeightedPoints) {
      return Math.round((result.earned_points / result.total_points) * 100)
    }
    if (result.total_questions > 0) {
      return Math.round((result.correct_answers / result.total_questions) * 100)
    }
    return Math.round(result.score_percent || 0)
  }, [result, hasWeightedPoints])

  const displayPct = useCountUp(scorePercent, 950)
  const scaled = analytics.scaled_score || null
  const displayScaled = useCountUp(scaled?.score || 0, 950)

  const answerBlocks = useMemo(() => {
    const sections = result?.sections || []
    if (!sections.length) {
      return [{
        key: 'all',
        label: result?.subject_name || 'Все вопросы',
        items: items.map((item, i) => ({ item, num: i + 1 })),
        total: result?.total_questions || items.length,
        correct: result?.correct_answers ?? items.filter(i => i.is_correct).length,
      }]
    }
    const grouped = {}
    items.forEach((it) => {
      const key = it.section || '__none__'
      ;(grouped[key] || (grouped[key] = [])).push(it)
    })
    const hasSections = items.some((it) => Boolean(it.section))
    let cursor = 0
    return sections.map((section) => {
      let blockItems
      if (hasSections) {
        blockItems = (grouped[section.section] || [])
          .slice()
          .sort((a, b) => (a.position || 0) - (b.position || 0))
          .map((item, i) => ({ item, num: i + 1 }))
      } else {
        const count = section.total_questions || 0
        blockItems = items.slice(cursor, cursor + count).map((item, i) => ({ item, num: i + 1 }))
        cursor += count
      }
      return {
        key: section.section,
        label: section.label || section.section_display || 'Секция',
        items: blockItems,
        total: section.total_questions || blockItems.length,
        correct: section.correct_answers,
      }
    })
  }, [result, items])

  if (!result) return null

  const isTeacher = viewerRole === 'teacher'
  const scoreColor = scorePercent >= 70 ? '#16a34a' : scorePercent >= 40 ? '#d97706' : '#dc2626'
  const skippedCount = analytics.skipped_count ?? items.filter((i) => i.is_skipped).length
  const wrongCount = analytics.wrong_count ?? items.filter((i) => !i.is_correct && !i.is_skipped).length
  const correctCount = result.correct_answers ?? items.filter((i) => i.is_correct).length
  const flaggedCount = items.filter((i) => i.is_flagged).length
  const wrongAndSkipped = wrongCount + skippedCount

  const dateText = result.completed_at
    ? new Date(result.completed_at).toLocaleDateString('ru-RU', { day: 'numeric', month: 'short', year: 'numeric' })
    : ''

  const titleMap = {
    ent_sim: 'Результаты ЕНТ',
    ent_trial: 'Результаты ЕНТ',
    nuet_trial: 'Результаты NUET',
    rush: 'Результаты Question Rush',
    duel: 'Результаты дуэли',
    mistakes: 'Работа над ошибками',
    standard: 'Результаты теста',
  }
  const modePillMap = {
    ent_sim: 'Симуляция ЕНТ',
    ent_trial: 'Пробник ЕНТ',
    nuet_trial: 'Пробник NUET',
    rush: 'Question Rush',
    duel: 'Дуэль',
    mistakes: 'Работа над ошибками',
    standard: 'Тренировка',
  }

  const pageTitle = titleMap[examKind] || 'Результаты теста'
  const modePill = modePillMap[examKind] || 'Тест'

  const reportYear = result.completed_at
    ? new Date(result.completed_at).getFullYear()
    : new Date().getFullYear()
  const studentDisplay = result.student_name || result.student_username || ''
  const groupsDisplay = result.student_groups?.length ? result.student_groups.join(', ') : ''
  const docTypeMap = {
    ent_sim: 'Симуляция ЕНТ · Официальный отчёт',
    ent_trial: 'Пробный ЕНТ · Отчёт о результатах',
    nuet_trial: 'NUET Mock Exam · Отчёт о результатах',
    mistakes: 'Работа над ошибками · Отчёт',
    rush: 'Question Rush · Отчёт о результатах',
    duel: 'Дуэль · Отчёт о результатах',
    standard: 'Тестирование · Отчёт о результатах',
  }
  const docHeaderTitle = docTypeMap[examKind] || 'Отчёт о результатах'
  const docHeaderSub = [result.subject_name || modePill, reportYear].filter(Boolean).join(' · ')

  const comp = analytics.comparison || {}
  const cohort = analytics.cohort || null
  const badges = analytics.badges || []

  let headline = 'Хорошая база — разбор ошибок даст быстрый скачок'
  if (scorePercent >= 95) {
    headline = 'Блестяще — уровень топового результата!'
  } else if (comp.is_personal_best) {
    headline = 'Новый личный рекорд! Отличная динамика'
  } else if (scorePercent >= 80) {
    headline = 'Сильный результат — уровень уверенного претендента'
  } else if (scorePercent >= 65) {
    const to80 = Math.max(1, Math.ceil(result.total_questions * 0.8 - correctCount))
    headline = wrongAndSkipped > 0
      ? `Хороший темп! До 80%+ остаётся всего ${to80} ${to80 === 1 ? 'вопрос' : to80 < 5 ? 'вопроса' : 'вопросов'}`
      : 'Хороший уверенный темп!'
  } else if (scorePercent >= 45) {
    headline = 'База собрана — разбор ошибок поднимет балл быстрее всего'
  } else {
    headline = 'Отличная диагностика — теперь точно видно, где набирать баллы'
  }

  const showConfetti = !isTeacher && (scorePercent >= 75 || Boolean(comp.is_personal_best))

  const scrollToReview = (targetFilter) => {
    setTopicFilter(null)
    if (targetFilter) setFilter(targetFilter)
    requestAnimationFrame(() => {
      document.getElementById('review-section')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    })
  }

  const jumpToTopic = (section, subtopic, onlyIssues = true) => {
    setTopicFilter({ section: section || '', subtopic })
    setFilter(onlyIssues ? 'issues' : 'all')
    requestAnimationFrame(() => {
      document.getElementById('review-section')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    })
  }

  const handleTileClick = (item) => {
    const visibleWithTopic =
      !topicFilter ||
      ((item.subtopic || '') === topicFilter.subtopic &&
        (!topicFilter.section || item.section === topicFilter.section))
    const visibleWithFilter =
      visibleWithTopic &&
      (filter === 'all' ||
        (filter === 'issues' && !item.is_correct) ||
        (filter === 'wrong' && !item.is_correct && !item.is_skipped) ||
        (filter === 'skipped' && item.is_skipped) ||
        (filter === 'flagged' && Boolean(item.is_flagged)) ||
        (filter === 'correct' && item.is_correct))
    if (!visibleWithTopic) setTopicFilter(null)
    if (!visibleWithFilter) setFilter('all')
    setTimeout(() => {
      const el = document.getElementById(`review-item-${item.question_id}`)
      if (el) {
        el.scrollIntoView({ behavior: 'smooth', block: 'center' })
        setHighlightId(item.question_id)
        setTimeout(() => setHighlightId((prev) => (prev === item.question_id ? null : prev)), 1700)
      }
    }, 40)
  }

  const requestAiExplain = async (item) => {
    const qid = item.question_id
    setAiState((prev) => ({ ...prev, [qid]: { loading: true, text: prev[qid]?.text || '', error: '' } }))
    try {
      const payload = item.answer_record_id
        ? { answer_record_id: item.answer_record_id }
        : { question_id: qid }
      const res = await testsAPI.aiExplain(sessionId, payload)
      setAiState((prev) => ({
        ...prev,
        [qid]: { loading: false, text: res.data?.explanation || '', error: '' },
      }))
    } catch (err) {
      const msg = err.response?.data?.error || err.response?.data?.detail || 'Не удалось получить разбор'
      setAiState((prev) => ({
        ...prev,
        [qid]: { loading: false, text: '', error: msg },
      }))
    }
  }

  const matchesFilter = (item) => {
    if (topicFilter) {
      if ((item.subtopic || '') !== topicFilter.subtopic) return false
      if (topicFilter.section && item.section !== topicFilter.section) return false
    }
    if (filter === 'issues') return !item.is_correct
    if (filter === 'wrong') return !item.is_correct && !item.is_skipped
    if (filter === 'skipped') return item.is_skipped
    if (filter === 'flagged') return Boolean(item.is_flagged)
    if (filter === 'correct') return item.is_correct
    return true
  }

  const scaledSectionMap = {}
  ;(scaled?.sections || []).forEach((s) => {
    scaledSectionMap[s.section] = s
  })

  const handleDownloadPdf = async () => {
    if (pdfLoading) return
    setPdfLoading(true)
    try {
      const res = isTeacher
        ? await testsAPI.teacherResultPdf(sessionId)
        : await testsAPI.resultPdf(sessionId)
      const blob = new Blob([res.data], { type: 'application/pdf' })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `intellect_protocol_${sessionId}.pdf`
      document.body.appendChild(a)
      a.click()
      a.remove()
      URL.revokeObjectURL(url)
    } catch {
      window.print()
    } finally {
      setPdfLoading(false)
    }
  }

  const handleSendTelegram = async () => {
    if (tgState.sending) return
    setTgState({ sending: true, text: '', error: '' })
    try {
      const res = await testsAPI.sendTelegram(sessionId)
      const who = res.data?.recipient ? `@${String(res.data.recipient).replace(/^@/, '')}` : 'Telegram'
      setTgState({ sending: false, text: `Отчёт отправлен в ${who}`, error: '' })
    } catch (err) {
      setTgState({
        sending: false,
        text: '',
        error: err.response?.data?.error || 'Не удалось отправить отчёт в Telegram',
      })
    }
  }

  const canSendTelegram = isTeacher || Boolean(user?.telegram_connected)

  return (
    <div className="rv-page">
      <ConfettiBurst active={showConfetti} />

      <div className="rv-topbar rv-no-print">
        <button type="button" className="card rv-back-btn" onClick={() => navigate(-1)}>
          <ArrowLeft size={16} strokeWidth={1.75} />
          <span>Назад</span>
        </button>

        <div className="rv-topbar-actions">
          {!isTeacher && (
            <button type="button" className="btn btn-outline rv-action-chip" onClick={() => setShareOpen(true)}>
              <Share2 size={15} strokeWidth={1.75} /> Поделиться
            </button>
          )}
          {canSendTelegram && (
            <button
              type="button"
              className="btn btn-outline rv-action-chip"
              onClick={handleSendTelegram}
              disabled={tgState.sending}
            >
              <Send size={15} strokeWidth={1.75} />
              {tgState.sending ? 'Отправка…' : 'В Telegram'}
            </button>
          )}
          <button
            type="button"
            className="btn btn-outline rv-action-chip"
            onClick={handleDownloadPdf}
            disabled={pdfLoading}
          >
            <Download size={15} strokeWidth={1.75} />
            {pdfLoading ? 'Готовим PDF…' : 'Скачать PDF'}
          </button>
          <button type="button" className="btn btn-outline rv-action-chip" onClick={() => window.print()}>
            <Printer size={15} strokeWidth={1.75} /> Печать
          </button>
        </div>
      </div>

      {(tgState.text || tgState.error) && (
        <div className={`rv-tg-toast rv-no-print ${tgState.error ? 'is-error' : 'is-ok'}`}>
          <span>{tgState.error || tgState.text}</span>
          <button type="button" onClick={() => setTgState({ sending: false, text: '', error: '' })} aria-label="Закрыть">
            <X size={14} />
          </button>
        </div>
      )}

      <header className="card rv-corp-head rv-stagger-1">
        <div className="rv-letterhead">
          <img
            src="/assets/logo.png"
            alt="INTELLECT — Физико-математический центр"
            className="rv-letterhead-logo"
          />
          <div className="rv-letterhead-meta">
            <div className="rv-letterhead-doc">{docHeaderTitle}</div>
            {docHeaderSub && <div className="rv-letterhead-sub">{docHeaderSub}</div>}
          </div>
        </div>
        <div className="rv-gold-rule" />
        <div className="rv-doc-banner">
          <div className="rv-doc-titles">
            <h1 className="rv-title">{pageTitle}</h1>
            <p className="rv-subtitle">{result.subject_name || modePill}</p>
          </div>
          <dl className="rv-passport">
            {studentDisplay && (
              <div className="rv-passport-item">
                <dt>Ученик</dt>
                <dd>{studentDisplay}</dd>
              </div>
            )}
            {groupsDisplay && (
              <div className="rv-passport-item">
                <dt>Группа</dt>
                <dd>{groupsDisplay}</dd>
              </div>
            )}
            {dateText && (
              <div className="rv-passport-item">
                <dt>Дата</dt>
                <dd>{dateText}</dd>
              </div>
            )}
            <div className="rv-passport-item">
              <dt>Протокол</dt>
              <dd>№{sessionId}</dd>
            </div>
          </dl>
        </div>
      </header>

      {/* HERO */}
      <section className="rv-hero card rv-stagger-1">
        <div className="rv-hero-accent" />
        <div className="rv-hero-inner">
          <div className="rv-hero-ring">
            <ProgressRing size={156} strokeWidth={11} percent={scorePercent} color={scoreColor}>
              <span className="rv-ring-pct" style={{ color: scoreColor }}>
                {displayPct}<span className="rv-ring-pct-sym">%</span>
              </span>
              <span className="rv-ring-sub">
                {hasWeightedPoints
                  ? `${fmtPts(result.earned_points)} / ${fmtPts(result.total_points)} б.`
                  : `${correctCount} / ${result.total_questions}`}
              </span>
            </ProgressRing>
          </div>

          <div className="rv-hero-content">
            <div className="rv-hero-pills">
              <span className="rv-mode-pill">{modePill}</span>
              {comp.delta_percent != null && (
                <span className={`rv-delta-pill ${comp.delta_percent >= 0 ? 'is-up' : 'is-down'}`}>
                  {comp.delta_percent > 0 ? `+${comp.delta_percent}%` : `${comp.delta_percent}%`} к {comp.prev_label}
                </span>
              )}
            </div>

            <h2 className="rv-headline">{headline}</h2>

            {badges.length > 0 && (
              <div className="rv-badges">
                {badges.map((b) => (
                  <span key={b.code} className="rv-badge">
                    <span>{b.icon}</span>
                    <span>{b.label}</span>
                  </span>
                ))}
              </div>
            )}

            {scaled && scaled.kind === 'ent' && (
              <div className="rv-scale-box">
                <div className="rv-scale-head">
                  <div className="rv-scale-score-wrap">
                    <span className="rv-scale-num">{displayScaled}</span>
                    <span className="rv-scale-max">/ 140 баллов</span>
                    {scaled.is_projected && <span className="rv-scale-tag">ориентир</span>}
                  </div>
                  <span className={`rv-threshold-pill ${scaled.thresholds_passed ? 'is-ok' : 'is-warn'}`}>
                    {scaled.thresholds_passed
                      ? 'Пороги пройдены'
                      : `Ниже порога: ${scaled.failed_thresholds.join(', ')}`}
                  </span>
                </div>

                <div className="rv-ruler">
                  <div className="rv-ruler-track">
                    <div
                      className="rv-ruler-fill"
                      style={{
                        width: `${Math.min(100, Math.max(2, (scaled.score / 140) * 100))}%`,
                        background: scoreColor,
                      }}
                    />
                    <div
                      className="rv-ruler-pin"
                      style={{ left: `${Math.min(98, Math.max(2, (scaled.score / 140) * 100))}%` }}
                    />
                  </div>
                  <div className="rv-ruler-marks">
                    <span>0</span>
                    <span style={{ left: `${(50 / 140) * 100}%` }} className="rv-ruler-mark">Порог 50</span>
                    <span style={{ left: `${(75 / 140) * 100}%` }} className="rv-ruler-mark">База 75</span>
                    <span style={{ left: `${(100 / 140) * 100}%` }} className="rv-ruler-mark">Грант 100+</span>
                    <span>140</span>
                  </div>
                </div>

                {scaled.grant_preview && (
                  <Link
                    to={`/grant-calc?score=${scaled.score}`}
                    className="rv-grant-strip"
                  >
                    <div className="rv-grant-strip-text">
                      <strong>
                        🏛️ Проходной в {scaled.grant_preview.eligible_count} из {scaled.grant_preview.total_universities} вузов
                      </strong>
                      <span>
                        {scaled.grant_preview.realistic
                          ? `Реалистично: ${scaled.grant_preview.realistic.name} (${scaled.grant_preview.realistic.min_score} б.)`
                          : scaled.grant_preview.safe
                            ? `Надёжно: ${scaled.grant_preview.safe.name} (${scaled.grant_preview.safe.min_score} б.)`
                            : scaled.grant_preview.dream
                              ? `До цели «${scaled.grant_preview.dream.name}»: ${Math.abs(scaled.grant_preview.dream.gap)} б.`
                              : 'Открыть калькулятор грантов'}
                      </span>
                    </div>
                    <ChevronRight size={16} />
                  </Link>
                )}
              </div>
            )}

            {scaled && scaled.kind === 'ent_trial' && (
              <div className="rv-scale-box">
                <div className="rv-scale-head">
                  <div className="rv-scale-score-wrap">
                    <span className="rv-scale-num">{displayScaled}</span>
                    <span className="rv-scale-max">/ {scaled.max} баллов</span>
                    <span className="rv-scale-tag">Пробник · {scaled.section_count || scaled.sections?.length || 0} блока</span>
                  </div>
                  <span className={`rv-threshold-pill ${scaled.thresholds_passed ? 'is-ok' : 'is-warn'}`}>
                    {scaled.thresholds_passed
                      ? 'Пороги блоков пройдены'
                      : `Ниже порога: ${scaled.failed_thresholds.join(', ')}`}
                  </span>
                </div>

                {scaled.sections?.length > 0 && (
                  <div className="rv-trial-blocks">
                    {scaled.sections.map((sec) => (
                      <div key={sec.section} className="rv-trial-block">
                        <div className="rv-trial-block-name">{sec.label}</div>
                        <div className="rv-trial-block-nums">
                          <strong>{sec.score}</strong>
                          <span>/ {sec.max}</span>
                          <span className={`rv-nuet-status ${sec.passes ? 'is-ok' : 'is-warn'}`}>
                            {sec.passes ? '✓ порог' : `< ${Math.round(sec.threshold)}`}
                          </span>
                        </div>
                      </div>
                    ))}
                  </div>
                )}

                <div className="rv-ruler">
                  <div className="rv-ruler-track">
                    <div
                      className="rv-ruler-fill"
                      style={{
                        width: `${Math.min(100, Math.max(2, scorePercent))}%`,
                        background: scoreColor,
                      }}
                    />
                    <div
                      className="rv-ruler-pin"
                      style={{ left: `${Math.min(98, Math.max(2, scorePercent))}%` }}
                    />
                  </div>
                  <div className="rv-ruler-marks">
                    <span>0%</span>
                    <span style={{ left: '50%' }} className="rv-ruler-mark">50%</span>
                    <span style={{ left: '70%' }} className="rv-ruler-mark">70%</span>
                    <span style={{ left: '85%' }} className="rv-ruler-mark">85%</span>
                    <span>100%</span>
                  </div>
                </div>
                <div className="rv-nuet-legend">
                  <span className={`rv-nuet-legend-item ${scorePercent >= 50 ? 'is-passed' : ''}`}>50%+ База</span>
                  <span className={`rv-nuet-legend-item ${scorePercent >= 70 ? 'is-passed' : ''}`}>70%+ Уверенно</span>
                  <span className={`rv-nuet-legend-item ${scorePercent >= 85 ? 'is-passed' : ''}`}>85%+ Топ</span>
                  <span className="rv-trial-scale-note">Шкала /140 и вузы — в полной симуляции ЕНТ</span>
                </div>
              </div>
            )}

            {scaled && scaled.kind === 'nuet' && (
              <div className="rv-scale-box">
                <div className="rv-scale-head">
                  <div className="rv-scale-score-wrap">
                    <span className="rv-scale-num">{displayScaled}</span>
                    <span className="rv-scale-max">/ {scaled.max} баллов NUET</span>
                  </div>
                  <span className={`rv-threshold-pill ${scaled.thresholds_passed ? 'is-ok' : 'is-warn'}`}>
                    {scaled.thresholds_passed
                      ? 'Порог пройден'
                      : `Ниже порога: ${scaled.failed_thresholds.join(', ')}`}
                  </span>
                </div>

                {scaled.sections?.length > 0 && (
                  <div className="rv-nuet-sections">
                    {scaled.sections.map((ns) => (
                      <div key={ns.section} className="rv-nuet-card">
                        <div className="rv-nuet-name">{ns.label}</div>
                        <div className="rv-nuet-score">
                          <strong>{Math.round(ns.score)}</strong>
                          <span>/ {Math.round(ns.max)}</span>
                          <span className={`rv-nuet-status ${ns.passes ? 'is-ok' : 'is-warn'}`}>
                            {ns.passes ? '✓ порог' : `< ${Math.round(ns.threshold)}`}
                          </span>
                        </div>
                      </div>
                    ))}
                  </div>
                )}

                {scaled.zones?.length > 0 && (
                  <>
                    <div className="rv-ruler">
                      <div className="rv-ruler-track">
                        <div
                          className="rv-ruler-fill"
                          style={{
                            width: `${Math.min(100, Math.max(2, (scaled.score / scaled.max) * 100))}%`,
                            background: scoreColor,
                          }}
                        />
                        <div
                          className="rv-ruler-pin"
                          style={{ left: `${Math.min(98, Math.max(2, (scaled.score / scaled.max) * 100))}%` }}
                        />
                      </div>
                      <div className="rv-ruler-marks">
                        <span>0</span>
                        {scaled.zones.map((z) => (
                          <span
                            key={z.label}
                            style={{ left: `${(z.score / scaled.max) * 100}%` }}
                            className="rv-ruler-mark"
                          >
                            {z.score}
                          </span>
                        ))}
                        <span>{scaled.max}</span>
                      </div>
                    </div>
                    <div className="rv-nuet-legend">
                      {scaled.zones.map((z) => (
                        <span
                          key={z.label}
                          className={`rv-nuet-legend-item ${scaled.score >= z.score ? 'is-passed' : ''}`}
                        >
                          {z.score}+ {z.label}
                        </span>
                      ))}
                    </div>
                  </>
                )}
              </div>
            )}

            <div className="rv-hero-actions rv-no-print">
              {!isTeacher ? (
                <>
                  <button
                    type="button"
                    className="btn btn-primary rv-cta-primary"
                    onClick={() => scrollToReview(wrongCount > 0 ? 'wrong' : skippedCount > 0 ? 'skipped' : 'all')}
                  >
                    {wrongAndSkipped > 0
                      ? `Разобрать ${wrongAndSkipped} ${pluralErrors(wrongAndSkipped)}`
                      : 'Посмотреть разбор'}
                  </button>
                  {wrongAndSkipped > 0 && (
                    <button
                      type="button"
                      className="btn btn-secondary rv-cta-secondary"
                      onClick={() => navigate(`/test/mistakes/${sessionId}`)}
                    >
                      <RotateCcw size={15} /> Перерешать ошибки ({wrongAndSkipped})
                    </button>
                  )}
                  <button
                    type="button"
                    className="btn btn-outline rv-cta-secondary"
                    onClick={() => setShareOpen(true)}
                  >
                    <Share2 size={15} /> Stories-карточка
                  </button>
                </>
              ) : (
                <>
                  <button
                    type="button"
                    className="btn btn-primary rv-cta-primary"
                    onClick={() => scrollToReview(wrongCount > 0 ? 'wrong' : skippedCount > 0 ? 'skipped' : 'all')}
                  >
                    {wrongAndSkipped > 0 ? `К ошибкам (${wrongAndSkipped})` : 'Смотреть разбор'}
                  </button>
                  <Link to="/teacher/tests" className="btn btn-outline rv-cta-secondary">
                    Все тесты
                  </Link>
                  {result.student_id && (
                    <Link to={`/teacher/tests?student=${result.student_id}`} className="btn btn-outline rv-cta-secondary">
                      История ученика
                    </Link>
                  )}
                </>
              )}
            </div>
          </div>
        </div>
      </section>

      {/* BENTO KPI GRID */}
      <section className="rv-bento rv-stagger-2">
        <div className="card rv-bento-card">
          <div className="rv-bento-head">
            <CheckCircle2 size={15} className="rv-bento-ico is-green" />
            <span>Ответы</span>
          </div>
          <div className="rv-bento-val">{correctCount} / {result.total_questions}</div>
          <div className="rv-bento-sub">{wrongCount} ош. · {skippedCount} проп.</div>
        </div>

        <div className="card rv-bento-card">
          <div className="rv-bento-head">
            <TrendingUp size={15} className="rv-bento-ico is-blue" />
            <span>Динамика</span>
          </div>
          {comp.delta_percent != null ? (
            <>
              <div className="rv-bento-val-row">
                <span className="rv-bento-val" style={{ color: comp.delta_percent >= 0 ? '#16a34a' : '#dc2626' }}>
                  {comp.delta_percent > 0 ? `+${comp.delta_percent}%` : `${comp.delta_percent}%`}
                </span>
                <MiniSparkline trend={comp.trend} />
              </div>
              <div className="rv-bento-sub">к {comp.prev_label}</div>
            </>
          ) : (
            <>
              <div className="rv-bento-val">Попытка №{comp.attempt_number || 1}</div>
              <div className="rv-bento-sub">Точка отсчёта задана</div>
            </>
          )}
        </div>

        <div className="card rv-bento-card">
          <div className="rv-bento-head">
            <Clock size={15} className="rv-bento-ico is-amber" />
            <span>Время и темп</span>
          </div>
          <div className="rv-bento-val">{formatDuration(analytics.duration_seconds)}</div>
          <div className="rv-bento-sub">
            {analytics.avg_seconds_per_question != null
              ? `~${analytics.avg_seconds_per_question} сек / вопрос`
              : result.time_limit ? `Лимит ${formatDuration(result.time_limit)}` : 'Без учёта времени'}
          </div>
        </div>

        <div className="card rv-bento-card">
          <div className="rv-bento-head">
            {cohort ? <Award size={15} className="rv-bento-ico is-gold" /> : <Flame size={15} className="rv-bento-ico is-orange" />}
            <span>{cohort ? 'В потоке' : 'Серия'}</span>
          </div>
          {cohort ? (
            cohort.percentile >= 50 ? (
              <>
                <div className="rv-bento-val">Топ {Math.max(1, 100 - cohort.percentile)}%</div>
                <div className="rv-bento-sub">Лучше {cohort.percentile}% · средн. {cohort.avg_percent}%</div>
              </>
            ) : (
              <>
                <div className="rv-bento-val">Средний {cohort.avg_percent}%</div>
                <div className="rv-bento-sub">
                  {cohort.avg_percent > scorePercent
                    ? `До среднего +${Number((cohort.avg_percent - scorePercent).toFixed(1))}%`
                    : `${cohort.participants} участников`}
                </div>
              </>
            )
          ) : (
            <>
              <div className="rv-bento-val">🔥 {analytics.max_correct_streak || 0}</div>
              <div className="rv-bento-sub">макс. серия верных подряд</div>
            </>
          )}
        </div>
      </section>

      {/* SECTIONS BREAKDOWN + SMART INSIGHT */}
      {((result.sections && result.sections.length > 0) || analytics.insight) && (
        <section className="card rv-sections-card rv-stagger-3">
          {result.sections && result.sections.length > 0 && (
            <>
              <div className="rv-card-eyebrow">Результаты по секциям</div>
              <div className="rv-sections-grid">
                {result.sections.map((s) => {
                  const pct = s.points_max > 0 ? Math.round((s.points_earned / s.points_max) * 100) : 0
                  const barColor = pct >= 70 ? '#16a34a' : pct >= 40 ? '#d97706' : '#dc2626'
                  const sInfo = scaledSectionMap[s.section]
                  const label = s.label || s.section_display
                  const showSubjTag = s.subject_name && s.subject_name !== label && !s.subject_name.startsWith('Пробные от INTELLECT')
                  const isNuet = scaled?.kind === 'nuet'
                  const ptsEarned = Number(s.points_earned) || 0
                  const ptsMax = Number(s.points_max) || 0
                  const totalQ = Number(s.total_questions) || 0
                  const correctQ = Number(s.correct_answers) || 0
                  const hasWeightedSectionPts =
                    !isNuet &&
                    ptsMax > 0 &&
                    (Math.abs(ptsMax - totalQ) > 0.01 || Math.abs(ptsEarned - correctQ) > 0.01)
                  const entScaledDiffers =
                    scaled?.kind === 'ent' &&
                    sInfo &&
                    (Math.abs((Number(sInfo.max) || 0) - ptsMax) > 0.01 ||
                      Math.abs((Number(sInfo.score) || 0) - ptsEarned) > 0.01)
                  return (
                    <div key={s.section} className="rv-section-row">
                      <div className="rv-section-top">
                        <div className="rv-section-title">
                          <strong>{label}</strong>
                          {showSubjTag && <span className="rv-subj-pill">{s.subject_name}</span>}
                        </div>
                        <div className="rv-section-nums">
                          <span>Верно: <b>{s.correct_answers}/{s.total_questions}</b></span>
                          {hasWeightedSectionPts && (
                            <span>Баллы: <b>{fmtPts(ptsEarned)}/{fmtPts(ptsMax)}</b></span>
                          )}
                          {sInfo && (
                            <span className={`rv-sec-thresh ${sInfo.passes ? 'is-ok' : 'is-warn'}`}>
                              {isNuet || entScaledDiffers
                                ? `${Math.round(sInfo.score)}/${Math.round(sInfo.max)} б.`
                                : (sInfo.passes ? '✓ порог' : `порог ${Math.round(sInfo.threshold)}`)}
                            </span>
                          )}
                          <span className="rv-section-pct" style={{ color: barColor }}>{pct}%</span>
                        </div>
                      </div>
                      <div className="rv-bar-track">
                        <div className="rv-bar-fill" style={{ width: `${pct}%`, background: barColor }} />
                      </div>
                    </div>
                  )
                })}
              </div>
            </>
          )}

          {analytics.insight && (
            <div className="rv-insight">
              <Lightbulb size={18} className="rv-insight-ico" />
              <div>
                <strong>Точка роста: </strong>
                <span>{analytics.insight}</span>
              </div>
            </div>
          )}
        </section>
      )}

      {/* TOPIC DIAGNOSTICS & PINPOINT ACTION PLAN */}
      {topicBreakdown.length > 0 && (
        <section className="card rv-diag-card rv-stagger-3">
          <div className="rv-diag-head">
            <div>
              <div className="rv-card-eyebrow" style={{ marginBottom: 4 }}>Диагностика по темам и план работы</div>
              <p className="rv-diag-sub">
                Точечный разбор по конкретным темам и типам задач — нажмите на любую тему, чтобы перейти к её заданиям.
              </p>
            </div>
            {diagSections.length > 1 && (
              <div className="rv-diag-tabs rv-no-print">
                <button
                  type="button"
                  className={`rv-diag-tab ${diagTab === 'all' ? 'is-active' : ''}`}
                  onClick={() => setDiagTab('all')}
                >
                  Все разделы
                </button>
                {diagSections.map((sec) => (
                  <button
                    key={sec.key}
                    type="button"
                    className={`rv-diag-tab ${diagTab === sec.key ? 'is-active' : ''}`}
                    onClick={() => setDiagTab(sec.key)}
                  >
                    {sec.label}
                  </button>
                ))}
              </div>
            )}
          </div>

          {filteredRecs.length > 0 && (
            <div className="rv-diag-block">
              <div className="rv-diag-block-title">Что подтянуть в первую очередь</div>
              <div className="rv-rec-grid">
                {filteredRecs.map((rec) => {
                  const issueCnt = (rec.wrong || 0) + (rec.skipped || 0)
                  const isHigh = rec.priority === 'high'
                  return (
                    <div key={`${rec.section}-${rec.subtopic}`} className={`rv-rec-card ${isHigh ? 'is-high' : 'is-mid'}`}>
                      <div className="rv-rec-top">
                        <span className={`rv-rec-priority ${isHigh ? 'is-high' : 'is-mid'}`}>
                          {isHigh ? 'Критично' : 'Зона роста'}
                        </span>
                        <span className="rv-rec-sec">
                          {rec.section_label} · <b>−{rec.lost_points} б.</b>
                        </span>
                      </div>

                      <div className="rv-rec-title-row">
                        <strong className="rv-rec-topic">{rec.subtopic}</strong>
                        <span className="rv-rec-stat">
                          {rec.correct}/{rec.total} ({rec.accuracy}%)
                        </span>
                      </div>

                      {rec.wrong_task_types?.length > 0 && (
                        <div className="rv-rec-types">
                          <span className="rv-rec-types-lbl">Ошибки в типах:</span>
                          {rec.wrong_task_types.map((tt) => (
                            <span key={tt} className="rv-rec-type-chip">{tt}</span>
                          ))}
                        </div>
                      )}

                      {rec.advice && <p className="rv-rec-advice">{rec.advice}</p>}

                      <button
                        type="button"
                        className="rv-rec-btn rv-no-print"
                        onClick={() => jumpToTopic(rec.section, rec.subtopic, true)}
                      >
                        Разобрать ошибки ({issueCnt}) <ChevronRight size={14} />
                      </button>
                    </div>
                  )
                })}
              </div>
            </div>
          )}

          <div className="rv-diag-block">
            <div className="rv-diag-block-title">Все темы в этом тесте</div>
            <div className="rv-topic-bars">
              {filteredTopics.map((t) => {
                const barCol = t.accuracy >= 75 ? '#16a34a' : t.accuracy >= 50 ? '#d97706' : '#dc2626'
                const hasIssues = (t.wrong || 0) + (t.skipped || 0) > 0
                const isSelected =
                  topicFilter &&
                  topicFilter.subtopic === t.subtopic &&
                  (!topicFilter.section || topicFilter.section === t.section)
                return (
                  <button
                    key={`${t.section}-${t.subtopic}`}
                    type="button"
                    className={`rv-topic-row ${isSelected ? 'is-selected' : ''}`}
                    onClick={() => jumpToTopic(t.section, t.subtopic, hasIssues)}
                  >
                    <div className="rv-topic-row-top">
                      <div className="rv-topic-row-name">
                        <strong>{t.subtopic}</strong>
                        {diagTab === 'all' && diagSections.length > 1 && (
                          <span className="rv-topic-row-sec">{t.section_label}</span>
                        )}
                      </div>
                      <div className="rv-topic-row-nums">
                        <span>{t.correct}/{t.total}</span>
                        <b style={{ color: barCol }}>{t.accuracy}%</b>
                      </div>
                    </div>
                    <div className="rv-bar-track">
                      <div className="rv-bar-fill" style={{ width: `${t.accuracy}%`, background: barCol }} />
                    </div>
                  </button>
                )
              })}
            </div>
          </div>

          {strongTopics.length > 0 && (
            <div className="rv-strong-strip">
              <span className="rv-strong-lbl">Уверенные темы:</span>
              {strongTopics.map((st) => (
                <button
                  key={`${st.section}-${st.subtopic}`}
                  type="button"
                  className="rv-strong-chip"
                  onClick={() => jumpToTopic(st.section, st.subtopic, false)}
                >
                  ✓ {st.subtopic} ({st.correct}/{st.total})
                </button>
              ))}
            </div>
          )}
        </section>
      )}

      <footer className="rv-corp-footer rv-print-only">
        <span>© {reportYear} INTELLECT · Физико-математический центр · Для учеников центра</span>
        <span>ent.pmci.kz · Протокол №{sessionId}</span>
      </footer>

      {/* HEATMAP + FILTERED REVIEW */}
      <section id="review-section" className="card rv-review-card rv-stagger-3">
        <div className="rv-print-review-head rv-print-only">
          <div className="rv-letterhead">
            <img
              src="/assets/logo.png"
              alt="INTELLECT — Физико-математический центр"
              className="rv-letterhead-logo rv-letterhead-logo--sm"
            />
            <div className="rv-letterhead-meta">
              <div className="rv-letterhead-doc">Разбор ответов · {pageTitle}</div>
              <div className="rv-letterhead-sub">
                {[studentDisplay, `Протокол №${sessionId}`].filter(Boolean).join(' · ')}
              </div>
            </div>
          </div>
          <div className="rv-gold-rule" />
        </div>
        <div className="rv-review-header">
          <div>
            <div className="rv-card-eyebrow" style={{ marginBottom: 4 }}>Карта и разбор ответов</div>
            <p className="rv-review-hint rv-no-print">
              Нажмите на любую плитку ниже, чтобы перейти к заданию. Для ошибок доступен пошаговый AI-разбор.
            </p>
          </div>
          <div className="rv-filter-pills rv-no-print">
            {[
              { id: 'all', label: `Все (${items.length})` },
              ...(wrongAndSkipped > 0 && wrongCount > 0 && skippedCount > 0
                ? [{ id: 'issues', label: `Ошибки и пропуски (${wrongAndSkipped})` }]
                : []),
              { id: 'wrong', label: `Ошибки (${wrongCount})` },
              { id: 'skipped', label: `Пропущенные (${skippedCount})` },
              ...(flaggedCount > 0 ? [{ id: 'flagged', label: `🚩 Флажки (${flaggedCount})` }] : []),
              { id: 'correct', label: `Верные (${correctCount})` },
            ].map((pill) => (
              <button
                key={pill.id}
                type="button"
                className={`rv-filter-pill ${filter === pill.id ? 'is-active' : ''}`}
                onClick={() => setFilter(pill.id)}
              >
                {pill.label}
              </button>
            ))}
          </div>
          {topicFilter && (
            <div className="rv-active-topic-bar rv-no-print">
              <span>
                Фильтр по теме: <strong>«{topicFilter.subtopic}»</strong>
              </span>
              <button
                type="button"
                className="rv-active-topic-clear"
                onClick={() => {
                  setTopicFilter(null)
                  if (filter === 'issues') setFilter('all')
                }}
              >
                <X size={13} /> Сбросить тему
              </button>
            </div>
          )}
        </div>

        {/* Interactive Heatmap */}
        <div className="rv-heatmap-wrap rv-no-print">
          {answerBlocks.map((block) => (
            <div key={block.key} className="rv-heatmap-block">
              {answerBlocks.length > 1 && (
                <div className="rv-heatmap-label">
                  <span>{block.label}</span>
                  <span>{block.correct}/{block.total}</span>
                </div>
              )}
              <div className="rv-heatmap-grid">
                {block.items.map(({ item, num }) => {
                  const st = item.is_skipped ? 'skipped' : item.is_correct ? 'correct' : 'wrong'
                  return (
                    <button
                      key={`${block.key}-${item.question_id}`}
                      type="button"
                      className={`rv-tile is-${st} ${item.is_flagged ? 'is-flagged' : ''}`}
                      title={`Вопрос ${num}: ${item.is_skipped ? 'Пропущен' : item.is_correct ? 'Верно' : 'Ошибка'}${item.is_flagged ? ' · 🚩' : ''}`}
                      onClick={() => handleTileClick(item)}
                    >
                      {num}
                    </button>
                  )
                })}
              </div>
            </div>
          ))}
        </div>

        {/* Filtered Questions List */}
        <div className="rv-review-list">
          {answerBlocks.map((block) => {
            const visibleItems = block.items.filter(({ item }) => matchesFilter(item))
            if (visibleItems.length === 0) return null
            return (
              <div key={block.key} className="rv-block-group">
                <div className="rv-block-head">
                  <strong>{block.label}</strong>
                  <div className="rv-block-meta">
                    <span className="rv-block-score">{block.correct}/{block.total} верно</span>
                    {dateText && <span>{dateText}</span>}
                  </div>
                </div>

                {visibleItems.map(({ item, num }) => {
                  const isSkipped = item.is_skipped
                  const isCorrect = item.is_correct
                  const statusLabel = isSkipped ? 'Пропущен' : isCorrect ? 'Верно' : 'Ошибка'
                  const statusCls = isSkipped ? 'is-skipped' : isCorrect ? 'is-correct' : 'is-wrong'
                  const Icon = isSkipped ? MinusCircle : isCorrect ? CheckCircle2 : XCircle
                  const ai = aiState[item.question_id]
                  const aiText = ai?.text || item.ai_explanation || ''
                  const explanationText = cleanExplanation(item.explanation)

                  return (
                    <div
                      key={item.question_id}
                      id={`review-item-${item.question_id}`}
                      className={`review-item rv-review-item ${highlightId === item.question_id ? 'is-highlighted' : ''}`}
                    >
                      <div className="rv-item-top">
                        <div className="rv-item-badges">
                          <span className={`rv-status-badge ${statusCls}`}>
                            <Icon size={13} strokeWidth={2.2} />
                            {statusLabel}
                          </span>
                          {item.is_flagged && <span className="rv-flag-badge">🚩 Флажок</span>}
                          {item.subtopic ? (
                            <>
                              <span className="rv-topic-badge rv-subtopic-badge">{item.subtopic}</span>
                              {item.task_type && <span className="rv-tasktype-badge">{item.task_type}</span>}
                            </>
                          ) : (
                            item.topic_name && <span className="rv-topic-badge">{item.topic_name}</span>
                          )}
                        </div>
                        <span className={`rv-points-badge ${statusCls}`}>
                          {isCorrect ? `+${item.points_earned}` : `${item.points_earned}/${item.points_max}`}
                        </span>
                      </div>

                      <div className="rv-item-question">
                        <span className="rv-item-num">{num}.</span>
                        <div className="rv-item-qtext">
                          <FormattedText text={item.question_text} />
                        </div>
                      </div>

                      {item.question_image && (
                        <div className="rv-item-img-wrap">
                          <button
                            type="button"
                            className="rv-item-img-btn"
                            onClick={() => setZoomImage(item.question_image)}
                            title="Увеличить изображение"
                          >
                            <img src={item.question_image} alt="К задаче" className="question-image rv-item-img" />
                            <span className="rv-img-zoom-hint rv-no-print"><ZoomIn size={14} /> Увеличить</span>
                          </button>
                        </div>
                      )}

                      <div className="rv-item-answers">
                        {isSkipped ? (
                          <>
                            <div className="rv-ans-line is-skipped">
                              <MinusCircle size={14} /> Ответ не дан (вопрос пропущен)
                            </div>
                            <div className="rv-ans-line is-correct">
                              <CheckCircle2 size={14} />
                              <span>Правильный ответ: <FormattedText text={item.correct_answer_text} /></span>
                            </div>
                          </>
                        ) : item.question_type === 'single_choice' ? (
                          isCorrect ? (
                            <div className="rv-ans-line is-correct">
                              <CheckCircle2 size={14} />
                              <FormattedText text={item.selected_answer_text} />
                            </div>
                          ) : (
                            <>
                              <div className="rv-ans-line is-wrong">
                                <XCircle size={14} />
                                <span>{isTeacher ? 'Ответ ученика: ' : 'Ваш ответ: '}
                                  <FormattedText text={item.selected_answer_text} />
                                </span>
                              </div>
                              <div className="rv-ans-line is-correct">
                                <CheckCircle2 size={14} />
                                <span>Правильный ответ: <FormattedText text={item.correct_answer_text} /></span>
                              </div>
                            </>
                          )
                        ) : (
                          <>
                            <div className={`rv-ans-line ${isCorrect ? 'is-correct' : 'is-wrong'}`}>
                              {isCorrect ? <CheckCircle2 size={14} /> : <XCircle size={14} />}
                              <span>
                                {item.question_type === 'matching' ? 'Ваши пары: ' : isTeacher ? 'Ответ ученика: ' : 'Ваш ответ: '}
                                <FormattedText text={item.selected_answer_text} />
                              </span>
                            </div>
                            {!isCorrect && (
                              <div className="rv-ans-line is-correct">
                                <CheckCircle2 size={14} />
                                <span>
                                  {item.question_type === 'matching' ? 'Правильные пары: ' : 'Правильный ответ: '}
                                  <FormattedText text={item.correct_answer_text} />
                                </span>
                              </div>
                            )}
                          </>
                        )}
                      </div>

                      {explanationText && (
                        <div className="review-explanation">
                          <strong>Пояснение: </strong>
                          <FormattedText text={explanationText} markdown />
                        </div>
                      )}

                      {!isCorrect && (
                        <div className="rv-ai-wrap">
                          {aiText ? (
                            <div className="review-ai">
                              <Sparkles size={16} className="rv-ai-ico" />
                              <div className="rv-ai-body">
                                <div className="rv-ai-title">AI-разбор</div>
                                <FormattedText text={aiText} markdown />
                              </div>
                            </div>
                          ) : (
                            <div className="rv-no-print">
                              <button
                                type="button"
                                className="rv-ai-btn"
                                disabled={ai?.loading}
                                onClick={() => requestAiExplain(item)}
                              >
                                <Sparkles size={14} />
                                {ai?.loading ? 'Готовим разбор…' : 'Объяснить с AI'}
                              </button>
                              {ai?.error && <div className="rv-ai-error">{ai.error}</div>}
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  )
                })}
              </div>
            )
          })}

          {items.filter(matchesFilter).length === 0 && (
            <div className="rv-empty-filter">
              {filter === 'wrong'
                ? 'Ошибок нет — отличная точность!'
                : filter === 'skipped'
                  ? 'Пропущенных вопросов нет.'
                  : 'В этом фильтре нет вопросов.'}
            </div>
          )}
        </div>
      </section>

      <footer className="rv-corp-footer">
        <span>© {reportYear} INTELLECT · Физико-математический центр · Для учеников центра</span>
        <span>ent.pmci.kz · Протокол №{sessionId}</span>
      </footer>

      <div className="rv-footer-nav rv-no-print">
        {!isTeacher ? (
          <>
            <Link to="/" className="btn btn-primary">На дашборд</Link>
            <Link to="/history" className="btn btn-outline">Мои результаты</Link>
            <Link to="/subjects" className="btn btn-outline">
              <RotateCcw size={15} /> Новый тест
            </Link>
          </>
        ) : (
          <>
            <Link to="/teacher/tests" className="btn btn-primary">К списку тестов</Link>
            {result.student_id && (
              <Link to={`/teacher/tests?student=${result.student_id}`} className="btn btn-outline">
                Все тесты ученика
              </Link>
            )}
          </>
        )}
      </div>

      <ShareResultCard
        open={shareOpen}
        onClose={() => setShareOpen(false)}
        result={result}
        scorePercent={scorePercent}
        dateText={dateText}
      />

      {zoomImage && (
        <div className="modal-overlay rv-no-print" onClick={() => setZoomImage(null)}>
          <div className="rv-lightbox" onClick={(e) => e.stopPropagation()}>
            <button type="button" className="rv-lightbox-close" onClick={() => setZoomImage(null)}>
              <X size={20} />
            </button>
            <img src={zoomImage} alt="Увеличенное изображение" className="rv-lightbox-img" />
          </div>
        </div>
      )}
    </div>
  )
}
