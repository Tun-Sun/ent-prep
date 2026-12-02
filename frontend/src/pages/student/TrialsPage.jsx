import { useState, useEffect, useMemo } from 'react'
import { useNavigate } from 'react-router-dom'
import { ArrowLeft, CalendarDays, Trophy, CheckCircle2 } from 'lucide-react'
import { subjectsAPI } from '../../api'
import { useAuth } from '../../context/AuthContext'
import TrialCard from '../../components/TrialCard'

export default function TrialsPage() {
  const { user } = useAuth()
  const navigate = useNavigate()
  const [trials, setTrials] = useState([])
  const [loading, setLoading] = useState(true)
  const [trackFilter, setTrackFilter] = useState('all')
  const [statusFilter, setStatusFilter] = useState('all')

  const isTeacher = user?.role === 'teacher' || user?.role === 'admin'

  useEffect(() => {
    subjectsAPI.trials()
      .then(res => setTrials(Array.isArray(res.data) ? res.data : []))
      .catch(() => {})
      .finally(() => setLoading(false))
  }, [])

  const tracksPresent = useMemo(() => {
    const set = new Set(trials.map(t => t.track).filter(Boolean))
    return [...set]
  }, [trials])

  const stats = useMemo(() => {
    const total = trials.length
    const open = trials.filter(t => t.status === 'open').length
    const completed = trials.filter(t => (t.user_progress?.attempts || 0) > 0).length
    let bestText = '—'
    let bestScaled = -1
    let bestMax = null
    let bestPct = -1
    for (const t of trials) {
      const p = t.user_progress
      if (!p) continue
      if (p.best_scaled_score != null && p.best_scaled_score > bestScaled) {
        bestScaled = p.best_scaled_score
        bestMax = p.best_scaled_max
      }
      if (p.best_score_percent != null && p.best_score_percent > bestPct) {
        bestPct = p.best_score_percent
      }
    }
    if (bestScaled >= 0 && bestMax) bestText = `${bestScaled} / ${bestMax}`
    else if (bestPct >= 0) bestText = `${bestPct}%`
    return { total, open, completed, bestText }
  }, [trials])

  const visibleTrials = useMemo(() => {
    return trials.filter(t => {
      if (trackFilter !== 'all' && t.track !== trackFilter) return false
      if (statusFilter === 'open') return t.status === 'open'
      if (statusFilter === 'done') return (t.user_progress?.attempts || 0) > 0
      if (statusFilter === 'upcoming') return t.status === 'upcoming' || t.status === 'empty'
      return true
    })
  }, [trials, trackFilter, statusFilter])

  const handleStart = (trial) => {
    if (isTeacher) {
      navigate(`/teacher/questions?subject=${trial.id}`)
      return
    }
    navigate(`/test/start/${trial.id}`, {
      state: { trial: (trial.slug || '').startsWith('ent-'), resume: true },
    })
  }

  if (loading) return <div className="text-center mt-8"><div className="spinner"></div></div>

  return (
    <div className="trials-hub-page">
      <div className="card" style={{
        display: 'inline-flex', alignItems: 'center', gap: 8, padding: '10px 16px', marginBottom: 20, cursor: 'pointer',
      }} onClick={() => navigate('/')}>
        <ArrowLeft size={16} strokeWidth={1.5} />
        <span style={{ fontSize: 14, fontWeight: 600 }}>На главную</span>
      </div>

      <div className="trials-hub-header">
        <div>
          <div className="trials-hub-eyebrow">Пробное тестирование INTELLECT</div>
          <h1 className="trials-hub-title">Хаб пробных вариантов</h1>
          <p className="trials-hub-sub">
            Реальные варианты с таймером, сохранением ответов, разбором ошибок и расчётом итогового балла.
          </p>
        </div>
      </div>

      <div className="trials-hub-kpis">
        <div className="d-card trials-hub-kpi">
          <div className="trials-hub-kpi-icon is-blue"><CheckCircle2 size={18} /></div>
          <div>
            <div className="trials-hub-kpi-val">{stats.completed} / {stats.total}</div>
            <div className="trials-hub-kpi-label">Пройдено вариантов</div>
          </div>
        </div>
        <div className="d-card trials-hub-kpi">
          <div className="trials-hub-kpi-icon is-green"><CalendarDays size={18} /></div>
          <div>
            <div className="trials-hub-kpi-val">{stats.open}</div>
            <div className="trials-hub-kpi-label">Доступно сейчас</div>
          </div>
        </div>
        <div className="d-card trials-hub-kpi">
          <div className="trials-hub-kpi-icon is-amber"><Trophy size={18} /></div>
          <div>
            <div className="trials-hub-kpi-val">{stats.bestText}</div>
            <div className="trials-hub-kpi-label">Лучший пробник</div>
          </div>
        </div>
      </div>

      <div className="trials-hub-filters">
        {tracksPresent.length > 1 && (
          <div className="trials-filter-group">
            {[
              { id: 'all', label: 'Все треки' },
              { id: 'ent', label: 'ЕНТ' },
              { id: 'nuet', label: 'NUET' },
            ].map(tab => (
              <button
                key={tab.id}
                type="button"
                className={`trials-filter-pill ${trackFilter === tab.id ? 'is-active' : ''}`}
                onClick={() => setTrackFilter(tab.id)}
              >
                {tab.label}
              </button>
            ))}
          </div>
        )}
        <div className="trials-filter-group">
          {[
            { id: 'all', label: 'Все' },
            { id: 'open', label: 'Открытые' },
            { id: 'done', label: 'Пройденные' },
            { id: 'upcoming', label: 'Скоро' },
          ].map(pill => (
            <button
              key={pill.id}
              type="button"
              className={`trials-filter-pill ${statusFilter === pill.id ? 'is-active' : ''}`}
              onClick={() => setStatusFilter(pill.id)}
            >
              {pill.label}
            </button>
          ))}
        </div>
      </div>

      {visibleTrials.length === 0 ? (
        <div className="d-card" style={{ padding: 36, textAlign: 'center', color: 'var(--text-secondary)' }}>
          По выбранному фильтру пробных вариантов пока нет.
        </div>
      ) : (
        <div className="trials-hub-grid">
          {visibleTrials.map(trial => (
            <TrialCard
              key={trial.id}
              trial={trial}
              isTeacher={isTeacher}
              onStart={handleStart}
              onOpenResult={(sid) => navigate(`/test/result/${sid}`)}
              onRetryMistakes={(sid) => navigate(`/test/mistakes/${sid}`)}
            />
          ))}
        </div>
      )}
    </div>
  )
}
