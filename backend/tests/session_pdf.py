"""Генерация официального корпоративного PDF-протокола результата теста (ReportLab)."""
from __future__ import annotations

import re
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from django.conf import settings
from django.utils import timezone
from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    HRFlowable,
    Image,
    KeepTogether,
    NextPageTemplate,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

from dashboard.reports import GOLD, GRAY, LIGHT, NAVY, RULE, _register_fonts
from subjects.models import Question

from .result_analytics import (
    _fmt_num,
    build_session_analytics,
    clean_explanation,
    resolve_effective_sections,
)
from .serializers import _build_review_items


def _safe(text, max_len: int | None = None) -> str:
    """Нормализует текст и экранирует XML-спецсимволы для ReportLab Paragraph."""
    cleaned = re.sub(r'[\x00-\x08\x0b-\x1f\x7f]', ' ', str(text or ''))
    cleaned = re.sub(r'[ \t\r\n]+', ' ', cleaned).strip()
    if max_len and len(cleaned) > max_len:
        cleaned = f'{cleaned[:max_len - 1].rstrip()}…'
    return escape(cleaned)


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


def _resolve_question_images(items: list[dict]) -> dict[int, Path]:
    """Одним запросом собирает локальные пути к изображениям вопросов из MEDIA_ROOT."""
    qids = [it['question_id'] for it in items if it.get('question_id')]
    if not qids:
        return {}

    media_root = Path(settings.MEDIA_ROOT).resolve()
    media_prefix = (getattr(settings, 'MEDIA_URL', '/media/') or '/media/').strip('/') + '/'
    out: dict[int, Path] = {}

    for q in Question.objects.filter(id__in=qids).only('id', 'image', 'image_ref'):
        resolved: Path | None = None
        if q.image:
            try:
                cand = Path(q.image.path).resolve()
                if cand.is_file():
                    resolved = cand
            except Exception:
                resolved = None
        if resolved is None and q.image_ref and '/' in q.image_ref and not q.image_ref.startswith('http'):
            rel = q.image_ref.lstrip('/')
            if rel.startswith(media_prefix):
                rel = rel[len(media_prefix):]
            try:
                cand = (media_root / rel).resolve()
                if cand.is_relative_to(media_root) and cand.is_file():
                    resolved = cand
            except Exception:
                resolved = None
        if resolved is not None:
            out[q.id] = resolved
    return out


def _build_question_image_flowable(img_path: Path, img_buffers: list[BytesIO]):
    """Готовит картинку вопроса в аккуратной рамке под ширину карточки A4."""
    try:
        with PILImage.open(img_path) as im:
            px_w, px_h = im.size
            if px_w <= 0 or px_h <= 0:
                return None

            w_pt = px_w * 72.0 / 150.0
            h_pt = px_h * 72.0 / 150.0
            max_w = 168.0 * mm
            max_h = 98.0 * mm
            scale = min(max_w / w_pt, max_h / h_pt, 1.35)
            draw_w = w_pt * scale
            draw_h = h_pt * scale

            src: str | BytesIO = str(img_path)
            if im.mode in ('RGBA', 'LA', 'P'):
                # Прозрачные PNG переносим на белый лист, чтобы не появлялся чёрный фон
                rgba = im.convert('RGBA')
                bg = PILImage.new('RGB', rgba.size, (255, 255, 255))
                bg.paste(rgba, mask=rgba.split()[3])
                out_buf = BytesIO()
                bg.save(out_buf, format='JPEG', quality=88)
                out_buf.seek(0)
                img_buffers.append(out_buf)
                src = out_buf

        img = Image(src, width=draw_w, height=draw_h)
        frame_tbl = Table([[img]], colWidths=[178 * mm])
        frame_tbl.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), colors.white),
            ('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor('#DCE3EE')),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('LEFTPADDING', (0, 0), (-1, -1), 3),
            ('RIGHTPADDING', (0, 0), (-1, -1), 3),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ]))
        return frame_tbl
    except Exception:
        return None


def _group_items_by_sections(items: list[dict], sections, default_label: str) -> list[dict]:
    """Группирует вопросы по секциям, сохраняя порядковый номер внутри каждого блока."""
    if not sections:
        return [{
            'key': 'all',
            'label': default_label,
            'items': [(it, idx + 1) for idx, it in enumerate(items)],
            'total': len(items),
            'correct': sum(1 for it in items if it.get('is_correct')),
        }]

    has_sections = any(bool(it.get('section')) for it in items)
    grouped: dict[str, list[dict]] = {}
    for it in items:
        key = it.get('section') or '__none__'
        grouped.setdefault(key, []).append(it)

    blocks = []
    cursor = 0
    used_qids = set()
    for sr in sections:
        if has_sections:
            raw_list = sorted(grouped.get(sr.section, []), key=lambda x: x.get('position') or 0)
            block_items = [(it, i + 1) for i, it in enumerate(raw_list)]
        else:
            cnt = int(sr.total_questions or 0)
            raw_list = items[cursor:cursor + cnt]
            block_items = [(it, i + 1) for i, it in enumerate(raw_list)]
            cursor += cnt

        for it, _ in block_items:
            used_qids.add(it.get('question_id'))
        label = sr.label or sr.get_section_display() or default_label
        blocks.append({
            'key': sr.section,
            'label': label,
            'items': block_items,
            'total': sr.total_questions or len(block_items),
            'correct': sr.correct_answers,
        })

    if has_sections:
        leftover = [it for it in items if it.get('question_id') not in used_qids]
        if leftover:
            blocks.append({
                'key': 'other',
                'label': 'Дополнительные вопросы',
                'items': [(it, i + 1) for i, it in enumerate(leftover)],
                'total': len(leftover),
                'correct': sum(1 for it in leftover if it.get('is_correct')),
            })
    return blocks


def build_session_pdf(session, only: str = 'all') -> bytes:
    """Собирает корпоративный PDF-протокол INTELLECT по тестовой сессии.

    1-я страница — официальная сводка и разбивка по секциям;
    со 2-й страницы — полный разбор вопросов (текст, картинка, ответ ученика и правильный ответ).
    """
    _register_fonts()
    buf = BytesIO()
    img_buffers: list[BytesIO] = []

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
    date_short = local_ts.strftime('%d.%m.%Y')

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
    logo_path = Path(settings.BASE_DIR) / 'assets' / 'logo.png'
    has_logo = logo_path.exists()

    page_w, page_h = A4

    def _draw_footer(canvas, doc_obj):
        canvas.saveState()
        canvas.setStrokeColor(RULE)
        canvas.setLineWidth(0.6)
        canvas.line(16 * mm, 13 * mm, page_w - 16 * mm, 13 * mm)
        canvas.setFont('DejaVu', 7.8)
        canvas.setFillColor(GRAY)
        canvas.drawString(
            16 * mm, 8.8 * mm,
            f'© {year} INTELLECT · Физико-математический центр · Для учеников центра',
        )
        canvas.drawRightString(
            page_w - 16 * mm, 8.8 * mm,
            f'ent.pmci.kz · Протокол №{session.id} · Стр. {canvas.getPageNumber()}',
        )
        canvas.restoreState()

    def _draw_review_page(canvas, doc_obj):
        canvas.saveState()
        if has_logo:
            try:
                canvas.drawImage(
                    str(logo_path),
                    16 * mm, page_h - 17.2 * mm,
                    width=36 * mm, height=7.38 * mm,
                    mask='auto',
                )
            except Exception:
                has_drawn = False
            else:
                has_drawn = True
        else:
            has_drawn = False
        if not has_drawn:
            canvas.setFont('DejaVu-Bold', 12)
            canvas.setFillColor(NAVY)
            canvas.drawString(16 * mm, page_h - 14.5 * mm, 'INTELLECT')

        canvas.setFont('DejaVu-Bold', 9)
        canvas.setFillColor(NAVY)
        canvas.drawRightString(page_w - 16 * mm, page_h - 12.2 * mm, f'Разбор ответов · {page_title}')
        canvas.setFont('DejaVu', 7.8)
        canvas.setFillColor(GRAY)
        sub_meta = f'{student_display} · Протокол №{session.id}'
        if len(sub_meta) > 58:
            sub_meta = f'{sub_meta[:57]}…'
        canvas.drawRightString(page_w - 16 * mm, page_h - 16.0 * mm, sub_meta)

        canvas.setStrokeColor(GOLD)
        canvas.setLineWidth(1.2)
        canvas.line(16 * mm, page_h - 19.2 * mm, page_w - 16 * mm, page_h - 19.2 * mm)
        canvas.restoreState()
        _draw_footer(canvas, doc_obj)

    doc = BaseDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=14 * mm,
        bottomMargin=16 * mm,
        title=f'{page_title} — {student_display} (№{session.id})',
    )
    summary_frame = Frame(
        16 * mm, 16 * mm, page_w - 32 * mm, page_h - 30 * mm,
        id='summary_frame', leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0,
    )
    review_frame = Frame(
        16 * mm, 16 * mm, page_w - 32 * mm, page_h - 40 * mm,
        id='review_frame', leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0,
    )
    doc.addPageTemplates([
        PageTemplate(id='summary', frames=[summary_frame], onPage=_draw_footer),
        PageTemplate(id='review', frames=[review_frame], onPage=_draw_review_page),
    ])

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

    # Стили карточек разбора вопросов
    st_blk_title = ParagraphStyle('s_btitle', fontName='DejaVu-Bold', fontSize=10.5, leading=13, textColor=NAVY)
    st_blk_meta = ParagraphStyle('s_bmeta', fontName='DejaVu-Bold', fontSize=8.5, leading=11, textColor=colors.HexColor('#059669'), alignment=TA_RIGHT)
    st_q_head = ParagraphStyle('s_qhead', fontName='DejaVu-Bold', fontSize=9.5, leading=12, textColor=NAVY)
    st_q_pts_ok = ParagraphStyle('s_qpok', fontName='DejaVu-Bold', fontSize=8.5, leading=11, textColor=colors.HexColor('#15803D'), alignment=TA_RIGHT)
    st_q_pts_bad = ParagraphStyle('s_qpbad', fontName='DejaVu-Bold', fontSize=8.5, leading=11, textColor=colors.HexColor('#B91C1C'), alignment=TA_RIGHT)
    st_q_pts_skip = ParagraphStyle('s_qpskip', fontName='DejaVu-Bold', fontSize=8.5, leading=11, textColor=colors.HexColor('#64748B'), alignment=TA_RIGHT)
    st_q_text = ParagraphStyle('s_qtext', fontName='DejaVu', fontSize=9.5, leading=13.2, textColor=colors.HexColor('#0F172A'))
    st_ans_ok = ParagraphStyle('s_aok', fontName='DejaVu-Bold', fontSize=9, leading=12.5, textColor=colors.HexColor('#15803D'))
    st_ans_bad = ParagraphStyle('s_abad', fontName='DejaVu-Bold', fontSize=9, leading=12.5, textColor=colors.HexColor('#DC2626'))
    st_ans_skip = ParagraphStyle('s_askip', fontName='DejaVu', fontSize=9, leading=12.5, textColor=colors.HexColor('#64748B'))
    st_exp = ParagraphStyle('s_exp', fontName='DejaVu', fontSize=8.5, leading=11.5, textColor=colors.HexColor('#475569'))

    story = []

    # ─── 1. Фирменная шапка INTELLECT (Страница 1) ─────────────────────────────
    if has_logo:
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

    # ─── 2. Заголовок и паспорт ученика ───────────────────────────────────────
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

    # ─── 3. KPI-сводка (4 колонки) ────────────────────────────────────────────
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

    if scaled and scaled.get('kind') == 'ent' and scaled.get('grant_preview'):
        gp = scaled['grant_preview']
        story.append(Spacer(1, 6))
        story.append(Paragraph(
            _safe(f"Ориентир по вузам: проходной в {gp['eligible_count']} из {gp['total_universities']} вузов."),
            st_small,
        ))

    # ─── 4. Разбивка по секциям (без дублирования 23/30) ──────────────────────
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

    # ─── 5. Точка роста ──────────────────────────────────────────────────────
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

    # ─── 5.1. Диагностика по темам и точечные рекомендации ──────────────────
    topic_breakdown = analytics.get('topic_breakdown') or []
    recommendations = analytics.get('recommendations') or []
    strong_topics = analytics.get('strong_topics') or []
    pdf_weak_rows = recommendations or [
        t for t in topic_breakdown if (t.get('wrong', 0) + t.get('skipped', 0)) > 0
    ]
    if pdf_weak_rows or strong_topics:
        story.append(Paragraph('Диагностика по темам и рекомендации', st_h2))
        if pdf_weak_rows:
            diag_rows = [['Предмет и тема', 'Верно', 'Точность', 'Что повторить']]
            for rec in pdf_weak_rows[:6]:
                sec_lbl = (rec.get('section_label') or '').strip()
                sub = rec.get('subtopic') or ''
                title_html = f"<b>{_safe(sub)}</b>"
                if sec_lbl and sec_lbl.casefold() != sub.casefold():
                    title_html += f"<br/><font size='7.5' color='#64748B'>{_safe(sec_lbl)}</font>"
                acc = int(rec.get('accuracy') or 0)
                acc_style = st_cell_warn if acc < 50 else st_cell
                types_list = rec.get('wrong_task_types') or []
                advice_parts = []
                if types_list:
                    advice_parts.append(f"<i>Ошибки в типах:</i> {_safe(', '.join(types_list))}")
                if rec.get('advice'):
                    advice_parts.append(_safe(rec['advice']))
                diag_rows.append([
                    Paragraph(title_html, st_cell),
                    Paragraph(f"{rec.get('correct', 0)}/{rec.get('total', 0)}", st_cell),
                    Paragraph(f'{acc}%', acc_style),
                    Paragraph('<br/>'.join(advice_parts), st_small),
                ])

            diag_tbl = Table(diag_rows, colWidths=[50 * mm, 16 * mm, 18 * mm, 94 * mm], repeatRows=1)
            diag_tbl.setStyle(TableStyle([
                ('FONT', (0, 0), (-1, 0), 'DejaVu-Bold', 8.5),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                ('BACKGROUND', (0, 0), (-1, 0), NAVY),
                ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, LIGHT]),
                ('BOX', (0, 0), (-1, -1), 0.5, RULE),
                ('INNERGRID', (0, 0), (-1, -1), 0.3, RULE),
                ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                ('TOPPADDING', (0, 0), (-1, -1), 5),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
            ]))
            story.append(diag_tbl)
        if strong_topics:
            strong_txt = ', '.join(
                f"{st['subtopic']} ({st['correct']}/{st['total']})"
                for st in strong_topics[:5]
            )
            story.append(Spacer(1, 5))
            story.append(Paragraph(f'<b>Сильные темы:</b> {_safe(strong_txt)}', st_cell_ok))

    # ─── 6. Полный разбор всех вопросов (Страница 2+) ─────────────────────────
    only_mode = (only or 'all').strip().lower()
    blocks = _group_items_by_sections(items, sections, subject_name)
    if only_mode == 'wrong':
        filtered_blocks = []
        for b in blocks:
            wrong_only = [(it, num) for it, num in b['items'] if not it.get('is_correct')]
            if wrong_only:
                filtered_blocks.append({**b, 'items': wrong_only})
        blocks = filtered_blocks

    image_paths = _resolve_question_images(items)

    if any(b['items'] for b in blocks):
        story.append(NextPageTemplate('review'))
        story.append(PageBreak())

        for blk in blocks:
            if not blk['items']:
                continue
            blk_head = Table([[
                Paragraph(_safe(blk['label']), st_blk_title),
                Paragraph(_safe(f"{blk['correct']}/{blk['total']} верно · {date_short}"), st_blk_meta),
            ]], colWidths=[122 * mm, 56 * mm])
            blk_head.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#EEF2FA')),
                ('BOX', (0, 0), (-1, -1), 0.6, colors.HexColor('#CBD5E1')),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('LEFTPADDING', (0, 0), (-1, -1), 8),
                ('RIGHTPADDING', (0, 0), (-1, -1), 8),
                ('TOPPADDING', (0, 0), (-1, -1), 6),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
            ]))
            story.append(blk_head)
            story.append(Spacer(1, 6))

            for it, num in blk['items']:
                is_skipped = bool(it.get('is_skipped'))
                is_correct = bool(it.get('is_correct'))
                if is_skipped:
                    badge_txt = '— Пропущен'
                    badge_col = '#475569'
                    pts_txt = f"{_fmt_num(it.get('points_earned', 0))}/{_fmt_num(it.get('points_max', 1))}"
                    pts_style = st_q_pts_skip
                elif is_correct:
                    badge_txt = '✓ Верно'
                    badge_col = '#15803D'
                    pts_txt = f"+{_fmt_num(it.get('points_earned', 1))}"
                    pts_style = st_q_pts_ok
                else:
                    badge_txt = '✗ Ошибка'
                    badge_col = '#B91C1C'
                    pts_txt = f"{_fmt_num(it.get('points_earned', 0))}/{_fmt_num(it.get('points_max', 1))}"
                    pts_style = st_q_pts_bad

                subtopic = (it.get('subtopic') or '').strip()
                task_type = (it.get('task_type') or '').strip()
                topic_name = (it.get('topic_name') or '').strip()
                if subtopic:
                    tag_txt = f'{subtopic} · {task_type}' if task_type else subtopic
                elif topic_name and topic_name.casefold() != blk['label'].strip().casefold():
                    tag_txt = topic_name
                else:
                    tag_txt = ''
                topic_html = f"  <font color='#64748B' size='8'>[{_safe(tag_txt)}]</font>" if tag_txt else ''
                header_html = f"<b>{num}.</b>  <font color='{badge_col}'><b>{badge_txt}</b></font>{topic_html}"

                q_text_raw = (it.get('question_text') or '').strip()
                use_keep_together = len(q_text_raw) < 800
                head_style = (
                    st_q_head
                    if use_keep_together
                    else ParagraphStyle('s_qhead_k', parent=st_q_head, keepWithNext=True)
                )

                top_strip = Table([[
                    Paragraph(header_html, head_style),
                    Paragraph(_safe(pts_txt), pts_style),
                ]], colWidths=[148 * mm, 30 * mm])
                top_strip.setStyle(TableStyle([
                    ('LEFTPADDING', (0, 0), (-1, -1), 0),
                    ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                    ('TOPPADDING', (0, 0), (-1, -1), 1),
                    ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
                    ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ]))

                card_parts = [top_strip]

                if q_text_raw and q_text_raw.strip('. ') != '':
                    card_parts.append(Spacer(1, 2))
                    card_parts.append(Paragraph(_safe(q_text_raw), st_q_text))

                img_path = image_paths.get(it.get('question_id'))
                if img_path is not None:
                    img_flow = _build_question_image_flowable(img_path, img_buffers)
                    if img_flow is not None:
                        card_parts.append(Spacer(1, 4))
                        card_parts.append(img_flow)

                card_parts.append(Spacer(1, 4))
                selected_txt = it.get('selected_answer_text') or '—'
                correct_txt = it.get('correct_answer_text') or '—'
                if is_skipped:
                    card_parts.append(Paragraph('— Ответ не дан (вопрос пропущен)', st_ans_skip))
                    card_parts.append(Paragraph(f'✓ Правильный ответ: {_safe(correct_txt)}', st_ans_ok))
                elif is_correct:
                    card_parts.append(Paragraph(f'✓ Ответ ученика: {_safe(selected_txt)}', st_ans_ok))
                else:
                    card_parts.append(Paragraph(f'✗ Ответ ученика: {_safe(selected_txt)}', st_ans_bad))
                    card_parts.append(Paragraph(f'✓ Правильный ответ: {_safe(correct_txt)}', st_ans_ok))

                expl = clean_explanation(it.get('explanation') or '') or (it.get('ai_explanation') or '').strip()
                if expl:
                    card_parts.append(Spacer(1, 3))
                    card_parts.append(Paragraph(f"<b>Пояснение:</b> {_safe(expl, max_len=1000)}", st_exp))

                card_parts.append(HRFlowable(width='100%', thickness=0.5, color=RULE, spaceBefore=6, spaceAfter=6))

                if use_keep_together:
                    story.append(KeepTogether(card_parts))
                else:
                    # Длинные тексты (грамотность чтения / аргументы) не оборачиваем в KeepTogether
                    # во избежание ReportLab LayoutError, но держим шапку вопроса со стартом текста.
                    story.extend(card_parts)
    elif only_mode == 'wrong':
        story.append(Spacer(1, 10))
        story.append(Paragraph('Все задания решены без ошибок — отличный результат!', st_cell_ok))

    doc.build(story)
    return buf.getvalue()
