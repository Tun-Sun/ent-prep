import { useState, useEffect, useRef } from 'react'
import { questionsAPI } from '../api'
import FormattedText from './FormattedText'
import {
  Check,
  X,
  Edit3,
  Trash2,
  Save,
  RefreshCw,
  ImagePlus,
  AlertTriangle,
  ChevronDown,
  ChevronRight,
  ZoomIn,
} from 'lucide-react'

export const DIFF_LABELS = { easy: 'Лёгкий', medium: 'Средний', hard: 'Сложный' }

export const TYPE_LABELS = {
  single_choice: '1 ответ',
  multiple_choice: 'Несколько',
  short_answer: 'Короткий ответ',
  matching: 'Соответствие',
  open_answer: 'Открытый',
}

export function getQuestionIssues(q) {
  const issues = []
  const answers = q.answers || []
  const correctCount = answers.filter(a => a.is_correct).length
  if (q.question_type !== 'open_answer' && correctCount === 0) {
    issues.push({ key: 'no_key', label: 'Нет ключа!' })
  }
  if (q.verification_status === 'draft') {
    issues.push({ key: 'draft', label: 'Черновик' })
  }
  if (q.source_type === 'authorial' && !q.image) {
    issues.push({ key: 'no_image', label: 'Нет картинки' })
  }
  if ((q.text || '').toLowerCase().includes('ответ:')) {
    issues.push({ key: 'spoiler', label: 'Спойлер в тексте' })
  }
  return issues
}

export function ImageLightboxModal({ src, onClose }) {
  useEffect(() => {
    if (!src) return undefined
    const onKey = (e) => { if (e.key === 'Escape') onClose?.() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [src, onClose])

  if (!src) return null
  return (
    <div className="q-lightbox" onClick={onClose}>
      <button type="button" className="q-lightbox-close" onClick={onClose} aria-label="Закрыть">
        <X size={20} />
      </button>
      <img src={src} alt="Увеличенное изображение вопроса" onClick={e => e.stopPropagation()} />
    </div>
  )
}

export function QuestionAnswersPreview({ question, onZoomImage }) {
  const answers = question.answers || []
  const correctCount = answers.filter(a => a.is_correct).length
  if (answers.length === 0) {
    return question.question_type === 'open_answer' ? null : (
      <div className="q-no-key-alert">
        <AlertTriangle size={14} /> Варианты ответов отсутствуют
      </div>
    )
  }

  return (
    <div>
      {question.question_type !== 'open_answer' && correctCount === 0 && (
        <div className="q-no-key-alert" style={{ marginBottom: 8 }}>
          <AlertTriangle size={14} /> Правильный ответ не отмечен
        </div>
      )}
      <div className="q-review-answers">
        {answers.map((a, idx) => (
          <div
            key={a.id ?? idx}
            className={`q-ans-pill ${a.is_correct ? 'is-correct' : ''}`}
            style={a.image ? { flexDirection: 'column', alignItems: 'flex-start', gap: 6 } : undefined}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              {a.is_correct && <Check size={13} strokeWidth={2.5} style={{ flexShrink: 0 }} />}
              <span><FormattedText text={a.text} /></span>
            </div>
            {a.image && (
              <img
                src={a.image}
                alt={`Вариант ${a.text}`}
                onClick={onZoomImage ? (e) => { e.stopPropagation(); onZoomImage(a.image) } : undefined}
                style={{
                  maxWidth: 260,
                  maxHeight: 160,
                  objectFit: 'contain',
                  borderRadius: 6,
                  cursor: onZoomImage ? 'zoom-in' : 'default',
                }}
              />
            )}
          </div>
        ))}
      </div>
    </div>
  )
}

export function QuestionReviewCard({
  question,
  indexNumber,
  topics = [],
  showSubjectBadge = false,
  isEditing,
  onToggleEdit,
  onSaved,
  onDeleted,
  onZoomImage,
  savedNote = '',
}) {
  const issues = getQuestionIssues(question)
  const [deleting, setDeleting] = useState(false)
  const [delError, setDelError] = useState('')

  const handleQuickDelete = async () => {
    if (!confirm(`Удалить вопрос №${indexNumber} (#${question.id})?`)) return
    setDeleting(true)
    setDelError('')
    try {
      await questionsAPI.delete(question.id)
      onDeleted?.(question.id)
    } catch (err) {
      setDelError(err.response?.data?.error || 'Не удалось удалить вопрос')
    } finally {
      setDeleting(false)
    }
  }

  const pts = Number(question.points ?? 1)
  const qtype = question.question_type || 'single_choice'

  return (
    <div
      id={`q-card-${question.id}`}
      className={`q-review-card ${issues.length > 0 ? 'has-issue' : ''} ${isEditing ? 'is-editing' : ''}`}
    >
      <div className="q-review-head">
        <div className="q-review-badges">
          <span className="q-num-pill">№{indexNumber}</span>
          <span className="q-id-pill">#{question.id}</span>
          <span className="q-meta-pill">{TYPE_LABELS[qtype] || qtype}</span>
          <span className={`q-meta-pill ${pts > 1 ? 'is-pts-multi' : ''}`}>{pts} б.</span>
          {showSubjectBadge && question.subject_name && (
            <span className="q-meta-pill is-subj">{question.subject_name}</span>
          )}
          {question.topic_name && (
            <span className="q-meta-pill is-topic">{question.topic_name}</span>
          )}
          {question.subtopic && (
            <span className="q-meta-pill is-subtopic">{question.subtopic}</span>
          )}
          {(question.attempts_count || 0) > 0 && (
            <span className="q-meta-pill" title="Есть попытки учеников с этим вопросом">
              попыток: {question.attempts_count}
            </span>
          )}
          {issues.map(iss => (
            <span key={iss.key} className="q-issue-pill">
              <AlertTriangle size={11} /> {iss.label}
            </span>
          ))}
          {savedNote && (
            <span className="q-saved-pill">
              <Check size={12} /> {savedNote}
            </span>
          )}
        </div>

        <div className="q-review-actions">
          <button
            type="button"
            className={`btn btn-sm ${isEditing ? 'btn-primary' : 'btn-outline'}`}
            onClick={onToggleEdit}
            style={{ borderRadius: 9, display: 'inline-flex', alignItems: 'center', gap: 5 }}
          >
            <Edit3 size={13} strokeWidth={1.6} />
            {isEditing ? 'Свернуть' : 'Изменить'}
          </button>
          <button
            type="button"
            onClick={handleQuickDelete}
            disabled={deleting}
            title="Удалить вопрос"
            className="q-trash-btn"
          >
            <Trash2 size={14} />
          </button>
        </div>
      </div>

      {delError && <div className="alert alert-error" style={{ marginTop: 8, padding: '8px 12px', fontSize: 13 }}>{delError}</div>}

      <div className="q-review-body">
        {question.text && (
          <div className="q-review-text">
            <FormattedText text={question.text} markdown />
          </div>
        )}
        {question.image && (
          <div className="q-review-img-wrap" onClick={() => onZoomImage?.(question.image)} title="Нажмите, чтобы увеличить">
            <img src={question.image} alt={`Вопрос №${indexNumber}`} />
            <span className="q-review-zoom-hint"><ZoomIn size={13} /></span>
          </div>
        )}
        <QuestionAnswersPreview question={question} onZoomImage={onZoomImage} />
        {question.explanation && (
          <div className="q-review-expl">
            <strong>Пояснение:</strong> <FormattedText text={question.explanation} />
          </div>
        )}
      </div>

      {isEditing && (
        <InlineQuestionEditor
          question={question}
          topics={topics}
          onSaved={onSaved}
          onCancel={onToggleEdit}
          onDeleted={onDeleted}
          onZoomImage={onZoomImage}
        />
      )}
    </div>
  )
}

function buildInitialState(question, defaultTopic = '') {
  if (!question) {
    return {
      text: '',
      topic: defaultTopic || '',
      difficulty: 'medium',
      question_type: 'single_choice',
      points: 1,
      subtopic: '',
      explanation: '',
      verification_status: 'verified',
      answers: [
        { text: '', is_correct: true },
        { text: '', is_correct: false },
        { text: '', is_correct: false },
        { text: '', is_correct: false },
      ],
    }
  }
  return {
    text: question.text || '',
    topic: question.topic || defaultTopic || '',
    difficulty: question.difficulty || 'medium',
    question_type: question.question_type || 'single_choice',
    points: question.points ?? 1,
    subtopic: question.subtopic || '',
    explanation: question.explanation || '',
    verification_status: question.verification_status || 'verified',
    answers: (question.answers || []).length > 0
      ? question.answers.map(a => ({ id: a.id, text: a.text, is_correct: Boolean(a.is_correct) }))
      : [
          { text: '', is_correct: true },
          { text: '', is_correct: false },
          { text: '', is_correct: false },
          { text: '', is_correct: false },
        ],
  }
}

export default function InlineQuestionEditor({
  question = null,
  topics = [],
  defaultTopic = '',
  onSaved,
  onCancel,
  onDeleted,
  onZoomImage,
}) {
  const isNew = !question?.id
  const [form, setForm] = useState(() => buildInitialState(question, defaultTopic))
  const [imageUrl, setImageUrl] = useState(question?.image || '')
  const [showExtra, setShowExtra] = useState(isNew)
  const [saving, setSaving] = useState(false)
  const [recalcing, setRecalcing] = useState(false)
  const [imgBusy, setImgBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const fileInputRef = useRef(null)

  useEffect(() => {
    setForm(buildInitialState(question, defaultTopic))
    setImageUrl(question?.image || '')
    setError('')
    setNotice('')
  }, [question?.id])

  useEffect(() => {
    setImageUrl(question?.image || '')
  }, [question?.image])

  const minAnswers = form.question_type === 'short_answer' ? 1 : 2
  const attemptsCount = question?.attempts_count || 0

  const handleTypeChange = (nextType) => {
    setForm(prev => {
      let nextAnswers = prev.answers.map(a => ({ ...a }))
      if (nextType === 'single_choice') {
        const firstIdx = nextAnswers.findIndex(a => a.is_correct)
        const target = firstIdx >= 0 ? firstIdx : 0
        nextAnswers = nextAnswers.map((a, i) => ({ ...a, is_correct: i === target }))
      } else if (nextType === 'short_answer') {
        nextAnswers = nextAnswers.map(a => ({ ...a, is_correct: true }))
      }
      return { ...prev, question_type: nextType, answers: nextAnswers }
    })
  }

  const setAnswerText = (idx, text) => {
    setForm(prev => ({
      ...prev,
      answers: prev.answers.map((a, i) => (i === idx ? { ...a, text } : a)),
    }))
  }

  const toggleAnswerCorrect = (idx) => {
    setForm(prev => {
      if (prev.question_type === 'single_choice') {
        return {
          ...prev,
          answers: prev.answers.map((a, i) => ({ ...a, is_correct: i === idx })),
        }
      }
      if (prev.question_type === 'multiple_choice') {
        return {
          ...prev,
          answers: prev.answers.map((a, i) => (i === idx ? { ...a, is_correct: !a.is_correct } : a)),
        }
      }
      return prev
    })
  }

  const addAnswer = () => {
    setForm(prev => ({
      ...prev,
      answers: [
        ...prev.answers,
        { text: '', is_correct: prev.question_type === 'short_answer' },
      ],
    }))
  }

  const removeAnswer = (idx) => {
    setForm(prev => {
      if (prev.answers.length <= minAnswers) return prev
      const next = prev.answers.filter((_, i) => i !== idx)
      if (prev.question_type === 'single_choice' && next.length > 0 && !next.some(a => a.is_correct)) {
        next[0] = { ...next[0], is_correct: true }
      }
      return { ...prev, answers: next }
    })
  }

  const handleImageFile = async (file) => {
    if (!file || isNew) return
    setImgBusy(true)
    setError('')
    try {
      const res = await questionsAPI.uploadImage(question.id, file)
      setImageUrl(res.data.image || '')
      setNotice('Картинка обновлена ✓')
      onSaved?.(res.data, { keepOpen: true, message: 'Картинка обновлена' })
    } catch (err) {
      setError(err.response?.data?.error || 'Не удалось загрузить изображение')
    } finally {
      setImgBusy(false)
      if (fileInputRef.current) fileInputRef.current.value = ''
    }
  }

  const handleDeleteImage = async () => {
    if (isNew || !imageUrl) return
    if (!confirm('Удалить картинку этого вопроса?')) return
    setImgBusy(true)
    setError('')
    try {
      const res = await questionsAPI.deleteImage(question.id)
      setImageUrl('')
      setNotice('Картинка удалена')
      onSaved?.(res.data, { keepOpen: true, message: 'Картинка удалена' })
    } catch (err) {
      setError(err.response?.data?.error || 'Не удалось удалить картинку')
    } finally {
      setImgBusy(false)
    }
  }

  const handlePaste = (e) => {
    if (isNew) return
    const items = e.clipboardData?.items
    if (!items) return
    for (const item of items) {
      if (item.type && item.type.startsWith('image/')) {
        const file = item.getAsFile()
        if (file) {
          e.preventDefault()
          handleImageFile(file)
          return
        }
      }
    }
  }

  const buildPayload = () => ({
    text: form.text.trim(),
    topic: form.topic,
    difficulty: form.difficulty,
    question_type: form.question_type,
    points: parseFloat(form.points) || 1,
    subtopic: form.subtopic.trim(),
    explanation: form.explanation,
    verification_status: form.verification_status,
    answers: form.answers.map(a => ({
      ...(a.id ? { id: a.id } : {}),
      text: a.text.trim(),
      is_correct: form.question_type === 'short_answer' ? true : Boolean(a.is_correct),
    })),
  })

  const formatApiError = (err) => {
    const data = err.response?.data
    if (!data) return 'Ошибка сохранения вопроса'
    if (typeof data === 'string') return data
    if (data.error) return data.error
    const parts = Object.entries(data).map(([k, v]) => {
      const msg = Array.isArray(v) ? v[0] : v
      return `${k}: ${msg}`
    })
    return parts.join('; ') || 'Проверьте заполнение полей'
  }

  const handleSave = async ({ andRecalculate = false } = {}) => {
    setError('')
    setNotice('')
    if (!form.text.trim()) {
      setError('Введите текст или номер вопроса')
      return
    }
    if (!form.topic) {
      setError('Выберите тему')
      return
    }
    setSaving(true)
    try {
      const payload = buildPayload()
      const res = isNew
        ? await questionsAPI.create(payload)
        : await questionsAPI.update(question.id, payload)
      let message = isNew ? 'Создано ✓' : 'Сохранено ✓'
      if (andRecalculate && !isNew) {
        const r = await questionsAPI.recalculate(question.id)
        const d = r.data
        message = `Сохранено и пересчитано: ${d.sessions_recalculated} попыток (изм. ${d.answers_changed})`
      }
      onSaved?.(res.data, { message })
    } catch (err) {
      setError(formatApiError(err))
    } finally {
      setSaving(false)
    }
  }

  const handleStandaloneRecalc = async () => {
    if (isNew) return
    setRecalcing(true)
    setError('')
    setNotice('')
    try {
      const r = await questionsAPI.recalculate(question.id)
      const d = r.data
      setNotice(`Пересчитано: ${d.sessions_recalculated} сессий, изменилось ответов: ${d.answers_changed}`)
      onSaved?.({ ...question }, {
        keepOpen: true,
        message: `Пересчёт: ${d.sessions_recalculated} сес. / изм. ${d.answers_changed}`,
      })
    } catch (err) {
      setError(err.response?.data?.error || 'Не удалось пересчитать попытки')
    } finally {
      setRecalcing(false)
    }
  }

  const handleDelete = async () => {
    if (isNew) return
    if (!confirm('Удалить этот вопрос без возможности восстановления?')) return
    setError('')
    try {
      await questionsAPI.delete(question.id)
      onDeleted?.(question.id)
    } catch (err) {
      setError(err.response?.data?.error || 'Не удалось удалить вопрос')
    }
  }

  return (
    <div className="q-inline-editor" onPaste={handlePaste}>
      {error && <div className="alert alert-error" style={{ marginBottom: 12, padding: '8px 12px', fontSize: 13 }}>{error}</div>}
      {notice && <div className="alert alert-success" style={{ marginBottom: 12, padding: '8px 12px', fontSize: 13 }}>{notice}</div>}

      {/* Компактная строка основных настроек */}
      <div className="q-editor-row">
        <div>
          <label className="q-editor-label">Тип вопроса</label>
          <select
            className="form-select q-editor-input"
            value={form.question_type}
            onChange={e => handleTypeChange(e.target.value)}
          >
            <option value="single_choice">Один ответ</option>
            <option value="multiple_choice">Несколько правильных</option>
            <option value="short_answer">Короткий ответ</option>
          </select>
        </div>

        <div style={{ width: 92 }}>
          <label className="q-editor-label">Баллы</label>
          <input
            type="number"
            min="0"
            step="0.5"
            className="form-input q-editor-input"
            value={form.points}
            onChange={e => setForm(prev => ({ ...prev, points: e.target.value }))}
          />
        </div>

        <div>
          <label className="q-editor-label">Статус</label>
          <select
            className="form-select q-editor-input"
            value={form.verification_status}
            onChange={e => setForm(prev => ({ ...prev, verification_status: e.target.value }))}
          >
            <option value="verified">Проверен</option>
            <option value="draft">Черновик</option>
          </select>
        </div>

        <div>
          <label className="q-editor-label">Сложность</label>
          <select
            className="form-select q-editor-input"
            value={form.difficulty}
            onChange={e => setForm(prev => ({ ...prev, difficulty: e.target.value }))}
          >
            <option value="easy">Лёгкий</option>
            <option value="medium">Средний</option>
            <option value="hard">Сложный</option>
          </select>
        </div>
      </div>

      {/* Заголовок / текст */}
      <div style={{ marginBottom: 12 }}>
        <label className="q-editor-label">Текст / заголовок вопроса *</label>
        <textarea
          rows={isNew ? 3 : 2}
          className="form-input q-editor-input"
          value={form.text}
          onChange={e => setForm(prev => ({ ...prev, text: e.target.value }))}
          placeholder="Например: 17. или текст вопроса..."
          style={{ width: '100%', resize: 'vertical' }}
        />
      </div>

      {/* Ответы */}
      <div style={{ marginBottom: 12 }}>
        <label className="q-editor-label">
          {form.question_type === 'short_answer'
            ? 'Допустимые правильные ответы (можно несколько записей)'
            : form.question_type === 'multiple_choice'
              ? 'Варианты ответов (отметьте все правильные)'
              : 'Варианты ответов (отметьте один правильный)'}
        </label>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          {form.answers.map((ans, i) => (
            <div key={ans.id ?? `new-${i}`} style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              {form.question_type === 'short_answer' ? (
                <span className="q-short-badge" title="Правильный эталон"><Check size={14} /></span>
              ) : (
                <input
                  type={form.question_type === 'multiple_choice' ? 'checkbox' : 'radio'}
                  name={`correct_${question?.id || 'new'}`}
                  checked={ans.is_correct}
                  onChange={() => toggleAnswerCorrect(i)}
                  style={{ width: 18, height: 18, accentColor: 'var(--primary)', cursor: 'pointer', flexShrink: 0 }}
                />
              )}
              <input
                value={ans.text}
                onChange={e => setAnswerText(i, e.target.value)}
                placeholder={form.question_type === 'short_answer' ? 'Например: 24-4.5pi' : `Вариант ${i + 1}`}
                className={`form-input q-editor-ans-input ${ans.is_correct ? 'is-correct' : ''}`}
              />
              {form.answers.length > minAnswers && (
                <button
                  type="button"
                  onClick={() => removeAnswer(i)}
                  className="q-trash-btn"
                  title="Убрать вариант"
                >
                  <X size={14} />
                </button>
              )}
            </div>
          ))}
        </div>
        <button
          type="button"
          onClick={addAnswer}
          className="btn btn-outline btn-sm"
          style={{ marginTop: 8, borderStyle: 'dashed', borderRadius: 8 }}
        >
          + Добавить вариант
        </button>
      </div>

      {/* Замена / вставка картинки (для сохранённых вопросов) */}
      {!isNew && (
        <div className="q-editor-img-bar">
          {imageUrl && (
            <img
              src={imageUrl}
              alt=""
              className="q-editor-thumb"
              onClick={() => onZoomImage?.(imageUrl)}
              title="Увеличить"
            />
          )}
          <input
            ref={fileInputRef}
            type="file"
            accept="image/*"
            style={{ display: 'none' }}
            onChange={e => handleImageFile(e.target.files?.[0])}
          />
          <button
            type="button"
            className="btn btn-outline btn-sm"
            disabled={imgBusy}
            onClick={() => fileInputRef.current?.click()}
            style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}
          >
            <ImagePlus size={14} />
            {imgBusy ? 'Загрузка…' : imageUrl ? 'Заменить картинку' : 'Добавить картинку'}
          </button>
          <span className="q-editor-hint">или вставьте скрин сюда через Ctrl+V</span>
          {imageUrl && (
            <button
              type="button"
              className="btn btn-outline btn-sm"
              disabled={imgBusy}
              onClick={handleDeleteImage}
              style={{ color: '#dc2626', borderColor: 'rgba(239,68,68,0.35)' }}
            >
              Убрать картинку
            </button>
          )}
        </div>
      )}

      {/* Дополнительно: подтема, тема, пояснение */}
      <div style={{ marginTop: 10 }}>
        <button
          type="button"
          className="q-extra-toggle"
          onClick={() => setShowExtra(v => !v)}
        >
          {showExtra ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
          <span>{isNew ? 'Тема и пояснение' : 'Тема, подтема и пояснение'}</span>
        </button>

        {showExtra && (
          <div className="q-extra-box">
            {topics.length > 0 && (
              <div style={{ marginBottom: 10 }}>
                <label className="q-editor-label">Тема *</label>
                <select
                  className="form-select q-editor-input"
                  value={form.topic}
                  onChange={e => setForm(prev => ({ ...prev, topic: e.target.value ? Number(e.target.value) : '' }))}
                  style={{ width: '100%' }}
                >
                  <option value="">Выберите тему</option>
                  {topics.map(t => <option key={t.id} value={t.id}>{t.name}</option>)}
                </select>
              </div>
            )}
            <div style={{ marginBottom: 10 }}>
              <label className="q-editor-label">Подтема (для аналитики)</label>
              <input
                className="form-input q-editor-input"
                value={form.subtopic}
                onChange={e => setForm(prev => ({ ...prev, subtopic: e.target.value }))}
                placeholder="Например: Тригонометрия"
                style={{ width: '100%' }}
              />
            </div>
            <div>
              <label className="q-editor-label">Пояснение (необязательно)</label>
              <textarea
                rows={2}
                className="form-input q-editor-input"
                value={form.explanation}
                onChange={e => setForm(prev => ({ ...prev, explanation: e.target.value }))}
                placeholder="Пояснение к решению..."
                style={{ width: '100%', resize: 'vertical' }}
              />
            </div>
          </div>
        )}
      </div>

      {/* Нижняя панель кнопок */}
      <div className="q-editor-footer">
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          {!isNew && (
            <button
              type="button"
              className="btn btn-outline btn-sm"
              onClick={handleDelete}
              style={{ color: '#dc2626', borderColor: 'rgba(239,68,68,0.35)' }}
            >
              Удалить
            </button>
          )}
          {!isNew && attemptsCount > 0 && (
            <button
              type="button"
              className="btn btn-outline btn-sm"
              disabled={recalcing || saving}
              onClick={handleStandaloneRecalc}
              style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}
              title="Пересчитать оценки учеников по текущему ключу"
            >
              <RefreshCw size={13} />
              {recalcing ? 'Пересчёт…' : `Пересчитать (${attemptsCount})`}
            </button>
          )}
        </div>

        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          {onCancel && (
            <button type="button" className="btn btn-outline btn-sm" onClick={onCancel}>
              Отмена
            </button>
          )}
          {!isNew && attemptsCount > 0 && (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={saving || recalcing}
              onClick={() => handleSave({ andRecalculate: true })}
              style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}
            >
              <RefreshCw size={13} />
              {saving ? 'Сохранение…' : `Сохранить и пересчитать (${attemptsCount})`}
            </button>
          )}
          <button
            type="button"
            className="btn btn-primary btn-sm"
            disabled={saving || recalcing}
            onClick={() => handleSave({ andRecalculate: false })}
            style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}
          >
            <Save size={14} />
            {saving ? 'Сохранение…' : isNew ? 'Создать вопрос' : 'Сохранить'}
          </button>
        </div>
      </div>
    </div>
  )
}
