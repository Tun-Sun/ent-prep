"""Логика геймификации: достижения, серии дней, XP/уровни, разрешение дуэлей."""

from datetime import timedelta

from django.db.models import Avg, Count, Q
from django.db.models.functions import TruncDate
from django.utils import timezone

from subjects.trial_variants import ENT_TRIAL_SLUGS, TRIAL_SLUGS

from .models import UserAchievement

# ── Достижения ──────────────────────────────────────────────────────────────
# Условия проверяются в check_achievements(). Добавление нового достижения —
# одна строка здесь + ветка в _earned_codes().

ACHIEVEMENTS = [
    {'code': 'first_test',      'icon': '🎯', 'title': 'Первый шаг',          'description': 'Пройдите первый тест'},
    {'code': 'trial_done',      'icon': '📝', 'title': 'Первый пробник',      'description': 'Пройдите пробный вариант ЕНТ или NUET'},
    {'code': 'tests_10',        'icon': '📚', 'title': 'Разогрев',            'description': 'Пройдите 10 тестов'},
    {'code': 'tests_50',        'icon': '🎓', 'title': 'Марафонец',           'description': 'Пройдите 50 тестов'},
    {'code': 'perfect_run',     'icon': '🏅', 'title': 'Идеально!',           'description': '100% за тест (от 5 вопросов)'},
    {'code': 'streak_7',        'icon': '🔥', 'title': 'Неделя огня',         'description': '7 дней подряд с тестами'},
    {'code': 'ent_warrior',     'icon': '⚔️', 'title': 'Воин ЕНТ',            'description': 'Полная симуляция или пробник ЕНТ пройден'},
    {'code': 'mistakes_crusher','icon': '🛠️', 'title': 'Работа над ошибками', 'description': 'Закройте ошибки в режиме перерешивания'},
    {'code': 'rush_master',     'icon': '⚡', 'title': 'Молния',              'description': '25+ верных из 30 в Question Rush'},
    {'code': 'duel_winner',     'icon': '🏆', 'title': 'Победитель дуэли',    'description': 'Выиграйте дуэль у соперника'},
    {'code': 'subject_master',  'icon': '👑', 'title': 'Мастер предмета',     'description': 'Средний балл 90%+ по предмету (5+ тестов)'},
]

ACHIEVEMENTS_BY_CODE = {a['code']: a for a in ACHIEVEMENTS}

DUEL_EXPIRE_DAYS = 7

LEVELS = (
    (1, 0, 'Новичок'),
    (2, 100, 'Исследователь'),
    (3, 250, 'Практик'),
    (4, 500, 'Уверенный'),
    (5, 850, 'Эрудит'),
    (6, 1300, 'Стратег'),
    (7, 1900, 'Претендент на грант'),
    (8, 2700, 'Мастер'),
    (9, 3700, 'Эксперт INTELLECT'),
    (10, 5000, 'Легенда INTELLECT'),
)

WEEKDAYS_RU = ('Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс')


def get_streak(user):
    """Текущая и лучшая серии дней с завершёнными тестами."""
    from tests.models import TestSession

    dates = list(
        TestSession.objects
        .filter(student=user, is_completed=True, completed_at__isnull=False)
        .annotate(d=TruncDate('completed_at'))
        .values_list('d', flat=True)
        .distinct()
        .order_by('-d')
    )
    if not dates:
        return {'current': 0, 'best': 0, 'active_today': False}

    # Текущая серия: отсчитываем назад от сегодня/вчера
    current = 0
    today = timezone.localdate()
    expected = today
    if dates[0] < today - timedelta(days=1):
        current = 0
    else:
        expected = dates[0]
        for d in dates:
            if d == expected:
                current += 1
                expected -= timedelta(days=1)
            else:
                break

    # Лучшая серия за всё время
    best = 0
    run = 0
    prev = None
    for d in sorted(dates):
        if prev is not None and d == prev + timedelta(days=1):
            run += 1
        else:
            run = 1
        if run > best:
            best = run
        prev = d

    return {'current': current, 'best': best, 'active_today': bool(dates and dates[0] == today)}


def session_xp(row: dict) -> int:
    """XP за одну завершённую тестовую сессию."""
    slug = row.get('subject__slug') or ''
    mode = row.get('mode') or 'standard'
    is_exam = (bool(row.get('is_ent')) or slug in TRIAL_SLUGS) and mode != 'mistakes'
    base = 50 if is_exam else (20 if mode == 'mistakes' else 15)
    correct_xp = int(row.get('correct_answers') or 0) * 2
    total_q = int(row.get('total_questions') or 0)
    pct = float(row.get('score_percent') or 0)
    bonus = 50 if (total_q >= 5 and pct >= 100) else (25 if (total_q >= 5 and pct >= 80) else 0)
    return base + correct_xp + bonus


def _level_index_for_xp(total_xp: int) -> int:
    cur_idx = 0
    for idx, (_lvl, min_xp, _title) in enumerate(LEVELS):
        if total_xp >= min_xp:
            cur_idx = idx
        else:
            break
    return cur_idx


def bulk_xp_and_levels(student_ids: list[int]) -> dict[int, dict]:
    """Пакетный расчёт XP и уровня для списка учеников (без N+1 запросов)."""
    from tests.models import TestSession
    from .models import Duel

    ids = [int(sid) for sid in student_ids if sid]
    if not ids:
        return {}

    session_rows = (
        TestSession.objects
        .filter(student_id__in=ids, is_completed=True)
        .values(
            'student_id', 'mode', 'is_ent', 'correct_answers',
            'total_questions', 'score_percent', 'subject__slug',
        )
    )
    xp_by_user = {sid: 0 for sid in ids}
    for row in session_rows:
        sid = row['student_id']
        xp_by_user[sid] = xp_by_user.get(sid, 0) + session_xp(row)

    ach_counts = (
        UserAchievement.objects
        .filter(user_id__in=ids)
        .values('user_id')
        .annotate(cnt=Count('id'))
    )
    for row in ach_counts:
        uid = row['user_id']
        xp_by_user[uid] = xp_by_user.get(uid, 0) + row['cnt'] * 40

    duel_counts = (
        Duel.objects
        .filter(winner_id__in=ids)
        .values('winner_id')
        .annotate(cnt=Count('id'))
    )
    for row in duel_counts:
        uid = row['winner_id']
        xp_by_user[uid] = xp_by_user.get(uid, 0) + row['cnt'] * 30

    out = {}
    for sid in ids:
        total_xp = xp_by_user.get(sid, 0)
        lvl, _min, title = LEVELS[_level_index_for_xp(total_xp)]
        out[sid] = {
            'xp': total_xp,
            'level': lvl,
            'level_title': title,
        }
    return out


def gamification_summary(user) -> dict:
    """Сводка по XP, уровню, серии и 14-дневной активности ученика."""
    from tests.models import TestSession

    rows = list(
        TestSession.objects.filter(student=user, is_completed=True)
        .values(
            'mode', 'is_ent', 'correct_answers', 'total_questions',
            'score_percent', 'subject__slug', 'completed_at', 'started_at',
        )
    )

    now = timezone.now()
    today = timezone.localdate()
    week_ago = now - timedelta(days=7)

    sessions_xp = 0
    weekly_xp = 0
    day_counts = {}

    for r in rows:
        xp = session_xp(r)
        sessions_xp += xp
        ts = r.get('completed_at') or r.get('started_at')
        if ts:
            if ts >= week_ago:
                weekly_xp += xp
            d = timezone.localtime(ts).date()
            day_counts[d] = day_counts.get(d, 0) + 1

    ach_xp = UserAchievement.objects.filter(user=user).count() * 40
    duel_xp = user.duels_won.count() * 30
    total_xp = sessions_xp + ach_xp + duel_xp

    cur_idx = _level_index_for_xp(total_xp)
    cur_lvl, cur_min, cur_title = LEVELS[cur_idx]
    next_entry = LEVELS[cur_idx + 1] if cur_idx + 1 < len(LEVELS) else None
    if next_entry:
        next_lvl, next_min, next_title = next_entry
        level_xp = total_xp - cur_min
        next_level_xp = next_min - cur_min
        xp_to_next = max(0, next_min - total_xp)
        progress_percent = min(100, round(level_xp / max(next_level_xp, 1) * 100))
    else:
        next_lvl, next_title = None, None
        level_xp = total_xp - cur_min
        next_level_xp = 0
        xp_to_next = 0
        progress_percent = 100

    activity_14d = []
    for offset in range(13, -1, -1):
        d = today - timedelta(days=offset)
        cnt = day_counts.get(d, 0)
        activity_14d.append({
            'date': d.isoformat(),
            'day': WEEKDAYS_RU[d.weekday()],
            'count': cnt,
            'active': cnt > 0,
            'is_today': d == today,
        })

    today_tests = day_counts.get(today, 0)

    return {
        'xp': total_xp,
        'weekly_xp': weekly_xp,
        'level': cur_lvl,
        'title': cur_title,
        'next_level': next_lvl,
        'next_title': next_title,
        'level_xp': level_xp,
        'next_level_xp': next_level_xp,
        'xp_to_next': xp_to_next,
        'progress_percent': progress_percent,
        'streak': get_streak(user),
        'today_tests': today_tests,
        'daily_goal_done': today_tests >= 1,
        'activity_14d': activity_14d,
    }


def _earned_codes(user):
    """Список кодов достижений, заслуженных пользователем сейчас."""
    from tests.models import TestSession

    completed = TestSession.objects.filter(student=user, is_completed=True)

    codes = []
    total = completed.count()
    if total >= 1:
        codes.append('first_test')
    if completed.filter(subject__slug__in=TRIAL_SLUGS).exclude(mode='mistakes').exists():
        codes.append('trial_done')
    if total >= 10:
        codes.append('tests_10')
    if total >= 50:
        codes.append('tests_50')
    if completed.filter(total_questions__gte=5, score_percent=100).exists():
        codes.append('perfect_run')
    if completed.filter(Q(is_ent=True) | Q(subject__slug__in=ENT_TRIAL_SLUGS)).exclude(mode='mistakes').exists():
        codes.append('ent_warrior')
    if completed.filter(mode='mistakes').exists():
        codes.append('mistakes_crusher')
    if completed.filter(mode='rush', correct_answers__gte=25).exists():
        codes.append('rush_master')
    if user.duels_won.exists():
        codes.append('duel_winner')
    if get_streak(user)['best'] >= 7:
        codes.append('streak_7')

    # Мастер предмета: avg ≥ 90% при 5+ тестах
    subj = (
        completed.values('subject')
        .annotate(c=Count('id'), avg=Avg('score_percent'))
        .filter(c__gte=5, avg__gte=90)
    )
    if subj.exists():
        codes.append('subject_master')

    return codes


def check_achievements(user):
    """Начисляет заслуженные достижения. Возвращает список новых кодов."""
    newly = []
    for code in _earned_codes(user):
        _, created = UserAchievement.objects.get_or_create(user=user, code=code)
        if created:
            newly.append(code)
    return newly


def achievements_payload(user):
    """Данные для эндпоинта: все достижения + серия дней + уровень XP."""
    unlocked = {ua.code: ua.unlocked_at for ua in user.achievements.all()}
    items = []
    for a in ACHIEVEMENTS:
        at = unlocked.get(a['code'])
        items.append({
            'code': a['code'],
            'icon': a['icon'],
            'title': a['title'],
            'description': a['description'],
            'unlocked': at is not None,
            'unlocked_at': at.strftime('%d.%m.%Y') if at else None,
        })
    items.sort(key=lambda x: (not x['unlocked'],))
    streak = get_streak(user)
    return {
        'achievements': items,
        'unlocked_count': sum(1 for i in items if i['unlocked']),
        'total_count': len(items),
        'streak': streak,
        'level_info': gamification_summary(user),
    }


def resolve_duel(duel):
    """Определяет победителя, если обе сессии дуэли завершены."""
    from .models import Duel

    if duel.status != 'active':
        return False
    cs, os_ = duel.challenger_session, duel.opponent_session
    if not cs or not os_ or not cs.is_completed or not os_.is_completed:
        return False

    if cs.earned_points > os_.earned_points:
        duel.winner = duel.challenger
    elif os_.earned_points > cs.earned_points:
        duel.winner = duel.opponent
    else:
        duel.is_draw = True
    duel.status = 'completed'
    duel.completed_at = timezone.now()
    duel.save()

    if duel.winner:
        check_achievements(duel.winner)
    return True


def resolve_user_duels(user):
    """Лениво завершает активные дуэли пользователя (вызов после финиша теста)."""
    from .models import Duel

    duels = Duel.objects.filter(status='active') & (
        Duel.objects.filter(challenger=user) | Duel.objects.filter(opponent=user)
    )
    for duel in duels:
        resolve_duel(duel)


def expire_stale_duels():
    """Помечает истёкшие ожидающие дуэли (старше DUEL_EXPIRE_DAYS дней)."""
    from .models import Duel

    deadline = timezone.now() - timedelta(days=DUEL_EXPIRE_DAYS)
    Duel.objects.filter(status='pending', created_at__lt=deadline).update(status='expired')
