import { CalendarDays, Clock, BookOpen, Play, RotateCcw, FileSearch, AlertCircle, Lock } from 'lucide-react'

function formatMoment(value) {
  if (!value) return ''
  return new Date(value).toLocaleString('ru-RU', {
    day: 'numeric',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  })
}

export default function TrialCard({ trial, isTeacher, onStart, onOpenResult, onRetryMistakes }) {
  const slug = trial.slug || ''
  const num = slug.split('-')[1]?.replace(/^0/, '') || '—'
  const isEnt = trial.track === 'ent'
  const title = isEnt ? `Пробный вариант ЕНТ №${num}` : `Пробник NUET №${num}`
  const progress = trial.user_progress || {}
  const inProgress = progress.in_progress
  const hasAttempts = (progress.attempts || 0) > 0
  const questions = trial.total_questions || trial.question_count || 0
  const rangeText = trial.questions_min != null && trial.questions_max != null
    ? (trial.questions_min === trial.questions_max
      ? `${trial.questions_min} вопросов`
      : `${trial.questions_min}–${trial.questions_max} вопросов`)
    : (questions > 0 ? `${questions} вопросов` : 'Вопросы готовятся')
  const durationMin = Math.round((trial.time_limit || 0) / 60)

  const statusMeta = (() => {
    if (trial.status === 'upcoming') {
      return { label: `Откроется ${formatMoment(trial.available_from)}`, tone: 'upcoming', disabled: true, cta: 'Скоро' }
    }
    if (trial.status === 'closed') {
      return { label: `Закрыт ${formatMoment(trial.available_until)}`, tone: 'closed', disabled: true, cta: 'Закрыт' }
    }
    if (trial.status === 'empty') {
      return { label: 'Материалы готовятся', tone: 'empty', disabled: true, cta: 'Скоро' }
    }
    if (trial.has_personal_access) {
      return { label: 'Открыт лично преподавателем', tone: 'personal', disabled: false, cta: 'Начать' }
    }
    if (trial.available_until) {
      return { label: `Открыт до ${formatMoment(trial.available_until)}`, tone: 'open', disabled: false, cta: 'Начать' }
    }
    return { label: 'Открыт сейчас', tone: 'open', disabled: false, cta: 'Начать' }
  })()

  const resumePct = inProgress && inProgress.total_questions > 0
    ? Math.round((inProgress.answered_count / inProgress.total_questions) * 100)
    : 0

  return (
    <div className={`trial-card ${isEnt ? 'is-ent' : 'is-nuet'} ${statusMeta.disabled ? 'is-locked' : ''}`}>
      <div className="trial-card-top">
        <div className="trial-card-badges">
          <span className={`trial-track-pill ${isEnt ? 'is-ent' : 'is-nuet'}`}>
            {isEnt ? 'ЕНТ' : 'NUET'} #{num}
          </span>
          <span className={`trial-status-pill is-${statusMeta.tone}`}>
            {statusMeta.disabled ? <Lock size={11} /> : <CalendarDays size={11} />}
            {statusMeta.label}
          </span>
        </div>
        <h3 className="trial-card-title">{title}</h3>
        <div className="trial-card-meta">
          <span><BookOpen size={13} strokeWidth={1.6} /> {rangeText}</span>
          {durationMin > 0 && <span><Clock size={13} strokeWidth={1.6} /> {durationMin} мин</span>}
        </div>
      </div>

      {!isTeacher && inProgress ? (
        <div className="trial-card-progress is-resume">
          <div className="trial-card-progress-row">
            <span className="trial-card-progress-label">Незавершённая попытка</span>
            <span className="trial-card-progress-val">
              {inProgress.answered_count} / {inProgress.total_questions}
            </span>
          </div>
          <div className="trial-card-bar">
            <div className="trial-card-bar-fill is-amber" style={{ width: `${Math.max(resumePct, 4)}%` }} />
          </div>
          <div className="trial-card-actions">
            <button
              type="button"
              className="btn btn-primary btn-sm trial-cta-main"
              onClick={() => onStart?.(trial)}
            >
              <Play size={14} /> Продолжить
            </button>
          </div>
        </div>
      ) : !isTeacher && hasAttempts ? (
        <div className="trial-card-progress is-done">
          <div className="trial-card-score-row">
            <div>
              <div className="trial-card-score-main">
                {progress.best_scaled_score != null ? (
                  <>
                    <strong>{progress.best_scaled_score}</strong>
                    <span> / {progress.best_scaled_max}{isEnt ? ' б.' : ''}</span>
                  </>
                ) : (
                  <strong>{progress.best_score_percent ?? 0}%</strong>
                )}
              </div>
              <div className="trial-card-score-sub">
                Лучший ({progress.best_score_percent ?? 0}%) · попыток: {progress.attempts}
              </div>
            </div>
          </div>
          <div className="trial-card-actions">
            {progress.last_session_id && (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => onOpenResult?.(progress.last_session_id)}
              >
                <FileSearch size={14} /> Разбор
              </button>
            )}
            {progress.last_mistakes_count > 0 && progress.last_session_id && onRetryMistakes && (
              <button
                type="button"
                className="btn btn-outline btn-sm"
                onClick={() => onRetryMistakes(progress.last_session_id)}
              >
                <AlertCircle size={14} /> Ошибки ({progress.last_mistakes_count})
              </button>
            )}
            {trial.status === 'open' && (
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => onStart?.(trial)}
              >
                <RotateCcw size={13} /> Ещё раз
              </button>
            )}
          </div>
        </div>
      ) : (
        <div className="trial-card-actions is-bottom">
          <button
            type="button"
            className={statusMeta.disabled ? 'btn btn-outline btn-sm trial-cta-main' : 'btn btn-primary btn-sm trial-cta-main'}
            disabled={!isTeacher && statusMeta.disabled}
            onClick={() => onStart?.(trial)}
          >
            {isTeacher ? 'Открыть банк →' : (statusMeta.disabled ? statusMeta.cta : 'Начать пробник →')}
          </button>
        </div>
      )}
    </div>
  )
}
