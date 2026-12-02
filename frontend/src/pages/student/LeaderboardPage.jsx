import { useState, useEffect, useMemo } from 'react'
import { useNavigate } from 'react-router-dom'
import { ArrowLeft, Trophy, Medal, Target, Users, Flame, Sparkles, GraduationCap } from 'lucide-react'
import { dashboardAPI, subjectsAPI } from '../../api'
import { useAuth } from '../../context/AuthContext'

const TRACK_OPTIONS = [
  { id: 'ent', label: 'ЕНТ' },
  { id: 'nuet', label: 'NUET' },
  { id: 'all', label: 'Все треки' },
]

const SCOPE_OPTIONS = [
  { id: 'all', label: 'Весь поток' },
  { id: 'group', label: 'Моя группа' },
]

const MODE_OPTIONS = [
  { id: 'all', label: 'Все тесты' },
  { id: 'trials', label: 'Пробники' },
]

const PERIOD_OPTIONS = [
  { id: 'week', label: 'Неделя' },
  { id: 'month', label: 'Месяц' },
  { id: 'all', label: 'Всё время' },
]

function isTrialSubject(s) {
  return /^(ent|nuet)-\d+/i.test(s?.slug || '')
}

function scoreTone(avg) {
  if (avg >= 70) return 'is-high'
  if (avg >= 45) return 'is-mid'
  return 'is-low'
}

export default function LeaderboardPage() {
  const navigate = useNavigate()
  const { user } = useAuth()
  const defaultTrack = user?.track === 'ent' || user?.track === 'nuet' ? user.track : 'all'

  const [users, setUsers] = useState([])
  const [subjects, setSubjects] = useState([])
  const [loading, setLoading] = useState(true)
  const [track, setTrack] = useState(defaultTrack)
  const [scope, setScope] = useState('all')
  const [mode, setMode] = useState('all')
  const [period, setPeriod] = useState('all')
  const [activeSubject, setActiveSubject] = useState(null)

  useEffect(() => {
    setActiveSubject(null)
  }, [track, mode])

  useEffect(() => {
    let active = true
    setLoading(true)
    Promise.all([
      dashboardAPI.leaderboard({
        period,
        track,
        scope,
        mode,
        subject_id: activeSubject || undefined,
      }),
      subjectsAPI.minimal(),
    ])
      .then(([usersRes, subjectsRes]) => {
        if (!active) return
        setUsers(Array.isArray(usersRes.data) ? usersRes.data : [])
        setSubjects(Array.isArray(subjectsRes.data) ? subjectsRes.data : [])
      })
      .catch(() => {})
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [period, track, scope, mode, activeSubject])

  const filteredSubjects = useMemo(() => {
    return subjects.filter((s) => {
      if (mode === 'trials') return isTrialSubject(s)
      if (isTrialSubject(s)) return false
      if (track === 'all') return true
      return !s.track || s.track === track
    })
  }, [subjects, track, mode])

  const me = useMemo(() => users.find((u) => u.is_me) || null, [users])
  const podium = !loading && users.length >= 3 ? users.slice(0, 3) : []

  const renderRankBadge = (rank) => {
    if (rank === 1) return <Trophy size={18} strokeWidth={1.8} fill="#F6C326" color="#D97706" />
    if (rank === 2) return <Medal size={18} strokeWidth={1.8} fill="#CBD5E1" color="#64748B" />
    if (rank === 3) return <Medal size={18} strokeWidth={1.8} fill="#D97706" color="#92400E" />
    return `#${rank}`
  }

  return (
    <div className="dashboard lb-page">
      <button type="button" className="card lb-back-btn" onClick={() => navigate(-1)}>
        <ArrowLeft size={16} strokeWidth={1.75} />
        <span>Назад</span>
      </button>

      <header className="lb-hero card">
        <div className="lb-hero-main">
          <div className="lb-hero-ico">
            <Trophy size={26} strokeWidth={1.7} />
          </div>
          <div>
            <div className="lb-eyebrow">Рейтинг INTELLECT</div>
            <h1 className="lb-title">Таблица лидеров</h1>
            <p className="lb-sub">Сравнение по среднему баллу, опыту и пробным вариантам</p>
          </div>
        </div>

        {me && (
          <div className="lb-my-banner">
            <div className="lb-my-rank">#{me.rank}</div>
            <div className="lb-my-meta">
              <div className="lb-my-name">Ваша позиция в выборке</div>
              <div className="lb-my-stats">
                Средний <b>{me.avg_score}%</b> · Лучший <b>{me.best_score}%</b> · Ур. {me.level} ({me.xp} XP)
              </div>
            </div>
          </div>
        )}
      </header>

      <section className="card lb-controls">
        <div className="lb-control-row">
          <div className="lb-seg" role="tablist" aria-label="Трек подготовки">
            {TRACK_OPTIONS.map((t) => (
              <button
                key={t.id}
                type="button"
                className={`lb-seg-btn ${track === t.id ? 'is-active' : ''}`}
                onClick={() => setTrack(t.id)}
              >
                <GraduationCap size={14} /> {t.label}
              </button>
            ))}
          </div>

          <div className="lb-seg" role="tablist" aria-label="Масштаб">
            {SCOPE_OPTIONS.map((s) => (
              <button
                key={s.id}
                type="button"
                className={`lb-seg-btn ${scope === s.id ? 'is-active' : ''}`}
                onClick={() => setScope(s.id)}
              >
                <Users size={14} /> {s.label}
              </button>
            ))}
          </div>
        </div>

        <div className="lb-control-row">
          <div className="lb-pills">
            {MODE_OPTIONS.map((m) => (
              <button
                key={m.id}
                type="button"
                className={`lb-pill ${mode === m.id ? 'is-active' : ''}`}
                onClick={() => setMode(m.id)}
              >
                {m.label}
              </button>
            ))}
          </div>

          <div className="lb-pills">
            {PERIOD_OPTIONS.map((p) => (
              <button
                key={p.id}
                type="button"
                className={`lb-pill ${period === p.id ? 'is-active' : ''}`}
                onClick={() => setPeriod(p.id)}
              >
                {p.label}
              </button>
            ))}
          </div>
        </div>

        {filteredSubjects.length > 0 && (
          <div className="lb-subject-scroll leaderboard-pills">
            <button
              type="button"
              onClick={() => setActiveSubject(null)}
              className={`lb-pill ${activeSubject === null ? 'is-active' : ''}`}
            >
              Все предметы
            </button>
            {filteredSubjects.map((s) => (
              <button
                key={s.id}
                type="button"
                onClick={() => setActiveSubject(s.id)}
                className={`lb-pill ${activeSubject === s.id ? 'is-active' : ''}`}
              >
                {s.icon} {s.name}
              </button>
            ))}
          </div>
        )}
      </section>

      {loading ? (
        <div className="text-center mt-8"><div className="spinner" /></div>
      ) : (
        <>
          {podium.length === 3 && (
            <section className="lb-podium">
              {[podium[1], podium[0], podium[2]].map((u, idx) => {
                const posClass = idx === 1 ? 'is-first' : idx === 0 ? 'is-second' : 'is-third'
                return (
                  <div key={u.id} className={`card lb-podium-card ${posClass} ${u.is_me ? 'is-me' : ''}`}>
                    <div className="lb-podium-medal">{renderRankBadge(u.rank)}</div>
                    <div className="lb-podium-name" title={u.full_name}>
                      {u.full_name}
                      {u.is_me && <span className="lb-me-tag">Вы</span>}
                    </div>
                    <div className="lb-podium-score">{u.avg_score}%</div>
                    <div className="lb-podium-meta">
                      Ур. {u.level} · {u.xp} XP · {u.tests_taken} тест.
                    </div>
                  </div>
                )
              })}
            </section>
          )}

          <section className="lb-list">
            {users.length === 0 ? (
              <div className="card lb-empty">
                <Target size={38} strokeWidth={1.5} style={{ opacity: 0.45, marginBottom: 10 }} />
                <p>В этой выборке пока нет завершённых тестов.</p>
              </div>
            ) : (
              users.map((u) => {
                const rank = u.rank
                return (
                  <div
                    key={u.id}
                    className={`card lb-row ${rank <= 3 ? `is-top-${rank}` : ''} ${u.is_me ? 'is-me' : ''}`}
                  >
                    <div className={`lb-rank-box ${rank <= 3 ? `is-top-${rank}` : ''}`}>
                      {renderRankBadge(rank)}
                    </div>
                    <div className="lb-user-info">
                      <div className="lb-user-name">
                        <span>{u.full_name || u.username}</span>
                        {u.is_me && <span className="lb-me-tag">Вы</span>}
                        {u.track && (
                          <span className="lb-track-badge">{u.track.toUpperCase()}</span>
                        )}
                      </div>
                      <div className="lb-user-sub">
                        <span className="lb-xp-pill">
                          <Sparkles size={11} /> Ур. {u.level} · {u.xp} XP
                        </span>
                        <span>{u.tests_taken} {u.tests_taken === 1 ? 'тест' : u.tests_taken < 5 ? 'теста' : 'тестов'}</span>
                        <span>Лучший: {u.best_score}%</span>
                      </div>
                    </div>
                    <div className={`lb-score-badge ${scoreTone(u.avg_score)}`}>
                      <Flame size={13} />
                      <span>{u.avg_score}%</span>
                    </div>
                  </div>
                )
              })
            )}
          </section>
        </>
      )}
    </div>
  )
}
