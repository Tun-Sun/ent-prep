"""Генерация официального PDF-протокола результата теста (ReportLab)."""
from __future__ import annotations

import re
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
from reportlab.platypus import (
    HRFlowable,
    Image,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from dashboard.reports import GRAY, LIGHT, NAVY, GOLD, RULE, _register_fonts

from .result_analytics import (
    _fmt_num,
    build_session_analytics,
    resolve_effective_sections,
)
from .serializers import _build_review_items


def _format_duration(seconds: int | None) -> str:
    if seconds is None:
        return '—'
    s = max(0, int(seconds))
    h = s // 3600
    m = (s % 3600) // 60
    rem = s % 60
    if h > 0:
        return f'{h} ч {m} мин'
    if m > 0:
        return f'{m} мин {rem} с'
    return f'{rem} с'


def _safe(text, max_len: int | None = None) -> str:
    """Нормализует текст и экранирует XML-спецсимволы для ReportLab Paragraph."""
    cleaned = re.sub(r'[\x00-\x08\x0b-\x1f\x7f]', ' ', str(text or ''))
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()
    if max_len and len(cleaned) > max_len:
        cleaned = f'{cleaned[:max_len - 1].rstrip()}…'
    return escape(cleaned)


def build_session_pdf(session) -> bytes:
    """Собирает корпоративный PDF-протокол по тестовой сессии INTELLECT."""
    _register_fonts()
    buf = BytesIO()

    analytics = build_session_analytics(session)
    exam_kind = analytics.get('exam_kind', 'standard')
    scaled = analytics.get('scaled_score')
    comp = analytics.get('comparison') or {}
    cohort = analytics.get('cohort')
    sections = resolve_effective_sections(session)
    items = _build_review_items(session)

    ts = session.completed_at or session.started_at or timezone.now()
    local_ts = timezone.localtime(ts)
    year = local_ts.year
    date_str = local_ts.strftime('%d.%m.%Y %H:%M')

    student = session.student
    student_display = student.full_name or student.username
    groups = ', '.join(student.student_groups.values_list('name', flat=True))
    subject_name = (
        session.subject.name
        if session.subject_id
        else ('Симуляция ЕНТ (5 блоков)' if session.is_ent else 'Тест')
    )

    title_map = {
        'ent_sim': 'Результаты ЕНТ',
        'ent_trial': 'Результаты ЕНТ',
        'nuet_trial': 'Результаты NUET',
        'rush': 'Результаты Question Rush',
        'duel': 'Результаты дуэли',
        'mistakes': 'Работа над ошибками',
        'standard': 'Результаты теста',
    }
    doc_type_map = {
        'ent_sim': 'Симуляция ЕНТ · Официальный протокол',
        'ent_trial': 'Пробный ЕНТ · Протокол результата',
        'nuet_trial': 'NUET Mock Exam · Протокол результата',
        'mistakes': 'Работа над ошибками · Протокол',
        'rush': 'Question Rush · Протокол результата',
        'duel': 'Дуэль · Протокол результата',
        'standard': 'Тестирование · Протокол результата',
    }
    page_title = title_map.get(exam_kind, 'Результаты теста')
    doc_hdr_title = doc_type_map.get(exam_kind, 'Протокол результата')

    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title=f'{page_title} — {student_display} (№{session.id})',
    )

    # Стили параграфов
    st_hdr_doc = ParagraphStyle('s_hdr_doc', fontName='DejaVu-Bold', fontSize=9.5, leading=12, textColor=NAVY, alignment=TA_RIGHT)
    st_hdr_sub = ParagraphStyle('s_hdr_sub', fontName='DejaVu', fontSize=8, leading=10, textColor=GRAY, alignment=TA_RIGHT)
    st_title = ParagraphStyle('s_title', fontName='DejaVu-Bold', fontSize=16, leading=20, textColor=NAVY, alignment=TA_CENTER)
    st_subtitle = ParagraphStyle('s_sub', fontName='DejaVu', fontSize=9.5, leading=13, textColor=GRAY, alignment=TA_CENTER)
    st_h2 = ParagraphStyle('s_h2', fontName='DejaVu-Bold', fontSize=12, leading=15, textColor=NAVY, spaceBefore=12, spaceAfter=5)
    st_meta_lbl = ParagraphStyle('s_mlbl', fontName='DejaVu', fontSize=9, leading=12, textColor=GRAY)
    st_meta_val = ParagraphStyle('s_mval', fontName='DejaVu-Bold', fontSize=9.5, leading=12, textColor=colors.HexColor('#0F172A'))
    st_cell = ParagraphStyle('s_cell', fontName='DejaVu', fontSize=8.5, leading=11.5, textColor=colors.HexColor('#0F172A'))
    st_cell_b = ParagraphStyle('s_cell_b', fontName='DejaVu-Bold', fontSize=8.5, leading=11.5, textColor=NAVY)
    st_cell_ok = ParagraphStyle('s_ok', fontName='DejaVu-Bold', fontSize=8.5, leading=11.5, textColor=colors.HexColor('#059669'))
    st_cell_warn = ParagraphStyle('s_warn', fontName='DejaVu-Bold', fontSize=8.5, leading=11.5, textColor=colors.HexColor('#DC2626'))
    st_insight = ParagraphStyle('s_ins', fontName='DejaVu', fontSize=9, leading=12.5, textColor=colors.HexColor('#78350F'))
    st_small = ParagraphStyle('s_sm', fontName='DejaVu', fontSize=8, leading=11, textColor=GRAY)
    st_small_r = ParagraphStyle('s_sm_r', fontName='DejaVu', fontSize=8, leading=11, textColor=GRAY, alignment=TA_RIGHT)

    story = []

    # 1. Фирменная шапка INTELLECT
    logo_path = Path(settings.BASE_DIR) / 'assets' / 'logo.png'
    if logo_path.exists():
        left_cell = Image(str(logo_path), width=48 * mm, height=9.84 * mm, mask='auto')
    else:
        left_cell = Paragraph(
            '<b>INTELLECT</b>',
            ParagraphStyle('s_logo_fb', fontName='DejaVu-Bold', fontSize=14, leading=16, textColor=NAVY),
        )
    right_cell = [
        Paragraph(_safe(doc_hdr_title), st_hdr_doc),
        Paragraph(_safe(f'{subject_name} · {year}'), st_hdr_sub),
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

    # 2. Заголовок и паспорт ученика
    story.append(Paragraph(_safe(page_title), st_title))
    story.append(Paragraph(_safe(subject_name), st_subtitle))
    story.append(Spacer(1, 8))

    duration_str = _format_duration(analytics.get('duration_seconds'))
    meta_rows = [
        [Paragraph('Ученик', st_meta_lbl), Paragraph(_safe(student_display), st_meta_val)],
    ]
    if groups:
        meta_rows.append([Paragraph('Группа', st_meta_lbl), Paragraph(_safe(groups), st_meta_val)])
    meta_rows.append([
        Paragraph('Дата и время', st_meta_lbl),
        Paragraph(_safe(f'{date_str} · Протокол №{session.id} · Время: {duration_str}'), st_meta_val),
    ])
    meta_table = Table(meta_rows, colWidths=[38 * mm, 140 * mm])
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

    # 3. KPI-сводка (4 колонки)
    if session.total_points > 0 and abs(session.total_points - session.total_questions) > 0.01:
        score_pct = round((session.earned_points / session.total_points) * 100)
    elif session.total_questions > 0:
        score_pct = round((session.correct_answers / session.total_questions) * 100)
    else:
        score_pct = round(session.score_percent or 0)

    if scaled:
        if scaled['kind'] == 'nuet':
            main_val = f"{_fmt_num(scaled['score'])} / {int(round(scaled['max']))} б."
        elif scaled['kind'] == 'ent':
            main_val = f"{_fmt_num(scaled['score'])} / 140 б."
        else:
            main_val = f"{_fmt_num(scaled['score'])} / {_fmt_num(scaled['max'])} б."
        thresh_val = 'Пройдены' if scaled.get('thresholds_passed') else 'Ниже порога'
    else:
        main_val = f'{score_pct}%'
        thresh_val = 'Завершён' if session.is_completed else 'В процессе'

    delta = comp.get('delta_percent')
    if delta is not None:
        fourth_lbl = 'Динамика'
        fourth_val = f'{"+" if delta > 0 else ""}{delta}%'
    elif cohort:
        fourth_lbl = 'В потоке'
        fourth_val = f"Топ {max(1, 100 - cohort['percentile'])}%" if cohort['percentile'] >= 50 else f"Средн. {cohort['avg_percent']}%"
    else:
        fourth_lbl = 'Темп'
        avg_sec = analytics.get('avg_seconds_per_question')
        fourth_val = f'~{avg_sec} с/вопр.' if avg_sec is not None else duration_str

    kpi_rows = [
        ['Итоговый результат', 'Верные ответы', 'Пороги блоков', fourth_lbl],
        [
            main_val,
            f'{session.correct_answers} / {session.total_questions} ({score_pct}%)',
            thresh_val,
            fourth_val,
        ],
    ]
    kpi_table = Table(kpi_rows, colWidths=[44.5 * mm] * 4)
    kpi_table.setStyle(TableStyle([
        ('FONT', (0, 0), (-1, 0), 'DejaVu-Bold', 8),
        ('FONT', (0, 1), (-1, 1), 'DejaVu-Bold', 10.5),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('TEXTCOLOR', (0, 1), (-1, 1), NAVY),
        ('BACKGROUND', (0, 0), (-1, 0), NAVY),
        ('BACKGROUND', (0, 1), (-1, 1), LIGHT),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('BOX', (0, 0), (-1, -1), 0.5, RULE),
        ('INNERGRID', (0, 0), (-1, -1), 0.4, RULE),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
    ]))
    story.append(kpi_table)

    # Информация по вузам, если это полная симуляция ЕНТ
    if scaled and scaled.get('kind') == 'ent' and scaled.get('grant_preview'):
        gp = scaled['grant_preview']
        story.append(Spacer(1, 6))
        story.append(Paragraph(
            _safe(f"Ориентир по вузам: проходной в {gp['eligible_count']} из {gp['total_universities']} вузов."),
            st_small,
        ))

    # 4. Разбивка по секциям (без дублирования 23/30)
    if sections:
        story.append(Paragraph('Результаты по секциям', st_h2))
        scaled_map = {s['section']: s for s in (scaled.get('sections') or [])} if scaled else {}
        scaled_kind = scaled.get('kind') if scaled else None
        is_nuet = scaled_kind == 'nuet'

        sec_meta = []
        show_scale_col = False
        for sr in sections:
            pts_earned = float(sr.points_earned or 0)
            pts_max = float(sr.points_max or 0)
            total_q = int(sr.total_questions or 0)
            correct_q = int(sr.correct_answers or 0)
            s_info = scaled_map.get(sr.section)
            has_weighted = (
                not is_nuet
                and pts_max > 0
                and (abs(pts_max - total_q) > 0.01 or abs(pts_earned - correct_q) > 0.01)
            )
            ent_scaled_differs = (
                scaled_kind == 'ent'
                and s_info is not None
                and (abs(float(s_info['max']) - pts_max) > 0.01 or abs(float(s_info['score']) - pts_earned) > 0.01)
            )
            if is_nuet or has_weighted or ent_scaled_differs:
                show_scale_col = True
            sec_meta.append((sr, s_info, has_weighted, ent_scaled_differs))

        if show_scale_col:
            sec_rows = [['Секция', 'Верно', 'Баллы / Шкала', 'Точность', 'Статус']]
            col_widths = [74 * mm, 24 * mm, 32 * mm, 22 * mm, 26 * mm]
        else:
            sec_rows = [['Секция', 'Верно', 'Точность', 'Статус']]
            col_widths = [96 * mm, 28 * mm, 26 * mm, 28 * mm]

        for sr, s_info, has_weighted, ent_scaled_differs in sec_meta:
            label = sr.label or sr.get_section_display() or (sr.subject.name if sr.subject_id else 'Секция')
            sec_pct = round((sr.points_earned / sr.points_max) * 100) if sr.points_max > 0 else 0
            correct_txt = f'{sr.correct_answers}/{sr.total_questions}'
            if s_info:
                status_p = Paragraph(
                    '✓ порог' if s_info.get('passes') else _safe(f"< {round(s_info['threshold'])}"),
                    st_cell_ok if s_info.get('passes') else st_cell_warn,
                )
            else:
                status_p = Paragraph('—', st_cell)

            if show_scale_col:
                if (is_nuet or ent_scaled_differs) and s_info:
                    scale_cell = f"{round(s_info['score'])}/{round(s_info['max'])} б."
                elif has_weighted:
                    scale_cell = f"{_fmt_num(sr.points_earned)}/{_fmt_num(sr.points_max)} б."
                else:
                    scale_cell = '—'
                sec_rows.append([
                    Paragraph(_safe(label), st_cell_b),
                    Paragraph(correct_txt, st_cell),
                    Paragraph(_safe(scale_cell), st_cell_b if scale_cell != '—' else st_cell),
                    Paragraph(f'{sec_pct}%', st_cell_b),
                    status_p,
                ])
            else:
                sec_rows.append([
                    Paragraph(_safe(label), st_cell_b),
                    Paragraph(correct_txt, st_cell),
                    Paragraph(f'{sec_pct}%', st_cell_b),
                    status_p,
                ])

        sec_table = Table(sec_rows, colWidths=col_widths, repeatRows=1)
        sec_table.setStyle(TableStyle([
            ('FONT', (0, 0), (-1, 0), 'DejaVu-Bold', 8.5),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('BACKGROUND', (0, 0), (-1, 0), NAVY),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, LIGHT]),
            ('BOX', (0, 0), (-1, -1), 0.5, RULE),
            ('INNERGRID', (0, 0), (-1, -1), 0.3, RULE),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 5),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ]))
        story.append(sec_table)

    # 5. Точка роста
    insight = analytics.get('insight')
    if insight:
        story.append(Spacer(1, 8))
        ins_box = Table(
            [[Paragraph(f'<b>Точка роста:</b> {_safe(insight)}', st_insight)]],
            colWidths=[178 * mm],
        )
        ins_box.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#FFFBEB')),
            ('BOX', (0, 0), (-1, -1), 0.6, colors.HexColor('#FDE68A')),
            ('LINEBEFORE', (0, 0), (0, -1), 2.5, GOLD),
            ('LEFTPADDING', (0, 0), (-1, -1), 8),
            ('RIGHTPADDING', (0, 0), (-1, -1), 8),
            ('TOPPADDING', (0, 0), (-1, -1), 6),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ]))
        story.append(ins_box)

    # 6. Ошибки и пропуски (до 30)
    problem_items = [it for it in items if not it.get('is_correct')]
    if problem_items:
        shown = problem_items[:30]
        extra_note = (
            f' (показаны первые {len(shown)} из {len(problem_items)})'
            if len(problem_items) > len(shown) else ''
        )
        story.append(Paragraph(f'Ошибки и пропуски: {len(problem_items)}{extra_note}', st_h2))
        err_rows = [['№', 'Вопрос / Тема', 'Ответ ученика', 'Верный ответ']]
        for it in shown:
            num = str(it.get('position') or '—')
            topic_prefix = f"[{it['topic_name']}] " if it.get('topic_name') else ''
            q_preview = _safe(f"{topic_prefix}{it.get('question_text') or ''}", max_len=140)
            sel = 'Пропущен' if it.get('is_skipped') else _safe(it.get('selected_answer_text') or '—', max_len=80)
            corr = _safe(it.get('correct_answer_text') or '—', max_len=80)
            err_rows.append([
                Paragraph(num, st_cell_b),
                Paragraph(q_preview, st_cell),
                Paragraph(sel, st_cell_warn if not it.get('is_skipped') else st_small),
                Paragraph(corr, st_cell_ok),
            ])
        err_table = Table(
            err_rows,
            colWidths=[12 * mm, 74 * mm, 46 * mm, 46 * mm],
            repeatRows=1,
        )
        err_table.setStyle(TableStyle([
            ('FONT', (0, 0), (-1, 0), 'DejaVu-Bold', 8),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('BACKGROUND', (0, 0), (-1, 0), NAVY),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, LIGHT]),
            ('BOX', (0, 0), (-1, -1), 0.5, RULE),
            ('INNERGRID', (0, 0), (-1, -1), 0.3, RULE),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ]))
        story.append(err_table)
    else:
        story.append(Spacer(1, 8))
        story.append(Paragraph('Все задания решены без ошибок — отличный результат!', st_cell_ok))

    # 7. Корпоративный колонтитул
    story.append(Spacer(1, 12))
    story.append(HRFlowable(width='100%', thickness=0.6, color=RULE, spaceBefore=0, spaceAfter=6))
    ftr_table = Table([[
        Paragraph(f'© {year} INTELLECT · Физико-математический центр · Для учеников центра', st_small),
        Paragraph(f'ent.pmci.kz · Протокол №{session.id}', st_small_r),
    ]], colWidths=[124 * mm, 54 * mm])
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
