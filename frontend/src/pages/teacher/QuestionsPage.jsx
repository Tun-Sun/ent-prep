import { useState, useEffect, useCallback } from 'react'
import { useSearchParams } from 'react-router-dom'
import { questionsAPI, subjectsAPI } from '../../api'
import InlineQuestionEditor, {
  QuestionReviewCard,
  ImageLightboxModal,
} from '../../components/InlineQuestionEditor'
import { Plus, X, HelpCircle, AlertTriangle, Search } from 'lucide-react'

const DEFAULT_PAGE_SIZE = 50
const SUBJECT_PAGE_SIZE = 200

export default function QuestionsPage() {
  const [searchParams] = useSearchParams()
  const initialSubject = searchParams.get('subject') || ''
  const initialTopic = searchParams.get('topic') || ''

  const [questions, setQuestions] = useState([])
  const [subjects, setSubjects] = useState([])
  const [topics, setTopics] = useState([])
  const [filterSubject, setFilterSubject] = useState(initialSubject)
  const [filterTopic, setFilterTopic] = useState(initialTopic)
  const [filterSource, setFilterSource] = useState('')
  const [onlyIssues, setOnlyIssues] = useState(false)
  const [searchDraft, setSearchDraft] = useState('')
  const [searchQuery, setSearchQuery] = useState('')
  const [page, setPage] = useState(1)
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)

  const [showCreate, setShowCreate] = useState(false)
  const [editingId, setEditingId] = useState(null)
  const [savedNotes, setSavedNotes] = useState({})
  const [zoomImage, setZoomImage] = useState(null)

  const pageSize = filterSubject ? SUBJECT_PAGE_SIZE : DEFAULT_PAGE_SIZE
  const pages = Math.max(1, Math.ceil(total / pageSize))

  useEffect(() => {
    const paramSubj = searchParams.get('subject')
    const paramTopic = searchParams.get('topic')
    if (paramSubj !== null && paramSubj !== filterSubject) {
      setFilterSubject(paramSubj)
      setFilterTopic(paramTopic || '')
    }
  }, [searchParams])

  useEffect(() => {
    subjectsAPI.list().then(res => setSubjects(res.data || []))
  }, [])

  useEffect(() => {
    if (filterSubject) {
      subjectsAPI.topics(filterSubject).then(res => setTopics(res.data || []))
    } else {
      setTopics([])
    }
  }, [filterSubject])

  const loadQuestions = useCallback((pg = page) => {
    setLoading(true)
    const params = {
      page: pg,
      page_size: filterSubject ? SUBJECT_PAGE_SIZE : DEFAULT_PAGE_SIZE,
    }
    if (filterSubject) params.subject = filterSubject
    if (filterTopic) params.topic = filterTopic
    if (filterSource) params.source_type = filterSource
    if (onlyIssues) params.has_issues = '1'
    if (searchQuery.trim()) params.q = searchQuery.trim()

    questionsAPI.list(params)
      .then(res => {
        const d = Array.isArray(res.data) ? { count: res.data.length, results: res.data } : res.data
        setQuestions(d.results || [])
        setTotal(d.count || 0)
      })
      .finally(() => setLoading(false))
  }, [page, filterSubject, filterTopic, filterSource, onlyIssues, searchQuery])

  useEffect(() => {
    setPage(1)
    setEditingId(null)
    loadQuestions(1)
  }, [filterSubject, filterTopic, filterSource, onlyIssues, searchQuery])

  const goPage = (pg) => {
    setPage(pg)
    setEditingId(null)
    loadQuestions(pg)
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  const handleSearchSubmit = (e) => {
    e.preventDefault()
    setSearchQuery(searchDraft.trim())
  }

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

  const handleQuestionSaved = (updated, opts = {}) => {
    setQuestions(prev => prev.map(item => (item.id === updated.id ? { ...item, ...updated } : item)))
    if (opts.message) {
      flashSavedNote(updated.id, opts.message)
    }
    if (!opts.keepOpen) {
      setEditingId(null)
    }
  }

  const handleQuestionCreated = (created) => {
    setShowCreate(false)
    setQuestions(prev => [created, ...prev])
    setTotal(prev => prev + 1)
    flashSavedNote(created.id, 'Создано ✓')
  }

  const handleQuestionDeleted = (qId) => {
    setQuestions(prev => prev.filter(item => item.id !== qId))
    setTotal(prev => Math.max(0, prev - 1))
    if (editingId === qId) setEditingId(null)
  }

  const topicsTotal = topics.reduce((acc, t) => acc + (t.question_count || 0), 0)

  return (
    <div>
      <div className="page-header" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12, flexWrap: 'wrap' }}>
        <div>
          <h1 className="page-title">Проверка и редактура вопросов</h1>
          <p className="page-subtitle">
            Листайте ленту сверху вниз — ключ виден сразу, а нажатие «Изменить» открывает редактор прямо под нужным вопросом
          </p>
        </div>
        <button
          type="button"
          className="btn btn-primary"
          onClick={() => setShowCreate(v => !v)}
          style={{ borderRadius: 12, padding: '10px 18px', display: 'flex', alignItems: 'center', gap: 6 }}
        >
          {showCreate ? <X size={16} /> : <Plus size={16} />}
          {showCreate ? 'Закрыть форму' : 'Добавить вопрос'}
        </button>
      </div>

      {/* Форма создания — только для нового вопроса */}
      {showCreate && (
        <div className="card" style={{ padding: 20, marginBottom: 18 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
            <h3 style={{ fontSize: 17, fontWeight: 800, margin: 0 }}>Новый вопрос</h3>
            <button
              type="button"
              onClick={() => setShowCreate(false)}
              style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text-secondary)' }}
            >
              <X size={18} />
            </button>
          </div>
          {!filterSubject && (
            <div className="alert" style={{ marginBottom: 12, fontSize: 13 }}>
              Сначала выберите предмет в фильтре ниже, чтобы загрузился список его тем.
            </div>
          )}
          <InlineQuestionEditor
            question={null}
            topics={topics}
            defaultTopic={filterTopic ? Number(filterTopic) : (topics[0]?.id || '')}
            onSaved={handleQuestionCreated}
            onCancel={() => setShowCreate(false)}
          />
        </div>
      )}

      {/* Фильтры */}
      <div className="card" style={{ padding: 16, marginBottom: 16 }}>
        <form onSubmit={handleSearchSubmit} style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center' }}>
          <select
            className="form-select"
            value={filterSubject}
            onChange={e => { setFilterSubject(e.target.value); setFilterTopic('') }}
            style={{ height: 38, borderRadius: 10, padding: '0 12px', fontSize: 13, maxWidth: 260 }}
          >
            <option value="">Все предметы</option>
            {subjects.map(s => <option key={s.id} value={s.id}>{s.icon} {s.name}</option>)}
          </select>

          <select
            className="form-select"
            value={filterSource}
            onChange={e => setFilterSource(e.target.value)}
            style={{ height: 38, borderRadius: 10, padding: '0 12px', fontSize: 13, maxWidth: 190 }}
          >
            <option value="">Все базы</option>
            <option value="authorial">Авторские (Google Forms)</option>
            <option value="collected">Собранные (ЕНТ)</option>
            <option value="book_scan">Оцифровано из книги</option>
          </select>

          <div style={{ display: 'flex', alignItems: 'center', gap: 6, flex: '1 1 200px', maxWidth: 280 }}>
            <div style={{ position: 'relative', flex: 1 }}>
              <input
                className="form-input"
                value={searchDraft}
                onChange={e => setSearchDraft(e.target.value)}
                placeholder="Поиск по тексту или ID..."
                style={{ width: '100%', height: 38, borderRadius: 10, fontSize: 13, paddingRight: searchQuery ? 28 : 10 }}
              />
              {searchQuery && (
                <button
                  type="button"
                  onClick={() => { setSearchDraft(''); setSearchQuery('') }}
                  style={{
                    position: 'absolute', right: 6, top: '50%', transform: 'translateY(-50%)',
                    background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text-secondary)',
                  }}
                >
                  <X size={14} />
                </button>
              )}
            </div>
            <button type="submit" className="btn btn-outline btn-sm" style={{ height: 38, borderRadius: 10 }} title="Найти">
              <Search size={14} />
            </button>
          </div>

          <button
            type="button"
            className={`q-filter-toggle ${onlyIssues ? 'is-active' : ''}`}
            onClick={() => setOnlyIssues(v => !v)}
          >
            <AlertTriangle size={14} />
            Только с проблемами
          </button>
        </form>

        {/* Вкладки по разделам / предметам внутри выбранного варианта */}
        {filterSubject && topics.length > 0 && (
          <div className="q-topic-tabs">
            <button
              type="button"
              className={`q-topic-pill ${filterTopic === '' ? 'is-active' : ''}`}
              onClick={() => setFilterTopic('')}
            >
              Все разделы ({topicsTotal})
            </button>
            {topics.map(t => (
              <button
                key={t.id}
                type="button"
                className={`q-topic-pill ${String(filterTopic) === String(t.id) ? 'is-active' : ''}`}
                onClick={() => setFilterTopic(String(t.id))}
              >
                {t.name} ({t.question_count})
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Лента вопросов */}
      <div className="q-review-summary">
        Всего найдено: <strong>{total}</strong> · на странице: {questions.length}
        {filterSubject && total > pageSize && ' · переключите раздел сверху, чтобы видеть весь предмет сразу'}
      </div>

      {loading ? (
        <div className="text-center py-4"><div className="spinner"></div></div>
      ) : questions.length === 0 ? (
        <div className="card" style={{ textAlign: 'center', padding: 40, color: 'var(--text-secondary)' }}>
          <HelpCircle size={40} strokeWidth={1.5} style={{ opacity: 0.3, marginBottom: 12 }} />
          <p style={{ margin: 0 }}>
            {onlyIssues ? 'Проблемных вопросов по этим фильтрам не найдено!' : 'Вопросов не найдено.'}
          </p>
        </div>
      ) : (
        <div className="q-review-list">
          {questions.map((q, idx) => (
            <QuestionReviewCard
              key={q.id}
              question={q}
              indexNumber={(page - 1) * pageSize + idx + 1}
              topics={topics}
              showSubjectBadge={!filterSubject}
              isEditing={editingId === q.id}
              onToggleEdit={() => setEditingId(prev => (prev === q.id ? null : q.id))}
              onSaved={handleQuestionSaved}
              onDeleted={handleQuestionDeleted}
              onZoomImage={setZoomImage}
              savedNote={savedNotes[q.id] || ''}
            />
          ))}
        </div>
      )}

      {!loading && pages > 1 && (
        <div className="card" style={{ display: 'flex', gap: 12, alignItems: 'center', padding: '12px 18px', marginTop: 16 }}>
          <button
            className="btn btn-outline btn-sm"
            disabled={page <= 1}
            onClick={() => goPage(page - 1)}
          >
            ← Назад
          </button>
          <span style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
            Стр. {page} из {pages}
          </span>
          <button
            className="btn btn-outline btn-sm"
            disabled={page >= pages}
            onClick={() => goPage(page + 1)}
          >
            Вперёд →
          </button>
        </div>
      )}

      <ImageLightboxModal src={zoomImage} onClose={() => setZoomImage(null)} />
    </div>
  )
}
