import json
import re
import urllib.request
import urllib.error
from decimal import Decimal, InvalidOperation
from django.conf import settings

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework import status
from django.utils import timezone
from django.shortcuts import get_object_or_404
from django.db import transaction
from django.db.models import Count, Q

from subjects.models import Question, Answer, Subject, Topic
from subjects.serializers import QuestionDetailSerializer
from subjects.permissions import IsTeacherOrAdmin
from core.choices import TrackChoices
from core.tracks import (available_tracks, can_use_subject, filter_subjects_for_user,
                         requires_track, student_track)
from subjects.trial_variants import (
    ENT_TRIAL_SLUGS, TRIAL_SLUGS,
    trial_topic_role as _trial_topic_role,
    trial_topics as _trial_topics,
)
from .text import strip_source_number
from users.models import User, StudyGroup
from users.audit import log_action
from .access import can_take_subject, manual_access_open
from .models import TestSession, TestSessionQuestion, TestSectionResult, AnswerRecord, TrialAccess
from .serializers import (
    StartTestSerializer, StartEntSerializer, StartTrialSerializer, AnswerBulkSerializer,
    AnswerRecordCreateSerializer,
    TestSessionListSerializer, TestSessionDetailSerializer,
    TeacherTestSessionListSerializer, TeacherTestSessionDetailSerializer,
)


ENT_SECTION_CONFIG = {
    'history':  {'count': 20, 'section_label': 'История Казахстана', 'subject_slug': 'history'},
    'reading':  {'count': 10, 'section_label': 'Грамотность чтения', 'subject_slug': 'reading'},
    'math_lit': {'count': 10, 'section_label': 'Математическая грамотность', 'subject_slug': 'math_profile'},
}

# Профильные предметы, которые ученик выбирает в окне старта ЕНТ-пробника.
TRIAL_PROFILE_SLUGS = ('math', 'physics', 'geography')
TRIAL_PROFILE_ROLE = {'math': 'math', 'physics': 'physics', 'geography': 'geography'}


def _build_question_data(questions, request):
    request_scheme = request.scheme
    host = request.get_host()

    def build_url(image_field):
        if not image_field:
            return None
        return f'{request_scheme}://{host}{image_field.url}'

    result = []
    for q in questions:
        answers = q.answers.all()
        # У короткого ответа `answers` — это эталон, а не варианты: отдать его
        # вместе с вопросом значит показать ученику ключ до ответа.
        visible_answers = [] if q.question_type == 'short_answer' else [
            {'id': a.id, 'text': a.text, 'image': build_url(a.image) if a.image else None}
            for a in answers
        ]
        result.append({
            'id': q.id,
            'text': strip_source_number(q.text),
            'question_type': q.question_type,
            'points': q.points,
            'section': q.section,
            'topic': q.topic.name,
            'difficulty': q.difficulty,
            'image': build_url(q.image) if q.image else (q.image_ref if q.image_ref and '/' in q.image_ref else None),
            'answers': visible_answers,
            'matching_options': list(dict.fromkeys(
                a.text.rsplit(' → ', 1)[1]
                for a in answers if ' → ' in a.text
            )) if q.question_type == 'matching' else [],
        })
    return result


DEADLINE_SUBMIT_GRACE_SECONDS = 30


def _effective_time_limit(user, subject, base_limit: int) -> int:
    """Ограничивает длительность сессии дедлайном окна `available_until`.

    Если окно закрывается в 17:00, а ученик зашёл в 15:08, таймер сразу
    показывает 1:52:00. Для персонального TrialAccess и тренеров/админов
    ограничение окна не действует.
    """
    if (subject is None
            or not subject.available_until
            or getattr(user, 'role', '') != 'student'
            or manual_access_open(user, subject)):
        return base_limit
    remaining = int((subject.available_until - timezone.now()).total_seconds())
    if remaining <= 0:
        return 1
    return min(base_limit, max(1, remaining))


def _effective_expires_at(session, user=None):
    """Фактический момент окончания сессии: минимум из `started_at + time_limit`
    и `subject.available_until` (если нет персонального доступа)."""
    natural_end = session.started_at + timezone.timedelta(seconds=session.time_limit)
    subject = session.subject if session.subject_id else None
    if subject is None or not subject.available_until:
        return natural_end
    owner = user or session.student
    if getattr(owner, 'role', '') != 'student' or manual_access_open(owner, subject):
        return natural_end
    return min(natural_end, subject.available_until)


def _session_meta(session):
    """Служебные метаданные активной сессии для синхронизации клиента."""
    subj_slug = getattr(session.subject, 'slug', '') or ''
    subj_track = getattr(session.subject, 'track', '') or ''
    if subj_track == 'nuet' or subj_slug.startswith('nuet-'):
        exam_track = 'nuet'
    elif session.is_ent or subj_track == 'ent' or subj_slug.startswith('ent-'):
        exam_track = 'ent'
    else:
        exam_track = ''

    if session.is_ent:
        subject_name = 'Симуляция ЕНТ'
    elif session.subject:
        subject_name = session.subject.name
    else:
        subject_name = {
            'rush': 'Question Rush',
            'duel': 'Дуэль',
            'mistakes': 'Работа над ошибками',
        }.get(session.mode, 'Тренировка')

    expires_at = _effective_expires_at(session).isoformat()
    return {
        'expires_at': expires_at,
        'server_now': timezone.now().isoformat(),
        'flagged': list(
            session.session_questions
            .filter(is_flagged=True)
            .values_list('question_id', flat=True)
        ),
        'exam_track': exam_track,
        'subject_name': subject_name,
    }


def _session_payload(session, request, *, with_answers=False):
    """Отдать уже начатую попытку вместо создания новой."""
    rows = list(session.session_questions.select_related('question').order_by('position'))
    questions = _build_question_data([row.question for row in rows], request)
    sections = []
    for result in session.section_results.all().order_by('id'):
        positions = list(session.session_questions
                         .filter(section=result.section)
                         .values_list('position', flat=True))
        first = min(positions) if positions else None
        last = max(positions) if positions else None
        sections.append({
            'id': result.section,
            'label': result.label or result.get_section_display(),
            'start': first or 1,
            'end': last or result.total_questions,
            'count': result.total_questions,
            'points_max': result.points_max,
        })
    sections.sort(key=lambda item: item['start'])
    remaining = int((_effective_expires_at(session, request.user) - timezone.now()).total_seconds())
    payload = {
        'session_id': session.id,
        'total_questions': len(questions),
        'total_points': session.total_points,
        'time_limit': max(1, remaining),
        'sections': sections,
        'questions': questions,
        **_session_meta(session),
    }
    if with_answers:
        payload['answer_map'] = {
            a.question_id: {
                'selected_answer': a.selected_answer_id,
                'selected_answers': a.selected_answers,
                'matching_pairs': a.matching_pairs,
                'text_answer': a.text_answer,
            }
            for a in session.answers.all()
        }
    return payload


def _score_single_choice(question, selected_id):
    correct = question.answers.filter(is_correct=True)
    if correct and correct.first().id == selected_id:
        return question.points, question.points
    return 0, question.points


def _score_multiple_choice(question, selected_ids):
    correct_ids = set(question.answers.filter(is_correct=True).values_list('id', flat=True))
    selected = set(selected_ids)
    if not correct_ids:
        return 0, question.points
    correct_selected = len(correct_ids & selected)
    wrong_selected = len(selected - correct_ids)
    points_per_correct = question.points / len(correct_ids)
    earned = max(0, (correct_selected - wrong_selected) * points_per_correct)
    return round(earned, 1), question.points


def _score_matching(question, pairs):
    correct_pairs = {
        str(answer.id): answer.text.rsplit(' → ', 1)[1]
        for answer in question.answers.filter(is_correct=True)
        if ' → ' in answer.text
    }
    if not correct_pairs:
        return 0, question.points
    correct_count = sum(
        1 for left_id, right_text in pairs.items()
        if correct_pairs.get(str(left_id)) == right_text
    )
    earned = (correct_count / len(correct_pairs)) * question.points
    return round(earned, 1), question.points


def _normalize_short_answer(value):
    """Приводит ответ к сравнимому виду.

    В формах NUET эталоны записаны по-разному: «B=76», «x=2.3», «3/2» и «1.5»
    как два допустимых варианта, «(7, 10)». Ученик печатает с пробелами,
    запятой вместо точки и в другом регистре — это тот же ответ. Дроби
    специально не вычисляем: если нужен эквивалент, его добавляют вторым
    эталоном в форме.
    """
    text = (value or '').strip().casefold()
    text = (text.replace('ё', 'е')
                .replace('−', '-').replace('–', '-').replace('—', '-')
                .replace('×', '*').replace('·', '*')
                .replace('π', 'pi'))
    text = text.replace(',', '.')
    text = re.sub(r'\s+', '', text)
    return text.rstrip('.')


def _score_short_answer(question, text_answer):
    expected = [a.text for a in question.answers.filter(is_correct=True)]
    given = _normalize_short_answer(text_answer)
    if not expected or not given:
        return 0, question.points
    accepted = {_normalize_short_answer(value) for value in expected}
    if given in accepted:
        return question.points, question.points
    # «1,50» и «1,5» — одна и та же величина, но строки разные. Сравниваем
    # числами то, что числами и является; дроби вроде «3/2» остаются строками
    # (их эквивалент добавляют вторым эталоном в форме).
    try:
        given_number = Decimal(given)
    except InvalidOperation:
        return 0, question.points
    for value in accepted:
        try:
            if Decimal(value) == given_number:
                return question.points, question.points
        except InvalidOperation:
            continue
    return 0, question.points


def _score_question(question, selected_answer=None, selected_answers=None, matching_pairs=None,
                    text_answer=''):
    if question.question_type == 'single_choice':
        return _score_single_choice(question, selected_answer)
    if question.question_type == 'multiple_choice':
        return _score_multiple_choice(question, selected_answers or [])
    if question.question_type == 'matching':
        return _score_matching(question, matching_pairs or {})
    if question.question_type == 'short_answer':
        return _score_short_answer(question, text_answer)
    return 0, question.points


RUSH_QUESTIONS = 30
RUSH_TIME_LIMIT = 300  # 5 минут


def _pick_questions(base_qs, num_questions):
    """Предпочитаем проверенные вопросы; если их мало — добираем остальные.

    Открытые задачи банка оцифровки (401 строка) отсядаются: см. QuestionQuerySet.answerable.
    """
    base_qs = base_qs.answerable()
    questions = list(base_qs.filter(verification_status='verified').order_by('?')[:num_questions])
    if len(questions) < num_questions:
        extra = num_questions - len(questions)
        questions.extend(
            base_qs.exclude(id__in=[q.id for q in questions]).order_by('?')[:extra]
        )
    return questions


class StartTestView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = StartTestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        mode = serializer.validated_data.get('mode', 'standard')
        topic_ids = serializer.validated_data.get('topic_ids') or []

        if mode == 'rush':
            return self._start_rush(request)

        subject_id = serializer.validated_data.get('subject_id')
        subject = get_object_or_404(Subject, id=subject_id)

        # 11-классник без трека: новые тесты не стартуют, пока не выбран ЕНТ/NUET.
        # Старые уроки и результаты это не трогает — блокируется только каталог.
        if requires_track(request.user):
            return Response(
                {'error': 'Выберите трек: ЕНТ или NUET', 'code': 'track_required'},
                status=status.HTTP_403_FORBIDDEN,
            )
        # Предмет чужого трека — не «невидимый», а именно недоступный: id приходит
        # из запроса, и обойти каталог прямым вызовом нельзя.
        if not can_use_subject(request.user, subject):
            return Response(
                {'error': 'Этот предмет относится к другому треку'},
                status=status.HTTP_403_FORBIDDEN,
            )
        # Прямая ссылка на /test/start/<id> не должна обходить расписание.
        if (getattr(request.user, 'role', '') == 'student'
                and not can_take_subject(request.user, subject)):
            return Response(
                {'error': 'Пробный тест сейчас недоступен'},
                status=status.HTTP_403_FORBIDDEN,
            )

        # Ученики не стартуют скрытые предметы (учителя/админы — могут для проверки)
        if getattr(request.user, 'role', '') == 'student' and not subject.is_visible:
            return Response(
                {'error': 'Этот предмет сейчас недоступен'},
                status=status.HTTP_403_FORBIDDEN,
            )

        # Повторный тап «Начать» не должен плодить пустые попытки: возвращаем
        # уже начатую сессию вместе с сохранёнными ответами.
        if not topic_ids:
            existing = TestSession.objects.filter(
                student=request.user, subject_id=subject_id, is_completed=False,
                mode='standard',
            ).select_related('subject').order_by('-started_at').first()
            if existing and existing.session_questions.exists():
                return Response(_session_payload(existing, request, with_answers=True))

        num_questions = serializer.validated_data.get('num_questions') or subject.question_count
        time_limit = _effective_time_limit(request.user, subject, subject.time_limit)

        base_qs = Question.objects.filter(topic__subject_id=subject_id)
        if topic_ids:
            base_qs = base_qs.filter(topic_id__in=topic_ids)
            # При тренировке по темам разрешаем больше вопросов, чем в предмете по умолчанию
            if not serializer.validated_data.get('num_questions'):
                num_questions = min(max(len(topic_ids) * 5, 10), 40)

        questions = _pick_questions(base_qs, num_questions)

        if not questions:
            return Response(
                {'error': 'По выбранным темам нет вопросов'},
                status=status.HTTP_400_BAD_REQUEST
            )

        by_topic = {}
        for question in questions:
            tname = question.topic.name if question.topic_id else 'Предмет'
            by_topic.setdefault(tname, []).append(question)

        ordered_questions = list(questions)
        q_section_map = {}
        sections_info = []
        section_creates = []

        if len(by_topic) > 1:
            def _topic_sort_key(name):
                cf = (name or '').casefold()
                is_math = ('матем' in cf or 'math' in cf) and 'грамотност' not in cf
                return (0 if is_math else 1, cf)

            section_keys = ['profile1', 'profile2', 'history', 'math_lit', 'reading']
            ordered_questions = []
            cursor = 0
            for index, topic_name in enumerate(sorted(by_topic.keys(), key=_topic_sort_key)):
                group = by_topic[topic_name]
                ordered_questions.extend(group)
                sec_key = section_keys[index] if index < len(section_keys) else ''
                if sec_key:
                    for q in group:
                        q_section_map[q.id] = sec_key
                    pts_max = sum(q.points for q in group)
                    sections_info.append({
                        'id': sec_key,
                        'label': topic_name,
                        'start': cursor + 1,
                        'end': cursor + len(group),
                        'count': len(group),
                        'points_max': pts_max,
                    })
                    section_creates.append((sec_key, group[0].topic.subject, topic_name, len(group), pts_max))
                cursor += len(group)

        session = TestSession.objects.create(
            student=request.user,
            subject_id=subject_id,
            total_questions=len(ordered_questions),
            total_points=sum(q.points for q in ordered_questions),
            time_limit=time_limit,
        )
        TestSessionQuestion.objects.bulk_create([
            TestSessionQuestion(
                session=session,
                question=question,
                position=position,
                section=q_section_map.get(question.id, ''),
            )
            for position, question in enumerate(ordered_questions, start=1)
        ])
        if section_creates:
            TestSectionResult.objects.bulk_create([
                TestSectionResult(
                    session=session,
                    section=sec_key,
                    subject=sec_subj,
                    label=topic_name,
                    total_questions=cnt,
                    points_max=pts_max,
                )
                for sec_key, sec_subj, topic_name, cnt, pts_max in section_creates
            ])

        question_data = _build_question_data(ordered_questions, request)
        payload = {
            'session_id': session.id,
            'total_questions': len(ordered_questions),
            'total_points': session.total_points,
            'questions': question_data,
            'time_limit': time_limit,
            **_session_meta(session),
        }
        if sections_info:
            payload['sections'] = sections_info
        return Response(payload)

    def _start_rush(self, request):
        """Question Rush: 30 быстрых вопросов за 5 минут, без matching."""
        user = request.user
        if getattr(user, 'role', '') == 'student':
            if requires_track(user):
                return Response(
                    {'error': 'Выберите трек: ЕНТ или NUET', 'code': 'track_required'},
                    status=status.HTTP_403_FORBIDDEN,
                )
            # Rush — игра ЕНТ-подготовки. Школе и NUET её не показывают и не
            # запускают: тратить 5 минут на чужие вопросы ученику незачем.
            if student_track(user) in (TrackChoices.SCHOOL, TrackChoices.NUET) and TrackChoices.ENT not in available_tracks(user):
                return Response(
                    {'error': 'Question Rush доступен только в треке ЕНТ'},
                    status=status.HTTP_403_FORBIDDEN,
                )
            profile_ids = list(user.profile_subjects.values_list('id', flat=True))
            subjects = filter_subjects_for_user(Subject.objects.filter(is_visible=True), user)
            if profile_ids:
                subjects = subjects.filter(
                    Q(subject_type='mandatory') | Q(id__in=profile_ids)
                )
            subject_ids = list(subjects.values_list('id', flat=True))
        else:
            subject_ids = list(
                Subject.objects.filter(is_visible=True).values_list('id', flat=True)
            )

        base_qs = Question.objects.filter(
            topic__subject_id__in=subject_ids,
        ).exclude(question_type='matching')

        questions = _pick_questions(base_qs, RUSH_QUESTIONS)
        if len(questions) < RUSH_QUESTIONS:
            return Response(
                {'error': f'Недостаточно вопросов для Rush. Доступно: {len(questions)}'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        session = TestSession.objects.create(
            student=request.user,
            total_questions=RUSH_QUESTIONS,
            time_limit=RUSH_TIME_LIMIT,
            mode='rush',
        )
        TestSessionQuestion.objects.bulk_create([
            TestSessionQuestion(session=session, question=question, position=position)
            for position, question in enumerate(questions, start=1)
        ])

        return Response({
            'session_id': session.id,
            'mode': 'rush',
            'total_questions': RUSH_QUESTIONS,
            'questions': _build_question_data(questions, request),
            'time_limit': RUSH_TIME_LIMIT,
            **_session_meta(session),
        })


class StartEntView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = StartEntSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        profile1_id = serializer.validated_data['profile1_id']
        profile2_id = serializer.validated_data['profile2_id']

        try:
            profile1_subj = Subject.objects.get(id=profile1_id)
            profile2_subj = Subject.objects.get(id=profile2_id)
        except Subject.DoesNotExist:
            return Response({'error': 'Предмет не найден'}, status=status.HTTP_400_BAD_REQUEST)

        # Тот же запрет, что в StartTestView: id предмета приходит из запроса, а не
        # из меню ученика, поэтому скрытый предмет нельзя протащить в симуляцию ЕНТ.
        if getattr(request.user, 'role', '') == 'student':
            if requires_track(request.user):
                return Response(
                    {'error': 'Выберите трек: ЕНТ или NUET', 'code': 'track_required'},
                    status=status.HTTP_403_FORBIDDEN,
                )
            if student_track(request.user) in (TrackChoices.SCHOOL, TrackChoices.NUET) and TrackChoices.ENT not in available_tracks(request.user):
                return Response(
                    {'error': 'Полная симуляция ЕНТ доступна только в треке ЕНТ'},
                    status=status.HTTP_403_FORBIDDEN,
                )
            # Фиксированные секции ищутся по слагу и на видимость не смотрят:
            # пока старый банк скрыт, симуляция выдала бы ровно его, в обход
            # каталога. Проверяем те же слаги, что и выборка ниже.
            hidden_sections = [
                cfg['section_label'] for cfg in ENT_SECTION_CONFIG.values()
                if not Subject.objects.filter(
                    slug=cfg['subject_slug'], is_visible=True).exists()
            ]
            if hidden_sections:
                return Response(
                    {'error': 'Полная симуляция ЕНТ временно недоступна: '
                              'база обязательных предметов скрыта'},
                    status=status.HTTP_403_FORBIDDEN,
                )
            for subj in (profile1_subj, profile2_subj):
                if not subj.is_visible:
                    return Response(
                        {'error': 'Этот предмет сейчас недоступен'},
                        status=status.HTTP_403_FORBIDDEN,
                    )
                if not can_use_subject(request.user, subj):
                    return Response(
                        {'error': 'Этот предмет относится к другому треку'},
                        status=status.HTTP_403_FORBIDDEN,
                    )

        selected = {}
        selected_question_ids = set()
        sections_order = ['history', 'reading', 'math_lit', 'profile1', 'profile2']

        # Фиксированные секции — предпочитаем verified, но берём любые
        for sect, cfg in ENT_SECTION_CONFIG.items():
            qs = list(Question.objects.filter(
                topic__subject__slug=cfg['subject_slug'],
                verification_status='verified',
            ).answerable().exclude(id__in=selected_question_ids).order_by('?')[:cfg['count']])
            if len(qs) < cfg['count']:
                extra = cfg['count'] - len(qs)
                extra_qs = Question.objects.filter(
                    topic__subject__slug=cfg['subject_slug'],
                ).answerable().exclude(id__in=selected_question_ids | {q.id for q in qs}).order_by('?')[:extra]
                qs.extend(extra_qs)
            selected[sect] = qs
            selected_question_ids.update(q.id for q in qs)

        # Профильные предметы
        for sect, subj_id, subj_obj in [
            ('profile1', profile1_id, profile1_subj),
            ('profile2', profile2_id, profile2_subj),
        ]:
            qs = list(Question.objects.filter(
                topic__subject_id=subj_id,
                verification_status='verified',
            ).answerable().exclude(id__in=selected_question_ids).order_by('?')[:40])
            if len(qs) < 40:
                extra = 40 - len(qs)
                extra_qs = Question.objects.filter(
                    topic__subject_id=subj_id,
                ).answerable().exclude(id__in=selected_question_ids | {q.id for q in qs}).order_by('?')[:extra]
                qs.extend(extra_qs)
            selected[sect] = qs
            selected_question_ids.update(q.id for q in qs)

        # Проверка
        for sect, qs in selected.items():
            expected = 20 if sect == 'history' else 10 if sect in ('reading', 'math_lit') else 40
            if len(qs) < expected:
                return Response({
                    'error': f'Недостаточно вопросов для секции "{sect}". Нужно {expected}, доступно {len(qs)}'
                }, status=status.HTTP_400_BAD_REQUEST)

        # Создаём сессию
        all_questions = []
        for sect in sections_order:
            all_questions.extend(selected[sect])

        session = TestSession.objects.create(
            student=request.user,
            total_questions=len(all_questions),
            time_limit=14400,
            is_ent=True,
            total_points=sum(q.points for q in all_questions),
            ent_data={
                'profile1': {'id': profile1_id, 'name': profile1_subj.name},
                'profile2': {'id': profile2_id, 'name': profile2_subj.name},
            },
        )
        session_questions = []
        position = 1
        for sect in sections_order:
            for question in selected[sect]:
                session_questions.append(
                    TestSessionQuestion(
                        session=session, question=question, position=position, section=sect,
                    )
                )
                position += 1
        TestSessionQuestion.objects.bulk_create(session_questions)

        # Создаём section results
        for sect in sections_order:
            qs = selected[sect]
            subj = profile1_subj if sect == 'profile1' else profile2_subj if sect == 'profile2' else None
            TestSectionResult.objects.create(
                session=session,
                section=sect,
                subject=subj,
                total_questions=len(qs),
                points_max=sum(q.points for q in qs),
            )

        question_data = _build_question_data(all_questions, request)

        # Добавляем информацию о секциях
        sections_info = []
        idx = 0
        for sect in sections_order:
            qs = selected[sect]
            sections_info.append({
                'id': sect,
                'label': dict(Question.SECTION_CHOICES).get(sect, sect),
                'start': idx + 1,
                'end': idx + len(qs),
                'count': len(qs),
                'points_max': sum(q.points for q in qs),
            })
            idx += len(qs)

        return Response({
            'session_id': session.id,
            'total_questions': len(all_questions),
            'total_points': session.total_points,
            'time_limit': session.time_limit,
            'sections': sections_info,
            'questions': question_data,
            **_session_meta(session),
        })


_SINGLE_ENT_ROLES = ('history', 'math_lit', 'math', 'physics', 'geography')
_SINGLE_ENT_LABELS = {
    'history': 'История Казахстана',
    'math_lit': 'Математическая грамотность',
    'math': 'Математика',
    'physics': 'Физика',
    'geography': 'География',
}


def _single_subject_time_limit(role: str, count: int) -> int:
    """Время на 1 предмет ЕНТ зависит от предмета/количества вопросов."""
    if role == 'math_lit':
        return max(1800, count * 180)  # 10 вопр. -> 30 мин
    if role == 'history':
        return max(2400, count * 120)  # 20 вопр. -> 40 мин
    return max(1800, count * 120)      # 30 вопр. -> 60 мин, 40 вопр. -> 80 мин


class TrialProfileOptionsView(APIView):
    """Какие профильные предметы (и все части для сдачи 1 предмета) доступны в ЕНТ-пробнике."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        subject_id = request.query_params.get('subject_id')
        subject = Subject.objects.filter(id=subject_id, slug__in=ENT_TRIAL_SLUGS).first()
        if not subject:
            return Response({'error': 'Пробный вариант не найден'}, status=status.HTTP_404_NOT_FOUND)
        result = []
        profile_by_role = {}
        for profile in Subject.objects.filter(slug__in=TRIAL_PROFILE_SLUGS).order_by('sort_order', 'name'):
            role = TRIAL_PROFILE_ROLE[profile.slug]
            profile_by_role[role] = profile
            topics = _trial_topics(subject, role)
            count = Question.objects.filter(topic__in=topics).answerable().count()
            result.append({
                'id': profile.id, 'slug': profile.slug, 'name': profile.name,
                'questions': count, 'available': count > 0,
            })

        if request.query_params.get('include_all') != '1':
            return Response(result)

        # История сдач ученика по этому варианту — чтобы показать, какие части уже сданы.
        completed_by_label = {}
        if request.user.is_authenticated:
            done_sections = (
                TestSectionResult.objects
                .filter(session__student=request.user, session__subject=subject, session__is_completed=True, session__mode='standard')
                .select_related('session')
                .order_by('-session__completed_at', '-session__id')
            )
            for sr in done_sections:
                key = (sr.label or '').strip().casefold()
                pct = round((sr.points_earned / sr.points_max) * 100, 1) if sr.points_max else 0.0
                prev = completed_by_label.get(key)
                if not prev or pct > prev['best_score_percent']:
                    completed_by_label[key] = {
                        'session_id': sr.session_id,
                        'best_score_percent': pct,
                    }

        all_parts = []
        for role in _SINGLE_ENT_ROLES:
            topics = _trial_topics(subject, role)
            raw_count = Question.objects.filter(topic__in=topics).answerable().count()
            cap = 20 if role == 'history' else (10 if role == 'math_lit' else 40)
            q_count = min(raw_count, cap)
            profile = profile_by_role.get(role)
            label = profile.name if profile else _SINGLE_ENT_LABELS[role]
            done_info = completed_by_label.get(label.strip().casefold())
            if not done_info and topics:
                done_info = completed_by_label.get(topics[0].name.strip().casefold())
            all_parts.append({
                'role': role,
                'id': profile.id if profile else None,
                'name': label,
                'questions': q_count,
                'time_minutes': _single_subject_time_limit(role, q_count) // 60 if q_count else 0,
                'available': q_count > 0,
                'is_mandatory': role in ('history', 'math_lit'),
                'completed_session_id': done_info['session_id'] if done_info else None,
                'best_score_percent': done_info['best_score_percent'] if done_info else None,
            })

        return Response({'profiles': result, 'all_parts': all_parts})


class StartTrialView(APIView):
    """ЕНТ-пробник: история + матграмотность + два выбранных профильных предмета."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = StartTrialSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        subject = Subject.objects.filter(
            id=serializer.validated_data['subject_id'],
            slug__in=ENT_TRIAL_SLUGS,
        ).first()
        if not subject:
            return Response({'error': 'Пробный вариант не найден'}, status=status.HTTP_404_NOT_FOUND)
        if getattr(request.user, 'role', '') == 'student' and not subject.is_visible:
            return Response({'error': 'Этот предмет сейчас недоступен'},
                            status=status.HTTP_403_FORBIDDEN)
        if not can_use_subject(request.user, subject):
            return Response({'error': 'Этот предмет относится к другому треку'},
                            status=status.HTTP_403_FORBIDDEN)
        if (getattr(request.user, 'role', '') == 'student'
                and not can_take_subject(request.user, subject)):
            return Response({'error': 'Пробный тест сейчас недоступен'},
                            status=status.HTTP_403_FORBIDDEN)

        single_role = (serializer.validated_data.get('single_role') or '').strip()
        profile_ids = serializer.validated_data.get('profile_ids') or []

        if single_role:
            role_label = _SINGLE_ENT_LABELS[single_role]
            existing_single = None
            for cand in (
                TestSession.objects
                .filter(student=request.user, subject=subject, is_completed=False, mode='standard')
                .select_related('subject')
                .prefetch_related('section_results')
                .order_by('-started_at')
            ):
                srs = list(cand.section_results.all())
                if len(srs) == 1 and (srs[0].section == single_role or (srs[0].label or '').strip() == role_label):
                    existing_single = cand
                    break
            if existing_single and existing_single.session_questions.exists():
                return Response(_session_payload(existing_single, request, with_answers=True))

            topics = _trial_topics(subject, single_role)
            cap = 20 if single_role == 'history' else (10 if single_role == 'math_lit' else 40)
            qs = _pick_questions(Question.objects.filter(topic__in=topics), cap)
            if not qs:
                return Response({
                    'error': f'По предмету «{role_label}» в этом варианте пока нет вопросов',
                }, status=status.HTTP_400_BAD_REQUEST)

            selected = {single_role: qs}
            labels = {single_role: role_label}
            section_keys = {single_role: single_role if single_role in ('history', 'math_lit') else 'profile1'}
            order = [single_role]
            base_time_limit = _single_subject_time_limit(single_role, len(qs))
        else:
            existing = TestSession.objects.filter(
                student=request.user, subject=subject, is_completed=False, mode='standard',
            ).select_related('subject').order_by('-started_at').first()
            if existing and existing.session_questions.exists() and existing.section_results.count() != 1:
                return Response(_session_payload(existing, request, with_answers=True))

            profiles = list(Subject.objects.filter(id__in=profile_ids))
            if len(profiles) != len(profile_ids):
                return Response({'error': 'Профильный предмет не найден'},
                                status=status.HTTP_400_BAD_REQUEST)
            chosen = []
            for profile in profiles:
                role = TRIAL_PROFILE_ROLE.get(profile.slug)
                if not role:
                    return Response({'error': f'«{profile.name}» не профильный предмет'},
                                    status=status.HTTP_400_BAD_REQUEST)
                chosen.append((role, profile))
            if len({role for role, _ in chosen}) != len(chosen):
                return Response({'error': 'Выберите разные профильные предметы'},
                                status=status.HTTP_400_BAD_REQUEST)

            selected = {}
            labels = {}
            for role in ('history', 'math_lit'):
                topics = _trial_topics(subject, role)
                need = 20 if role == 'history' else 10
                qs = _pick_questions(Question.objects.filter(topic__in=topics), need)
                if len(qs) < need:
                    return Response({
                        'error': f'В варианте не хватает вопросов: {role} — '
                                 f'нужно {need}, есть {len(qs)}',
                    }, status=status.HTTP_400_BAD_REQUEST)
                selected[role] = qs
                labels[role] = topics[0].name if topics else role

            for role, profile in chosen:
                qs = _pick_questions(
                    Question.objects.filter(topic__in=_trial_topics(subject, role)), 40)
                if not qs:
                    return Response({
                        'error': f'По предмету «{profile.name}» в этом варианте '
                                 f'пока нет вопросов',
                    }, status=status.HTTP_400_BAD_REQUEST)
                selected[role] = qs
                labels[role] = profile.name

            section_keys = {'history': 'history', 'math_lit': 'math_lit'}
            order = ['history', 'math_lit']
            for number, (role, _) in enumerate(chosen, start=1):
                section_keys[role] = f'profile{number}'
                order.append(role)
            base_time_limit = subject.time_limit

        all_questions = []
        for role in order:
            all_questions.extend(selected[role])

        time_limit = _effective_time_limit(request.user, subject, base_time_limit)
        session = TestSession.objects.create(
            student=request.user,
            subject=subject,
            total_questions=len(all_questions),
            time_limit=time_limit,
            total_points=sum(q.points for q in all_questions),
        )
        TestSessionQuestion.objects.bulk_create([
            TestSessionQuestion(
                session=session, question=question, position=position,
                section=section_keys[role],
            )
            for role in order
            for position, question in enumerate(selected[role],
                                                start=1 + sum(len(selected[r]) for r in order[:order.index(role)]))
        ])

        TestSectionResult.objects.bulk_create([
            TestSectionResult(
                session=session,
                section=section_keys[role],
                subject=subject if role in ('math', 'physics', 'geography') else None,
                label=labels[role],
                total_questions=len(selected[role]),
                points_max=sum(q.points for q in selected[role]),
            )
            for role in order
        ])

        sections_info = []
        idx = 0
        for role in order:
            qs = selected[role]
            sections_info.append({
                'id': section_keys[role],
                'label': labels[role],
                'start': idx + 1,
                'end': idx + len(qs),
                'count': len(qs),
                'points_max': sum(q.points for q in qs),
            })
            idx += len(qs)

        return Response({
            'session_id': session.id,
            'total_questions': len(all_questions),
            'total_points': session.total_points,
            'time_limit': session.time_limit,
            'sections': sections_info,
            'questions': _build_question_data(all_questions, request),
            **_session_meta(session),
        })


def _save_answer_record(session, question, selected_answer=None, selected_answers=None,
                        matching_pairs=None, text_answer=''):
    earned, max_pts = _score_question(question, selected_answer, selected_answers,
                                      matching_pairs, text_answer)
    is_correct = earned >= max_pts and max_pts > 0

    record, created = AnswerRecord.objects.update_or_create(
        session=session,
        question=question,
        defaults={
            'selected_answer_id': selected_answer,
            'selected_answers': selected_answers or [],
            'matching_pairs': matching_pairs or {},
            'text_answer': (text_answer or '')[:500],
            'is_correct': is_correct,
            'points_earned': earned,
            'points_max': max_pts,
        },
    )
    return record


def _recalc_session(session):
    answers = session.answers.select_related('question__topic__subject').all()
    sq_rows = list(session.session_questions.select_related('question__topic').all())
    correct_count = answers.filter(is_correct=True).count()
    earned = sum(a.points_earned for a in answers)
    total = sum(a.points_max for a in answers)
    issued_points = sum(sq.question.points for sq in sq_rows)

    session.correct_answers = correct_count
    session.earned_points = earned
    # Максимум — это все выданные в сессию вопросы, а не только те, на которые
    # успели ответить. Иначе в результате было бы «2 из 5» при 90 вопросах.
    session.total_points = issued_points if issued_points > 0 else max(session.total_points, total)
    session.calculate_score()

    # Обновляем section results
    legacy_sections = {}
    if session.is_ent and not sq_rows:
        profile1_id = session.ent_data.get('profile1', {}).get('id')
        profile2_id = session.ent_data.get('profile2', {}).get('id')
        for answer in answers:
            subject = answer.question.topic.subject
            if subject.slug == 'history':
                section = 'history'
            elif subject.slug == 'reading':
                section = 'reading'
            elif subject.slug == 'math_profile':
                section = 'math_lit'
            elif subject.id == profile1_id:
                section = 'profile1'
            elif subject.id == profile2_id:
                section = 'profile2'
            else:
                continue
            legacy_sections.setdefault(section, []).append(answer.id)

    for sr in session.section_results.all():
        if legacy_sections:
            qs = answers.filter(id__in=legacy_sections.get(sr.section, []))
        else:
            matching_sqs = [sq for sq in sq_rows if sr.section and sq.section == sr.section]
            if not matching_sqs and sr.label:
                lbl = sr.label.strip().casefold()
                matching_sqs = [
                    sq for sq in sq_rows
                    if sq.question.topic_id and (sq.question.topic.name or '').strip().casefold() == lbl
                ]
            question_ids = [sq.question_id for sq in matching_sqs]
            qs = answers.filter(question_id__in=question_ids)
            sr.total_questions = len(matching_sqs) or sr.total_questions
            sr.points_max = sum(sq.question.points for sq in matching_sqs)
        sr.answered = qs.count()
        sr.correct_answers = qs.filter(is_correct=True).count()
        sr.points_earned = sum(a.points_earned for a in qs)
        if legacy_sections:
            sr.points_max = sum(a.points_max for a in qs)
        sr.save()


def _session_expired(session):
    return timezone.now() >= _effective_expires_at(session)


def _expire_session(session):
    _recalc_session(session)
    session.completed_at = timezone.now()
    session.is_completed = True
    session.save()
    _on_session_completed(session)


def _session_access_error(session, user, *, allow_finish=False, allow_grace_flush=False):
    """После дедлайна ответы не принимаем, пока тренер не откроет доступ.

    Исключения для корректной автосдачи ровно в дедлайн (например, 17:00):
    - `allow_finish`: начатая до `available_until` сессия всегда может
      завершиться (новые ответы при этом не принимаются).
    - `allow_grace_flush`: в первые `DEADLINE_SUBMIT_GRACE_SECONDS` после
      `available_until` разрешаем финальный сброс буфера ответов для сессии,
      начатой до дедлайна (после чего сессия сразу закрывается как expired).
    """
    if session.mode == 'mistakes':
        return None
    if not session.subject_id or can_take_subject(user, session.subject):
        return None
    subject = session.subject
    started_before_deadline = (
        subject.available_until is not None
        and session.started_at <= subject.available_until
    )
    if allow_finish and started_before_deadline:
        return None
    if allow_grace_flush and started_before_deadline:
        grace_until = subject.available_until + timezone.timedelta(
            seconds=DEADLINE_SUBMIT_GRACE_SECONDS
        )
        if timezone.now() <= grace_until:
            return None
    return Response({'error': 'Срок прохождения теста истёк'},
                    status=status.HTTP_403_FORBIDDEN)


def _on_session_completed(session):
    """Пост-обработка завершённой сессии: достижения, дуэли и Telegram-отчёт."""
    import logging

    logger = logging.getLogger(__name__)
    try:
        from gamification.services import check_achievements, resolve_user_duels
        check_achievements(session.student)
        resolve_user_duels(session.student)
    except Exception:
        # Геймификация не должна ломать завершение теста
        logger.exception('gamification post-processing failed')

    try:
        from .telegram_notify import notify_session_completed
        notify_session_completed(session, async_send=True)
    except Exception:
        # Уведомления не должны ломать выдачу результата
        logger.exception('telegram notification post-processing failed')


def _validate_answer_payload(question, selected_answer, selected_answers, matching_pairs,
                             text_answer=''):
    if question.question_type == 'short_answer':
        if not (text_answer or '').strip():
            return 'Введите ответ'
        return None
    answer_ids = set(question.answers.values_list('id', flat=True))
    if selected_answer is not None and selected_answer not in answer_ids:
        return 'Выбранный вариант не относится к вопросу'
    if len(selected_answers) != len(set(selected_answers)) or not set(selected_answers).issubset(answer_ids):
        return 'Выбранные варианты не относятся к вопросу'
    if question.question_type == 'matching':
        correct_pairs = {
            str(answer.id): answer.text.rsplit(' → ', 1)[1]
            for answer in question.answers.filter(is_correct=True)
            if ' → ' in answer.text
        }
        allowed_right_values = set(correct_pairs.values())
        if any(
            str(left_id) not in correct_pairs or right_text not in allowed_right_values
            for left_id, right_text in matching_pairs.items()
        ):
            return 'Пары не относятся к вопросу'
    return None


class SubmitAnswerView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, session_id):
        try:
            session = TestSession.objects.get(id=session_id, student=request.user)
        except TestSession.DoesNotExist:
            return Response({'error': 'Сессия не найдена'}, status=status.HTTP_404_NOT_FOUND)

        access_error = _session_access_error(session, request.user)
        if access_error:
            return access_error

        if session.is_completed:
            return Response({'error': 'Тест уже завершён'}, status=status.HTTP_400_BAD_REQUEST)
        expired = _session_expired(session)

        serializer = AnswerRecordCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        question = serializer.validated_data['question']
        selected_answer = serializer.validated_data.get('selected_answer')
        selected_answers = serializer.validated_data.get('selected_answers', [])
        matching_pairs = serializer.validated_data.get('matching_pairs', {})
        text_answer = serializer.validated_data.get('text_answer', '')

        if not session.session_questions.filter(question=question).exists():
            return Response({'error': 'Вопрос не относится к этой попытке'}, status=status.HTTP_400_BAD_REQUEST)

        if question.question_type == 'single_choice' and selected_answer:
            selected_answers = [selected_answer]

        validation_error = _validate_answer_payload(
            question, selected_answer, selected_answers, matching_pairs, text_answer
        )
        if validation_error:
            return Response({'error': validation_error}, status=status.HTTP_400_BAD_REQUEST)

        _save_answer_record(session, question, selected_answer, selected_answers,
                            matching_pairs, text_answer)
        _recalc_session(session)
        # Даже после истечения времени сохраняем последний ответ, чтобы в
        # результате было видно, на что ученик успел ответить.
        if expired:
            _expire_session(session)

        return Response({
            'answered': session.answers.count(),
            'total': session.total_questions,
            'correct': session.correct_answers,
            'earned_points': session.earned_points,
            'expired': expired,
        })


class SubmitBulkAnswersView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, session_id):
        try:
            session = TestSession.objects.get(id=session_id, student=request.user)
        except TestSession.DoesNotExist:
            return Response({'error': 'Сессия не найдена'}, status=status.HTTP_404_NOT_FOUND)

        access_error = _session_access_error(session, request.user, allow_grace_flush=True)
        if access_error:
            return access_error

        if session.is_completed:
            return Response({'error': 'Тест уже завершён'}, status=status.HTTP_400_BAD_REQUEST)
        expired = _session_expired(session)

        serializer = AnswerBulkSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        prepared_answers = []
        for ans_data in serializer.validated_data['answers']:
            question = ans_data['question']
            selected_answer = ans_data.get('selected_answer')
            selected_answers = ans_data.get('selected_answers', [])
            matching_pairs = ans_data.get('matching_pairs', {})
            text_answer = ans_data.get('text_answer', '')
            if question.question_type == 'single_choice' and selected_answer:
                selected_answers = [selected_answer]
            if not session.session_questions.filter(question=question).exists():
                return Response({'error': 'Вопрос не относится к этой попытке'}, status=status.HTTP_400_BAD_REQUEST)
            validation_error = _validate_answer_payload(
                question, selected_answer, selected_answers, matching_pairs, text_answer
            )
            if validation_error:
                return Response({'error': validation_error}, status=status.HTTP_400_BAD_REQUEST)
            prepared_answers.append((question, selected_answer, selected_answers,
                                     matching_pairs, text_answer))

        with transaction.atomic():
            for prepared in prepared_answers:
                _save_answer_record(session, *prepared)

        _recalc_session(session)
        if expired:
            _expire_session(session)

        return Response({
            'answered': session.answers.count(),
            'total': session.total_questions,
            'correct': session.correct_answers,
            'earned_points': session.earned_points,
            'expired': expired,
        })


class FinishTestView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, session_id):
        try:
            session = TestSession.objects.get(id=session_id, student=request.user)
        except TestSession.DoesNotExist:
            return Response({'error': 'Сессия не найдена'}, status=status.HTTP_404_NOT_FOUND)

        access_error = _session_access_error(session, request.user, allow_finish=True)
        if access_error:
            return access_error

        # Повторное нажатие «Завершить» и авто-завершение по таймеру не должны
        # ломать экран результата: отвечаем тем же набором данных.
        if not session.is_completed:
            if _session_expired(session):
                _expire_session(session)
            else:
                _recalc_session(session)
                session.completed_at = timezone.now()
                session.is_completed = True
                session.save()
                _on_session_completed(session)
        else:
            session.refresh_from_db()

        return Response({
            'session_id': session.id,
            'total_questions': session.total_questions,
            'correct_answers': session.correct_answers,
            'score_percent': session.score_percent,
            'earned_points': session.earned_points,
            'total_points': session.total_points,
        })


class ResumeTestView(APIView):
    """Продолжить незавершённую сессию вместо создания новой.

    Когда окно доступности закрылось раньше, чем ученик нажал «Завершить»,
    ответы уже сохранены, а сам тест висит незавершённым. После открытия
    доступа человек должен договорить её, а не начинать заново.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request, subject_id):
        # Берём последнюю попытку: если ученик уже сдал более позднюю, старые
        # незавершённые сессии не должны перезаписывать результат в статистике.
        session = TestSession.objects.filter(
            student=request.user, subject_id=subject_id, mode='standard',
        ).select_related('subject').order_by('-started_at').first()
        if (not session or session.is_completed
                or not session.session_questions.exists()):
            return Response({'error': 'Незавершённой попытки нет'},
                            status=status.HTTP_404_NOT_FOUND)
        if not can_take_subject(request.user, session.subject):
            return Response({'error': 'Срок прохождения теста истёк'},
                            status=status.HTTP_403_FORBIDDEN)

        return Response(_session_payload(session, request, with_answers=True))


class TestStateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, session_id):
        try:
            session = TestSession.objects.get(id=session_id, student=request.user)
        except TestSession.DoesNotExist:
            return Response({'error': 'Сессия не найдена'}, status=status.HTTP_404_NOT_FOUND)

        access_error = _session_access_error(session, request.user)
        if access_error:
            return access_error

        answers = session.answers.all()
        time_left = max(
            0,
            int((_effective_expires_at(session, request.user) - timezone.now()).total_seconds()),
        )

        answered_ids = set()
        answer_map = {}
        for a in answers:
            answered_ids.add(a.question_id)
            answer_map[a.question_id] = {
                'selected_answer': a.selected_answer_id,
                'selected_answers': a.selected_answers,
                'matching_pairs': a.matching_pairs,
                'text_answer': a.text_answer,
            }

        meta = _session_meta(session)
        return Response({
            'session_id': session.id,
            'is_completed': session.is_completed,
            'time_left': time_left,
            'answered': list(answered_ids),
            'answer_map': answer_map,
            'earned_points': session.earned_points,
            'total_points': session.total_points,
            'correct_answers': session.correct_answers,
            'total_questions': session.total_questions,
            **meta,
        })


class ToggleFlagView(APIView):
    """Сохранить или снять флажок на вопросе активной сессии."""
    permission_classes = [IsAuthenticated]

    def post(self, request, session_id):
        try:
            session = TestSession.objects.get(id=session_id, student=request.user)
        except TestSession.DoesNotExist:
            return Response({'error': 'Сессия не найдена'}, status=status.HTTP_404_NOT_FOUND)

        access_error = _session_access_error(session, request.user)
        if access_error:
            return access_error

        if session.is_completed:
            return Response({'error': 'Тест уже завершён'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            question_id = int(request.data.get('question'))
        except (TypeError, ValueError):
            return Response({'error': 'Укажите question'}, status=status.HTTP_400_BAD_REQUEST)

        sq = TestSessionQuestion.objects.filter(session=session, question_id=question_id).first()
        if not sq:
            return Response({'error': 'Вопрос не относится к этой попытке'}, status=status.HTTP_404_NOT_FOUND)

        if 'flagged' in request.data and request.data.get('flagged') is not None:
            next_val = bool(request.data.get('flagged'))
        else:
            next_val = not sq.is_flagged

        sq.is_flagged = next_val
        sq.save(update_fields=['is_flagged'])
        return Response({'question': sq.question_id, 'flagged': sq.is_flagged})


class RetryMistakesView(APIView):
    """Запустить тренировку из ошибочных и пропущенных вопросов завершённой сессии."""
    permission_classes = [IsAuthenticated]

    def post(self, request, session_id):
        source = (
            TestSession.objects
            .select_related('subject')
            .filter(id=session_id, student=request.user, is_completed=True)
            .first()
        )
        if not source:
            return Response({'error': 'Сессия не найдена'}, status=status.HTTP_404_NOT_FOUND)

        answered_records = {r.question_id: r for r in source.answers.all()}
        sq_rows = list(source.session_questions.select_related('question').order_by('position'))

        mistake_rows = []
        if sq_rows:
            for sq in sq_rows:
                rec = answered_records.get(sq.question_id)
                if rec is None or not rec.is_correct:
                    if sq.question.question_type != 'open_answer':
                        mistake_rows.append((sq.question, sq.section))
        else:
            for rec in source.answers.select_related('question').filter(is_correct=False).order_by('id'):
                if rec.question.question_type != 'open_answer':
                    mistake_rows.append((rec.question, ''))

        if not mistake_rows:
            return Response(
                {'error': 'В этой попытке нет ошибок для повторения'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        time_limit = min(max(len(mistake_rows) * 90, 300), 7200)
        new_session = TestSession.objects.create(
            student=request.user,
            subject=source.subject,
            total_questions=len(mistake_rows),
            total_points=sum(q.points for q, _ in mistake_rows),
            time_limit=time_limit,
            mode='mistakes',
            is_ent=False,
        )
        TestSessionQuestion.objects.bulk_create([
            TestSessionQuestion(
                session=new_session,
                question=question,
                position=position,
                section=section,
            )
            for position, (question, section) in enumerate(mistake_rows, start=1)
        ])

        ordered_sections = list(dict.fromkeys(sec for _, sec in mistake_rows if sec))
        if len(ordered_sections) >= 2:
            source_sections = {
                sr.section: sr
                for sr in source.section_results.select_related('subject').all()
            }
            for sec in ordered_sections:
                group = [q for q, s in mistake_rows if s == sec]
                src_sr = source_sections.get(sec)
                TestSectionResult.objects.create(
                    session=new_session,
                    section=sec,
                    subject=src_sr.subject if src_sr else source.subject,
                    label=src_sr.label if src_sr else '',
                    total_questions=len(group),
                    points_max=sum(q.points for q in group),
                )

        payload = _session_payload(new_session, request, with_answers=False)
        payload['mode'] = 'mistakes'
        payload['source_session_id'] = source.id
        return Response(payload)


class TestResultView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, session_id):
        try:
            session = TestSession.objects.get(id=session_id, student=request.user)
        except TestSession.DoesNotExist:
            return Response({'error': 'Сессия не найдена'}, status=status.HTTP_404_NOT_FOUND)

        # Legacy ENT sessions predate the immutable section assignment.
        if session.is_ent and not session.session_questions.exists():
            _recalc_session(session)

        serializer = TestSessionDetailSerializer(session)
        return Response(serializer.data)


class StudentTestHistoryView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        sessions = TestSession.objects.filter(
            student=request.user, is_completed=True
        ).select_related('subject')
        serializer = TestSessionListSerializer(sessions, many=True)
        return Response(serializer.data)


class TeacherTestHistoryView(APIView):
    permission_classes = [IsAuthenticated, IsTeacherOrAdmin]

    def get(self, request):
        sessions = TestSession.objects.filter(
            is_completed=True
        ).select_related('subject', 'student')

        student_id = request.query_params.get('student')
        subject_id = request.query_params.get('subject')
        status_param = request.query_params.get('status', 'active')

        # Результаты деактивированных не висят в общей ленте: доступ снят,
        # но история осталась и находится фильтром «Деактивированные».
        if status_param != 'all':
            sessions = sessions.filter(student__is_active=status_param != 'inactive')

        if student_id:
            sessions = sessions.filter(student_id=student_id)
        if subject_id:
            sessions = sessions.filter(subject_id=subject_id)

        sessions = sessions.order_by('-completed_at')
        serializer = TeacherTestSessionListSerializer(sessions, many=True)
        return Response(serializer.data)


class TeacherStudentSessionsView(APIView):
    """Полная история попыток конкретного ученика по запросу (включая незавершённые)."""
    permission_classes = [IsAuthenticated, IsTeacherOrAdmin]

    def get(self, request, student_id):
        from .serializers import _session_type_label

        student = get_object_or_404(User, id=student_id, role='student')
        sessions = (
            TestSession.objects
            .filter(student=student)
            .select_related('subject')
            .prefetch_related('section_results')
            .annotate(answered_count=Count('answers'))
            .order_by('-started_at', '-id')
        )

        rows = []
        for s in sessions:
            sections = [
                {
                    'label': sr.label or sr.section,
                    'points_earned': sr.points_earned,
                    'points_max': sr.points_max,
                }
                for sr in s.section_results.all()
                if sr.points_max > 0 or sr.total_questions > 0
            ]
            rows.append({
                'id': s.id,
                'mode': s.mode,
                'type_label': _session_type_label(s),
                'subject_name': s.subject.name if s.subject_id else 'Полный ЕНТ',
                'subject_slug': s.subject.slug if s.subject_id else '',
                'is_trial': bool(s.subject_id and s.subject.slug in TRIAL_SLUGS),
                'is_completed': s.is_completed,
                'started_at': s.started_at.isoformat() if s.started_at else None,
                'completed_at': s.completed_at.isoformat() if s.completed_at else None,
                'total_questions': s.total_questions,
                'answered_count': s.answered_count,
                'correct_answers': s.correct_answers,
                'score_percent': round(s.score_percent or 0, 1),
                'sections': sections,
            })

        return Response({
            'student': {
                'id': student.id,
                'username': student.username,
                'full_name': student.full_name,
                'is_active': student.is_active,
                'date_joined': student.date_joined.isoformat() if student.date_joined else None,
                'last_login': student.last_login.isoformat() if student.last_login else None,
                'groups': list(student.student_groups.values_list('name', flat=True)),
            },
            'sessions': rows,
        })


class TeacherTestResultView(APIView):
    permission_classes = [IsAuthenticated, IsTeacherOrAdmin]

    def get(self, request, session_id):
        try:
            session = TestSession.objects.get(id=session_id)
        except TestSession.DoesNotExist:
            return Response({'error': 'Сессия не найдена'}, status=status.HTTP_404_NOT_FOUND)

        if session.is_ent and not session.session_questions.exists():
            _recalc_session(session)

        serializer = TeacherTestSessionDetailSerializer(session)
        return Response(serializer.data)


def _session_pdf_response(session, only='all'):
    from django.http import HttpResponse
    from .session_pdf import build_session_pdf

    pdf_bytes = build_session_pdf(session, only=only)
    response = HttpResponse(pdf_bytes, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="intellect_protocol_{session.id}.pdf"'
    return response


class TestResultPdfView(APIView):
    """Официальный PDF-протокол результата теста (для ученика или преподавателя)."""
    permission_classes = [IsAuthenticated]

    def get(self, request, session_id):
        qs = TestSession.objects.select_related('student', 'subject')
        if request.user.role in ('teacher', 'admin'):
            session = get_object_or_404(qs, id=session_id)
        else:
            session = get_object_or_404(qs, id=session_id, student=request.user)
        if not session.is_completed:
            return Response({'error': 'Тест ещё не завершён'}, status=status.HTTP_400_BAD_REQUEST)
        if session.is_ent and not session.session_questions.exists():
            _recalc_session(session)
        only = request.query_params.get('only', 'all')
        return _session_pdf_response(session, only=only)


class TeacherTestResultPdfView(APIView):
    """Официальный PDF-протокол результата теста для преподавателя/администратора."""
    permission_classes = [IsAuthenticated, IsTeacherOrAdmin]

    def get(self, request, session_id):
        session = get_object_or_404(
            TestSession.objects.select_related('student', 'subject'),
            id=session_id,
        )
        if not session.is_completed:
            return Response({'error': 'Тест ещё не завершён'}, status=status.HTTP_400_BAD_REQUEST)
        if session.is_ent and not session.session_questions.exists():
            _recalc_session(session)
        only = request.query_params.get('only', 'all')
        return _session_pdf_response(session, only=only)


class SendSessionTelegramView(APIView):
    """Ручная отправка отчёта по завершённой сессии в Telegram ученика."""
    permission_classes = [IsAuthenticated]

    def post(self, request, session_id):
        from .telegram_notify import send_session_report_to_student

        qs = TestSession.objects.select_related('student', 'subject')
        if request.user.role in ('teacher', 'admin'):
            session = get_object_or_404(qs, id=session_id)
        else:
            session = get_object_or_404(qs, id=session_id, student=request.user)

        if not session.is_completed:
            return Response({'error': 'Тест ещё не завершён'}, status=status.HTTP_400_BAD_REQUEST)

        ok, err = send_session_report_to_student(session)
        if not ok:
            return Response({'error': err}, status=status.HTTP_400_BAD_REQUEST)
        recipient = session.student.telegram_username or (session.student.full_name or session.student.username)
        return Response({'sent': True, 'recipient': recipient})


class TrialAccessView(APIView):
    """Тренер открывает/закрывает пробник конкретному ученику вручную."""
    permission_classes = [IsAuthenticated, IsTeacherOrAdmin]

    def _targets(self, request, from_body=False):
        source = request.data if from_body else request.query_params
        student_id = source.get('student_id')
        subject_id = source.get('subject_id')
        student = User.objects.filter(id=student_id, role='student').first()
        subject = Subject.objects.filter(id=subject_id, slug__in=TRIAL_SLUGS).first()
        if not student or not subject:
            return None, None, Response(
                {'error': 'Ученик или пробный вариант не найден'},
                status=status.HTTP_404_NOT_FOUND,
            )
        return student, subject, None

    def get(self, request):
        subject_id = request.query_params.get('subject_id')
        qs = TrialAccess.objects.select_related('student', 'subject', 'granted_by')
        if subject_id:
            qs = qs.filter(subject_id=subject_id)
        return Response([
            {
                'student_id': row.student_id,
                'student_name': row.student.full_name or row.student.username,
                'subject_id': row.subject_id,
                'subject_name': row.subject.name,
                'granted_by': row.granted_by.username if row.granted_by else '',
                'created_at': row.created_at.isoformat(),
                'note': row.note,
            }
            for row in qs.order_by('-created_at')
        ])

    def post(self, request):
        student, subject, error = self._targets(request, from_body=True)
        if error:
            return error
        access, created = TrialAccess.objects.get_or_create(
            student=student, subject=subject,
            defaults={
                'granted_by': request.user,
                'note': str(request.data.get('note', ''))[:500],
            },
        )
        log_action(request, 'Открыт ручной доступ к пробнику',
                   target_type='student', target_id=student.id,
                   target_name=student.full_name or student.username,
                   details=f'{subject.slug}: {request.data.get("note", "")}')
        return Response({
            'student_id': student.id, 'subject_id': subject.id,
            'is_open': True, 'created_at': access.created_at.isoformat(),
        }, status=status.HTTP_201_CREATED)

    def delete(self, request):
        student, subject, error = self._targets(request)
        if error:
            return error
        TrialAccess.objects.filter(student=student, subject=subject).delete()
        log_action(request, 'Закрыт ручной доступ к пробнику',
                   target_type='student', target_id=student.id,
                   target_name=student.full_name or student.username,
                   details=subject.slug)
        return Response({'student_id': student.id, 'subject_id': subject.id,
                         'is_open': False})


class TrialAccessStatsView(APIView):
    """Кто сдал и кто не сдал пробник из учеников выбранной группы."""
    permission_classes = [IsAuthenticated, IsTeacherOrAdmin]

    def get(self, request):
        group_id = request.query_params.get('group_id')
        subject_id = request.query_params.get('subject_id')
        group = StudyGroup.objects.filter(id=group_id).first()
        subject = Subject.objects.filter(id=subject_id, slug__in=TRIAL_SLUGS).first()
        if not group or not subject:
            return Response({'error': 'Группа или пробный вариант не найден'},
                            status=status.HTTP_404_NOT_FOUND)

        # В отчёте нужны все зарегистрированные в группе, включая тех, у кого
        # доступ уже снят: факт сдачи/несдачи от этого не меняется.
        students = group.students.filter(role='student').order_by('full_name', 'username')
        opened = set(TrialAccess.objects.filter(
            subject=subject, student__in=students).values_list('student_id', flat=True))

        latest = {}
        sessions = TestSession.objects.filter(
            subject=subject, student__in=students, is_completed=True,
        ).select_related('student').order_by('completed_at', 'id')
        for session in sessions:
            latest[session.student_id] = session

        results = []
        for student in students:
            session = latest.get(student.id)
            results.append({
                'student_id': student.id,
                'student_name': student.full_name or student.username,
                'username': student.username,
                'is_active': student.is_active,
                'submitted': session is not None,
                'completed_at': session.completed_at.isoformat() if session else None,
                'score_percent': round(session.score_percent, 1) if session else None,
                'session_id': session.id if session else None,
                'manual_access': student.id in opened,
            })

        submitted = sum(1 for row in results if row['submitted'])
        return Response({
            'group': {'id': group.id, 'name': group.name},
            'subject': {'id': subject.id, 'name': subject.name, 'slug': subject.slug,
                        'available_from': subject.available_from.isoformat()
                        if subject.available_from else None,
                        'available_until': subject.available_until.isoformat()
                        if subject.available_until else None,
                        'is_open_now': subject.is_available_now()},
            'summary': {
                'total': len(results),
                'submitted': submitted,
                'not_submitted': len(results) - submitted,
                'manual_access': len(opened),
            },
            'results': results,
        })


class TestPreviewView(APIView):
    permission_classes = [IsAuthenticated, IsTeacherOrAdmin]

    def post(self, request):
        subject_id = request.data.get('subject_id')
        num_questions = request.data.get('num_questions', 24)
        topic_id = request.data.get('topic_id')
        source_type = request.data.get('source_type')

        try:
            subject_id = int(subject_id)
        except (TypeError, ValueError):
            return Response({'error': 'subject_id required'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            num_questions = max(1, min(100, int(num_questions)))
        except (TypeError, ValueError):
            num_questions = 24

        qs = Question.objects.filter(topic__subject_id=subject_id)
        if topic_id:
            qs = qs.filter(topic_id=topic_id)
        if source_type:
            qs = qs.filter(source_type=source_type)

        questions = list(qs.order_by('?')[:num_questions])

        if not questions:
            return Response({'error': 'Нет вопросов по заданным фильтрам'}, status=status.HTTP_400_BAD_REQUEST)

        serializer = QuestionDetailSerializer(questions, many=True, context={'request': request})
        return Response({
            'subject_id': subject_id,
            'total_questions': len(questions),
            'questions': serializer.data,
        })


class AuthorialTestListView(APIView):
    permission_classes = [IsAuthenticated, IsTeacherOrAdmin]

    def get(self, request):
        from collections import defaultdict
        qs = Question.objects.filter(source_type='authorial').select_related('topic')
        groups = defaultdict(lambda: {'topic': '', 'topic_id': 0, 'subject': '', 'count': 0, 'form_id': ''})
        for q in qs:
            parts = q.external_id.rsplit('/', 1)
            form_id = parts[0] if len(parts) > 1 else q.external_id
            groups[form_id]['topic'] = q.topic.name
            groups[form_id]['topic_id'] = q.topic.id
            groups[form_id]['subject'] = q.topic.subject.name
            groups[form_id]['count'] += 1
            groups[form_id]['form_id'] = form_id

        result = sorted(groups.values(), key=lambda x: -x['count'])
        return Response(result)


class AuthorialTestDetailView(APIView):
    permission_classes = [IsAuthenticated, IsTeacherOrAdmin]

    def get(self, request, form_id):
        from django.db.models import Prefetch
        from subjects.models import Answer
        from subjects.serializers import QuestionDetailSerializer
        from subjects.views import attach_question_attempts_count

        qs = (
            Question.objects
            .filter(source_type='authorial')
            .select_related('topic__subject')
            .prefetch_related(Prefetch('answers', queryset=Answer.objects.order_by('id')))
            .order_by('id')
        )
        questions = []
        for q in qs:
            parts = q.external_id.rsplit('/', 1)
            q_form_id = parts[0] if len(parts) > 1 else q.external_id
            if q_form_id == form_id:
                questions.append(q)
        serializer = QuestionDetailSerializer(questions, many=True, context={'request': request})
        items = list(serializer.data)
        attach_question_attempts_count(items)
        topic_name = questions[0].topic.name if questions else ''
        subject_name = questions[0].topic.subject.name if questions else ''
        return Response({
            'form_id': form_id,
            'subject': subject_name,
            'topic': topic_name,
            'count': len(questions),
            'questions': items,
        })


class AuthorialTestDeleteView(APIView):
    permission_classes = [IsAuthenticated, IsTeacherOrAdmin]

    def delete(self, request, form_id):
        qs = Question.objects.filter(source_type='authorial')
        deleted = 0
        for q in qs:
            parts = q.external_id.rsplit('/', 1)
            q_form_id = parts[0] if len(parts) > 1 else q.external_id
            if q_form_id == form_id:
                q.delete()
                deleted += 1
        if deleted:
            return Response({'deleted': deleted, 'form_id': form_id})
        return Response({'error': 'Тест не найден'}, status=status.HTTP_404_NOT_FOUND)


class AIExplainView(APIView):
    permission_classes = [IsAuthenticated]
    # Лимит AI-запросов в сутки (для авторизованных — по пользователю)
    from rest_framework.throttling import ScopedRateThrottle
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'ai_explain'

    def post(self, request, session_id):
        from .result_analytics import format_correct_answer, format_selected_answer

        answer_id = request.data.get('answer_record_id')
        question_id = request.data.get('question_id')
        force = bool(request.data.get('force'))

        try:
            session = TestSession.objects.select_related('subject').get(id=session_id)
        except TestSession.DoesNotExist:
            return Response({'error': 'Сессия не найдена'}, status=404)

        # Студент может разбирать только свои тесты
        if request.user.role == 'student' and session.student != request.user:
            return Response({'error': 'Доступ запрещён'}, status=403)

        record = None
        question = None

        if answer_id:
            try:
                record = (
                    AnswerRecord.objects
                    .select_related('question', 'selected_answer')
                    .prefetch_related('question__answers')
                    .get(id=answer_id, session=session)
                )
                question = record.question
            except AnswerRecord.DoesNotExist:
                return Response({'error': 'Не найдено'}, status=404)
        elif question_id:
            sq = (
                session.session_questions
                .select_related('question')
                .prefetch_related('question__answers')
                .filter(question_id=question_id)
                .first()
            )
            if sq:
                question = sq.question
                record = (
                    AnswerRecord.objects
                    .select_related('selected_answer')
                    .prefetch_related('question__answers')
                    .filter(session=session, question=question)
                    .first()
                )
            else:
                record = (
                    AnswerRecord.objects
                    .select_related('question', 'selected_answer')
                    .prefetch_related('question__answers')
                    .filter(session=session, question_id=question_id)
                    .first()
                )
                if record:
                    question = record.question
            if not question:
                return Response({'error': 'Вопрос не найден в этой попытке'}, status=404)
        else:
            return Response({'error': 'Укажите answer_record_id или question_id'}, status=400)

        selected_text = format_selected_answer(record) if record else 'Вопрос пропущен (ответ не дан)'
        correct_text = format_correct_answer(question)
        clean_question = strip_source_number(question.text)

        cached_text = (question.ai_explanation or '').strip()
        if cached_text and not cached_text.startswith('⚠️') and not force:
            return Response({
                'answer_record_id': record.id if record else None,
                'question_id': question.id,
                'question_text': clean_question,
                'correct_answer': correct_text,
                'selected_answer': selected_text,
                'explanation': cached_text,
                'cached': True,
            })

        hf_token = getattr(settings, 'HF_API_TOKEN', '')
        gemini_key = getattr(settings, 'GEMINI_API_KEY', '')
        if not gemini_key and not hf_token:
            return Response(
                {'error': 'AI-разбор временно не настроен на сервере'},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        slug = getattr(session.subject, 'slug', '') or ''
        is_nuet = getattr(session.subject, 'track', '') == 'nuet' or slug.startswith('nuet-')
        if is_nuet:
            system_prompt = (
                'Ты репетитор по подготовке к экзамену NUET (Mathematics и Critical Thinking). '
                'Отвечай на русском языке, чётко и по шагам. Математические формулы пиши в LaTeX и оборачивай в $...$.'
            )
        else:
            system_prompt = (
                'Ты опытный репетитор по подготовке к ЕНТ. '
                'Отвечай на русском языке, чётко и по шагам. Математические формулы пиши в LaTeX и оборачивай в $...$.'
            )

        prompt = (
            f"Вопрос: {clean_question}\n"
            f"Правильный ответ: {correct_text}\n"
            f"Ответ ученика: {selected_text}\n\n"
            f"Объясни: 1) почему ответ ученика неверный (или с чего начать, если вопрос пропущен); "
            f"2) пошаговое решение к правильному ответу; "
            f"3) короткий вывод или приём на будущее (всего 4–7 предложений)."
        )
        full_prompt = f'{system_prompt}\n\n{prompt}'

        ai_explanation = ''
        last_error = ''

        # Сначала пробуем Gemini (основной)
        if gemini_key:
            try:
                data = json.dumps({
                    'contents': [{
                        'parts': [{'text': full_prompt}]
                    }],
                    'generationConfig': {
                        'maxOutputTokens': 900,
                        'temperature': 0.5,
                    },
                }).encode('utf-8')
                url = f'https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={gemini_key}'
                req = urllib.request.Request(url, data=data, headers={'Content-Type': 'application/json'})
                with urllib.request.urlopen(req, timeout=25) as resp:
                    result = json.loads(resp.read())
                    ai_explanation = result['candidates'][0]['content']['parts'][0]['text'].strip()
            except Exception as e:
                ai_explanation = ''
                last_error = str(e)[:120]

        # Если Gemini не сработал — пробуем Hugging Face
        if not ai_explanation and hf_token:
            try:
                data = json.dumps({
                    'inputs': f'<s>[INST] {full_prompt} [/INST]',
                    'parameters': {'max_new_tokens': 700, 'temperature': 0.5},
                }).encode('utf-8')
                req = urllib.request.Request(
                    'https://router.huggingface.co/hf-inference/models/mistralai/Mistral-7B-Instruct-v0.3',
                    data=data, headers={
                        'Content-Type': 'application/json',
                        'Authorization': f'Bearer {hf_token}',
                    },
                )
                with urllib.request.urlopen(req, timeout=30) as resp:
                    result = json.loads(resp.read())
                    ai_explanation = result[0]['generated_text'].strip()
                    if '[/INST]' in ai_explanation:
                        ai_explanation = ai_explanation.split('[/INST]')[-1].strip()
            except urllib.error.HTTPError as e:
                body = e.read().decode('utf-8')[:200]
                last_error = f'AI ({e.code}): {body}'
                ai_explanation = ''
            except Exception as e:
                last_error = str(e)[:120]
                ai_explanation = ''

        if not ai_explanation:
            return Response(
                {'error': f'Не удалось получить AI-разбор: {last_error or "нет ответа от модели"}'},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        question.ai_explanation = ai_explanation
        question.save(update_fields=['ai_explanation'])

        return Response({
            'answer_record_id': record.id if record else None,
            'question_id': question.id,
            'question_text': clean_question,
            'correct_answer': correct_text,
            'selected_answer': selected_text,
            'explanation': ai_explanation,
            'cached': False,
        })
