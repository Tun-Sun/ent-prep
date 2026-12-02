"""Аналитика, масштабирование баллов ЕНТ/NUET и инсайты для экрана результатов."""
from __future__ import annotations

import re

from django.db.models import Q

from subjects.taxonomy import (
    detect_question_domain,
    get_topic_advice,
    resolve_question_subtopic,
)
from subjects.trial_variants import ENT_TRIAL_SLUGS, NUET_TRIAL_SLUGS, TRIAL_SLUGS

_GFORMS_IMPORT_RE = re.compile(r'(?im)^\s*Импортировано из Google Forms:[^\r\n]*$')


def clean_explanation(text: str) -> str:
    """Убрать технические пометки импорта из Google Forms в пояснении к вопросу."""
    if not text:
        return ''
    cleaned = _GFORMS_IMPORT_RE.sub('', text)
    cleaned = re.sub(r'\n{3,}', '\n\n', cleaned).strip()
    return cleaned


def _fmt_num(val: float):
    r = round(float(val), 1)
    return int(round(r)) if abs(r - round(r)) < 1e-6 else r

ENT_SECTION_WEIGHTS = {
    'history': 20.0,
    'reading': 10.0,
    'math_lit': 10.0,
    'profile1': 50.0,
    'profile2': 50.0,
}

ENT_SECTION_THRESHOLDS = {
    'history': 5.0,
    'reading': 3.0,
    'math_lit': 3.0,
    'profile1': 5.0,
    'profile2': 5.0,
}

NUET_ZONES = [
    {'label': 'Порог', 'score': 120},
    {'label': 'Foundation', 'score': 140},
    {'label': 'Конкурентный', 'score': 170},
    {'label': 'Топ / Direct', 'score': 195},
]


def format_selected_answer(record) -> str:
    """Читаемое представление ответа ученика для всех типов вопросов."""
    q = record.question
    qtype = q.question_type
    if qtype == 'single_choice':
        return record.selected_answer.text if record.selected_answer else '—'
    if qtype == 'multiple_choice':
        ids = set(record.selected_answers or [])
        if not ids:
            return '—'
        texts = [a.text for a in q.answers.all() if a.id in ids]
        return ', '.join(texts) if texts else '—'
    if qtype == 'matching':
        pairs = record.matching_pairs or {}
        if not pairs:
            return '—'
        left_map = {
            str(a.id): (a.text.split(' → ', 1)[0] if ' → ' in a.text else a.text)
            for a in q.answers.all()
        }
        return '; '.join(f'{left_map.get(str(k), k)} → {v}' for k, v in pairs.items())
    if qtype == 'short_answer':
        return record.text_answer or '—'
    return '—'


def format_correct_answer(question) -> str:
    """Читаемое представление правильного ответа для всех типов вопросов."""
    correct = [a for a in question.answers.all() if a.is_correct]
    qtype = question.question_type
    if qtype == 'single_choice':
        return correct[0].text if correct else '—'
    if qtype == 'multiple_choice':
        return ', '.join(a.text for a in correct) if correct else '—'
    if qtype == 'matching':
        return '; '.join(a.text for a in correct) if correct else '—'
    if qtype == 'short_answer':
        return ' или '.join(a.text for a in correct) if correct else '—'
    return '—'


def _detect_exam_kind(session) -> str:
    if session.mode == 'mistakes':
        return 'mistakes'
    if session.is_ent:
        return 'ent_sim'
    slug = getattr(session.subject, 'slug', '') or ''
    if slug in ENT_TRIAL_SLUGS or slug.startswith('ent-'):
        return 'ent_trial'
    if slug in NUET_TRIAL_SLUGS or slug.startswith('nuet-'):
        return 'nuet_trial'
    if session.mode == 'rush':
        return 'rush'
    if session.mode == 'duel':
        return 'duel'
    return 'standard'


def _session_short_label(session) -> str:
    slug = getattr(session.subject, 'slug', '') or ''
    if slug.startswith('ent-'):
        return f"ЕНТ {slug.split('-', 1)[1]}"
    if slug.startswith('nuet-'):
        return f"NUET {slug.split('-', 1)[1]}"
    dt = session.completed_at or session.started_at
    return dt.strftime('%d.%m') if dt else f'#{session.id}'


def _section_display_name(sr) -> str:
    if sr.label:
        return sr.label
    if sr.subject and sr.subject.slug not in TRIAL_SLUGS:
        return sr.subject.name
    return sr.get_section_display()


def _compute_duration(session):
    if not session.started_at or not session.completed_at:
        return None
    seconds = max(0, int((session.completed_at - session.started_at).total_seconds()))
    if session.time_limit and session.time_limit > 0 and seconds > session.time_limit + 300:
        seconds = session.time_limit
    return seconds


def _compute_max_streak(ordered_q_ids, answer_by_qid) -> int:
    best = 0
    current = 0
    for qid in ordered_q_ids:
        rec = answer_by_qid.get(qid)
        if rec and rec.is_correct:
            current += 1
            if current > best:
                best = current
        else:
            current = 0
    return best


def _build_comparison(session, exam_kind: str) -> dict:
    from .models import TestSession

    qs = TestSession.objects.filter(
        student=session.student,
        is_completed=True,
    ).select_related('subject')

    if exam_kind == 'mistakes':
        qs = qs.filter(mode='mistakes')
    else:
        qs = qs.exclude(mode='mistakes')
        if exam_kind == 'ent_trial':
            qs = qs.filter(Q(subject__slug__in=ENT_TRIAL_SLUGS) | Q(subject__slug__startswith='ent-'))
        elif exam_kind == 'nuet_trial':
            qs = qs.filter(Q(subject__slug__in=NUET_TRIAL_SLUGS) | Q(subject__slug__startswith='nuet-'))
        elif exam_kind == 'ent_sim':
            qs = qs.filter(is_ent=True)
        elif session.subject_id:
            qs = qs.filter(subject_id=session.subject_id)
        else:
            qs = qs.filter(mode=session.mode, is_ent=False, subject__isnull=True)

    current_ts = session.completed_at or session.started_at
    prior = list(
        qs.exclude(id=session.id)
        .filter(completed_at__isnull=False)
        .filter(Q(completed_at__lt=current_ts) | Q(completed_at=current_ts, id__lt=session.id))
        .order_by('completed_at', 'id')
    )

    prev = prior[-1] if prior else None
    delta_percent = round(session.score_percent - prev.score_percent, 1) if prev else None
    is_personal_best = bool(prior and session.score_percent > max(p.score_percent for p in prior))

    trend_sessions = prior[-5:] + [session]
    trend = [
        {
            'id': s.id,
            'label': _session_short_label(s),
            'score': round(s.score_percent, 1),
            'is_current': s.id == session.id,
        }
        for s in trend_sessions
    ]

    return {
        'prev_score_percent': round(prev.score_percent, 1) if prev else None,
        'prev_label': _session_short_label(prev) if prev else None,
        'delta_percent': delta_percent,
        'is_personal_best': is_personal_best,
        'attempt_number': len(prior) + 1,
        'trend': trend,
    }


def _build_cohort(session):
    from .models import TestSession

    if session.mode == 'mistakes':
        return None

    qs = TestSession.objects.filter(
        is_completed=True,
        student__is_active=True,
    ).exclude(mode='mistakes')
    if session.subject_id:
        qs = qs.filter(subject_id=session.subject_id)
    elif session.is_ent:
        qs = qs.filter(is_ent=True)
    else:
        qs = qs.filter(mode=session.mode, is_ent=False, subject__isnull=True)

    latest_by_student = {}
    for row in qs.order_by('completed_at', 'id').values('student_id', 'score_percent'):
        latest_by_student[row['student_id']] = float(row['score_percent'])

    other_scores = [sc for sid, sc in latest_by_student.items() if sid != session.student_id]
    if not other_scores:
        return None

    current_score = float(session.score_percent)
    all_scores = other_scores + [current_score]
    avg_percent = round(sum(all_scores) / len(all_scores), 1)
    below = sum(1 for sc in other_scores if sc < current_score)
    percentile = max(1, min(99, round(below / len(other_scores) * 100)))
    rank = 1 + sum(1 for sc in other_scores if sc > current_score)

    return {
        'avg_percent': avg_percent,
        'percentile': percentile,
        'rank': rank,
        'participants': len(other_scores) + 1,
    }


def _build_grant_preview(projected_140: int):
    from grant_calc.models import University

    unis = list(University.objects.all())
    if not unis:
        return None

    scored = []
    for u in unis:
        gap = projected_140 - u.min_score
        chance = 'high' if gap >= 15 else ('mid' if gap >= 0 else 'low')
        scored.append({
            'name': u.name,
            'city': u.city,
            'min_score': u.min_score,
            'gap': gap,
            'chance': chance,
        })

    chance_order = {'high': 0, 'mid': 1, 'low': 2}
    scored.sort(key=lambda item: (chance_order[item['chance']], -item['gap']))

    safe = next((u for u in scored if u['chance'] == 'high'), None)
    realistic = next((u for u in scored if u['chance'] == 'mid'), None)
    dream = next((u for u in scored if u['chance'] == 'low'), None)

    def _compact(u):
        if not u:
            return None
        return {
            'name': u['name'],
            'city': u['city'],
            'min_score': u['min_score'],
            'gap': u['gap'],
        }

    return {
        'eligible_count': sum(1 for u in unis if projected_140 >= u.min_score),
        'total_universities': len(unis),
        'safe': _compact(safe),
        'realistic': _compact(realistic),
        'dream': _compact(dream),
    }


def resolve_effective_sections(session, section_results=None):
    """Вернуть секции с актуальными баллами: добираем по темам, если в БД points_max=0."""
    from .models import TestSectionResult

    if section_results is None:
        section_results = list(session.section_results.select_related('subject').order_by('id'))

    if section_results and all(sr.points_max and sr.points_max > 0 for sr in section_results):
        return section_results

    sq_rows = list(session.session_questions.select_related('question__topic').order_by('position'))
    if not sq_rows:
        return section_results

    ans_by_qid = {r.question_id: r for r in session.answers.all()}

    if section_results:
        for sr in section_results:
            if sr.points_max and sr.points_max > 0:
                continue
            matching = [sq for sq in sq_rows if sr.section and sq.section == sr.section]
            if not matching and sr.label:
                lbl = sr.label.strip().casefold()
                matching = [
                    sq for sq in sq_rows
                    if sq.question.topic_id and (sq.question.topic.name or '').strip().casefold() == lbl
                ]
            if not matching:
                continue
            sr.total_questions = len(matching)
            sr.points_max = sum(sq.question.points for sq in matching)
            recs = [ans_by_qid[sq.question_id] for sq in matching if sq.question_id in ans_by_qid]
            sr.answered = len(recs)
            sr.correct_answers = sum(1 for r in recs if r.is_correct)
            sr.points_earned = sum(r.points_earned for r in recs)
        return section_results

    if _detect_exam_kind(session) == 'nuet_trial':
        by_topic = {}
        for sq in sq_rows:
            tname = sq.question.topic.name if sq.question.topic_id else 'Секция'
            by_topic.setdefault(tname, []).append(sq)
        if len(by_topic) > 1:
            keys = ['profile1', 'profile2', 'history', 'math_lit', 'reading']
            synth = []
            for idx, (tname, group) in enumerate(by_topic.items()):
                if idx >= len(keys):
                    break
                recs = [ans_by_qid[sq.question_id] for sq in group if sq.question_id in ans_by_qid]
                synth.append(TestSectionResult(
                    session=session,
                    section=keys[idx],
                    subject=session.subject,
                    label=tname,
                    total_questions=len(group),
                    answered=len(recs),
                    correct_answers=sum(1 for r in recs if r.is_correct),
                    points_earned=sum(r.points_earned for r in recs),
                    points_max=sum(sq.question.points for sq in group),
                ))
            return synth

    return section_results


def _is_full_ent_session(session, section_results=None) -> bool:
    """Полная симуляция ЕНТ (140 баллов / 5 блоков), а не неполный пробник."""
    if getattr(session, 'is_ent', False):
        return True
    valid_ent = [
        sr for sr in (section_results or [])
        if sr.points_max and sr.points_max > 0 and sr.section in ENT_SECTION_WEIGHTS
    ]
    return len(valid_ent) >= 5 and sum(float(sr.points_max) for sr in valid_ent) >= 120


def _scale_ent_score(session, section_results):
    sections_scaled = []
    raw_scaled = 0.0
    raw_max = 0.0

    for sr in section_results:
        weight = ENT_SECTION_WEIGHTS.get(sr.section)
        if weight is None:
            continue
        threshold = ENT_SECTION_THRESHOLDS.get(sr.section, 5.0)
        if sr.subject and sr.subject.slug not in TRIAL_SLUGS:
            if sr.subject.ent_max_score:
                weight = float(sr.subject.ent_max_score)
            if sr.subject.ent_threshold is not None:
                threshold = float(sr.subject.ent_threshold)

        scaled = round((sr.points_earned / sr.points_max) * weight, 1) if sr.points_max > 0 else 0.0
        passes = scaled >= threshold
        label = _section_display_name(sr)
        sections_scaled.append({
            'section': sr.section,
            'label': label,
            'score': scaled,
            'max': weight,
            'threshold': threshold,
            'passes': passes,
        })
        raw_scaled += scaled
        raw_max += weight

    if raw_max == 140:
        projected_140 = round(raw_scaled)
        is_projected = False
    elif raw_max > 0:
        projected_140 = round((raw_scaled / raw_max) * 140)
        is_projected = True
    else:
        projected_140 = round((session.score_percent / 100.0) * 140)
        is_projected = True

    return projected_140, raw_scaled, raw_max, is_projected, sections_scaled


def _partial_ent_trial_score(session, section_results):
    valid_srs = [
        sr for sr in section_results
        if sr.points_max and sr.points_max > 0 and sr.section in ENT_SECTION_WEIGHTS
    ]
    if valid_srs:
        earned = sum(float(sr.points_earned) for sr in valid_srs)
        max_pts = sum(float(sr.points_max) for sr in valid_srs)
    else:
        earned = float(session.earned_points or 0)
        max_pts = float(session.total_points or session.total_questions or 0)

    sections_real = []
    for sr in valid_srs:
        threshold = ENT_SECTION_THRESHOLDS.get(sr.section, 5.0)
        if sr.subject and sr.subject.slug not in TRIAL_SLUGS and sr.subject.ent_threshold is not None:
            threshold = float(sr.subject.ent_threshold)
        sc = round(float(sr.points_earned), 1)
        mx = round(float(sr.points_max), 1)
        passes = sc >= threshold
        sections_real.append({
            'section': sr.section,
            'label': _section_display_name(sr),
            'score': _fmt_num(sc),
            'max': _fmt_num(mx),
            'threshold': threshold,
            'passes': passes,
        })

    failed_thresholds = [s['label'] for s in sections_real if not s['passes']]
    thresholds_passed = len(failed_thresholds) == 0 if sections_real else (session.score_percent >= 50)
    return earned, max_pts, thresholds_passed, failed_thresholds, sections_real


def _scale_nuet_score(session, section_results):
    sections_scaled = []
    valid_srs = [sr for sr in section_results if sr.points_max and sr.points_max > 0]
    if valid_srs:
        if len(valid_srs) == 2:
            per_max, max_total = 120.0, 240
        elif len(valid_srs) == 1:
            per_max, max_total = 120.0, 120
        else:
            per_max, max_total = round(240.0 / len(valid_srs), 1), 240
        per_threshold = round(per_max * 0.5, 1)
        for sr in valid_srs:
            scaled = round((sr.points_earned / sr.points_max) * per_max, 1)
            passes = scaled >= per_threshold
            label = _section_display_name(sr)
            sections_scaled.append({
                'section': sr.section,
                'label': label,
                'score': scaled,
                'max': per_max,
                'threshold': per_threshold,
                'passes': passes,
            })
        total_nuet = sum(s['score'] for s in sections_scaled)
        failed_thresholds = [s['label'] for s in sections_scaled if not s['passes']]
        thresholds_passed = len(failed_thresholds) == 0
    else:
        max_total = 240
        total_nuet = (session.score_percent / 100.0) * 240.0
        thresholds_passed = total_nuet >= 120
        failed_thresholds = [] if thresholds_passed else ['Порог NUET (120)']

    return round(total_nuet), max_total, thresholds_passed, failed_thresholds, sections_scaled


def compute_scaled_score_fast(session, section_results=None):
    """Быстрый расчёт (балл, максимум) без лишних запросов в БД."""
    exam_kind = _detect_exam_kind(session)
    if exam_kind in ('ent_sim', 'ent_trial'):
        section_results = resolve_effective_sections(session, section_results)
        if _is_full_ent_session(session, section_results):
            projected_140, *_ = _scale_ent_score(session, section_results)
            return int(projected_140), 140
        earned, max_pts, *_ = _partial_ent_trial_score(session, section_results)
        if max_pts > 0:
            return _fmt_num(earned), _fmt_num(max_pts)
        return None
    if exam_kind == 'nuet_trial':
        section_results = resolve_effective_sections(session, section_results)
        total_nuet, max_total, *_ = _scale_nuet_score(session, section_results)
        return int(total_nuet), int(max_total)
    return None


def _build_scaled_score(session, exam_kind: str, section_results):
    section_results = resolve_effective_sections(session, section_results)

    if exam_kind in ('ent_sim', 'ent_trial'):
        if _is_full_ent_session(session, section_results):
            projected_140, raw_scaled, raw_max, is_projected, sections_scaled = _scale_ent_score(
                session, section_results
            )

            if sections_scaled:
                failed_thresholds = [s['label'] for s in sections_scaled if not s['passes']]
                thresholds_passed = len(failed_thresholds) == 0
            else:
                thresholds_passed = projected_140 >= 50
                failed_thresholds = [] if thresholds_passed else ['Общий порог (50 б.)']

            grant_preview = _build_grant_preview(projected_140) if (raw_max >= 80 or session.is_ent) else None

            return {
                'kind': 'ent',
                'is_full_ent': True,
                'score': projected_140,
                'max': 140,
                'raw_score': round(raw_scaled, 1),
                'raw_max': int(raw_max) if raw_max == int(raw_max) else round(raw_max, 1),
                'is_projected': is_projected,
                'thresholds_passed': thresholds_passed,
                'failed_thresholds': failed_thresholds,
                'sections': sections_scaled,
                'grant_preview': grant_preview,
            }

        earned, max_pts, thresholds_passed, failed_thresholds, sections_real = _partial_ent_trial_score(
            session, section_results
        )
        return {
            'kind': 'ent_trial',
            'is_full_ent': False,
            'score': _fmt_num(earned),
            'max': _fmt_num(max_pts),
            'percent': round((earned / max_pts) * 100) if max_pts > 0 else round(session.score_percent),
            'section_count': len(sections_real),
            'is_projected': False,
            'thresholds_passed': thresholds_passed,
            'failed_thresholds': failed_thresholds,
            'sections': sections_real,
            'grant_preview': None,
        }

    if exam_kind == 'nuet_trial':
        total_nuet, max_total, thresholds_passed, failed_thresholds, sections_scaled = _scale_nuet_score(
            session, section_results
        )

        return {
            'kind': 'nuet',
            'score': total_nuet,
            'max': max_total,
            'thresholds_passed': thresholds_passed,
            'failed_thresholds': failed_thresholds,
            'sections': sections_scaled,
            'zones': NUET_ZONES if max_total == 240 else [],
        }

    return None


def _build_badges(session, comparison: dict, cohort, max_streak: int, skipped_count: int) -> list[dict]:
    badges = []
    if session.total_questions > 0 and session.score_percent >= 100:
        badges.append({'code': 'perfect', 'icon': '🏅', 'label': 'Идеально: 100%'})
    if comparison.get('is_personal_best'):
        badges.append({'code': 'personal_best', 'icon': '🏆', 'label': 'Личный рекорд'})
    delta = comparison.get('delta_percent')
    if delta is not None and delta >= 5:
        badges.append({'code': 'progress_up', 'icon': '📈', 'label': f'+{delta}% к прошлому'})
    if max_streak >= 5:
        badges.append({'code': 'hot_streak', 'icon': '🔥', 'label': f'Серия {max_streak} подряд'})
    if cohort and cohort['percentile'] >= 75:
        top_pct = max(1, 100 - cohort['percentile'])
        badges.append({'code': 'top_cohort', 'icon': '⚡', 'label': f'Топ {top_pct}% потока'})
    if skipped_count == 0 and session.total_questions >= 10:
        badges.append({'code': 'no_skips', 'icon': '🛡️', 'label': 'Без пропусков'})
    return badges[:4]


def _build_topic_analytics(session, sq_rows, records, answer_by_qid, section_results):
    """Тематическая диагностика (subtopic + task_type) и точечные рекомендации."""
    sec_order: dict[str, int] = {}
    sec_labels: dict[str, str] = {}
    topic_to_section: dict[str, str] = {}

    for idx, sr in enumerate(section_results):
        sec_order[sr.section] = idx
        sec_labels[sr.section] = _section_display_name(sr)
        if sr.label:
            topic_to_section[sr.label.strip().casefold()] = sr.section

    default_label = session.subject.name if session.subject_id else 'Тест'
    entries = []
    if sq_rows:
        for sq in sq_rows:
            q = sq.question
            sec = sq.section or topic_to_section.get(
                (q.topic.name or '').strip().casefold() if q.topic_id else '', '',
            )
            entries.append((q, sec, answer_by_qid.get(q.id)))
    else:
        for rec in records:
            q = rec.question
            sec = topic_to_section.get(
                (q.topic.name or '').strip().casefold() if q.topic_id else '', '',
            )
            entries.append((q, sec, rec))

    groups: dict[tuple[str, str], dict] = {}
    for q, sec, rec in entries:
        subtopic = resolve_question_subtopic(q)
        if not subtopic:
            continue
        sec_label = sec_labels.get(sec) or (q.topic.name if q.topic_id and not sec else default_label)
        key = (sec, subtopic)
        g = groups.get(key)
        if g is None:
            g = {
                'section': sec,
                'section_label': sec_label,
                'section_order': sec_order.get(sec, 99 if sec else 0),
                'subtopic': subtopic,
                'domain': detect_question_domain(q),
                'total': 0,
                'correct': 0,
                'wrong': 0,
                'skipped': 0,
                'points_earned': 0.0,
                'points_max': 0.0,
                'question_ids': [],
                'wrong_question_ids': [],
                'wrong_task_type_counts': {},
            }
            groups[key] = g

        pts_max_q = float(rec.points_max) if (not sq_rows and rec is not None and rec.points_max) else float(q.points or 1)
        g['total'] += 1
        g['points_max'] += pts_max_q
        g['question_ids'].append(q.id)

        if rec is None:
            g['skipped'] += 1
            is_issue = True
        elif rec.is_correct:
            g['correct'] += 1
            g['points_earned'] += float(rec.points_earned or 0)
            is_issue = False
        else:
            g['wrong'] += 1
            g['points_earned'] += float(rec.points_earned or 0)
            is_issue = True

        if is_issue:
            g['wrong_question_ids'].append(q.id)
            tt = (q.task_type or '').strip()
            if tt:
                g['wrong_task_type_counts'][tt] = g['wrong_task_type_counts'].get(tt, 0) + 1

    topic_breakdown = []
    for g in groups.values():
        total = g['total']
        correct = g['correct']
        accuracy = round((correct / total) * 100) if total > 0 else 0
        lost_raw = max(0.0, g['points_max'] - g['points_earned'])
        status = 'weak' if accuracy < 50 else ('mid' if accuracy < 75 else 'strong')
        top_types = [
            name for name, _cnt in sorted(
                g['wrong_task_type_counts'].items(),
                key=lambda kv: (-kv[1], kv[0]),
            )[:3]
        ]
        topic_breakdown.append({
            'section': g['section'],
            'section_label': g['section_label'],
            '_order': g['section_order'],
            '_lost_raw': lost_raw,
            'subtopic': g['subtopic'],
            'total': total,
            'correct': correct,
            'wrong': g['wrong'],
            'skipped': g['skipped'],
            'points_earned': _fmt_num(g['points_earned']),
            'points_max': _fmt_num(g['points_max']),
            'lost_points': _fmt_num(lost_raw),
            'accuracy': accuracy,
            'status': status,
            'question_ids': g['question_ids'],
            'wrong_question_ids': g['wrong_question_ids'],
            'wrong_task_types': top_types,
            'advice': get_topic_advice(g['domain'], g['subtopic']),
        })

    topic_breakdown.sort(key=lambda t: (t['_order'], t['accuracy'], -t['_lost_raw'], -t['total'], t['subtopic']))

    rec_candidates = [
        t for t in topic_breakdown
        if (t['wrong'] + t['skipped']) > 0 and t['accuracy'] < 80
    ]
    rec_candidates.sort(key=lambda t: (-t['_lost_raw'], t['accuracy'], -t['total']))
    recommendations = [
        {
            **{k: v for k, v in t.items() if not k.startswith('_')},
            'priority': 'high' if t['accuracy'] < 50 else 'medium',
        }
        for t in rec_candidates[:4]
    ]

    strong_candidates = [t for t in topic_breakdown if t['accuracy'] >= 80 and t['total'] >= 2]
    strong_candidates.sort(key=lambda t: (-t['total'], -t['accuracy']))
    strong_topics = [
        {
            'section': t['section'],
            'section_label': t['section_label'],
            'subtopic': t['subtopic'],
            'correct': t['correct'],
            'total': t['total'],
            'accuracy': t['accuracy'],
        }
        for t in strong_candidates[:4]
    ]

    for t in topic_breakdown:
        t.pop('_order', None)
        t.pop('_lost_raw', None)

    return topic_breakdown, recommendations, strong_topics


def _build_insight(
    session,
    ordered_q_ids,
    answer_by_qid,
    section_results,
    skipped_count: int,
    wrong_count: int,
    recommendations=None,
) -> str:
    total_q = session.total_questions or len(ordered_q_ids)
    if total_q >= 6 and skipped_count >= max(3, int(total_q * 0.15)) and ordered_q_ids:
        split_idx = int(len(ordered_q_ids) * 2 / 3)
        tail_ids = ordered_q_ids[split_idx:]
        skips_in_tail = sum(1 for qid in tail_ids if qid not in answer_by_qid)
        if skips_in_tail >= skipped_count * 0.6:
            return (
                f'Вы пропустили {skipped_count} заданий, причём {skips_in_tail} из них — '
                f'в финальной трети теста. Попробуйте оставлять запас времени на проверку концовки.'
            )

    if recommendations:
        if len(recommendations) >= 2:
            r1, r2 = recommendations[0], recommendations[1]
            return (
                f'Главные пробелы: «{r1["subtopic"]}» ({r1["correct"]}/{r1["total"]} верно, −{r1["lost_points"]} б.) '
                f'и «{r2["subtopic"]}» ({r2["correct"]}/{r2["total"]} верно, −{r2["lost_points"]} б.). '
                f'Разберите эти темы в плане работы ниже — это самый быстрый рост баллов.'
            )
        r1 = recommendations[0]
        return (
            f'Главная точка роста — тема «{r1["subtopic"]}» ({r1["correct"]}/{r1["total"]} верно, −{r1["lost_points"]} б.). '
            f'{r1["advice"]}'
        )

    valid_sections = [sr for sr in section_results if sr.points_max > 0]
    if len(valid_sections) >= 2:
        weakest = min(valid_sections, key=lambda sr: (sr.points_earned / sr.points_max, -sr.points_max))
        pct = round((weakest.points_earned / weakest.points_max) * 100)
        if pct < 75:
            target_pct = min(85, pct + 25)
            gain_pts = ((target_pct / 100.0) - (weakest.points_earned / weakest.points_max)) * weakest.points_max
            total_pts = max(float(session.total_points or 0), sum(float(sr.points_max) for sr in valid_sections), 1.0)
            gain_pct = max(1, round((gain_pts / total_pts) * 100))
            new_overall = min(100, round(session.score_percent + gain_pct))
            weak_name = _section_display_name(weakest)
            return (
                f'Главная точка роста: «{weak_name}» ({pct}%). '
                f'Подтянув этот блок до {target_pct}%, вы вырастете на +{gain_pct}% (до {new_overall}%).'
            )

    total_errors = wrong_count + skipped_count
    if session.score_percent >= 85:
        if total_errors == 0:
            return 'Безупречное прохождение без единой ошибки — попробуйте следующий вариант, чтобы закрепить темп.'
        return (
            f'Сильный результат ({round(session.score_percent)}%)! '
            f'Закройте оставшиеся {total_errors} заданий с AI-разбором, чтобы выйти на максимум.'
        )

    if total_errors > 0:
        return (
            f'Откройте {total_errors} ошибок и пропусков ниже и разберите их с AI-репетитором — '
            f'это самый быстрый способ поднять балл перед следующим пробником.'
        )
    return 'Отличная работа! Регулярная практика поможет удерживать высокий результат.'


def build_session_analytics(session) -> dict:
    """Собрать аналитический блок для результата тестовой сессии."""
    exam_kind = _detect_exam_kind(session)
    records = list(session.answers.select_related('question__topic__subject').all())
    answer_by_qid = {r.question_id: r for r in records}

    sq_rows = list(
        session.session_questions
        .select_related('question__topic__subject')
        .order_by('position')
    )
    ordered_q_ids = [sq.question_id for sq in sq_rows] or [r.question_id for r in records]

    answered_count = len(records)
    total_q = session.total_questions or len(ordered_q_ids)
    skipped_count = max(0, total_q - answered_count)
    wrong_count = sum(1 for r in records if not r.is_correct)

    duration_seconds = _compute_duration(session)
    avg_seconds = (
        round(duration_seconds / answered_count)
        if duration_seconds is not None and answered_count > 0
        else None
    )

    max_streak = _compute_max_streak(ordered_q_ids, answer_by_qid)
    comparison = _build_comparison(session, exam_kind)
    cohort = _build_cohort(session)

    section_results = resolve_effective_sections(
        session, list(session.section_results.select_related('subject').order_by('id'))
    )
    scaled_score = _build_scaled_score(session, exam_kind, section_results)
    topic_breakdown, recommendations, strong_topics = _build_topic_analytics(
        session, sq_rows, records, answer_by_qid, section_results
    )
    badges = _build_badges(session, comparison, cohort, max_streak, skipped_count)
    insight = _build_insight(
        session, ordered_q_ids, answer_by_qid, section_results, skipped_count, wrong_count,
        recommendations=recommendations,
    )

    return {
        'exam_kind': exam_kind,
        'answered_count': answered_count,
        'skipped_count': skipped_count,
        'wrong_count': wrong_count,
        'duration_seconds': duration_seconds,
        'avg_seconds_per_question': avg_seconds,
        'max_correct_streak': max_streak,
        'comparison': comparison,
        'cohort': cohort,
        'scaled_score': scaled_score,
        'badges': badges,
        'insight': insight,
        'topic_breakdown': topic_breakdown,
        'recommendations': recommendations,
        'strong_topics': strong_topics,
    }
