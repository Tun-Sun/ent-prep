from rest_framework import status
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from django.conf import settings
from django.db.models import Avg, Count, Max, Prefetch, Q, Sum
from django.db.models import Case, When, F, FloatField
from django.db.models.functions import TruncDate
from django.http import HttpResponse
from django.utils import timezone
from datetime import date, timedelta

from core.tracks import available_tracks
from users.models import SystemSetting, User
from subjects import sso
from subjects.models import Subject, Question, Assignment, AssignmentSubmission, AssignmentAnswer
from subjects.permissions import IsTeacherOrAdmin
from tests.models import TestSession, TestSectionResult, AnswerRecord


# Деактивированный ученик остаётся в базе и в истории, но в общих списках
# тренера ему не место: снятый доступ — это не «ещё один ученик». Показываем
# его только по явному фильтру, чтобы при возврате было легко найти.
def _filter_student_status(qs, status, field='is_active'):
    """Оставить в выборке активных, деактивированных или всех.

    `active` — поведение по умолчанию для любого списка учеников. Опечатка или
    пустой параметр не должны внезапно показывать деактивированных, поэтому
    всё, кроме `inactive`/`all`, считается `active`.
    """
    if status == 'all':
        return qs
    return qs.filter(**{field: status != 'inactive'})


class StudentDashboardView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from gamification.services import check_achievements, gamification_summary
        from subjects.trial_hub import build_trials_payload
        from subjects.trial_variants import TRIAL_SLUGS
        from tests.access import can_take_subject
        from tests.result_analytics import compute_scaled_score_fast

        student = request.user
        completed_sessions = TestSession.objects.filter(
            student=student, is_completed=True
        ).select_related('subject')

        total_tests = completed_sessions.count()
        agg = completed_sessions.aggregate(
            avg=Avg('score_percent'),
            best=Max('score_percent'),
            total_q=Sum('total_questions'),
        )
        avg_score = agg['avg'] or 0
        best_score = round(agg['best'] or 0, 1)
        total_questions_answered = agg['total_q'] or 0

        # Прогресс по каждому предмету (только выбранные + обязательные)
        profile_ids = student.profile_subjects.values_list('id', flat=True)
        # Скрытый предмет исчезает и из «Прогресса», даже если тесты в нём уже были:
        # иначе снятая с платформы галочка оставляла бы его в ученическом кабинете.
        all_subjects = Subject.objects.filter(is_visible=True)
        if profile_ids:
            subjects = all_subjects.filter(
                Q(subject_type='mandatory') | Q(id__in=profile_ids)
            )
        else:
            subjects = all_subjects
        subject_progress = []
        for subj in subjects:
            sessions = completed_sessions.filter(subject=subj)
            count = sessions.count()
            if count == 0:
                continue
            avg = sessions.aggregate(avg=Avg('score_percent'))['avg'] or 0
            best = sessions.aggregate(best=Max('score_percent'))['best'] or 0
            last_score = sessions.first().score_percent if sessions.exists() else None
            subject_progress.append({
                'id': subj.id,
                'name': subj.name,
                'icon': subj.icon,
                'tests_taken': count,
                'avg_score': round(avg, 1),
                'best_score': round(best, 1),
                'last_score': round(last_score, 1) if last_score else None,
            })

        # Последние 10 тестов для графика
        recent = list(completed_sessions.prefetch_related('section_results__subject')[:10])
        # У Question Rush / дуэли предмета нет: раньше `s.subject.name` падал
        # с AttributeError и весь кабинет показывал «Не удалось загрузить данные».
        mode_labels = {'rush': 'Question Rush', 'duel': 'Дуэль', 'mistakes': 'Работа над ошибками'}
        chart_data = []
        for s in reversed(recent):
            scaled = compute_scaled_score_fast(s, list(s.section_results.all()))
            chart_data.append({
                'id': s.id,
                'mode': s.mode,
                'date': s.started_at.strftime('%d.%m'),
                'subject': s.subject.name if s.subject else mode_labels.get(s.mode, 'Тренировка'),
                'score': s.score_percent,
                'scaled_score': scaled[0] if scaled else None,
                'scaled_max': scaled[1] if scaled else None,
            })

        check_achievements(student)
        gamification = gamification_summary(student)
        exam_countdown = _exam_countdown_for(student)

        now = timezone.now()
        active_session = None
        incomplete = list(
            TestSession.objects.filter(
                student=student, is_completed=False,
                mode='standard', is_ent=False, subject__isnull=False,
            )
            .select_related('subject')
            .order_by('-started_at', '-id')[:5]
        )
        for s in incomplete:
            if s.started_at + timedelta(seconds=s.time_limit) <= now:
                continue
            if TestSession.objects.filter(
                student=student, subject_id=s.subject_id,
                mode='standard', started_at__gt=s.started_at,
            ).exists():
                continue
            if not s.session_questions.exists():
                continue
            if not can_take_subject(student, s.subject):
                continue
            slug = s.subject.slug or ''
            active_session = {
                'id': s.id,
                'subject_id': s.subject_id,
                'subject_name': s.subject.name,
                'subject_slug': slug,
                'is_ent_trial': slug.startswith('ent-'),
                'is_trial': slug in TRIAL_SLUGS,
                'answered_count': s.answers.count(),
                'total_questions': s.total_questions,
                'expires_at': (s.started_at + timedelta(seconds=s.time_limit)).isoformat(),
                'server_now': now.isoformat(),
            }
            break

        lm = (
            TestSession.objects
            .filter(student=student, is_completed=True)
            .exclude(mode='mistakes')
            .filter(total_questions__gt=F('correct_answers'))
            .select_related('subject')
            .order_by('-completed_at', '-id')
            .first()
        )
        last_mistakes = None
        if lm:
            lm_title = (
                lm.subject.name if lm.subject
                else ('Симуляция ЕНТ' if lm.is_ent else mode_labels.get(lm.mode, 'Тест'))
            )
            last_mistakes = {
                'session_id': lm.id,
                'title': lm_title,
                'mistakes_count': max(0, lm.total_questions - lm.correct_answers),
                'score_percent': round(lm.score_percent, 1),
                'completed_at': (lm.completed_at or lm.started_at).isoformat(),
            }

        tracks = available_tracks(student)
        is_non_student = getattr(student, 'role', '') != 'student'
        ent_forecast = _ent_forecast_for(student) if (is_non_student or 'ent' in tracks) else None
        nuet_forecast = _nuet_forecast_for(student) if (is_non_student or 'nuet' in tracks) else None
        trials = build_trials_payload(student)

        return Response({
            'total_tests': total_tests,
            'avg_score': round(avg_score, 1),
            'best_score': best_score,
            'total_questions_answered': total_questions_answered,
            'subject_progress': subject_progress,
            'recent_tests': chart_data,
            'gamification': gamification,
            'exam_countdown': exam_countdown,
            'target_score': getattr(student, 'target_score', None),
            'default_target': 170 if getattr(student, 'track', '') == 'nuet' else 110,
            'ent_forecast': ent_forecast,
            'nuet_forecast': nuet_forecast,
            'active_session': active_session,
            'last_mistakes': last_mistakes,
            'trials': trials,
        })


class TeacherDashboardView(APIView):
    permission_classes = [IsAuthenticated]

    # Предметы по умолчанию, пока тренер сам ничего не выбрал: платформа выросла из
    # тренажёра ЕНТ, и 15 предметов ЕНТ в его кабинете — это шум.
    DEFAULT_SUBJECT_SLUGS = ('math', 'physics', 'informatics', 'chemistry', 'geography')
    # сдача считается сданной в обоих состояниях: «проверено» — это тоже сданное
    SENT_STATES = ('submitted', 'reviewed')

    def get(self, request):
        if request.user.role not in ('teacher', 'admin'):
            return Response({'error': 'Доступ только для учителей'}, status=403)

        period = request.query_params.get('period', 'all')
        subject_id = request.query_params.get('subject_id')

        now = timezone.now()
        if period == 'week':
            start = now - timedelta(days=7)
        elif period == 'month':
            start = now - timedelta(days=30)
        else:
            start = None

        students = _filter_student_status(User.objects.filter(role='student'), 'active')
        total_students = students.count()

        completed = TestSession.objects.filter(is_completed=True, student__is_active=True)
        total_tests = completed.count()
        avg_score = completed.aggregate(avg=Avg('score_percent'))['avg'] or 0

        # Свои уроки тренера; админ смотрит все, как на остальных его экранах
        lesson_filter = Q(status='active')
        if request.user.role != 'admin':
            lesson_filter &= Q(teacher=request.user)
        lessons = Assignment.objects.filter(lesson_filter).select_related('subject') \
            .order_by('-published_at')
        lesson_ids = list(lessons.values_list('id', flat=True))

        # Очередь ручной проверки: сколько ответов ждут вердикта именно по этим урокам
        pending_review = AssignmentAnswer.objects.filter(
            verdict='pending_review', submission__assignment_id__in=lesson_ids).count()

        lesson_stats = lessons.annotate(
            # считаем людей, а не строки сдачи: ученик, сдавший два блока урока,
            # для тренера — один сдавший, а не «2 из 1»
            submitted_count=Count('submissions__student',
                                  filter=Q(submissions__state__in=self.SENT_STATES),
                                  distinct=True),
            assigned_count=Count('students', distinct=True),
        )
        lesson_data = [
            {
                'id': a.id,
                'title': a.title,
                'subject_id': a.subject_id,
                'subject_name': a.subject.name,
                'due_at': a.due_at,
                'assigned_count': a.assigned_count,
                'submitted_count': a.submitted_count,
                # подпись урока: без неё ссылка для GetCourse заведомо не работает,
                # и экран честко гасит «Скопировать ссылку урока»
                'lesson_token': sso.make_lesson_token(settings.GC_SSO_SECRET, a.id),
            }
            for a in lesson_stats
        ]

        # Книжный банк RU/KK: сколько задач оцифровано из книг на обоих языках
        bank_rows = (Question.objects.filter(source_type='book_scan')
                     .values('language').annotate(count=Count('id')))
        book_bank = {r['language'] or 'ru': r['count'] for r in bank_rows}

        # Уроки и банк по каждому предмету — по ним дашборд и решает, показывать
        # предмет или это пустая позиция-призрак
        lessons_by_subject = {}
        for row in lesson_data:
            lessons_by_subject[row['subject_id']] = lessons_by_subject.get(row['subject_id'], 0) + 1
        bank_by_subject = {
            r['topic__subject_id']: r['count']
            for r in Question.objects.filter(source_type='book_scan')
            .values('topic__subject_id').annotate(count=Count('id'))
        }

        # Топ учеников — по умолчанию только выбранные учителем предметы
        dashboard_ids = request.user.dashboard_subjects.values_list('id', flat=True)
        session_filter = Q(test_sessions__is_completed=True)
        if start:
            session_filter &= Q(test_sessions__started_at__gte=start)
        if subject_id:
            session_filter &= Q(test_sessions__subject_id=subject_id)
        elif dashboard_ids:
            session_filter &= Q(test_sessions__subject_id__in=dashboard_ids)

        top_students = students.annotate(
            test_count=Count('test_sessions', filter=session_filter),
            avg_score=Avg('test_sessions__score_percent', filter=session_filter),
        ).filter(test_count__gt=0).order_by('-avg_score')[:50]

        top_data = [
            {
                'id': s.id,
                'username': s.username,
                'full_name': s.full_name,
                'avg_score': round(s.avg_score or 0, 1),
                'test_count': s.test_count,
            }
            for s in top_students
        ]

        # Фильтр по выбранным предметам; без выбора — профильные, а не весь список ЕНТ
        selected = request.user.dashboard_subjects.all()
        subjects_qs = (selected if selected.exists()
                       else Subject.objects.filter(slug__in=self.DEFAULT_SUBJECT_SLUGS))

        # Средний балл по предметам
        subject_stats = subjects_qs.annotate(
            avg_score=Avg('test_sessions__score_percent', filter=Q(
                test_sessions__is_completed=True, test_sessions__student__is_active=True)),
            test_count=Count('test_sessions', filter=Q(
                test_sessions__is_completed=True, test_sessions__student__is_active=True)),
        )

        subject_data = [
            {
                'id': s.id,
                'name': s.name,
                'icon': s.icon,
                'avg_score': round(s.avg_score or 0, 1),
                'test_count': s.test_count,
                'lesson_count': lessons_by_subject.get(s.id, 0),
                'bank_count': bank_by_subject.get(s.id, 0),
            }
            for s in subject_stats
            # предмет без уроков, без банка и без сданных тестов в кабинете не нужен
            if lessons_by_subject.get(s.id, 0) or bank_by_subject.get(s.id, 0) or s.test_count
        ]

        return Response({
            'total_students': total_students,
            'total_tests': total_tests,
            'avg_score': round(avg_score, 1),
            'top_students': top_data,
            'subject_stats': subject_data,
            'dashboard_subject_ids': list(selected.values_list('id', flat=True)),
            'pending_review': pending_review,
            'active_lessons': lesson_data,
            'active_lesson_count': len(lesson_data),
            'book_bank': {'ru': book_bank.get('ru', 0), 'kk': book_bank.get('kk', 0)},
        })


class TeacherStudentsView(APIView):
    permission_classes = [IsAuthenticated, IsTeacherOrAdmin]

    def get(self, request):
        # Filters
        group_id = request.query_params.get('group_id')
        subject_id = request.query_params.get('subject_id')
        date_from = request.query_params.get('date_from')
        date_to = request.query_params.get('date_to')
        grade = request.query_params.get('grade')
        track = request.query_params.get('track')
        status_param = request.query_params.get('status', 'active')

        # Base student query: деактивированные не висят в общем журнале,
        # но остаются доступны отдельным фильтром.
        students = _filter_student_status(User.objects.filter(role='student'), status_param)

        # Класс 5–11: журнал тренера покрывает всю школу, а не только 11-й
        if grade:
            try:
                students = students.filter(grade=int(grade))
            except (TypeError, ValueError):
                return Response({'error': 'Класс — число от 5 до 11'}, status=400)

        # Трек: тренеру нужен срез «школа / ЕНТ / NUET», а не все ученики сразу
        if track:
            if track not in ('school', 'ent', 'nuet'):
                return Response({'error': 'Такого трека нет: school / ent / nuet'}, status=400)
            students = students.filter(track=track)

        # Filter by group membership
        if group_id:
            students = students.filter(student_groups__id=group_id)

        # Annotate with overall stats (may be further filtered by session filters)
        session_filter = Q(test_sessions__is_completed=True)
        if subject_id:
            session_filter &= Q(test_sessions__subject_id=subject_id)
        if date_from:
            session_filter &= Q(test_sessions__started_at__date__gte=date_from)
        if date_to:
            session_filter &= Q(test_sessions__started_at__date__lte=date_to)

        student_sessions = TestSession.objects.filter(
            is_completed=True
        ).select_related('subject')
        if subject_id:
            student_sessions = student_sessions.filter(subject_id=subject_id)
        if date_from:
            student_sessions = student_sessions.filter(started_at__date__gte=date_from)
        if date_to:
            student_sessions = student_sessions.filter(started_at__date__lte=date_to)

        students = students.annotate(
            total_tests=Count('test_sessions', filter=session_filter),
            avg_score=Avg('test_sessions__score_percent', filter=session_filter),
        ).prefetch_related(
            Prefetch('test_sessions', queryset=student_sessions, to_attr='filtered_sessions'),
            'student_groups',
            'profile_subjects',
        ).order_by('-avg_score')

        data = []
        for s in students:
            by_subject = {}
            for sess in s.filtered_sessions:
                if not sess.subject:
                    continue
                if sess.subject.name not in by_subject:
                    by_subject[sess.subject.name] = []
                by_subject[sess.subject.name].append(sess.score_percent)

            subject_progress = {
                name: round(sum(scores) / len(scores), 1)
                for name, scores in by_subject.items()
            }

            groups_info = [{'id': group.id, 'name': group.name} for group in s.student_groups.all()]

            data.append({
                'id': s.id,
                'username': s.username,
                'full_name': s.full_name,
                'school': s.school,
                'grade': s.grade,
                'track': s.track or '',
                'is_active': s.is_active,
                'extra_tracks': s.extra_tracks or [],
                'total_tests': s.total_tests,
                'avg_score': round(s.avg_score or 0, 1),
                'subject_progress': subject_progress,
                'groups': groups_info,
                'profile_subjects': [subject.id for subject in s.profile_subjects.all()],
            })

        return Response(data)


class TeacherAnalyticsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if request.user.role not in ('teacher', 'admin'):
            return Response({'error': 'Доступ только для учителей'}, status=403)
        return self._analytics_response(request)

    def _analytics_response(self, request):
        qs = self._filtered_queryset(request)

        # Общий средний балл
        agg = qs.aggregate(avg=Avg('score_percent'))
        avg_score = round(agg['avg'] or 0, 1)

        # Результаты (с пагинацией)
        page = int(request.query_params.get('page', 1))
        page_size = int(request.query_params.get('page_size', 20))
        total_count = qs.count()
        start = (page - 1) * page_size
        end = start + page_size

        results = []
        for s in qs[start:end].select_related('student', 'subject'):
            results.append({
                'id': s.id,
                'timestamp': s.started_at.strftime('%Y-%m-%d %H:%M'),
                'group': None,
                'subject': s.subject.name if s.subject else '',
                'student_name': s.student.full_name or s.student.username,
                'score': s.earned_points,
                'max_score': s.total_points,
                'score_percent': s.score_percent,
                'is_ent': s.is_ent,
                'ent_question_count': s.subject.ent_question_count if s.subject else None,
                'ent_max_score': s.subject.ent_max_score if s.subject else None,
                'ent_threshold': s.subject.ent_threshold if s.subject else None,
            })

        # Ежедневная статистика (для графика)
        daily = qs.annotate(
            date=TruncDate('started_at')
        ).values('date').annotate(
            count=Count('id'),
            avg_score=Avg('score_percent'),
            max_score=Max('score_percent'),
        ).order_by('date')

        daily_data = [
            {
                'date': d['date'].strftime('%d.%m') if d['date'] else '',
                'count': d['count'],
                'avg_score': round(d['avg_score'] or 0, 1),
                'max_score': round(d['max_score'] or 0, 1),
            }
            for d in daily
        ]

        # Распределение по предметам (для круговой диаграммы)
        subject_dist = qs.values('subject__id', 'subject__name', 'subject__slug').annotate(
            count=Count('id'),
            avg_score=Avg('score_percent'),
        ).order_by('-count')

        total = sum(d['count'] for d in subject_dist) or 1
        subject_qs = Subject.objects.all()
        ent_map = {s.slug: s for s in subject_qs}
        subject_data = []
        for d in subject_dist:
            slug = d.get('subject__slug')
            info = ent_map.get(slug)
            subject_data.append({
                'id': d['subject__id'],
                'name': d['subject__name'] or 'Без предмета',
                'count': d['count'],
                'percentage': round(d['count'] / total * 100, 1),
                'avg_score': round(d['avg_score'] or 0, 1),
                'ent_question_count': info.ent_question_count if info else None,
                'ent_max_score': info.ent_max_score if info else None,
                'ent_threshold': info.ent_threshold if info else None,
            })

        # Средний балл по каждому предмету
        subject_avgs = dict(
            qs.values('subject__slug', 'subject__name').annotate(
                avg=Avg('score_percent')
            ).values_list('subject__slug', 'avg')
        )

        # Ниже/выше среднего — сравниваем со средним баллом по предмету
        below = []
        above = []
        for s in qs.select_related('student', 'subject'):
            slug = s.subject.slug if s.subject else None
            subj_avg = subject_avgs.get(slug, avg_score)
            item = {
                'id': s.id,
                'timestamp': s.started_at.strftime('%Y-%m-%d %H:%M'),
                'group': None,
                'subject': s.subject.name if s.subject else '',
                'student_name': s.student.full_name or s.student.username,
                'score': s.earned_points,
                'max_score': s.total_points,
            }
            if s.score_percent < subj_avg:
                below.append(item)
            else:
                above.append(item)

        unique_students = qs.values('student').distinct().count()

        return Response({
            'results': results,
            'total_count': total_count,
            'unique_students': unique_students,
            'page': page,
            'page_size': page_size,
            'daily_stats': daily_data,
            'subject_distribution': subject_data,
            'average_score': avg_score,
            'below_average': below[:50],
            'above_average': above[:50],
        })

    def _filtered_queryset(self, request):
        qs = TestSession.objects.filter(is_completed=True)

        date_from = request.query_params.get('date_from')
        date_to = request.query_params.get('date_to')
        group_id = request.query_params.get('group_id')
        subject_id = request.query_params.get('subject_id')
        student_id = request.query_params.get('student_id')
        status_param = request.query_params.get('status', 'active')

        # Результаты деактивированных не должны попадать в общую аналитику:
        # их видно только отдельным фильтром «Деактивированные».
        qs = _filter_student_status(qs, status_param, field='student__is_active')

        if date_from:
            qs = qs.filter(started_at__date__gte=date_from)
        if date_to:
            qs = qs.filter(started_at__date__lte=date_to)
        if subject_id:
            qs = qs.filter(subject_id=subject_id)
        if student_id:
            qs = qs.filter(student_id=student_id)
        if group_id:
            from users.models import StudyGroup
            try:
                group = StudyGroup.objects.get(id=group_id)
                qs = qs.filter(student_id__in=group.students.values_list('id', flat=True))
            except StudyGroup.DoesNotExist:
                pass

        return qs


class LeaderboardView(APIView):
    """Оптимизированный рейтинг учеников по трекам, группам, периоду и предметам (без N+1)."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from datetime import timedelta
        from django.db.models import Avg, Count, Max
        from django.utils import timezone
        from gamification.services import bulk_xp_and_levels
        from subjects.trial_variants import TRIAL_SLUGS
        from users.models import User

        period = request.query_params.get('period', 'all')
        subject_id = request.query_params.get('subject_id')
        track = request.query_params.get('track', 'all')
        scope = request.query_params.get('scope', 'all')
        mode = request.query_params.get('mode', 'all')

        # Выпадающий список ученику уже отфильтрован сервером, но `?subject_id=`
        # приходит из запроса: таблицу лидеров по снятому предмету не отдаём.
        if subject_id and getattr(request.user, 'role', '') == 'student':
            if not Subject.objects.filter(pk=subject_id, is_visible=True).exists():
                return Response({'error': 'Этот предмет сейчас недоступен'},
                                status=status.HTTP_403_FORBIDDEN)

        sessions = (
            TestSession.objects
            .filter(is_completed=True, student__role='student', student__is_active=True)
            .exclude(mode='mistakes')
        )

        now = timezone.now()
        if period == 'week':
            start = now - timedelta(days=7)
            sessions = sessions.filter(
                Q(completed_at__gte=start) | Q(completed_at__isnull=True, started_at__gte=start)
            )
        elif period == 'month':
            start = now - timedelta(days=30)
            sessions = sessions.filter(
                Q(completed_at__gte=start) | Q(completed_at__isnull=True, started_at__gte=start)
            )

        if subject_id:
            sessions = sessions.filter(subject_id=subject_id)

        if track in ('ent', 'nuet'):
            sessions = sessions.filter(student__track=track)

        if mode == 'trials':
            sessions = sessions.filter(Q(is_ent=True) | Q(subject__slug__in=TRIAL_SLUGS))

        if scope == 'group':
            classmate_ids = set(
                User.objects.filter(
                    Q(student_groups__students=request.user)
                    | Q(student_groups__teacher=request.user)
                ).values_list('id', flat=True)
            )
            classmate_ids.add(request.user.id)
            sessions = sessions.filter(student_id__in=classmate_ids)

        agg_rows = list(
            sessions
            .values(
                'student_id',
                'student__username',
                'student__full_name',
                'student__track',
            )
            .annotate(
                tests_taken=Count('id'),
                avg_score=Avg('score_percent'),
                best_score=Max('score_percent'),
            )
            .order_by('-avg_score', '-tests_taken', 'student_id')[:100]
        )

        xp_map = bulk_xp_and_levels([r['student_id'] for r in agg_rows])
        rankings = []
        for idx, r in enumerate(agg_rows, start=1):
            sid = r['student_id']
            xp_info = xp_map.get(sid, {'xp': 0, 'level': 1, 'level_title': 'Новичок'})
            rankings.append({
                'id': sid,
                'rank': idx,
                'username': r['student__username'],
                'full_name': r['student__full_name'] or r['student__username'],
                'track': r['student__track'] or '',
                'tests_taken': r['tests_taken'],
                'avg_score': round(r['avg_score'] or 0, 1),
                'best_score': round(r['best_score'] or 0, 1),
                'xp': xp_info['xp'],
                'level': xp_info['level'],
                'level_title': xp_info['level_title'],
                'is_me': sid == request.user.id,
            })
        return Response(rankings)


class DashboardSubjectsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if request.user.role not in ('teacher', 'admin'):
            return Response({'error': 'Доступ только для учителей'}, status=403)
        selected = request.user.dashboard_subjects.all()
        all_subjects = Subject.objects.filter(is_visible=True)
        data = [
            {
                'id': s.id,
                'name': s.name,
                'icon': s.icon,
                'selected': selected.filter(id=s.id).exists(),
            }
            for s in all_subjects
        ]
        return Response(data)

    def put(self, request):
        if request.user.role not in ('teacher', 'admin'):
            return Response({'error': 'Доступ только для учителей'}, status=403)
        subject_ids = request.data.get('subject_ids', [])
        subjects = Subject.objects.filter(id__in=subject_ids)
        request.user.dashboard_subjects.set(subjects)
        return Response({'dashboard_subject_ids': list(subjects.values_list('id', flat=True))})


# ─── Слабые темы ──────────────────────────────────────────────────────────

def _student_subjects(student):
    subjects = Subject.objects.filter(is_visible=True)
    profile_ids = list(student.profile_subjects.values_list('id', flat=True))
    if profile_ids:
        subjects = subjects.filter(Q(subject_type='mandatory') | Q(id__in=profile_ids))
    return subjects


from subjects.taxonomy import normalize_legacy_topic_name, _TRIAL_TOPIC_PLACEHOLDERS


def _weak_topics_for(student, limit=10, min_answers=3, max_accuracy=50.0):
    """Темы с точностью ниже порога, отсортированные по худшей точности."""
    subjects = _student_subjects(student)
    rows = (
        AnswerRecord.objects
        .filter(
            session__student=student,
            session__is_completed=True,
            session__is_ent=False,
            question__topic__subject__in=subjects,
        )
        .values(
            'question__topic_id',
            'question__topic__name',
            'question__subtopic',
            'question__topic__subject_id',
            'question__topic__subject__name',
            'question__topic__subject__icon',
        )
        .annotate(
            total=Count('id'),
            correct=Sum(Case(When(is_correct=True, then=1), default=0)),
        )
    )
    merged = {}
    for r in rows:
        sub = (r['question__subtopic'] or '').strip()
        if sub:
            topic_label = sub
        else:
            raw_t = (r['question__topic__name'] or '').strip()
            if not raw_t or raw_t.casefold() in _TRIAL_TOPIC_PLACEHOLDERS:
                continue
            topic_label = normalize_legacy_topic_name(raw_t)

        key = (r['question__topic__subject_id'], topic_label)
        bucket = merged.get(key)
        if bucket is None:
            merged[key] = {
                'topic_id': r['question__topic_id'],
                'topic': topic_label,
                'subject_id': r['question__topic__subject_id'],
                'subject': r['question__topic__subject__name'],
                'icon': r['question__topic__subject__icon'],
                'total': r['total'],
                'correct': r['correct'] or 0,
            }
        else:
            bucket['total'] += r['total']
            bucket['correct'] += (r['correct'] or 0)

    topics = []
    for t in merged.values():
        if t['total'] < min_answers:
            continue
        accuracy = round(t['correct'] / t['total'] * 100, 1)
        if accuracy < max_accuracy:
            topics.append({**t, 'accuracy': accuracy})
    topics.sort(key=lambda t: (t['accuracy'], -t['total']))
    return topics[:limit]


class WeakTopicsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        topics = _weak_topics_for(request.user, limit=int(request.query_params.get('limit', 10)))
        by_subject = {}
        for t in topics:
            key = (t['subject_id'], t['subject'], t['icon'])
            by_subject.setdefault(key, []).append(t)
        grouped = [
            {
                'subject_id': key[0],
                'subject': key[1],
                'icon': key[2],
                'topics': [
                    {'topic_id': t['topic_id'], 'topic': t['topic'],
                     'accuracy': t['accuracy'], 'total': t['total']}
                    for t in items
                ],
                'topic_ids': [t['topic_id'] for t in items],
            }
            for key, items in by_subject.items()
        ]
        return Response({'groups': grouped})


# ─── Прогноз балла ЕНТ ────────────────────────────────────────────────────

def _exam_countdown_for(student):
    """Динамический отсчёт дней до ЕНТ или NUET из SystemSetting."""
    if getattr(student, 'role', '') == 'student':
        if getattr(student, 'track', None) == 'nuet':
            exam = 'nuet'
        elif 'ent' in available_tracks(student):
            exam = 'ent'
        else:
            exam = None
    else:
        exam = 'ent'

    if not exam:
        return None

    today = timezone.localdate()
    raw = SystemSetting.objects.filter(key=f'{exam}_exam_date').values_list('value', flat=True).first()
    target_date = None
    if raw:
        try:
            target_date = date.fromisoformat(raw.strip())
        except ValueError:
            target_date = None

    if target_date is None:
        month, day = (5, 16) if exam == 'ent' else (2, 22)
        target_date = date(today.year, month, day)
        if target_date <= today:
            target_date = date(today.year + 1, month, day)

    return {
        'exam': exam,
        'label': 'до ЕНТ' if exam == 'ent' else 'до NUET',
        'date': target_date.isoformat(),
        'days_left': max(0, (target_date - today).days),
    }


def _ent_forecast_for(student):
    """Прогноз по шкале ЕНТ (полная симуляция /140) + честные баллы пробников ЕНТ."""
    from subjects.trial_variants import ENT_TRIAL_SLUGS, TRIAL_SLUGS
    from tests.result_analytics import (
        _build_grant_preview,
        _fmt_num,
        _is_full_ent_session,
        _partial_ent_trial_score,
        _session_short_label,
        resolve_effective_sections,
    )

    ent_sessions = (
        TestSession.objects
        .filter(student=student, is_completed=True)
        .filter(Q(is_ent=True) | Q(subject__slug__in=ENT_TRIAL_SLUGS))
        .exclude(mode='mistakes')
        .select_related('subject')
        .prefetch_related('section_results__subject')
        .order_by('completed_at')
    )

    SECTION_MAX = {'history': 20.0, 'reading': 10.0, 'math_lit': 10.0}

    history = []
    sessions_with_data = []
    resolved_by_id = {}
    has_full_ent = False
    trial_entries = []

    for s in ent_sessions:
        srs = resolve_effective_sections(s, list(s.section_results.all()))
        total = 0.0
        has_data = False
        for sr in srs:
            if sr.points_max and sr.points_max > 0:
                if sr.section in SECTION_MAX:
                    scale = SECTION_MAX[sr.section]
                elif sr.section.startswith('profile'):
                    if sr.subject and sr.subject.slug not in TRIAL_SLUGS:
                        scale = float(sr.subject.ent_max_score)
                    else:
                        scale = 50.0
                else:
                    continue
                total += float(sr.points_earned) / float(sr.points_max) * scale
                has_data = True
        if has_data:
            history.append(round(total, 1))
            sessions_with_data.append(s)
            resolved_by_id[s.id] = srs
            if _is_full_ent_session(s, srs):
                has_full_ent = True
            earned, max_pts, *_ = _partial_ent_trial_score(s, srs)
            pct = round(earned / max_pts * 100, 1) if max_pts > 0 else round(s.score_percent, 1)
            dt_str = s.completed_at.strftime('%d.%m') if s.completed_at else s.started_at.strftime('%d.%m')
            trial_entries.append({
                'date': dt_str,
                'label': _session_short_label(s),
                'score_percent': pct,
                'earned': _fmt_num(earned),
                'max': _fmt_num(max_pts),
                'session_id': s.id,
            })

    result = {
        'has_ent_sessions': bool(history),
        'is_full_ent': has_full_ent,
        'max_score': 140,
        'history': [],
        'score': None,
        'best_score': None,
        'trend': None,
        'sections': [],
        'grant_preview': None,
        'trial_avg_percent': None,
        'trial_history': [],
        'trial_sections': [],
    }

    if history:
        dates = [
            s.completed_at.strftime('%d.%m') if s.completed_at else s.started_at.strftime('%d.%m')
            for s in sessions_with_data
        ]
        result['history'] = [
            {'date': d, 'label': _session_short_label(s), 'score': h, 'session_id': s.id}
            for d, s, h in zip(dates, sessions_with_data, history)
        ]
        result['trial_history'] = trial_entries
        if len(history) >= 4:
            recent, prev = history[-3:], history[:-3]
            recent_pcts = [t['score_percent'] for t in trial_entries[-3:]]
        elif len(history) >= 2:
            recent, prev = history[-1:], history[:-1]
            recent_pcts = [t['score_percent'] for t in trial_entries[-1:]]
        else:
            recent, prev = history, []
            recent_pcts = [t['score_percent'] for t in trial_entries]
        result['score'] = round(sum(recent) / len(recent), 1)
        result['best_score'] = max(history)
        result['trial_avg_percent'] = round(sum(recent_pcts) / len(recent_pcts), 1) if recent_pcts else None
        result['grant_preview'] = _build_grant_preview(round(result['score'])) if has_full_ent else None
        if prev:
            delta = sum(recent) / len(recent) - sum(prev) / len(prev)
            result['trend'] = 'rising' if delta >= 2 else ('falling' if delta <= -2 else 'stable')

        # Разбивка по секциям последней симуляции/пробника
        last = sessions_with_data[-1]
        last_srs = resolved_by_id.get(last.id, [])
        sections = []
        for sr in last_srs:
            if not sr.points_max:
                continue
            if sr.section in SECTION_MAX:
                scale = SECTION_MAX[sr.section]
                name = sr.label or sr.get_section_display()
                threshold = None
            elif sr.section.startswith('profile'):
                if sr.subject and sr.subject.slug not in TRIAL_SLUGS:
                    scale = float(sr.subject.ent_max_score)
                    name = sr.subject.name
                    threshold = float(sr.subject.ent_threshold)
                else:
                    scale = 50.0
                    name = sr.label or sr.get_section_display()
                    threshold = 5.0
            else:
                continue
            score = round(float(sr.points_earned) / float(sr.points_max) * scale, 1)
            sections.append({
                'name': name,
                'score': score,
                'max': scale,
                'threshold': threshold,
                'passes': (threshold is None) or score >= threshold,
            })
        result['sections'] = sections

        _, _, _, _, trial_secs_raw = _partial_ent_trial_score(last, last_srs)
        result['trial_sections'] = [
            {
                'name': ts['label'],
                'earned': ts['score'],
                'max': ts['max'],
                'percent': round(ts['score'] / ts['max'] * 100) if ts['max'] > 0 else 0,
                'threshold': ts['threshold'],
                'passes': ts['passes'],
            }
            for ts in trial_secs_raw
        ]
        return result

    # Оценка по предметным тестам, если симуляций нет
    subjects = _student_subjects(student)
    profile_ids = list(student.profile_subjects.values_list('id', flat=True))
    estimate = 0.0
    sections = []
    has_any = False
    for subj in subjects:
        sessions = TestSession.objects.filter(
            student=student, subject=subj, is_completed=True, is_ent=False,
        ).exclude(mode='mistakes')
        count = sessions.count()
        if not count:
            continue
        avg = sessions.aggregate(a=Avg('score_percent'))['a'] or 0
        scale = float(subj.ent_max_score) if subj.subject_type == 'profile' else (
            SECTION_MAX.get(
                'history' if subj.slug == 'history'
                else 'reading' if subj.slug == 'reading'
                else 'math_lit' if subj.slug == 'math_profile'
                else None, 10.0
            )
        )
        score = round(avg / 100 * scale, 1)
        if profile_ids and subj.id in profile_ids or subj.subject_type == 'mandatory':
            estimate += score
            has_any = True
        sections.append({
            'name': subj.name,
            'score': score,
            'max': scale,
            'threshold': float(subj.ent_threshold) if subj.subject_type == 'profile' else None,
            'passes': (subj.subject_type != 'profile') or score >= float(subj.ent_threshold),
        })
    if has_any:
        result['score'] = round(min(estimate, 140), 1)
        result['best_score'] = result['score']
        result['sections'] = sections
    return result


def _nuet_forecast_for(student):
    """Прогноз и динамика NUET по шкале /240 (Mathematics + Critical Thinking)."""
    from subjects.trial_variants import NUET_TRIAL_SLUGS
    from tests.result_analytics import (
        NUET_ZONES,
        _section_display_name,
        _session_short_label,
        compute_scaled_score_fast,
        resolve_effective_sections,
    )

    nuet_sessions = (
        TestSession.objects
        .filter(student=student, is_completed=True)
        .filter(Q(subject__slug__in=NUET_TRIAL_SLUGS) | Q(subject__slug__startswith='nuet-'))
        .exclude(mode='mistakes')
        .select_related('subject')
        .prefetch_related('section_results__subject')
        .order_by('completed_at', 'id')
    )

    raw_entries = []
    for s in nuet_sessions:
        srs = resolve_effective_sections(s, list(s.section_results.all()))
        scaled = compute_scaled_score_fast(s, srs)
        if scaled is not None:
            raw_entries.append((s, srs, scaled[0], scaled[1]))

    result = {
        'has_nuet_sessions': bool(raw_entries),
        'max_score': 240,
        'history': [],
        'score': None,
        'best_score': None,
        'trend': None,
        'zone': None,
        'next_zone': None,
        'zones': NUET_ZONES,
        'sections': [],
    }

    if not raw_entries:
        return result

    full_entries = [e for e in raw_entries if e[3] == 240]
    chosen = full_entries if full_entries else [
        (s, srs, round(val * (240 / max_v)) if max_v > 0 else val, 240)
        for s, srs, val, max_v in raw_entries
    ]
    history = [e[2] for e in chosen]

    result['history'] = [
        {
            'date': (s.completed_at.strftime('%d.%m') if s.completed_at else s.started_at.strftime('%d.%m')),
            'label': _session_short_label(s),
            'score': h,
            'session_id': s.id,
        }
        for (s, _srs, h, _maxv) in chosen
    ]

    if len(history) >= 4:
        recent, prev = history[-3:], history[:-3]
    elif len(history) >= 2:
        recent, prev = history[-1:], history[:-1]
    else:
        recent, prev = history, []

    score = round(sum(recent) / len(recent))
    result['score'] = score
    result['best_score'] = max(history)
    if prev:
        delta = sum(recent) / len(recent) - sum(prev) / len(prev)
        result['trend'] = 'rising' if delta >= 5 else ('falling' if delta <= -5 else 'stable')

    cur_zone = None
    for z in NUET_ZONES:
        if score >= z['score']:
            cur_zone = z
    next_z = next((z for z in NUET_ZONES if z['score'] > score), None)
    result['zone'] = cur_zone
    result['next_zone'] = (
        {'label': next_z['label'], 'score': next_z['score'], 'gap': next_z['score'] - score}
        if next_z else None
    )

    _last_s, last_srs, _h, _maxv = chosen[-1]
    valid_last = [sr for sr in last_srs if sr.points_max and sr.points_max > 0]
    if valid_last:
        per_max = 120.0 if len(valid_last) <= 2 else round(240.0 / len(valid_last), 1)
        per_threshold = round(per_max * 0.5, 1)
        sections = []
        for sr in valid_last:
            sc = round(float(sr.points_earned) / float(sr.points_max) * per_max, 1)
            sections.append({
                'name': _section_display_name(sr),
                'score': sc,
                'max': per_max,
                'threshold': per_threshold,
                'passes': sc >= per_threshold,
            })
        result['sections'] = sections

    return result


class EntForecastView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(_ent_forecast_for(request.user))


class NuetForecastView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(_nuet_forecast_for(request.user))


# ─── PDF-отчёт по ученику ─────────────────────────────────────────────────

class StudentReportView(APIView):
    permission_classes = [IsAuthenticated, IsTeacherOrAdmin]

    def get(self, request, student_id):
        try:
            student = User.objects.get(id=student_id, role='student')
        except User.DoesNotExist:
            return Response({'error': 'Ученик не найден'}, status=404)

        from .reports import build_student_report
        from gamification.services import get_streak

        sessions = TestSession.objects.filter(
            student=student, is_completed=True,
        ).select_related('subject')

        total_tests = sessions.count()
        avg_score = sessions.aggregate(a=Avg('score_percent'))['a'] or 0
        best_score = sessions.aggregate(m=Max('score_percent'))['m'] or 0

        subjects = []
        for subj in Subject.objects.filter(test_sessions__in=sessions).distinct():
            ss = sessions.filter(subject=subj)
            subjects.append({
                'name': subj.name,
                'tests': ss.count(),
                'avg': round(ss.aggregate(a=Avg('score_percent'))['a'] or 0, 1),
                'best': round(ss.aggregate(m=Max('score_percent'))['m'] or 0, 1),
            })
        subjects.sort(key=lambda s: -s['avg'])

        weak_topics = _weak_topics_for(student, limit=5)
        forecast = _ent_forecast_for(student)
        if not forecast.get('score'):
            forecast = None
        else:
            forecast = {'score': forecast['score'], 'trend': forecast['trend'],
                        'max_score': forecast['max_score'],
                        'sections': forecast.get('sections', [])}

        recent = [
            {
                'date': s.completed_at.strftime('%d.%m.%Y') if s.completed_at else '—',
                'label': ('Симуляция ЕНТ' if s.is_ent
                          else s.subject.name if s.subject
                          else {'rush': 'Question Rush', 'duel': 'Дуэль', 'mistakes': 'Работа над ошибками'}.get(s.mode, 'Тест')),
                'score': f"{round(s.score_percent, 1)}%"
                         + (f" ({round(s.earned_points, 1)}/{round(s.total_points, 1)} б.)"
                            if s.is_ent else ''),
            }
            for s in sessions.order_by('-completed_at')[:10]
        ]

        stats = {
            'total_tests': total_tests,
            'avg_score': round(avg_score, 1),
            'best_score': round(best_score, 1),
            'streak': get_streak(student)['current'],
        }

        try:
            pdf_bytes = build_student_report(student, stats, subjects, weak_topics, forecast, recent)
        except RuntimeError as e:
            return Response({'error': str(e)}, status=500)

        response = HttpResponse(pdf_bytes, content_type='application/pdf')
        filename = f"report_{student.username}_{timezone.localdate().strftime('%Y%m%d')}.pdf"
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response
