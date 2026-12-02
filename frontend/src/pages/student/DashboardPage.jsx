import { useState, useEffect, useMemo, useRef } from 'react'
import { useNavigate, useLocation } from 'react-router-dom'
import {
  AreaChart, Area, LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer,
} from 'recharts'
import {
  TrendingUp, TrendingDown, Minus, Trophy, Wallet, Settings, FileText,
  BookOpen, Zap, Award, Target, Flame, Swords, ClipboardList, Play,
  RotateCcw, CalendarDays, Pencil, Check, X, Sparkles, Clock,
} from 'lucide-react'
import { dashboardAPI, gamificationAPI, myAssignmentsAPI, authAPI } from '../../api'
import { useAuth } from '../../context/AuthContext'
import { seesEntTools, seesNuetTools } from '../../constants/tracks'
import ProgressRing from '../../components/ProgressRing'
import TrialCard from '../../components/TrialCard'

const iconSize = 20

function buildMenuItems(entTools, showTrialsLink = true) {
  return [
    showTrialsLink && { icon: <CalendarDays size={iconSize} strokeWidth={1.5} />, iconClass: 'blue', label: 'Пробники INTELLECT', sub: 'Варианты и разбор ошибок', to: '/trials' },
    { icon: <BookOpen size={iconSize} strokeWidth={1.5} />, iconClass: 'green', label: 'Тренажёр по предметам', sub: 'Тренировка по темам', to: '/subjects' },
    entTools && { icon: <Zap size={iconSize} strokeWidth={1.5} />, iconClass: 'yellow', label: 'Question Rush', sub: '30 вопросов за 5 минут', to: '/test/rush' },
    entTools && { icon: <Swords size={iconSize} strokeWidth={1.5} />, iconClass: 'red', label: 'Дуэли', sub: 'Соревнуйся с одноклассниками', to: '/duels' },
    entTools && { icon: <Wallet size={iconSize} strokeWidth={1.5} />, iconClass: 'purple', label: 'Калькулятор грантов', sub: 'Узнай свои шансы по вузам', to: '/grant-calc' },
    { icon: <Trophy size={iconSize} strokeWidth={1.5} />, iconClass: 'yellow', label: 'Таблица лидеров', sub: 'Рейтинг участников', to: '/leaderboard' },
    { icon: <FileText size={iconSize} strokeWidth={1.5} />, iconClass: 'blue', label: 'История тестов', sub: 'Все прошлые попытки', to: '/history' },
    { icon: <Settings size={iconSize} strokeWidth={1.5} />, iconClass: 'gray', label: 'Профиль и настройки', sub: 'Аккаунт и безопасность', to: '/settings' },
  ].filter(Boolean)
}

const TREND_META = {
  rising: { label: 'растёт', icon: <TrendingUp size={14} strokeWidth={2.2} />, cls: 'is-rising' },
  falling: { label: 'снижается', icon: <TrendingDown size={14} strokeWidth={2.2} />, cls: 'is-falling' },
  stable: { label: 'стабильно', icon: <Minus size={14} strokeWidth={2.2} />, cls: 'is-stable' },
}

function formatExamDate(iso) {
  if (!iso) return ''
  const [y, m, d] = iso.split('-').map(Number)
  if (!y || !m || !d) return iso
  return new Date(y, m - 1, d).toLocaleDateString('ru-RU', { day: 'numeric', month: 'long' })
}

export default function StudentDashboardPage() {
  const { user, refreshUser } = useAuth()
  const location = useLocation()
  const navigate = useNavigate()
  const isProgress = location.pathname === '/progress'

  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [achievementsData, setAchievementsData] = useState(null)
  const [weakTopics, setWeakTopics] = useState([])
  const [lessons, setLessons] = useState([])
  const [leaderboard, setLeaderboard] = useState(null)
  const [lbLoading, setLbLoading] = useState(false)
  const [lbSubject, setLbSubject] = useState('all')
  const lbFetched = useRef(false)

  const entTools = seesEntTools(user)
  const nuetTools = seesNuetTools(user)
  const hasDualTracks = entTools && nuetTools
  const isTeacher = user?.role === 'teacher' || user?.role === 'admin'
  const isSchoolOnly = user?.role === 'student' && user?.track === 'school'

  const [heroTrack, setHeroTrack] = useState(() => (
    user?.role === 'student' && user?.track === 'nuet' ? 'nuet' : 'ent'
  ))
  const [editingTarget, setEditingTarget] = useState(false)
  const [targetInput, setTargetInput] = useState('')
  const [savingTarget, setSavingTarget] = useState(false)
  const [targetError, setTargetError] = useState('')

  useEffect(() => {
    if (user?.role === 'student' && user?.track === 'nuet') setHeroTrack('nuet')
    else if (entTools) setHeroTrack('ent')
    else if (nuetTools) setHeroTrack('nuet')
  }, [user?.role, user?.track, entTools, nuetTools])

  useEffect(() => {
    Promise.all([
      dashboardAPI.student().then(res => setData(res.data)),
      gamificationAPI.achievements().then(res => setAchievementsData(res.data)).catch(() => {}),
      dashboardAPI.weakTopics().then(res => setWeakTopics(res.data.groups || [])).catch(() => {}),
      myAssignmentsAPI.list().then(res => setLessons(res.data || [])).catch(() => {}),
    ])
      .catch(() => {})
      .finally(() => setLoading(false))
  }, [])

  useEffect(() => {
    if (!isProgress || !data) return
    lbFetched.current = false
  }, [data, isProgress])

  useEffect(() => {
    if (!isProgress || !data || lbFetched.current) return
    lbFetched.current = true
    setLbLoading(true)
    const subs = data.subject_progress || []
    const ids = subs.map(s => s.id)
    Promise.all([
      dashboardAPI.leaderboard({ period: 'all' }).then(r => ({ id: 'all', data: r.data })),
      ...ids.map(id =>
        dashboardAPI.leaderboard({ subject_id: id, period: 'all' }).then(r => ({ id, data: r.data }))
      ),
    ])
      .then(results => {
        const map = {}
        results.forEach(r => { map[r.id] = r.data })
        setLeaderboard(map)
      })
      .catch(() => {})
      .finally(() => setLbLoading(false))
  }, [isProgress, data])

  const prioritizedTrials = useMemo(() => {
    const trials = Array.isArray(data?.trials) ? data.trials : []
    const trackOrder = [heroTrack, ...(heroTrack === 'ent' ? ['nuet'] : ['ent'])]
    const weight = (t) => {
      if (t.user_progress?.in_progress) return 0
      if (t.status === 'open') return (t.user_progress?.attempts || 0) === 0 ? 1 : 2
      if (t.status === 'upcoming') return 3
      if (t.status === 'closed') return 4
      return 5
    }
    return [...trials].sort((a, b) =>
      (hasDualTracks ? (trackOrder.indexOf(a.track) - trackOrder.indexOf(b.track)) : 0)
      || (weight(a) - weight(b))
      || (a.slug || '').localeCompare(b.slug || ''))
  }, [data?.trials, heroTrack, hasDualTracks])

  if (loading) return <div className="text-center mt-8"><div className="spinner"></div></div>
  if (!data) return <div className="alert alert-error">Не удалось загрузить данные</div>

  const initials = user?.full_name
    ? user.full_name.split(' ').map(n => n[0]).join('').toUpperCase().slice(0, 2)
    : user?.username?.[0]?.toUpperCase() || '?'
  const firstName = (user?.full_name || user?.username || '').split(' ')[0] || 'Ученик'

  const bestScore = data.best_score ?? (
    data.recent_tests?.length > 0 ? Math.max(...data.recent_tests.map(t => t.score)) : 0
  )
  const avgScore = data.avg_score || 0
  const testCount = data.total_tests || 0

  const gam = data.gamification || achievementsData?.level_info || {}
  const xp = gam.xp ?? 0
  const weeklyXp = gam.weekly_xp ?? 0
  const level = gam.level ?? 1
  const levelTitle = gam.title || 'Новичок'
  const levelXp = gam.level_xp ?? 0
  const nextLevelXp = gam.next_level_xp || 100
  const xpPercent = gam.progress_percent ?? 0
  const streak = gam.streak || { current: 0, best: 0, active_today: false }
  const activity14d = gam.activity_14d || []
  const dailyGoalDone = Boolean(gam.daily_goal_done)

  const achievements = (achievementsData?.achievements || []).map(a => ({
    code: a.code,
    icon: a.icon,
    label: a.title,
    description: a.description,
    unlocked: a.unlocked,
    unlockedAt: a.unlocked_at,
  }))

  const activeForecast = heroTrack === 'nuet' ? data.nuet_forecast : data.ent_forecast
  const isFullEnt = Boolean(heroTrack === 'ent' && activeForecast?.is_full_ent)
  const isPartialEntHero = heroTrack === 'ent' && !isFullEnt
  const maxScale = heroTrack === 'nuet' ? 240 : 140
  const targetMin = heroTrack === 'nuet' ? 60 : 50
  const effectiveTarget = data.target_score || (heroTrack === 'nuet' ? 170 : 110)

  const heroScore = activeForecast?.score ?? null
  const displayTrialPct = activeForecast?.trial_avg_percent ?? avgScore
  const heroRingPct = isPartialEntHero
    ? Math.min(100, Math.round(displayTrialPct))
    : (heroScore != null
      ? Math.min(100, Math.round((heroScore / maxScale) * 100))
      : Math.min(100, Math.round(avgScore)))
  const targetGap = (!isPartialEntHero && heroScore != null) ? Math.round(effectiveTarget - heroScore) : null

  const openTargetEditor = () => {
    setTargetInput(String(effectiveTarget))
    setTargetError('')
    setEditingTarget(true)
  }

  const saveTargetScore = async (e) => {
    e?.preventDefault()
    const num = parseInt(targetInput, 10)
    if (Number.isNaN(num) || num < targetMin || num > maxScale) {
      setTargetError(`Введите число от ${targetMin} до ${maxScale}`)
      return
    }
    setSavingTarget(true)
    setTargetError('')
    try {
      const res = await authAPI.updateProfile({ target_score: num })
      setData(prev => ({ ...prev, target_score: res.data.target_score }))
      setEditingTarget(false)
      refreshUser?.().catch(() => {})
    } catch (err) {
      setTargetError(err.response?.data?.error || 'Не удалось сохранить цель')
    } finally {
      setSavingTarget(false)
    }
  }

  const startTrialSubject = (trial) => {
    if (isTeacher) {
      navigate(`/teacher/questions?subject=${trial.id}`)
      return
    }
    navigate(`/test/start/${trial.id}`, {
      state: { trial: (trial.slug || '').startsWith('ent-'), resume: true },
    })
  }

  const primaryCta = (() => {
    if (data.active_session) {
      const a = data.active_session
      return {
        label: `Продолжить: ${a.subject_name}`,
        action: () => navigate(`/test/start/${a.subject_id}`, {
          state: { trial: a.is_ent_trial, resume: true },
        }),
      }
    }
    const nextOpen = prioritizedTrials.find(
      t => t.track === heroTrack && t.status === 'open' && (t.user_progress?.attempts || 0) === 0
    ) || prioritizedTrials.find(t => t.status === 'open')
    if (nextOpen) {
      return {
        label: 'Пройти открытый пробник',
        action: () => startTrialSubject(nextOpen),
      }
    }
    if (data.last_mistakes) {
      return {
        label: `Закрыть ошибки (${data.last_mistakes.mistakes_count})`,
        action: () => navigate(`/test/mistakes/${data.last_mistakes.session_id}`),
      }
    }
    return {
      label: 'Открыть хаб пробников',
      action: () => navigate('/trials'),
    }
  })()

  // ── Режим /progress (рейтинг + динамика) ──────────────────────────────────
  if (isProgress) {
    return (
      <div className="dashboard">
        <div className="d-stats">
          <div className="d-card d-stat">
            <div className="d-stat-accent yellow" />
            <div className="d-stat-icon">📚</div>
            <div className="d-stat-value">{testCount}</div>
            <div className="d-stat-label">Тестов сдал</div>
          </div>
          <div className="d-card d-stat">
            <div className="d-stat-accent blue" />
            <div className="d-stat-icon">📈</div>
            <div className="d-stat-value">{avgScore}%</div>
            <div className="d-stat-label">Средний балл</div>
          </div>
          <div className="d-card d-stat">
            <div className="d-stat-accent green" />
            <div className="d-stat-icon">🏆</div>
            <div className="d-stat-value">{bestScore}%</div>
            <div className="d-stat-label">Лучший результат</div>
          </div>
        </div>

        <div style={{ marginBottom: 24 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 16, marginBottom: 20 }}>
            <div className="d-menu-icon yellow" style={{ width: 48, height: 48 }}><Trophy size={24} strokeWidth={1.5} /></div>
            <div>
              <div style={{ fontSize: 11, fontWeight: 700, letterSpacing: '0.14em', textTransform: 'uppercase', color: 'var(--text-secondary)' }}>Кто прошёл больше тестов</div>
              <h2 style={{ fontSize: 24, fontWeight: 800, color: 'var(--text)', margin: 0 }}>Таблица лидеров</h2>
            </div>
          </div>
          <div style={{ display: 'flex', gap: 10, marginBottom: 20, overflowX: 'auto', paddingBottom: 8 }}>
            <button onClick={() => setLbSubject('all')}
              style={{
                flexShrink: 0, height: 40, borderRadius: 20, border: '1px solid var(--border)', cursor: 'pointer',
                padding: '0 18px', fontSize: 13, fontWeight: 600,
                background: lbSubject === 'all' ? 'var(--primary)' : '#fff',
                color: lbSubject === 'all' ? '#fff' : 'var(--text)',
                boxShadow: lbSubject === 'all' ? 'none' : 'var(--shadow)',
              }}>
              Все предметы
            </button>
            {data.subject_progress.map(s => (
              <button key={s.id} onClick={() => setLbSubject(s.id)}
                style={{
                  flexShrink: 0, height: 40, borderRadius: 20, border: '1px solid var(--border)', cursor: 'pointer',
                  padding: '0 18px', fontSize: 13, fontWeight: 600,
                  background: lbSubject === s.id ? 'var(--primary)' : '#fff',
                  color: lbSubject === s.id ? '#fff' : 'var(--text)',
                  boxShadow: lbSubject === s.id ? 'none' : 'var(--shadow)',
                }}>
                {s.icon} {s.name}
              </button>
            ))}
          </div>
          {lbLoading ? (
            <div className="text-center"><div className="spinner"></div></div>
          ) : leaderboard ? (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              {(!leaderboard[lbSubject] || leaderboard[lbSubject].length === 0) && (
                <div className="card" style={{ textAlign: 'center', padding: 48 }}>
                  <p style={{ color: 'var(--text-secondary)' }}>Пока никто не прошёл тесты. Будь первым! 🚀</p>
                </div>
              )}
              {(leaderboard[lbSubject] || []).slice(0, 10).map((u, i) => (
                <div key={u.id} className="card" style={{ display: 'flex', alignItems: 'center', gap: 14, padding: '14px 18px' }}>
                  <div style={{
                    width: 36, height: 36, borderRadius: 10,
                    display: 'flex', alignItems: 'center', justifyContent: 'center',
                    fontSize: 15, fontWeight: 700,
                    background: i < 3 ? ['#FEF3C7', '#F3F4F6', '#FDE68A'][i] : '#F3F4F6',
                    color: i < 3 ? '#92400E' : 'var(--text-secondary)',
                    flexShrink: 0,
                  }}>
                    {i === 0 ? '🏆' : i === 1 ? '🥈' : i === 2 ? '🥉' : `#${i + 1}`}
                  </div>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div style={{ fontSize: 16, fontWeight: 700, color: 'var(--text)' }}>{u.full_name || u.username}</div>
                    <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 2, display: 'flex', alignItems: 'center', gap: 4 }}>
                      <FileText size={13} strokeWidth={1.5} /> {u.tests_taken} {u.tests_taken === 1 ? 'тест' : 'тестов'}
                    </div>
                  </div>
                  <div style={{ fontSize: 18, fontWeight: 800, color: 'var(--primary)' }}>{u.avg_score}%</div>
                </div>
              ))}
            </div>
          ) : null}
        </div>

        {data.subject_progress.length > 0 && (
          <div>
            <div className="d-subj-header"><div className="d-subj-title">Результаты по предметам</div></div>
            {data.subject_progress.map(subj => {
              const barColor = subj.avg_score >= 70 ? 'gold' : subj.avg_score >= 40 ? 'blue' : 'red'
              return (
                <div key={subj.id} className="card d-subj-card" onClick={() => navigate(`/test/start/${subj.id}`)}>
                  <div className="d-subj-icon">{subj.icon}</div>
                  <div className="d-subj-info">
                    <div className="d-subj-name">{subj.name}</div>
                    <div className="d-subj-meta">{subj.tests_taken} тестов · лучший {subj.best_score}%</div>
                    <div className="d-subj-bar">
                      <div className={`d-subj-bar-fill ${barColor}`} style={{ width: `${Math.max(subj.avg_score, 2)}%` }} />
                    </div>
                  </div>
                  <div className="d-subj-score">{subj.avg_score}%</div>
                </div>
              )
            })}
          </div>
        )}

        {data.recent_tests.length > 0 && (
          <div className="card d-chart" style={{ marginTop: 20 }}>
            <div style={{ fontSize: 16, fontWeight: 700, marginBottom: 16 }}>Динамика результатов</div>
            <ResponsiveContainer width="100%" height={220}>
              <LineChart data={data.recent_tests}>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(15,23,42,0.06)" />
                <XAxis dataKey="date" stroke="#6B7280" fontSize={12} />
                <YAxis domain={[0, 100]} stroke="#6B7280" fontSize={12} />
                <Tooltip formatter={(value) => [`${value}%`, 'Балл']} />
                <Line type="monotone" dataKey="score" stroke="#243B82" strokeWidth={2} dot={{ r: 4, fill: '#243B82' }} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        )}
      </div>
    )
  }

  // ── Школьный трек (5–10 классы): фокус на уроках + реальные XP и серия ───
  if (isSchoolOnly) {
    const schoolMenu = buildMenuItems(false, false)
    return (
      <div className="dashboard">
        <div className="d-lessons">
          <div className="d-subj-header">
            <div className="d-subj-title">
              <ClipboardList size={15} strokeWidth={1.8} style={{ verticalAlign: -2, marginRight: 6 }} />
              Мои активные уроки и задания
            </div>
          </div>
          {lessons.length === 0 && (
            <div className="d-card" style={{ padding: 18, color: 'var(--text-secondary)', fontSize: 13 }}>
              Уроков пока не назначали. Тренажёр по предметам доступен и без них.
            </div>
          )}
          {lessons.map(a => (
            <div key={a.id} className="d-card" style={{ padding: 16, marginBottom: 10 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                <b style={{ fontSize: 16 }}>{a.title}</b>
                <span style={{ fontSize: 12, color: 'var(--text-secondary)' }}>{a.subject_name}</span>
                {a.expired
                  ? <span style={{ fontSize: 11, fontWeight: 600, color: '#991B1B', background: 'rgba(239,68,68,0.1)', padding: '2px 8px', borderRadius: 100 }}>срок вышел</span>
                  : a.due_at
                    ? <span style={{ fontSize: 12, color: 'var(--text-secondary)' }}>сдать до {String(a.due_at).slice(0, 10)}</span>
                    : null}
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginTop: 10 }}>
                <div style={{ flex: 1, minWidth: 90 }}>
                  <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginBottom: 6 }}>
                    Сдано: {a.blocks_sent}/{a.blocks_total}
                  </div>
                  <div className="d-subj-bar">
                    <div className={`d-subj-bar-fill ${a.blocks_sent === a.blocks_total ? 'gold' : 'blue'}`}
                         style={{ width: `${a.blocks_total ? Math.max(a.blocks_sent / a.blocks_total * 100, 2) : 2}%` }} />
                  </div>
                </div>
                <button className="btn btn-primary" style={{ borderRadius: 10 }}
                        onClick={() => navigate(`/assignments?open=${a.id}`)}>
                  Открыть урок →
                </button>
              </div>
            </div>
          ))}
        </div>

        <div className="d-card d-profile">
          <div className="d-profile-left">
            <div className="d-avatar">{user?.avatar ? <img src={user.avatar} alt="" style={{ width: '100%', height: '100%', objectFit: 'cover' }} /> : initials}</div>
            <div className="d-profile-info">
              <h2>{user?.full_name || user?.username}</h2>
              <div className="d-level-row">
                <span className="d-level-dot" />
                <span className="d-level-label">Уровень {level} · {levelTitle}</span>
              </div>
              <div className="d-level-name">
                🔥 Серия: {streak.current} дн. · +{weeklyXp} XP за неделю
              </div>
              <div className="d-xp-row">
                <div className="d-xp-bar"><div className="d-xp-fill" style={{ width: `${xpPercent}%` }} /></div>
                <span className="d-xp-text">
                  {nextLevelXp > 0 ? `${levelXp} / ${nextLevelXp} XP` : `${xp} XP · MAX`}
                </span>
              </div>
            </div>
          </div>
          <ProgressRing percent={avgScore} size={80} strokeWidth={5}>
            <span className="d-ring-value">{avgScore}</span>
            <span className="d-ring-label">средний</span>
          </ProgressRing>
        </div>

        {activity14d.length > 0 && (
          <div className="d-card d3-school-activity">
            <div className="d3-kpi-top">
              <span className="d3-kpi-title"><Flame size={15} /> Активность за 14 дней</span>
              <span className={`d3-daily-badge ${dailyGoalDone ? 'is-done' : ''}`}>
                {dailyGoalDone ? '✓ Цель дня выполнена' : 'Сдай 1 тест сегодня'}
              </span>
            </div>
            <div className="activity-14d-strip">
              {activity14d.map(d => (
                <div
                  key={d.date}
                  className={`activity-14d-cell ${d.active ? (d.count >= 2 ? 'is-high' : 'is-active') : ''} ${d.is_today ? 'is-today' : ''}`}
                  title={`${d.date} (${d.day}): тестов — ${d.count}`}
                >
                  <span className="activity-14d-dot" />
                  <span className="activity-14d-day">{d.day}</span>
                </div>
              ))}
            </div>
          </div>
        )}

        <div className="d-stats">
          <div className="d-card d-stat">
            <div className="d-stat-accent yellow" />
            <div className="d-stat-icon">📚</div>
            <div className="d-stat-value">{testCount}</div>
            <div className="d-stat-label">{testCount === 1 ? 'Тест' : 'Тестов'} пройдено</div>
          </div>
          <div className="d-card d-stat">
            <div className="d-stat-accent blue" />
            <div className="d-stat-icon">📈</div>
            <div className="d-stat-value">{avgScore}%</div>
            <div className="d-stat-label">Средний результат</div>
          </div>
          <div className="d-card d-stat">
            <div className="d-stat-accent green" />
            <div className="d-stat-icon">🏆</div>
            <div className="d-stat-value">{bestScore}%</div>
            <div className="d-stat-label">Лучший результат</div>
          </div>
        </div>

        <div className="d-menu">
          {schoolMenu.map(item => (
            <div key={item.label} className="d-card d-menu-card" onClick={() => navigate(item.to)}>
              <div className={`d-menu-icon ${item.iconClass}`}>{item.icon}</div>
              <div className="d-menu-content">
                <div className="d-menu-label">{item.label}</div>
                <div className="d-menu-sub">{item.sub}</div>
              </div>
              <span className="d-menu-arrow">→</span>
            </div>
          ))}
        </div>

        <div className="d-achievements" style={{ position: 'relative' }}>
          <div style={{ position: 'absolute', top: -26, left: 4, fontSize: 12, fontWeight: 700, color: 'var(--text-secondary)', display: 'flex', alignItems: 'center', gap: 6 }}>
            <Award size={14} strokeWidth={1.8} />
            Достижения · {achievementsData?.unlocked_count || 0}/{achievementsData?.total_count || 0}
          </div>
          {achievements.slice(0, 6).map((ach, i) => (
            <div key={ach.code || i} className={`d-card d-achievement ${ach.unlocked ? 'unlocked' : 'locked'}`}
              title={ach.description}>
              <div className="d-achievement-icon">{ach.icon}</div>
              <div className="d-achievement-label">{ach.label}</div>
            </div>
          ))}
        </div>
      </div>
    )
  }

  // ── ЕНТ / NUET Дашборд ───────────────────────────────────────────────────
  const trialsTotal = prioritizedTrials.length
  const trialsDoneCount = prioritizedTrials.filter(t => (t.user_progress?.attempts || 0) > 0).length
  const trialsOpenCount = prioritizedTrials.filter(t => t.status === 'open').length
  const quickTools = buildMenuItems(entTools, true)
  const regularSubjectProgress = (data.subject_progress || []).filter(
    s => !/^Пробные от INTELLECT/i.test(s.name || '')
  )

  const chartSeries = (() => {
    const scaledHist = activeForecast?.history || []
    if ((heroTrack === 'nuet' || isFullEnt) && scaledHist.length >= 2) {
      return {
        isScaled: true,
        maxY: maxScale,
        data: scaledHist.map(h => ({ name: h.label || h.date, value: h.score })),
      }
    }
    if (isPartialEntHero && (activeForecast?.trial_history?.length || 0) > 0) {
      return {
        isScaled: false,
        isTrialPct: true,
        maxY: 100,
        data: activeForecast.trial_history.map(h => ({
          name: h.label || h.date,
          value: Math.round(h.score_percent),
          earned: h.earned,
          max: h.max,
        })),
      }
    }
    return {
      isScaled: false,
      isTrialPct: false,
      maxY: 100,
      data: (data.recent_tests || []).map(t => ({ name: t.date, value: t.score, subject: t.subject })),
    }
  })()

  const displayForecastSections = (
    isPartialEntHero && activeForecast?.trial_sections?.length > 0
      ? activeForecast.trial_sections.map(s => ({
        name: s.name,
        score: s.earned,
        max: s.max,
        threshold: s.threshold,
        passes: s.passes,
      }))
      : (activeForecast?.sections || [])
  )

  return (
    <div className="dashboard d3-dashboard">
      {/* 1. Баннер незавершённого теста */}
      {data.active_session && (
        <div className="d3-resume-banner">
          <div className="d3-resume-left">
            <span className="d3-resume-pulse" />
            <div>
              <div className="d3-resume-title">
                У тебя незавершённый тест: <strong>{data.active_session.subject_name}</strong>
              </div>
              <div className="d3-resume-sub">
                Отвечено {data.active_session.answered_count} из {data.active_session.total_questions} вопросов · таймер продолжает идти
              </div>
            </div>
          </div>
          <button
            type="button"
            className="btn btn-primary btn-sm d3-resume-btn"
            onClick={() => navigate(`/test/start/${data.active_session.subject_id}`, {
              state: { trial: data.active_session.is_ent_trial, resume: true },
            })}
          >
            <Play size={14} /> Продолжить →
          </button>
        </div>
      )}

      {/* 2. Hero Readiness Bento */}
      <section className={`d3-hero ${heroTrack === 'nuet' ? 'is-nuet' : 'is-ent'}`}>
        <div className="d3-hero-main">
          <div className="d3-hero-identity">
            <div className="d3-hero-user-row">
              <div className="d3-hero-avatar">
                {user?.avatar ? <img src={user.avatar} alt="" /> : initials}
              </div>
              <div>
                <div className="d3-hero-greeting">Привет, {firstName}!</div>
                <div className="d3-hero-badges">
                  <span className="d3-hero-pill is-level">
                    <Sparkles size={12} /> Уровень {level} · {levelTitle}
                  </span>
                  <span className={`d3-hero-pill is-streak ${streak.current > 0 ? 'is-lit' : ''}`}>
                    <Flame size={12} /> Серия: {streak.current} дн.
                  </span>
                </div>
              </div>
            </div>

            {hasDualTracks && (
              <div className="d3-track-switch" role="tablist" aria-label="Выбор трека">
                {['ent', 'nuet'].map(t => (
                  <button
                    key={t}
                    type="button"
                    className={`d3-track-pill ${heroTrack === t ? 'is-active' : ''}`}
                    onClick={() => { setHeroTrack(t); setEditingTarget(false) }}
                  >
                    {t === 'ent' ? 'Трек ЕНТ' : 'Трек NUET'}
                  </button>
                ))}
              </div>
            )}

            <div className="d3-xp-box">
              <div className="d3-xp-meta">
                <span>
                  {nextLevelXp > 0
                    ? `${levelXp} / ${nextLevelXp} XP до ур. ${gam.next_level}`
                    : `${xp} XP · Максимальный уровень`}
                </span>
                <span className="d3-xp-week">+{weeklyXp} XP за 7 дн.</span>
              </div>
              <div className="d3-xp-track">
                <div className="d3-xp-fill" style={{ width: `${xpPercent}%` }} />
              </div>
            </div>

            <div className="d3-target-wrap">
              {!editingTarget ? (
                <div className="d3-target-row">
                  <button type="button" className="d3-target-chip" onClick={openTargetEditor}>
                    <Target size={13} />
                    Цель {heroTrack === 'nuet' ? 'NUET' : 'на ЕНТ'}: <strong>{effectiveTarget} / {maxScale}</strong>
                    <Pencil size={11} style={{ opacity: 0.75 }} />
                  </button>
                  {targetGap !== null && (
                    <span className="d3-target-gap">
                      {targetGap <= 0 ? '🎯 Цель достигнута!' : `Осталось +${targetGap} б.`}
                    </span>
                  )}
                </div>
              ) : (
                <form className="d3-target-form" onSubmit={saveTargetScore}>
                  <label className="d3-target-form-label">Цель ({targetMin}–{maxScale}):</label>
                  <input
                    type="number"
                    min={targetMin}
                    max={maxScale}
                    value={targetInput}
                    onChange={e => setTargetInput(e.target.value)}
                    className="d3-target-input"
                    autoFocus
                  />
                  <button type="submit" className="d3-target-icon-btn is-save" disabled={savingTarget} title="Сохранить">
                    <Check size={14} />
                  </button>
                  <button type="button" className="d3-target-icon-btn" onClick={() => setEditingTarget(false)} title="Отмена">
                    <X size={14} />
                  </button>
                  {targetError && <span className="d3-target-err">{targetError}</span>}
                </form>
              )}
            </div>
          </div>

          <div className="d3-hero-score">
            <ProgressRing
              percent={heroRingPct}
              size={132}
              strokeWidth={9}
              color={heroTrack === 'nuet' ? '#34D399' : '#FBBF24'}
              trackColor="rgba(255,255,255,0.16)"
            >
              {isPartialEntHero ? (
                <>
                  <span className="d3-hero-ring-val">{Math.round(displayTrialPct)}%</span>
                  <span className="d3-hero-ring-max">
                    {activeForecast?.has_ent_sessions ? 'пробники' : 'средний'}
                  </span>
                </>
              ) : heroScore != null ? (
                <>
                  <span className="d3-hero-ring-val">{Math.round(heroScore)}</span>
                  <span className="d3-hero-ring-max">из {maxScale}</span>
                </>
              ) : (
                <>
                  <span className="d3-hero-ring-val">{Math.round(avgScore)}%</span>
                  <span className="d3-hero-ring-max">средний</span>
                </>
              )}
            </ProgressRing>
            <div className="d3-hero-score-caption">
              {isPartialEntHero
                ? (activeForecast?.has_ent_sessions ? 'Средний результат пробников' : 'Пройдите 1-й пробник')
                : heroScore != null
                  ? (heroTrack === 'nuet' ? 'Оценка NUET' : 'Прогноз ЕНТ')
                  : 'Пройдите 1-й пробник'}
            </div>
            {activeForecast?.trend && TREND_META[activeForecast.trend] && (
              <span className={`d3-trend-badge ${TREND_META[activeForecast.trend].cls}`}>
                {TREND_META[activeForecast.trend].icon} {TREND_META[activeForecast.trend].label}
              </span>
            )}
          </div>
        </div>

        <div className="d3-hero-footer">
          {data.exam_countdown && (
            <div className="d3-countdown-inline">
              <Clock size={16} />
              <span>
                <strong>{data.exam_countdown.days_left}</strong> дн.{' '}
                {heroTrack === 'nuet' && hasDualTracks ? 'до NUET' : data.exam_countdown.label}{' '}
                <span className="d3-countdown-date">({formatExamDate(data.exam_countdown.date)})</span>
              </span>
            </div>
          )}
          <button type="button" className="d3-hero-cta" onClick={primaryCta.action}>
            {primaryCta.label} →
          </button>
        </div>
      </section>

      {/* 3. KPI & Momentum Bento Strip */}
      <section className="d3-kpi-grid">
        <div className="d-card d3-kpi-card d3-kpi-activity">
          <div className="d3-kpi-top">
            <span className="d3-kpi-title"><Flame size={15} className="is-fire" /> Ритм · 14 дней</span>
            <span className={`d3-daily-badge ${dailyGoalDone ? 'is-done' : ''}`}>
              {dailyGoalDone ? '✓ сегодня' : '0/1 сегодня'}
            </span>
          </div>
          <div className="activity-14d-strip">
            {activity14d.map(d => (
              <div
                key={d.date}
                className={`activity-14d-cell ${d.active ? (d.count >= 2 ? 'is-high' : 'is-active') : ''} ${d.is_today ? 'is-today' : ''}`}
                title={`${d.date} (${d.day}): тестов — ${d.count}`}
              >
                <span className="activity-14d-dot" />
                <span className="activity-14d-day">{d.day}</span>
              </div>
            ))}
          </div>
          <div className="d3-kpi-sub">Лучшая серия: {streak.best} дн.</div>
        </div>

        <div className="d-card d3-kpi-card is-clickable" onClick={() => navigate('/trials')}>
          <div className="d3-kpi-top">
            <span className="d3-kpi-title"><ClipboardList size={15} /> Пробники</span>
            <span className="d3-kpi-pill is-green">{trialsOpenCount} откр.</span>
          </div>
          <div className="d3-kpi-big">{trialsDoneCount} <span>/ {trialsTotal}</span></div>
          <div className="d3-kpi-sub">пройдено вариантов →</div>
        </div>

        <div className="d-card d3-kpi-card is-clickable" onClick={() => navigate('/history')}>
          <div className="d3-kpi-top">
            <span className="d3-kpi-title"><Trophy size={15} /> Лучший результат</span>
          </div>
          <div className="d3-kpi-big">{bestScore}%</div>
          <div className="d3-kpi-sub">Средний {avgScore}% · всего {testCount}</div>
        </div>

        {data.last_mistakes ? (
          <div className="d-card d3-kpi-card d3-kpi-mistakes is-clickable"
               onClick={() => navigate(`/test/mistakes/${data.last_mistakes.session_id}`)}>
            <div className="d3-kpi-top">
              <span className="d3-kpi-title"><RotateCcw size={15} /> Закрыть ошибки</span>
              <span className="d3-kpi-pill is-amber">{data.last_mistakes.mistakes_count} шт.</span>
            </div>
            <div className="d3-kpi-mistakes-name">{data.last_mistakes.title}</div>
            <div className="d3-kpi-cta-link">Перерешать ошибки →</div>
          </div>
        ) : (
          <div className="d-card d3-kpi-card is-clickable" onClick={() => navigate('/subjects')}>
            <div className="d3-kpi-top">
              <span className="d3-kpi-title"><BookOpen size={15} /> Тренажёр</span>
            </div>
            <div className="d3-kpi-big">{data.total_questions_answered ?? 0}</div>
            <div className="d3-kpi-sub">решённых вопросов →</div>
          </div>
        )}
      </section>

      {/* 4. Пробники INTELLECT (Inline Preview) */}
      {(isTeacher || prioritizedTrials.length > 0) && (
        <section className="d3-section">
          <div className="d3-section-header">
            <div>
              <h2 className="d3-section-title">Пробники INTELLECT</h2>
              <p className="d3-section-sub">Варианты с сохранённым прогрессом и разбором каждого вопроса</p>
            </div>
            <button type="button" className="btn btn-outline btn-sm" style={{ borderRadius: 10 }}
                    onClick={() => navigate('/trials')}>
              Все варианты ({trialsTotal}) →
            </button>
          </div>
          <div className="trials-hub-grid">
            {prioritizedTrials.slice(0, 4).map(trial => (
              <TrialCard
                key={trial.id}
                trial={trial}
                isTeacher={isTeacher}
                onStart={startTrialSubject}
                onOpenResult={(sid) => navigate(`/test/result/${sid}`)}
                onRetryMistakes={(sid) => navigate(`/test/mistakes/${sid}`)}
              />
            ))}
          </div>
        </section>
      )}

      {/* 5. Аналитика готовности к ЕНТ / NUET */}
      {activeForecast && (
        <section className="d-card d3-readiness">
          <div className="d3-section-header" style={{ marginBottom: 16 }}>
            <div>
              <h2 className="d3-section-title">
                {heroTrack === 'nuet'
                  ? 'Готовность к NUET (шкала 240)'
                  : isFullEnt
                    ? 'Готовность к ЕНТ (шкала 140)'
                    : 'Пробники ЕНТ: срез по блокам'}
              </h2>
              <p className="d3-section-sub">
                {heroTrack === 'nuet'
                  ? 'Mathematics + Critical Thinking · порог прохождения и целевые зоны'
                  : isFullEnt
                    ? 'Срез по полной симуляции и динамика баллов'
                    : (activeForecast.has_ent_sessions
                      ? 'Реальные баллы по блокам последнего пробника · шкала /140 — в полной симуляции ЕНТ'
                      : 'Пройдите пробный вариант, чтобы увидеть разбивку по блокам')}
              </p>
            </div>
            {isFullEnt && entTools && (
              <button type="button" className="btn btn-outline btn-sm" style={{ borderRadius: 10 }}
                      onClick={() => navigate('/grant-calc')}>
                Калькулятор грантов →
              </button>
            )}
          </div>

          {/* NUET: шкала зон 0..240 */}
          {heroTrack === 'nuet' && (
            <div className="nuet-zones-box">
              <div className="nuet-zones-head">
                <div>
                  <span className="nuet-zone-pill">
                    {activeForecast.zone ? activeForecast.zone.label : 'До порога (<120)'}
                  </span>
                  {activeForecast.next_zone && (
                    <span className="nuet-zone-next">
                      До «{activeForecast.next_zone.label}» ({activeForecast.next_zone.score}): +{activeForecast.next_zone.gap} б.
                    </span>
                  )}
                </div>
                {activeForecast.best_score != null && (
                  <span className="nuet-zone-best">Лучший: {activeForecast.best_score} / 240</span>
                )}
              </div>
              <div className="nuet-zones-track">
                <div
                  className="nuet-zones-fill"
                  style={{ width: `${Math.min(100, Math.round(((activeForecast.score || 0) / 240) * 100))}%` }}
                />
                {(activeForecast.zones || []).map(z => (
                  <div
                    key={z.label}
                    className={`nuet-zones-tick ${(activeForecast.score || 0) >= z.score ? 'is-passed' : ''}`}
                    style={{ left: `${(z.score / 240) * 100}%` }}
                  >
                    <span className="nuet-zones-tick-line" />
                    <span className="nuet-zones-tick-label">{z.score}</span>
                  </div>
                ))}
              </div>
              <div className="nuet-zones-legend">
                {(activeForecast.zones || []).map(z => (
                  <span key={z.label} className={(activeForecast.score || 0) >= z.score ? 'is-passed' : ''}>
                    {z.label} ({z.score}+)
                  </span>
                ))}
              </div>
            </div>
          )}

          {/* Разбивка по секциям */}
          {displayForecastSections.length > 0 && (
            <div className="d3-sections-bars">
              {displayForecastSections.map((s, idx) => {
                const pct = s.max > 0 ? Math.min(100, Math.round((s.score / s.max) * 100)) : 0
                return (
                  <div key={idx} className="d3-sec-row">
                    <div className="d3-sec-head">
                      <span className="d3-sec-name">{s.name}</span>
                      <span className="d3-sec-right">
                        <strong>{s.score}</strong> / {s.max}
                        {s.threshold != null && (
                          <span className={`d3-sec-badge ${s.passes ? 'is-ok' : 'is-fail'}`}>
                            {s.passes ? 'порог пройден' : `порог ${s.threshold}`}
                          </span>
                        )}
                      </span>
                    </div>
                    <div className="d3-sec-bar">
                      <div
                        className={`d3-sec-fill ${s.passes ? (heroTrack === 'nuet' ? 'is-nuet' : 'is-ent') : 'is-fail'}`}
                        style={{ width: `${Math.max(pct, 2)}%` }}
                      />
                    </div>
                  </div>
                )
              })}
            </div>
          )}

          {/* ENT: превью шансов на грант (только для полной симуляции 140) */}
          {isFullEnt && activeForecast.grant_preview && (
            <div className="d3-grant-preview">
              <div className="d3-grant-count">
                Проходишь по баллам в <strong>{activeForecast.grant_preview.eligible_count}</strong> из{' '}
                {activeForecast.grant_preview.total_universities} вузов
              </div>
              <div className="d3-grant-chips">
                {activeForecast.grant_preview.safe && (
                  <span className="d3-grant-chip is-safe">
                    Надёжный: {activeForecast.grant_preview.safe.name} ({activeForecast.grant_preview.safe.min_score})
                  </span>
                )}
                {activeForecast.grant_preview.realistic && (
                  <span className="d3-grant-chip is-mid">
                    Реальный: {activeForecast.grant_preview.realistic.name} ({activeForecast.grant_preview.realistic.min_score})
                  </span>
                )}
                {activeForecast.grant_preview.dream && (
                  <span className="d3-grant-chip is-dream">
                    Цель: {activeForecast.grant_preview.dream.name} ({activeForecast.grant_preview.dream.min_score})
                  </span>
                )}
              </div>
            </div>
          )}

          {/* График динамики */}
          {chartSeries.data.length > 0 && (
            <div className="d3-chart-wrap">
              <div className="d3-chart-label">
                {chartSeries.isScaled
                  ? `Динамика баллов (${heroTrack === 'nuet' ? 'NUET /240' : 'ЕНТ /140'})`
                  : chartSeries.isTrialPct
                    ? 'Динамика пробников ЕНТ (%)'
                    : 'Последние тесты (%)'}
              </div>
              <ResponsiveContainer width="100%" height={200}>
                <AreaChart data={chartSeries.data}>
                  <defs>
                    <linearGradient id="d3AreaGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor={heroTrack === 'nuet' ? '#059669' : '#243B82'} stopOpacity={0.28} />
                      <stop offset="95%" stopColor={heroTrack === 'nuet' ? '#059669' : '#243B82'} stopOpacity={0.02} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(15,23,42,0.06)" />
                  <XAxis dataKey="name" stroke="#6B7280" fontSize={12} />
                  <YAxis domain={[0, chartSeries.maxY]} stroke="#6B7280" fontSize={12} />
                  <Tooltip
                    formatter={(val, _n, item) => {
                      if (chartSeries.isScaled) return [`${val} / ${chartSeries.maxY}`, 'Балл']
                      if (item?.payload?.earned != null) return [`${val}% (${item.payload.earned}/${item.payload.max} б.)`, 'Пробник']
                      return [`${val}%`, 'Результат']
                    }}
                  />
                  <Area
                    type="monotone"
                    dataKey="value"
                    stroke={heroTrack === 'nuet' ? '#059669' : '#243B82'}
                    strokeWidth={2.5}
                    fill="url(#d3AreaGrad)"
                    dot={{ r: 4, fill: heroTrack === 'nuet' ? '#059669' : '#243B82' }}
                  />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          )}
        </section>
      )}

      {/* 6. Слабые темы */}
      {weakTopics.length > 0 && (
        <section className="d3-section">
          <div className="d3-section-header">
            <div>
              <h2 className="d3-section-title">Слабые темы — подтяни их</h2>
              <p className="d3-section-sub">Темы с точностью ниже 50%: короткая тренировка быстро поднимет балл</p>
            </div>
          </div>
          {weakTopics.map(g => (
            <div key={g.subject_id} className="d-card" style={{ padding: '16px 18px', marginBottom: 10 }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 10 }}>
                <div style={{ fontSize: 15, fontWeight: 700 }}>{g.icon} {g.subject}</div>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  style={{ borderRadius: 10, display: 'flex', alignItems: 'center', gap: 6 }}
                  onClick={() => navigate(`/test/start/${g.subject_id}`, { state: { topicIds: g.topic_ids } })}
                >
                  <Zap size={13} strokeWidth={2} /> Тренировать
                </button>
              </div>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                {g.topics.map(t => (
                  <span key={t.topic_id} style={{
                    fontSize: 12, padding: '5px 10px', borderRadius: 100,
                    background: 'rgba(239,68,68,0.08)', color: '#DC2626', fontWeight: 600,
                  }}>
                    {t.topic} · {t.accuracy}%
                  </span>
                ))}
              </div>
            </div>
          ))}
        </section>
      )}

      {/* 7. Активные уроки (показываем только когда есть назначенные) */}
      {lessons.length > 0 && (
        <section className="d3-section">
          <div className="d3-section-header">
            <h2 className="d3-section-title">Назначенные уроки ({lessons.length})</h2>
            <button type="button" className="btn btn-outline btn-sm" style={{ borderRadius: 10 }}
                    onClick={() => navigate('/assignments')}>
              Все уроки →
            </button>
          </div>
          {lessons.slice(0, 3).map(a => (
            <div key={a.id} className="d-card" style={{ padding: 16, marginBottom: 10 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                <b style={{ fontSize: 15 }}>{a.title}</b>
                <span style={{ fontSize: 12, color: 'var(--text-secondary)' }}>{a.subject_name}</span>
                {a.expired
                  ? <span style={{ fontSize: 11, fontWeight: 600, color: '#991B1B', background: 'rgba(239,68,68,0.1)', padding: '2px 8px', borderRadius: 100 }}>срок вышел</span>
                  : a.due_at
                    ? <span style={{ fontSize: 12, color: 'var(--text-secondary)' }}>до {String(a.due_at).slice(0, 10)}</span>
                    : null}
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginTop: 10 }}>
                <div style={{ flex: 1, minWidth: 90 }}>
                  <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginBottom: 6 }}>
                    Сдано: {a.blocks_sent}/{a.blocks_total}
                  </div>
                  <div className="d-subj-bar">
                    <div className={`d-subj-bar-fill ${a.blocks_sent === a.blocks_total ? 'gold' : 'blue'}`}
                         style={{ width: `${a.blocks_total ? Math.max(a.blocks_sent / a.blocks_total * 100, 2) : 2}%` }} />
                  </div>
                </div>
                <button type="button" className="btn btn-primary btn-sm" style={{ borderRadius: 10 }}
                        onClick={() => navigate(`/assignments?open=${a.id}`)}>
                  Открыть →
                </button>
              </div>
            </div>
          ))}
        </section>
      )}

      {/* 8. Достижения */}
      <section className="d3-section">
        <div className="d3-section-header">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Award size={18} strokeWidth={1.8} style={{ color: 'var(--primary)' }} />
            <h2 className="d3-section-title">
              Достижения · {achievementsData?.unlocked_count || 0}/{achievementsData?.total_count || 0}
            </h2>
          </div>
          <span className="d3-section-sub">+40 XP за каждое открытие</span>
        </div>
        <div className="d3-achievements-grid">
          {achievements.map(ach => (
            <div
              key={ach.code}
              className={`d-card d3-ach-card ${ach.unlocked ? 'is-unlocked' : 'is-locked'}`}
              title={ach.description}
            >
              <div className="d3-ach-icon">{ach.icon}</div>
              <div className="d3-ach-title">{ach.label}</div>
              <div className="d3-ach-desc">{ach.description}</div>
              {ach.unlocked && ach.unlockedAt && (
                <div className="d3-ach-date">Открыто {ach.unlockedAt}</div>
              )}
            </div>
          ))}
        </div>
      </section>

      {/* 9. Прогресс по предметам (без дублирования пробников) */}
      {regularSubjectProgress.length > 0 && (
        <section className="d3-section">
          <div className="d3-section-header">
            <h2 className="d3-section-title">Мои предметы</h2>
          </div>
          {regularSubjectProgress.map(subj => {
            const barColor = subj.avg_score >= 70 ? 'gold' : subj.avg_score >= 40 ? 'blue' : 'red'
            return (
              <div key={subj.id} className="d-card d-subj-card" onClick={() => navigate(`/test/start/${subj.id}`)}>
                <div className="d-subj-icon">{subj.icon}</div>
                <div className="d-subj-info">
                  <div className="d-subj-name">{subj.name}</div>
                  <div className="d-subj-meta">
                    {subj.tests_taken} {subj.tests_taken === 1 ? 'тест' : 'тестов'} ·{' '}
                    {subj.last_score ? `последний ${subj.last_score}%` : 'ещё нет результатов'}
                  </div>
                  <div className="d-subj-bar">
                    <div className={`d-subj-bar-fill ${barColor}`} style={{ width: `${Math.max(subj.avg_score, 2)}%` }} />
                  </div>
                </div>
                <div className="d-subj-score">{subj.avg_score}%</div>
              </div>
            )
          })}
        </section>
      )}

      {/* 10. Быстрые инструменты */}
      <section className="d3-section">
        <div className="d3-section-header">
          <h2 className="d3-section-title">Инструменты подготовки</h2>
        </div>
        <div className="d3-tools-grid">
          {quickTools.map(item => (
            <div key={item.label} className="d-card d3-tool-card" onClick={() => navigate(item.to)}>
              <div className={`d-menu-icon ${item.iconClass}`}>{item.icon}</div>
              <div className="d-menu-content">
                <div className="d-menu-label">{item.label}</div>
                <div className="d-menu-sub">{item.sub}</div>
              </div>
              <span className="d-menu-arrow">→</span>
            </div>
          ))}
        </div>
      </section>
    </div>
  )
}
