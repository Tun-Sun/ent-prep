"""Автоматическая и ручная отправка результатов тестирования в Telegram."""
from __future__ import annotations

import html
import json
import logging
import threading
import urllib.error
import urllib.request

from django.conf import settings

from subjects.trial_variants import TRIAL_SLUGS

from .result_analytics import (
    _fmt_num,
    build_session_analytics,
    resolve_effective_sections,
)

logger = logging.getLogger(__name__)


def _site_base_url() -> str:
    return (getattr(settings, 'SITE_URL', 'https://ent.pmci.kz') or 'https://ent.pmci.kz').rstrip('/')


def is_trial_or_exam_session(session) -> bool:
    """True для полной симуляции ЕНТ и пробных вариантов ЕНТ/NUET."""
    if getattr(session, 'mode', 'standard') == 'mistakes':
        return False
    if getattr(session, 'is_ent', False):
        return True
    return bool(session.subject_id and session.subject.slug in TRIAL_SLUGS)


def format_session_telegram_message(session, for_teacher: bool = False) -> tuple[str, dict]:
    """Формирует HTML-сообщение с итогами и inline-кнопкой разбора на сайте."""
    analytics = build_session_analytics(session)
    exam_kind = analytics.get('exam_kind', 'standard')
    scaled = analytics.get('scaled_score')
    comp = analytics.get('comparison') or {}
    sections = resolve_effective_sections(session)

    header_map = {
        'nuet_trial': '🎓 <b>INTELLECT · Результаты пробника NUET</b>',
        'ent_sim': '🎓 <b>INTELLECT · Результаты симуляции ЕНТ</b>',
        'ent_trial': '🎓 <b>INTELLECT · Результаты пробника ЕНТ</b>',
        'rush': '⚡ <b>INTELLECT · Результаты Question Rush</b>',
        'duel': '⚔️ <b>INTELLECT · Результаты дуэли</b>',
        'mistakes': '🛠 <b>INTELLECT · Работа над ошибками</b>',
        'standard': '📝 <b>INTELLECT · Результаты теста</b>',
    }
    header = header_map.get(exam_kind, header_map['standard'])

    student = session.student
    student_name = student.full_name or student.username
    subject_name = session.subject.name if session.subject_id else ('ЕНТ (5 блоков)' if session.is_ent else 'Тест')

    if session.total_points > 0 and abs(session.total_points - session.total_questions) > 0.01:
        score_pct = round((session.earned_points / session.total_points) * 100)
    elif session.total_questions > 0:
        score_pct = round((session.correct_answers / session.total_questions) * 100)
    else:
        score_pct = round(session.score_percent or 0)

    lines = [header, '']
    if for_teacher:
        groups = ', '.join(student.student_groups.values_list('name', flat=True))
        group_part = f' ({html.escape(groups)})' if groups else ''
        lines.append(f'Ученик: <b>{html.escape(student_name)}</b>{group_part}')
    else:
        lines.append(f'Ученик: <b>{html.escape(student_name)}</b>')
    lines.append(f'Тест: {html.escape(subject_name)} · Протокол №{session.id}')

    if scaled:
        if scaled['kind'] == 'nuet':
            lines.append(
                f"🎯 Итог: <b>{_fmt_num(scaled['score'])} / {int(round(scaled['max']))} б. NUET</b> "
                f"({score_pct}% · {session.correct_answers}/{session.total_questions} верно)"
            )
        elif scaled['kind'] == 'ent':
            lines.append(
                f"🎯 Итог: <b>{_fmt_num(scaled['score'])} / 140 б. ЕНТ</b> "
                f"({score_pct}% · {session.correct_answers}/{session.total_questions} верно)"
            )
            gp = scaled.get('grant_preview')
            if gp and gp.get('total_universities'):
                lines.append(f"🏛 Проходной в {gp['eligible_count']} из {gp['total_universities']} вузов")
        else:
            lines.append(
                f"🎯 Итог: <b>{_fmt_num(scaled['score'])} / {_fmt_num(scaled['max'])} б.</b> "
                f"({score_pct}% · {session.correct_answers}/{session.total_questions} верно)"
            )

        if scaled.get('thresholds_passed'):
            lines.append('✅ Пороги блоков пройдены')
        elif scaled.get('failed_thresholds'):
            failed = ', '.join(scaled['failed_thresholds'])
            lines.append(f'⚠️ Ниже порога: {html.escape(failed)}')
    else:
        lines.append(f'🎯 Итог: <b>{score_pct}%</b> · {session.correct_answers}/{session.total_questions} верно')

    delta = comp.get('delta_percent')
    if delta is not None:
        sign = '+' if delta > 0 else ''
        arrow = '📈' if delta >= 0 else '📉'
        prev_label = html.escape(comp.get('prev_label') or 'прошлому')
        lines.append(f'{arrow} Динамика: {sign}{delta}% к {prev_label}')

    if sections:
        lines.append('')
        lines.append('<b>По секциям:</b>')
        scaled_map = {s['section']: s for s in (scaled.get('sections') or [])} if scaled else {}
        scaled_kind = scaled.get('kind') if scaled else None
        is_nuet = scaled_kind == 'nuet'

        for sr in sections:
            label = sr.label or sr.get_section_display() or (sr.subject.name if sr.subject_id else 'Секция')
            sec_pct = round((sr.points_earned / sr.points_max) * 100) if sr.points_max > 0 else 0
            s_info = scaled_map.get(sr.section)

            pts_earned = float(sr.points_earned or 0)
            pts_max = float(sr.points_max or 0)
            total_q = int(sr.total_questions or 0)
            correct_q = int(sr.correct_answers or 0)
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

            if (is_nuet or ent_scaled_differs) and s_info:
                lines.append(
                    f"• {html.escape(label)}: <b>{correct_q}/{total_q}</b> — "
                    f"{round(s_info['score'])}/{round(s_info['max'])} б. ({sec_pct}%)"
                )
            elif has_weighted:
                lines.append(
                    f"• {html.escape(label)}: <b>{correct_q}/{total_q}</b> · "
                    f"{_fmt_num(pts_earned)}/{_fmt_num(pts_max)} б. ({sec_pct}%)"
                )
            else:
                thresh = ''
                if s_info:
                    thresh = ' ✓' if s_info.get('passes') else f" (&lt;{round(s_info['threshold'])})"
                lines.append(f"• {html.escape(label)}: <b>{correct_q}/{total_q}</b> ({sec_pct}%){thresh}")

    insight = analytics.get('insight')
    if insight:
        lines.append('')
        lines.append(f'💡 <b>Точка роста:</b> {html.escape(insight)}')

    path = f'/teacher/tests/{session.id}' if for_teacher else f'/test/result/{session.id}'
    reply_markup = {
        'inline_keyboard': [[
            {'text': '📄 Открыть разбор на сайте', 'url': f'{_site_base_url()}{path}'},
        ]],
    }
    return '\n'.join(lines), reply_markup


def _post_telegram_message(
    chat_id: int,
    text: str,
    reply_markup: dict | None = None,
    bot_token: str | None = None,
) -> tuple[bool, str]:
    """Отправляет сообщение через Telegram Bot API."""
    token = bot_token if bot_token is not None else getattr(settings, 'TELEGRAM_BOT_TOKEN', '')
    if not token:
        return False, 'Telegram-бот не настроен на сервере'

    payload = {
        'chat_id': chat_id,
        'text': text,
        'parse_mode': 'HTML',
        'disable_web_page_preview': True,
    }
    if reply_markup:
        payload['reply_markup'] = reply_markup

    data = json.dumps(payload).encode('utf-8')
    url = f'https://api.telegram.org/bot{token}/sendMessage'
    req = urllib.request.Request(url, data=data, headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=6) as resp:
            body = json.loads(resp.read().decode('utf-8'))
            if body.get('ok'):
                return True, ''
            return False, body.get('description') or 'Не удалось отправить сообщение в Telegram'
    except urllib.error.HTTPError as exc:
        desc = ''
        try:
            raw = exc.read().decode('utf-8')
            desc = json.loads(raw).get('description', '')
        except Exception:
            desc = str(exc)
        bot_name = getattr(settings, 'TELEGRAM_BOT_USERNAME', '') or 'бота'
        if exc.code in (400, 403) and any(w in desc.lower() for w in ('blocked', 'chat not found', 'initiate')):
            return False, f'Откройте @{bot_name.lstrip("@")} в Telegram и нажмите /start, чтобы получать сообщения'
        return False, f'Telegram ({exc.code}): {desc[:160]}'
    except Exception as exc:
        return False, f'Ошибка сети при отправке в Telegram: {str(exc)[:140]}'


def _dispatch_tasks(tasks: list[tuple[int, str, dict]], bot_token: str) -> None:
    for chat_id, text, reply_markup in tasks:
        try:
            ok, err = _post_telegram_message(chat_id, text, reply_markup, bot_token=bot_token)
            if not ok:
                logger.warning('Telegram notify skipped/failed for chat_id=%s: %s', chat_id, err)
        except Exception:
            logger.exception('Unexpected error sending Telegram report to chat_id=%s', chat_id)


def notify_session_completed(session, async_send: bool = True) -> int:
    """Рассылает результаты пробника/ЕНТ ученику и его учителям групп.

    Все ORM-запросы и форматирование выполняются синхронно до запуска фонового
    потока, чтобы не открывать лишних соединений БД в thread pool.
    """
    bot_token = getattr(settings, 'TELEGRAM_BOT_TOKEN', '')
    if not bot_token or not is_trial_or_exam_session(session):
        return 0

    from users.models import StudyGroup

    student = session.student
    tasks: list[tuple[int, str, dict]] = []

    if student.telegram_id and getattr(student, 'telegram_notifications', True):
        text_s, markup_s = format_session_telegram_message(session, for_teacher=False)
        tasks.append((student.telegram_id, text_s, markup_s))

    teachers_qs = (
        StudyGroup.objects
        .filter(
            students=student,
            teacher__is_active=True,
            teacher__telegram_id__isnull=False,
            teacher__telegram_notifications=True,
        )
        .exclude(teacher_id=student.id)
        .select_related('teacher')
    )
    teacher_chat_ids = []
    seen_ids = set()
    for grp in teachers_qs:
        tid = grp.teacher.telegram_id
        if tid and tid not in seen_ids:
            seen_ids.add(tid)
            teacher_chat_ids.append(tid)

    if teacher_chat_ids:
        text_t, markup_t = format_session_telegram_message(session, for_teacher=True)
        for tid in teacher_chat_ids:
            tasks.append((tid, text_t, markup_t))

    if not tasks:
        return 0

    if async_send:
        thread = threading.Thread(target=_dispatch_tasks, args=(tasks, bot_token), daemon=True)
        thread.start()
    else:
        _dispatch_tasks(tasks, bot_token)
    return len(tasks)


def send_session_report_to_student(session) -> tuple[bool, str]:
    """Ручная отправка отчёта ученику в Telegram (по кнопке со страницы результата)."""
    bot_token = getattr(settings, 'TELEGRAM_BOT_TOKEN', '')
    if not bot_token:
        return False, 'Telegram-бот не настроен на сервере'
    if not session.student.telegram_id:
        return False, 'У ученика не привязан Telegram-аккаунт'
    text, markup = format_session_telegram_message(session, for_teacher=False)
    return _post_telegram_message(session.student.telegram_id, text, markup, bot_token=bot_token)
