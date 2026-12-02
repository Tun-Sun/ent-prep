import { useState } from 'react'
import { X, Delete, BookOpen, Calculator } from 'lucide-react'

// Безопасный рекурсивный парсер арифметических выражений без eval()
function evaluateExpression(raw) {
  const input = String(raw || '').replace(/×/g, '*').replace(/÷/g, '/').replace(/−/g, '-').replace(/,/g, '.').trim()
  if (!input) return 0

  let pos = 0
  const peek = () => input[pos]
  const skipSpaces = () => {
    while (pos < input.length && /\s/.test(input[pos])) pos++
  }

  function parseExpr() {
    let left = parseTerm()
    while (true) {
      skipSpaces()
      const ch = peek()
      if (ch === '+' || ch === '-') {
        pos++
        const right = parseTerm()
        left = ch === '+' ? left + right : left - right
      } else {
        break
      }
    }
    return left
  }

  function parseTerm() {
    let left = parseFactor()
    while (true) {
      skipSpaces()
      const ch = peek()
      if (ch === '*' || ch === '/') {
        pos++
        const right = parseFactor()
        if (ch === '/') {
          if (right === 0) throw new Error('Деление на ноль')
          left = left / right
        } else {
          left = left * right
        }
      } else {
        break
      }
    }
    return left
  }

  function parseFactor() {
    skipSpaces()
    const ch = peek()
    if (ch === '+' || ch === '-') {
      pos++
      const val = parseFactor()
      return ch === '-' ? -val : val
    }
    if (ch === '(') {
      pos++
      const val = parseExpr()
      skipSpaces()
      if (peek() !== ')') throw new Error('Скобка')
      pos++
      return val
    }
    const start = pos
    let hasDot = false
    while (pos < input.length && (/[0-9]/.test(input[pos]) || (input[pos] === '.' && !hasDot))) {
      if (input[pos] === '.') hasDot = true
      pos++
    }
    if (pos === start) throw new Error('Синтаксис')
    const num = Number(input.slice(start, pos))
    if (!Number.isFinite(num)) throw new Error('Число')
    return num
  }

  const result = parseExpr()
  skipSpaces()
  if (pos < input.length || !Number.isFinite(result)) {
    throw new Error('Ошибка')
  }
  return result
}

function formatCalcResult(val) {
  if (!Number.isFinite(val)) return 'Ошибка'
  return String(Number(val.toPrecision(12)))
}

export function ExamCalculator({ open, onClose }) {
  const [expr, setExpr] = useState('')
  const [history, setHistory] = useState('')
  const [err, setErr] = useState('')

  if (!open) return null

  const append = (tok) => {
    setErr('')
    setExpr((prev) => prev + tok)
  }

  const clearAll = () => {
    setExpr('')
    setHistory('')
    setErr('')
  }

  const backspace = () => {
    setErr('')
    setExpr((prev) => prev.slice(0, -1))
  }

  const evaluate = () => {
    if (!expr.trim()) return
    try {
      const res = evaluateExpression(expr)
      setHistory(`${expr} =`)
      setExpr(formatCalcResult(res))
      setErr('')
    } catch (e) {
      setErr(e.message || 'Ошибка')
    }
  }

  const applyUnary = (kind) => {
    try {
      const val = evaluateExpression(expr || '0')
      let out
      if (kind === 'sqrt') {
        if (val < 0) throw new Error('√ из отриц.')
        out = Math.sqrt(val)
        setHistory(`√(${expr || '0'}) =`)
      } else if (kind === 'sq') {
        out = val * val
        setHistory(`(${expr || '0'})² =`)
      } else {
        out = val / 100
        setHistory(`(${expr || '0'})% =`)
      }
      setExpr(formatCalcResult(out))
      setErr('')
    } catch (e) {
      setErr(e.message || 'Ошибка')
    }
  }

  const keys = [
    { label: 'C', onClick: clearAll, cls: 'is-muted' },
    { label: '(', onClick: () => append('('), cls: 'is-muted' },
    { label: ')', onClick: () => append(')'), cls: 'is-muted' },
    { label: '÷', onClick: () => append('÷'), cls: 'is-op' },
    { label: '7', onClick: () => append('7') },
    { label: '8', onClick: () => append('8') },
    { label: '9', onClick: () => append('9') },
    { label: '×', onClick: () => append('×'), cls: 'is-op' },
    { label: '4', onClick: () => append('4') },
    { label: '5', onClick: () => append('5') },
    { label: '6', onClick: () => append('6') },
    { label: '−', onClick: () => append('-'), cls: 'is-op' },
    { label: '1', onClick: () => append('1') },
    { label: '2', onClick: () => append('2') },
    { label: '3', onClick: () => append('3') },
    { label: '+', onClick: () => append('+'), cls: 'is-op' },
    { label: '0', onClick: () => append('0') },
    { label: '.', onClick: () => append('.') },
    { label: '⌫', onClick: backspace, cls: 'is-muted', icon: <Delete size={15} /> },
    { label: '=', onClick: evaluate, cls: 'is-eq' },
  ]

  return (
    <div className="exam-calc card" role="dialog" aria-label="Калькулятор ЕНТ">
      <div className="exam-calc-head">
        <span className="exam-calc-title"><Calculator size={15} /> Калькулятор</span>
        <button type="button" className="exam-tool-close" onClick={onClose} aria-label="Закрыть">
          <X size={16} />
        </button>
      </div>
      <div className="exam-calc-screen">
        <div className="exam-calc-hist">{err || history || '\u00A0'}</div>
        <input
          type="text"
          className="exam-calc-input"
          value={expr}
          placeholder="0"
          onChange={(e) => { setErr(''); setExpr(e.target.value) }}
          onKeyDown={(e) => {
            if (e.key === 'Enter') { e.preventDefault(); evaluate() }
            if (e.key === 'Escape') { e.preventDefault(); onClose() }
          }}
        />
      </div>
      <div className="exam-calc-fn-row">
        <button type="button" className="exam-calc-fn" onClick={() => applyUnary('sqrt')}>√x</button>
        <button type="button" className="exam-calc-fn" onClick={() => applyUnary('sq')}>x²</button>
        <button type="button" className="exam-calc-fn" onClick={() => applyUnary('pct')}>%</button>
      </div>
      <div className="exam-calc-grid">
        {keys.map((k) => (
          <button
            key={k.label}
            type="button"
            className={`exam-calc-key ${k.cls || ''}`}
            onClick={k.onClick}
          >
            {k.icon || k.label}
          </button>
        ))}
      </div>
    </div>
  )
}

export function ExamReferenceSheet({ open, onClose }) {
  const [tab, setTab] = useState('math')

  if (!open) return null

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal exam-ref" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Справочные таблицы">
        <div className="exam-ref-head">
          <div className="exam-ref-title"><BookOpen size={18} /> Справочные материалы ЕНТ</div>
          <button type="button" className="exam-tool-close" onClick={onClose} aria-label="Закрыть">
            <X size={18} />
          </button>
        </div>

        <div className="exam-ref-tabs">
          {[
            { id: 'math', label: 'Математика' },
            { id: 'physics', label: 'Физика' },
            { id: 'chemistry', label: 'Химия' },
          ].map((t) => (
            <button
              key={t.id}
              type="button"
              className={`exam-ref-tab ${tab === t.id ? 'is-active' : ''}`}
              onClick={() => setTab(t.id)}
            >
              {t.label}
            </button>
          ))}
        </div>

        <div className="exam-ref-body">
          {tab === 'math' && (
            <div className="exam-ref-sections">
              <div className="exam-ref-box">
                <h4>Формулы сокращённого умножения и степени</h4>
                <ul>
                  <li>(a ± b)² = a² ± 2ab + b²</li>
                  <li>a² − b² = (a − b)(a + b)</li>
                  <li>a³ ± b³ = (a ± b)(a² ∓ ab + b²)</li>
                  <li>logₐ(bc) = logₐ b + logₐ c;  logₐ(bᵏ) = k · logₐ b</li>
                </ul>
              </div>
              <div className="exam-ref-box">
                <h4>Прогрессии</h4>
                <ul>
                  <li>Арифметическая: aₙ = a₁ + (n−1)d;  Sₙ = (a₁ + aₙ)·n / 2</li>
                  <li>Геометрическая: bₙ = b₁·qⁿ⁻¹;  Sₙ = b₁(qⁿ − 1)/(q − 1)</li>
                  <li>Бесконечно убывающая (|q| &lt; 1): S = b₁ / (1 − q)</li>
                </ul>
              </div>
              <div className="exam-ref-box">
                <h4>Тригонометрия (0° – 90°)</h4>
                <table className="exam-ref-table">
                  <thead>
                    <tr><th>α</th><th>0°</th><th>30°</th><th>45°</th><th>60°</th><th>90°</th></tr>
                  </thead>
                  <tbody>
                    <tr><td>sin α</td><td>0</td><td>1/2</td><td>√2/2</td><td>√3/2</td><td>1</td></tr>
                    <tr><td>cos α</td><td>1</td><td>√3/2</td><td>√2/2</td><td>1/2</td><td>0</td></tr>
                    <tr><td>tg α</td><td>0</td><td>√3/3</td><td>1</td><td>√3</td><td>—</td></tr>
                  </tbody>
                </table>
                <p className="exam-ref-note">sin²α + cos²α = 1 · sin(2α) = 2sin α cos α · cos(2α) = cos²α − sin²α</p>
              </div>
            </div>
          )}

          {tab === 'physics' && (
            <div className="exam-ref-sections">
              <div className="exam-ref-box">
                <h4>Фундаментальные константы</h4>
                <table className="exam-ref-table">
                  <tbody>
                    <tr><td>Ускорение своб. падения</td><td><strong>g = 9.8 м/с² (≈ 10)</strong></td></tr>
                    <tr><td>Скорость света в вакууме</td><td><strong>c = 3 · 10⁸ м/с</strong></td></tr>
                    <tr><td>Гравитационная постоянная</td><td><strong>G = 6.67 · 10⁻¹¹ Н·м²/кг²</strong></td></tr>
                    <tr><td>Постоянная Кулона</td><td><strong>k = 9 · 10⁹ Н·м²/Кл²</strong></td></tr>
                    <tr><td>Элементарный заряд</td><td><strong>e = 1.6 · 10⁻¹⁹ Кл</strong></td></tr>
                    <tr><td>Постоянная Планка</td><td><strong>h = 6.63 · 10⁻³⁴ Дж·с</strong></td></tr>
                    <tr><td>Число Авогадро</td><td><strong>Nₐ = 6.02 · 10²³ моль⁻¹</strong></td></tr>
                    <tr><td>Универсальная газовая</td><td><strong>R = 8.31 Дж/(моль·К)</strong></td></tr>
                  </tbody>
                </table>
              </div>
              <div className="exam-ref-box">
                <h4>Ключевые законы</h4>
                <ul>
                  <li>Механика: s = v₀t + at²/2 · F = ma · Eₖ = mv²/2 · p = mv</li>
                  <li>МКТ: pV = νRT · p = (1/3)nm₀v² · Q = cmΔT</li>
                  <li>Электричество: I = U/R · P = UI · F = k|q₁q₂|/r²</li>
                  <li>Оптика и квант: 1/F = 1/d + 1/f · E = hν = hc/λ</li>
                </ul>
              </div>
            </div>
          )}

          {tab === 'chemistry' && (
            <div className="exam-ref-sections">
              <div className="exam-ref-box">
                <h4>Ряд активности металлов</h4>
                <p className="exam-ref-mono">
                  Li &gt; K &gt; Ba &gt; Ca &gt; Na &gt; Mg &gt; Al &gt; Mn &gt; Zn &gt; Cr &gt; Fe &gt; Ni &gt; Sn &gt; Pb &gt; <strong>(H₂)</strong> &gt; Cu &gt; Hg &gt; Ag &gt; Pt &gt; Au
                </p>
              </div>
              <div className="exam-ref-box">
                <h4>Расчётные формулы</h4>
                <ul>
                  <li>n = m / M = V / Vₘ = N / Nₐ (Vₘ = 22.4 л/моль при н.у.)</li>
                  <li>ω = m(в-ва) / m(р-ра) · 100% · Cₘ = n / V(р-ра)</li>
                  <li>pV = nRT (R = 8.314 Дж/(моль·К), T = t°C + 273)</li>
                </ul>
              </div>
              <div className="exam-ref-box">
                <h4>Растворимость и индикаторы</h4>
                <ul>
                  <li>Все нитраты (NO₃⁻), соли Na⁺, K⁺, NH₄⁺ — <strong>растворимы (Р)</strong></li>
                  <li>Осадки: AgCl↓ (бел.), BaSO₄↓ (бел.), CaCO₃↓, Cu(OH)₂↓ (голуб.), Fe(OH)₃↓ (бур.)</li>
                  <li>Индикаторы (кисл. / нейтр. / щел.): лакмус (красн./фиол./син.), фенолфталеин (бесцв./бесцв./малин.)</li>
                </ul>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
