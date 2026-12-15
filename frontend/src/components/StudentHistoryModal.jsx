import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { X, History, CheckCircle2, Clock, ExternalLink } from 'lucide-react'
import { testsAPI } from '../api'

const fmtDt = (iso) => {
  if (!iso) return '—'
  return new Date(iso).toLocaleString('ru-RU', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

const MODE_LABELS = {
  standard: 'Стандарт',
  mistakes: 'Работа над ошибками',
  rush: 'Блиц',
  duel: 'Дуэль',
}

export default function StudentHistoryModal({ student, onClose }) {
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [filter, setFilter] = useState('all') // 'all' | 'trials' | 'completed'

  useEffect(() => {
    if (!student?.id) return
    let active = true
    setLoading(true)
    setError('')
    testsAPI.teacherStudentHistory(student.id)
      .then((res) => { if (active) setData(res.data) })
      .catch((err) => {
        if (active) setError(err.response?.data?.error || 'Не удалось загрузить историю ученика')
      })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [student?.id])

  const sessions = useMemo(() => {
    const list = data?.sessions || []
    if (filter === 'trials') return list.filter(s => s.is_trial)
    if (filter === 'completed') return list.filter(s => s.is_completed)
    return list
  }, [data, filter])

  if (!student) return null

  const info = data?.student || student

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div
        className="modal"
        onClick={(e) => e.stopPropagation()}
        style={{
          maxWidth: 860,
          width: '95vw',
          maxHeight: '88vh',
          display: 'flex',
          flexDirection: 'column',
          borderRadius: 'var(--radius)',
          boxShadow: 'var(--shadow-lg)',
        }}
      >
        <div className="modal-header" style={{ flexShrink: 0 }}>
          <div>
            <h3 style={{ fontSize: 18, fontWeight: 800, margin: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
              <History size={18} strokeWidth={1.8} />
              История тестов: {info.full_name || info.username}
            </h3>
            <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 4, display: 'flex', gap: 12, flexWrap: 'wrap' }}>
              {info.username && <span>Логин: <strong>{info.username}</strong></span>}
              {info.groups?.length > 0 && <span>Группы: {info.groups.join(', ')}</span>}
              {info.date_joined && <span>Регистрация: {fmtDt(info.date_joined)}</span>}
              {info.last_login && <span>Последний вход: {fmtDt(info.last_login)}</span>}
            </div>
          </div>
          <button type="button" className="btn btn-sm" onClick={onClose} aria-label="Закрыть">
            <X size={16} />
          </button>
        </div>

        <div style={{ padding: '12px 24px', borderBottom: '1px solid var(--border)', display: 'flex', gap: 8, flexWrap: 'wrap', flexShrink: 0 }}>
          {[
            { id: 'all', label: `Все (${(data?.sessions || []).length})` },
            { id: 'trials', label: `Пробники (${(data?.sessions || []).filter(s => s.is_trial).length})` },
            { id: 'completed', label: `Завершённые (${(data?.sessions || []).filter(s => s.is_completed).length})` },
          ].map((tab) => (
            <button
              key={tab.id}
              type="button"
              className={filter === tab.id ? 'btn btn-primary btn-sm' : 'btn btn-outline btn-sm'}
              onClick={() => setFilter(tab.id)}
              style={{ borderRadius: 9 }}
            >
              {tab.label}
            </button>
          ))}
        </div>

        <div style={{ padding: '16px 24px', overflowY: 'auto', flex: 1 }}>
          {loading ? (
            <div className="text-center" style={{ padding: 32 }}><div className="spinner"></div></div>
          ) : error ? (
            <div className="alert alert-error">{error}</div>
          ) : sessions.length === 0 ? (
            <div style={{ textAlign: 'center', color: 'var(--text-secondary)', padding: 32, fontSize: 14 }}>
              Попыток пока нет
            </div>
          ) : (
            <div className="table-container">
              <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                <thead>
                  <tr style={{ borderBottom: '1px solid var(--border)' }}>
                    {['Начат', 'Тест / режим', 'Статус', 'Ответы', 'Балл', ''].map((h) => (
                      <th
                        key={h}
                        style={{
                          textAlign: 'left',
                          padding: '10px 10px',
                          fontSize: 11,
                          fontWeight: 700,
                          color: 'var(--text-secondary)',
                          textTransform: 'uppercase',
                        }}
                      >
                        {h}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {sessions.map((s) => (
                    <tr key={s.id} style={{ borderBottom: '1px solid var(--border)' }}>
                      <td style={{ padding: '10px 10px', fontSize: 12, color: 'var(--text-secondary)', whiteSpace: 'nowrap' }}>
                        <div>{fmtDt(s.started_at)}</div>
                        {s.completed_at && (
                          <div style={{ fontSize: 11, opacity: 0.75 }}>до {fmtDt(s.completed_at)}</div>
                        )}
                      </td>
                      <td style={{ padding: '10px 10px', fontSize: 13 }}>
                        <div style={{ fontWeight: 700 }}>{s.subject_name}</div>
                        <div style={{ fontSize: 11, color: 'var(--text-secondary)' }}>
                          #{s.id} · {s.type_label || MODE_LABELS[s.mode] || s.mode}
                        </div>
                        {s.sections?.length > 1 && (
                          <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap', marginTop: 4 }}>
                            {s.sections.map((sec, idx) => (
                              <span key={idx} className="badge" style={{ fontSize: 10 }}>
                                {sec.label}: {sec.points_earned}/{sec.points_max}
                              </span>
                            ))}
                          </div>
                        )}
                      </td>
                      <td style={{ padding: '10px 10px', whiteSpace: 'nowrap' }}>
                        <span
                          className={`badge ${s.is_completed ? 'badge-easy' : 'badge-medium'}`}
                          style={{ display: 'inline-flex', alignItems: 'center', gap: 4, fontSize: 11 }}
                        >
                          {s.is_completed ? <CheckCircle2 size={12} /> : <Clock size={12} />}
                          {s.is_completed ? 'Завершён' : 'Не завершён'}
                        </span>
                      </td>
                      <td style={{ padding: '10px 10px', fontSize: 13, whiteSpace: 'nowrap' }}>
                        {s.answered_count} / {s.total_questions}
                      </td>
                      <td style={{ padding: '10px 10px', fontSize: 13, fontWeight: 700, whiteSpace: 'nowrap' }}>
                        {s.score_percent}%
                      </td>
                      <td style={{ padding: '10px 10px', textAlign: 'right', whiteSpace: 'nowrap' }}>
                        {s.is_completed && (
                          <Link
                            to={`/teacher/tests/${s.id}`}
                            className="btn btn-outline btn-sm"
                            style={{ display: 'inline-flex', alignItems: 'center', gap: 4, fontSize: 12 }}
                          >
                            Разбор <ExternalLink size={12} />
                          </Link>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
