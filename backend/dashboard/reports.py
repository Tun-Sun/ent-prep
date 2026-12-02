"""Генерация PDF-отчёта по прогрессу ученика (reportlab)."""

from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from django.conf import settings
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    HRFlowable, Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
)

# ── Шрифты с кириллицей ─────────────────────────────────────────────────────
# Основной вариант — DejaVu, положен в репозиторий (backend/assets/fonts).
# Fallback — системные шрифты (Windows: Arial, тоже с кириллицей).
_FONT_CANDIDATES = {
    'DejaVu': ['DejaVuSans.ttf', 'arial.ttf', 'LiberationSans-Regular.ttf'],
    'DejaVu-Bold': ['DejaVuSans-Bold.ttf', 'arialbd.ttf', 'LiberationSans-Bold.ttf'],
}
_FONT_DIRS = [
    Path(settings.BASE_DIR) / 'assets' / 'fonts',
    Path('/usr/share/fonts/truetype/dejavu'),
    Path('C:/Windows/Fonts'),
    Path('/usr/share/fonts/truetype/liberation'),
]

_fonts_registered = False


def _register_fonts():
    global _fonts_registered
    if _fonts_registered:
        return
    missing = []
    for name, candidates in _FONT_CANDIDATES.items():
        for d in _FONT_DIRS:
            found = next((d / c for c in candidates if (d / c).exists()), None)
            if found:
                pdfmetrics.registerFont(TTFont(name, str(found)))
                break
        else:
            missing.append(name)
    if missing:
        raise RuntimeError(f'Не найден шрифт для PDF-отчёта: {", ".join(missing)}')
    _fonts_registered = True


NAVY = colors.HexColor('#1B2A4A')
PRIMARY = NAVY
GOLD = colors.HexColor('#D4A437')
LIGHT = colors.HexColor('#F4F6FA')
GRAY = colors.HexColor('#64748B')
RULE = colors.HexColor('#CBD5E1')

_h1 = ParagraphStyle(
    'h1', fontName='DejaVu-Bold', fontSize=16, leading=20, textColor=NAVY, alignment=TA_CENTER,
)
_h2 = ParagraphStyle('h2', fontName='DejaVu-Bold', fontSize=12.5, leading=16, textColor=NAVY, spaceBefore=13, spaceAfter=4)
_normal = ParagraphStyle('normal', fontName='DejaVu', fontSize=9.5, leading=13, textColor=colors.HexColor('#0F172A'))
_small = ParagraphStyle('small', fontName='DejaVu', fontSize=8, leading=11, textColor=GRAY)
_small_right = ParagraphStyle('small_right', fontName='DejaVu', fontSize=8, leading=11, textColor=GRAY, alignment=TA_RIGHT)
_hdr_doc = ParagraphStyle('hdr_doc', fontName='DejaVu-Bold', fontSize=9.5, leading=12, textColor=NAVY, alignment=TA_RIGHT)
_hdr_sub = ParagraphStyle('hdr_sub', fontName='DejaVu', fontSize=8, leading=10, textColor=GRAY, alignment=TA_RIGHT)
_meta_lbl = ParagraphStyle('meta_lbl', fontName='DejaVu', fontSize=9, leading=12, textColor=GRAY)
_meta_val = ParagraphStyle('meta_val', fontName='DejaVu-Bold', fontSize=9.5, leading=12, textColor=colors.HexColor('#0F172A'))


def build_student_report(student, stats, subjects, weak_topics, forecast, recent):
    """Собирает PDF-отчёт. Возвращает bytes.

    stats: {total_tests, avg_score, best_score, streak}
    subjects: [{name, tests, avg, best}]
    weak_topics: [{topic, subject, accuracy}]
    forecast: {score, trend, max_score} | None
    recent: [{date, label, score}]
    """
    _register_fonts()
    buf = BytesIO()
    student_display = student.full_name or student.username
    today = timezone.localdate()
    year = today.year

    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        leftMargin=16 * mm, rightMargin=16 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
        title=f'Отчёт по прогрессу — {student_display}',
    )

    story = []

    # Корпоративный бланк INTELLECT (логотип слева, мета документа справа, золотая линия)
    logo_path = Path(settings.BASE_DIR) / 'assets' / 'logo.png'
    if logo_path.exists():
        left_cell = Image(str(logo_path), width=48 * mm, height=9.84 * mm, mask='auto')
    else:
        left_cell = Paragraph('<b>INTELLECT</b>', ParagraphStyle(
            'logo_fb', fontName='DejaVu-Bold', fontSize=14, leading=16, textColor=NAVY,
        ))
    right_cell = [
        Paragraph('Отчёт по прогрессу ученика', _hdr_doc),
        Paragraph(f'INTELLECT · {year}', _hdr_sub),
    ]
    hdr_table = Table([[left_cell, right_cell]], colWidths=[90 * mm, 88 * mm])
    hdr_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
    ]))
    story.append(hdr_table)
    story.append(HRFlowable(width='100%', thickness=1.5, color=GOLD, spaceBefore=4, spaceAfter=10))

    story.append(Paragraph('Отчёт по прогрессу ученика', _h1))
    story.append(Paragraph(
        'Физико-математический центр INTELLECT · Подготовка к ЕНТ и NUET',
        ParagraphStyle('sub_c', parent=_small, alignment=TA_CENTER),
    ))
    story.append(Spacer(1, 8))

    groups = ', '.join(student.student_groups.values_list('name', flat=True))
    school = getattr(student, 'school', '') or ''
    group_or_school = ' · '.join(filter(None, [groups, school]))

    meta_rows = [
        [Paragraph('Ученик', _meta_lbl),
         Paragraph(f'{escape(student_display)} <font color="#64748B">(@{escape(student.username)})</font>', _meta_val)],
    ]
    if group_or_school:
        meta_rows.append([
            Paragraph('Группа / Школа', _meta_lbl),
            Paragraph(escape(group_or_school), _meta_val),
        ])
    meta_rows.append([
        Paragraph('Дата формирования', _meta_lbl),
        Paragraph(today.strftime('%d.%m.%Y'), _meta_val),
    ])
    meta_table = Table(meta_rows, colWidths=[44 * mm, 134 * mm])
    meta_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'BOTTOM'),
        ('LEFTPADDING', (0, 0), (-1, -1), 2),
        ('RIGHTPADDING', (0, 0), (-1, -1), 2),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('LINEBELOW', (0, 0), (-1, -1), 0.6, RULE),
    ]))
    story.append(meta_table)
    story.append(Spacer(1, 10))

    # Общая статистика
    story.append(Paragraph('Общая статистика', _h2))
    gen_stats = [
        ['Тестов пройдено', 'Средний балл', 'Лучший балл', 'Серия дней'],
        [str(stats.get('total_tests', 0)), f"{stats.get('avg_score', 0)}%",
         f"{stats.get('best_score', 0)}%", f"{stats.get('streak', 0)}"],
    ]
    t = Table(gen_stats, colWidths=[44.5 * mm] * 4)
    t.setStyle(TableStyle([
        ('FONT', (0, 0), (-1, 0), 'DejaVu-Bold', 8.5),
        ('FONT', (0, 1), (-1, 1), 'DejaVu-Bold', 11),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('TEXTCOLOR', (0, 1), (-1, 1), NAVY),
        ('BACKGROUND', (0, 0), (-1, 0), NAVY),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [LIGHT]),
        ('BOX', (0, 0), (-1, -1), 0.5, RULE),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
    ]))
    story.append(t)

    # Прогноз ЕНТ
    if forecast:
        story.append(Paragraph('Прогноз балла ЕНТ', _h2))
        trend_labels = {'rising': 'растёт ↗', 'falling': 'падает ↘', 'stable': 'стабильно →'}
        trend = trend_labels.get(forecast.get('trend'), '—')
        story.append(Paragraph(
            f'Прогнозируемый балл: <b>{forecast["score"]}</b> из {forecast.get("max_score", 140)} '
            f'· динамика: <b>{trend}</b>', _normal))
        if forecast.get('sections'):
            rows = [['Предмет', 'Прогноз', 'Порог ЕНТ', 'Статус']]
            for s in forecast['sections']:
                rows.append([
                    s['name'], str(s['score']), str(s['threshold']),
                    '✓ проходит' if s['passes'] else '✗ не проходит',
                ])
            t = Table(rows, colWidths=[66 * mm, 26 * mm, 28 * mm, 58 * mm])
            t.setStyle(TableStyle([
                ('FONT', (0, 0), (-1, 0), 'DejaVu-Bold', 8.5),
                ('FONT', (0, 1), (-1, -1), 'DejaVu', 9),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                ('BACKGROUND', (0, 0), (-1, 0), NAVY),
                ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, LIGHT]),
                ('BOX', (0, 0), (-1, -1), 0.5, RULE),
                ('TOPPADDING', (0, 0), (-1, -1), 4),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ]))
            story.append(t)

    # Результаты по предметам
    if subjects:
        story.append(Paragraph('Результаты по предметам', _h2))
        rows = [['Предмет', 'Тестов', 'Средний', 'Лучший']]
        for s in subjects:
            rows.append([s['name'], str(s['tests']), f"{s['avg']}%", f"{s['best']}%"])
        t = Table(rows, colWidths=[82 * mm, 28 * mm, 34 * mm, 34 * mm])
        t.setStyle(TableStyle([
            ('FONT', (0, 0), (-1, 0), 'DejaVu-Bold', 8.5),
            ('FONT', (0, 1), (-1, -1), 'DejaVu', 9),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('BACKGROUND', (0, 0), (-1, 0), NAVY),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, LIGHT]),
            ('BOX', (0, 0), (-1, -1), 0.5, RULE),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ]))
        story.append(t)

    # Слабые темы
    if weak_topics:
        story.append(Paragraph('Слабые темы (точность ниже 50%)', _h2))
        for wt in weak_topics:
            story.append(Paragraph(
                f"• {escape(wt['topic'])} <font color='#64748B'>({escape(wt['subject'])})</font> — "
                f"<b>{wt['accuracy']}%</b>", _normal))
    else:
        story.append(Paragraph('Слабые темы: не выявлены — отличная работа!', _normal))

    # Последние тесты
    if recent:
        story.append(Paragraph('Последние тесты', _h2))
        rows = [['Дата', 'Тип', 'Результат']]
        for r in recent:
            rows.append([r['date'], r['label'], r['score']])
        t = Table(rows, colWidths=[32 * mm, 102 * mm, 44 * mm])
        t.setStyle(TableStyle([
            ('FONT', (0, 0), (-1, 0), 'DejaVu-Bold', 8.5),
            ('FONT', (0, 1), (-1, -1), 'DejaVu', 9),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('BACKGROUND', (0, 0), (-1, 0), NAVY),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, LIGHT]),
            ('BOX', (0, 0), (-1, -1), 0.5, RULE),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ]))
        story.append(t)

    # Рекомендации
    story.append(Paragraph('Рекомендации', _h2))
    recs = []
    if weak_topics:
        worst = weak_topics[0]
        recs.append(
            f"Приоритет — тема «{worst['topic']}» ({worst['subject']}): "
            f"точность {worst['accuracy']}%. Рекомендуем 2-3 тренировки в неделю."
        )
    if subjects:
        low = min(subjects, key=lambda s: s['avg'])
        if low['avg'] < 60:
            recs.append(
                f"Предмет «{low['name']}» требует внимания (средний {low['avg']}%). "
                f"Разберите ошибки с преподавателем."
            )
    if forecast and forecast.get('trend') == 'falling':
        recs.append('Динамика результатов снижается — стоит пересмотреть план подготовки.')
    if stats.get('total_tests', 0) < 5:
        recs.append('Пройдено мало тестов — для точного прогноза нужно минимум 5-10 тестов.')
    if not recs:
        recs.append('Продолжайте в том же темпе — результаты стабильны и выше среднего.')
    for i, r in enumerate(recs, 1):
        story.append(Paragraph(f'{i}. {escape(r)}', _normal))

    story.append(Spacer(1, 14))
    story.append(HRFlowable(width='100%', thickness=0.6, color=RULE, spaceBefore=0, spaceAfter=6))
    ftr_table = Table([[
        Paragraph(f'© {year} INTELLECT · Физико-математический центр · Для учеников центра', _small),
        Paragraph('ent.pmci.kz', _small_right),
    ]], colWidths=[132 * mm, 46 * mm])
    ftr_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
    ]))
    story.append(ftr_table)

    doc.build(story)
    return buf.getvalue()
