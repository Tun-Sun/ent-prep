import { useState } from 'react'
import { Bell, Moon, Palette, Send, Sun } from 'lucide-react'
import { authAPI } from '../api'
import { useAuth } from '../context/AuthContext'
import { useTheme } from '../context/ThemeContext'

export default function PreferencesCard({ profile, onProfileUpdate }) {
  const { isDark, setTheme } = useTheme()
  const { refreshUser } = useAuth()
  const [savingTg, setSavingTg] = useState(false)
  const [tgMsg, setTgMsg] = useState('')

  const tgConnected = Boolean(profile?.telegram_connected || profile?.telegram_username)
  const tgEnabled = profile?.telegram_notifications ?? true

  const toggleTelegram = async () => {
    if (savingTg) return
    const next = !tgEnabled
    setSavingTg(true)
    setTgMsg('')
    try {
      const res = await authAPI.updateProfile({ telegram_notifications: next })
      onProfileUpdate?.((prev) => ({
        ...prev,
        telegram_notifications: res.data.telegram_notifications,
      }))
      refreshUser().catch(() => {})
      setTgMsg(next ? 'Уведомления включены' : 'Уведомления отключены')
    } catch (err) {
      setTgMsg(err.response?.data?.error || 'Не удалось обновить настройку')
    } finally {
      setSavingTg(false)
    }
  }

  return (
    <>
      <div
        style={{
          fontSize: 11,
          fontWeight: 700,
          letterSpacing: '0.14em',
          textTransform: 'uppercase',
          color: 'var(--text-secondary)',
          marginBottom: 10,
          paddingLeft: 4,
        }}
      >
        <Palette size={14} strokeWidth={1.5} style={{ display: 'inline', marginRight: 6, verticalAlign: -2 }} />
        Оформление и уведомления
      </div>

      <div className="card" style={{ padding: 24, marginBottom: 28 }}>
        <div className="pref-row">
          <div className="pref-info">
            <div className="pref-title">Тема интерфейса</div>
            <div className="pref-sub">Комфортный режим для дневных и вечерних занятий</div>
          </div>
          <div className="pref-theme-switch" role="group" aria-label="Выбор темы">
            <button
              type="button"
              className={`pref-theme-btn ${!isDark ? 'is-active' : ''}`}
              onClick={() => setTheme('light')}
            >
              <Sun size={14} strokeWidth={1.8} /> Светлая
            </button>
            <button
              type="button"
              className={`pref-theme-btn ${isDark ? 'is-active' : ''}`}
              onClick={() => setTheme('dark')}
            >
              <Moon size={14} strokeWidth={1.8} /> Тёмная
            </button>
          </div>
        </div>

        <div className="pref-divider" />

        <div className="pref-row">
          <div className="pref-info">
            <div className="pref-title" style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <Bell size={14} strokeWidth={1.8} style={{ color: 'var(--primary)' }} />
              Отчёты в Telegram после пробников
            </div>
            <div className="pref-sub">
              {tgConnected
                ? `Привязан ${profile.telegram_username ? `@${profile.telegram_username}` : 'Telegram-аккаунт'}`
                : 'Telegram не привязан — войдите через виджет Telegram на экране входа'}
            </div>
            {tgMsg && (
              <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--primary)', marginTop: 4 }}>
                {tgMsg}
              </div>
            )}
          </div>
          <button
            type="button"
            role="switch"
            aria-checked={tgEnabled}
            disabled={savingTg}
            onClick={toggleTelegram}
            className={`pref-switch ${tgEnabled ? 'is-on' : ''}`}
            title={tgEnabled ? 'Отключить уведомления в Telegram' : 'Включить уведомления в Telegram'}
          >
            <span className="pref-switch-thumb">
              <Send size={10} />
            </span>
          </button>
        </div>
      </div>
    </>
  )
}
