from rest_framework import serializers
from .models import TestSession, TestSectionResult, AnswerRecord
from subjects.serializers import AnswerDetailSerializer, QuestionDetailSerializer
from subjects.models import Question
from subjects.taxonomy import resolve_question_subtopic
from .text import strip_source_number
from .result_analytics import (
    build_session_analytics,
    clean_explanation,
    format_correct_answer,
    format_selected_answer,
    resolve_effective_sections,
)


def _question_image_url(q):
    if q.image:
        try:
            return q.image.url
        except Exception:
            pass
    if q.image_ref and '/' in q.image_ref:
        return q.image_ref
    return None


def _build_review_items(session):
    """Полный список вопросов попытки (включая пропущенные) в порядке выдачи."""
    session_questions = list(
        session.session_questions
        .select_related('question__topic__subject')
        .prefetch_related('question__answers')
        .order_by('position')
    )
    records = list(
        session.answers
        .select_related('question__topic__subject', 'selected_answer')
        .prefetch_related('question__answers')
        .all()
    )
    record_by_qid = {r.question_id: r for r in records}

    topic_to_section = {}
    if not session_questions or any(not sq.section for sq in session_questions):
        for sr in resolve_effective_sections(session):
            if sr.label:
                topic_to_section[sr.label.strip().casefold()] = sr.section

    if session_questions:
        ordered = [
            (
                sq.question,
                sq.position,
                sq.section or topic_to_section.get((sq.question.topic.name or '').strip().casefold() if sq.question.topic_id else '', ''),
                record_by_qid.get(sq.question_id),
                bool(sq.is_flagged),
            )
            for sq in session_questions
        ]
    else:
        ordered = [
            (r.question, idx, topic_to_section.get((r.question.topic.name or '').strip().casefold() if r.question.topic_id else '', ''), r, False)
            for idx, r in enumerate(records, start=1)
        ]

    items = []
    for q, position, section, rec, is_flagged in ordered:
        is_answered = rec is not None
        items.append({
            'id': rec.id if rec else f'q-{q.id}',
            'answer_record_id': rec.id if rec else None,
            'question_id': q.id,
            'position': position,
            'section': section,
            'is_flagged': is_flagged,
            'topic_name': q.topic.name if q.topic_id else '',
            'subtopic': resolve_question_subtopic(q),
            'task_type': (q.task_type or '').strip(),
            'difficulty': q.difficulty,
            'question_text': strip_source_number(q.text),
            'question_type': q.question_type,
            'question_image': _question_image_url(q),
            'is_answered': is_answered,
            'is_skipped': not is_answered,
            'is_correct': rec.is_correct if rec else False,
            'points_earned': rec.points_earned if rec else 0,
            'points_max': rec.points_max if rec else q.points,
            'selected_answer_text': format_selected_answer(rec) if rec else '—',
            'correct_answer_text': format_correct_answer(q),
            'selected_answers': rec.selected_answers if rec else [],
            'matching_pairs': rec.matching_pairs if rec else {},
            'text_answer': rec.text_answer if rec else '',
            'explanation': clean_explanation(q.explanation or ''),
            'ai_explanation': q.ai_explanation or '',
        })
    return items


class AnswerRecordSerializer(serializers.ModelSerializer):
    question_id = serializers.IntegerField(source='question.id', read_only=True)
    question_text = serializers.SerializerMethodField()
    question_type = serializers.CharField(source='question.question_type', read_only=True)
    question_image = serializers.SerializerMethodField()
    topic_name = serializers.CharField(source='question.topic.name', read_only=True, default='')
    subtopic = serializers.SerializerMethodField()
    task_type = serializers.CharField(source='question.task_type', read_only=True, default='')
    difficulty = serializers.CharField(source='question.difficulty', read_only=True, default='')
    explanation = serializers.SerializerMethodField()
    ai_explanation = serializers.CharField(source='question.ai_explanation', read_only=True, default='')
    selected_answer_text = serializers.SerializerMethodField()
    correct_answer_text = serializers.SerializerMethodField()
    matching_pairs = serializers.JSONField(read_only=True)
    selected_answers = serializers.JSONField(read_only=True)
    section = serializers.SerializerMethodField()
    position = serializers.SerializerMethodField()

    class Meta:
        model = AnswerRecord
        fields = ('id', 'question_id', 'question_text', 'question_type', 'question_image',
                  'topic_name', 'subtopic', 'task_type', 'difficulty', 'explanation', 'ai_explanation',
                  'selected_answer_text', 'correct_answer_text',
                  'selected_answers', 'matching_pairs', 'text_answer',
                  'is_correct', 'points_earned', 'points_max',
                  'section', 'position')

    def get_subtopic(self, obj):
        return resolve_question_subtopic(obj.question)

    def get_section(self, obj):
        return self.context.get('positions', {}).get(obj.question_id, (0, ''))[1]

    def get_position(self, obj):
        return self.context.get('positions', {}).get(obj.question_id, (0, 0))[0]

    def get_question_text(self, obj):
        return strip_source_number(obj.question.text)

    def get_explanation(self, obj):
        return clean_explanation(obj.question.explanation or '')

    def get_selected_answer_text(self, obj):
        return format_selected_answer(obj)

    def get_question_image(self, obj):
        return _question_image_url(obj.question)

    def get_correct_answer_text(self, obj):
        return format_correct_answer(obj.question)


class AnswerRecordCreateSerializer(serializers.ModelSerializer):
    selected_answer = serializers.IntegerField(required=False, allow_null=True)
    selected_answers = serializers.ListField(
        child=serializers.IntegerField(), required=False, default=list,
        max_length=3, label='Выбранные ответы',
    )
    matching_pairs = serializers.JSONField(required=False, default=dict, label='Пары соответствия')
    text_answer = serializers.CharField(required=False, allow_blank=True, default='',
                                        max_length=500, label='Ответ текстом')
    question = serializers.IntegerField()

    class Meta:
        model = AnswerRecord
        fields = ('question', 'selected_answer', 'selected_answers', 'matching_pairs',
                  'text_answer')

    def validate_question(self, value):
        if isinstance(value, int):
            try:
                return Question.objects.get(id=value)
            except Question.DoesNotExist:
                raise serializers.ValidationError('Вопрос не найден')
        return value


class TestSectionResultSerializer(serializers.ModelSerializer):
    section_display = serializers.CharField(source='get_section_display', read_only=True)
    subject_name = serializers.CharField(source='subject.name', read_only=True, default='')

    class Meta:
        model = TestSectionResult
        fields = ('section', 'section_display', 'subject_name', 'label',
                  'total_questions', 'answered', 'correct_answers',
                  'points_earned', 'points_max')


def _session_type_label(obj):
    if obj.mode == 'mistakes':
        return f'Ошибки · {obj.subject.name}' if obj.subject else 'Работа над ошибками'
    if obj.is_ent:
        return 'ЕНТ'
    return obj.subject.name if obj.subject else 'Тест'


class TestSessionListSerializer(serializers.ModelSerializer):
    subject_name = serializers.CharField(source='subject.name', read_only=True, default='')
    subject_icon = serializers.CharField(source='subject.icon', read_only=True, default='')
    type_label = serializers.SerializerMethodField()

    class Meta:
        model = TestSession
        fields = ('id', 'subject_name', 'subject_icon', 'started_at', 'completed_at',
                  'total_questions', 'correct_answers', 'score_percent',
                  'is_completed', 'total_points', 'earned_points', 'is_ent', 'mode', 'type_label')

    def get_type_label(self, obj):
        return _session_type_label(obj)


class _SessionDetailBaseSerializer(serializers.ModelSerializer):
    student_name = serializers.CharField(source='student.full_name', read_only=True)
    student_username = serializers.CharField(source='student.username', read_only=True)
    student_groups = serializers.SerializerMethodField()
    subject_name = serializers.CharField(source='subject.name', read_only=True, default='')
    subject_slug = serializers.CharField(source='subject.slug', read_only=True, default='')
    subject_track = serializers.CharField(source='subject.track', read_only=True, default='')
    answers = serializers.SerializerMethodField()
    items = serializers.SerializerMethodField()
    sections = serializers.SerializerMethodField()
    analytics = serializers.SerializerMethodField()

    def get_student_groups(self, obj):
        return list(obj.student.student_groups.values_list('name', flat=True))

    def get_answers(self, obj):
        records = (
            obj.answers
            .select_related('question__topic__subject', 'selected_answer')
            .prefetch_related('question__answers')
            .all()
        )
        topic_to_section = {
            (sr.label or '').strip().casefold(): sr.section
            for sr in resolve_effective_sections(obj)
            if sr.label
        }
        positions = {
            row.question_id: (
                row.position,
                row.section or topic_to_section.get(
                    (row.question.topic.name or '').strip().casefold() if row.question.topic_id else '', ''
                ),
            )
            for row in obj.session_questions.select_related('question__topic').all()
        }
        return AnswerRecordSerializer(
            records, many=True, context={'positions': positions},
        ).data

    def get_items(self, obj):
        return _build_review_items(obj)

    def get_sections(self, obj):
        records = resolve_effective_sections(
            obj, list(obj.section_results.select_related('subject').order_by('id'))
        )
        return TestSectionResultSerializer(records, many=True).data

    def get_analytics(self, obj):
        return build_session_analytics(obj)


class TestSessionDetailSerializer(_SessionDetailBaseSerializer):
    class Meta:
        model = TestSession
        fields = ('id', 'student_name', 'student_username', 'student_groups',
                  'subject_name', 'subject_slug', 'subject_track', 'mode',
                  'started_at', 'completed_at', 'total_questions', 'correct_answers',
                  'score_percent', 'is_completed', 'is_ent', 'time_limit',
                  'total_points', 'earned_points', 'answers', 'items', 'sections',
                  'analytics')


class StartTestSerializer(serializers.Serializer):
    subject_id = serializers.IntegerField(required=False, allow_null=True)
    num_questions = serializers.IntegerField(required=False, min_value=1, max_value=40)
    topic_ids = serializers.ListField(
        child=serializers.IntegerField(), required=False, default=list,
        label='ID тем (тренировка по темам)',
    )
    mode = serializers.ChoiceField(choices=['standard', 'rush'], default='standard')


class StartEntSerializer(serializers.Serializer):
    profile1_id = serializers.IntegerField(label='Профильный предмет 1')
    profile2_id = serializers.IntegerField(label='Профильный предмет 2')


class StartTrialSerializer(serializers.Serializer):
    """Старт ЕНТ-пробника: полный (обязательные + 0–2 профиля) или только 1 предмет."""
    subject_id = serializers.IntegerField()
    profile_ids = serializers.ListField(
        child=serializers.IntegerField(), min_length=0, max_length=2,
        required=False, default=list,
        label='Профильные предметы (необязательно)',
    )
    single_role = serializers.ChoiceField(
        choices=['history', 'math_lit', 'math', 'physics', 'geography'],
        required=False, allow_null=True, allow_blank=True,
        label='Сдать только 1 предмет',
    )


class AnswerBulkSerializer(serializers.Serializer):
    answers = serializers.ListField(child=AnswerRecordCreateSerializer())


class TeacherTestSessionListSerializer(serializers.ModelSerializer):
    subject_name = serializers.CharField(source='subject.name', read_only=True, default='')
    subject_icon = serializers.CharField(source='subject.icon', read_only=True, default='')
    student_name = serializers.CharField(source='student.full_name', read_only=True)
    student_username = serializers.CharField(source='student.username', read_only=True)
    student_groups = serializers.SerializerMethodField()
    type_label = serializers.SerializerMethodField()

    class Meta:
        model = TestSession
        fields = ('id', 'student_name', 'student_username', 'subject_name', 'subject_icon',
                  'student_groups', 'started_at', 'completed_at', 'total_questions',
                  'correct_answers', 'score_percent', 'is_completed', 'is_ent', 'mode', 'type_label')

    def get_type_label(self, obj):
        return _session_type_label(obj)

    def get_student_groups(self, obj):
        return list(obj.student.student_groups.values_list('name', flat=True))


class TeacherTestSessionDetailSerializer(_SessionDetailBaseSerializer):
    student_id = serializers.IntegerField(source='student.id', read_only=True)

    class Meta:
        model = TestSession
        fields = ('id', 'student_id', 'student_name', 'student_username', 'student_groups',
                  'subject_name', 'subject_slug', 'subject_track', 'mode',
                  'started_at', 'completed_at', 'total_questions', 'correct_answers',
                  'score_percent', 'is_completed', 'is_ent', 'time_limit',
                  'total_points', 'earned_points', 'answers', 'items', 'sections',
                  'analytics')
