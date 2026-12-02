"""Автотесты предметно-тематической аналитики, рекомендаций и авторазметки."""
from __future__ import annotations

import json
from io import BytesIO, StringIO
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from dashboard.views import _weak_topics_for
from subjects.models import Answer, Question, Subject, Topic
from subjects.taxonomy import (
    detect_question_domain,
    get_topic_advice,
    resolve_question_subtopic,
)
from tests.models import AnswerRecord, TestSectionResult, TestSession, TestSessionQuestion
from tests.result_analytics import build_session_analytics
from tests.serializers import TestSessionDetailSerializer
from tests.session_pdf import build_session_pdf

User = get_user_model()
TEST_PWD = 'TopicAnalytics!99'


def _make_mc(topic, text, subtopic='', task_type='', points=1.0, diff='medium'):
    q = Question.objects.create(
        topic=topic,
        text=text,
        subtopic=subtopic,
        task_type=task_type,
        difficulty=diff,
        question_type='single_choice',
        points=points,
        verification_status='verified',
    )
    ok = Answer.objects.create(question=q, text='Верный', is_correct=True)
    bad = Answer.objects.create(question=q, text='Неверный', is_correct=False)
    return q, ok, bad


class TaxonomyTest(TestCase):
    def test_detects_domain_and_translates_legacy_topics(self):
        math_lit_subj = Subject.objects.create(name='Матграмотность', slug='math_profile', track='ent')
        t_ml = Topic.objects.create(name='Math Modeling', subject=math_lit_subj)
        q_ml = Question.objects.create(topic=t_ml, text='Задача')
        self.assertEqual(detect_question_domain(q_ml), 'math_lit')
        self.assertEqual(resolve_question_subtopic(q_ml), 'Текстовые задачи')

        math_subj = Subject.objects.create(name='Математика', slug='math', track='ent')
        t_pl = Topic.objects.create(name='Planimetry', subject=math_subj)
        q_pl = Question.objects.create(topic=t_pl, text='Треугольник')
        self.assertEqual(detect_question_domain(q_pl), 'math')
        self.assertEqual(resolve_question_subtopic(q_pl), 'Планиметрия')

        ent2 = Subject.objects.create(name='ЕНТ 02', slug='ent-02', track='ent')
        t_hist = Topic.objects.create(name='История Казахстана', subject=ent2)
        q_untagged = Question.objects.create(topic=t_hist, text='1 вопрос')
        self.assertEqual(detect_question_domain(q_untagged), 'history')
        self.assertEqual(resolve_question_subtopic(q_untagged), '')

        q_untagged.subtopic = 'Монгольская эпоха и Золотая Орда'
        self.assertEqual(resolve_question_subtopic(q_untagged), 'Монгольская эпоха и Золотая Орда')

        nuet1 = Subject.objects.create(name='NUET 01', slug='nuet-01', track='nuet')
        t_crit = Topic.objects.create(name='NUET. Thinking Skills', subject=nuet1)
        q_crit = Question.objects.create(topic=t_crit, text='Q1')
        self.assertEqual(detect_question_domain(q_crit), 'nuet_crit')

        self.assertIn('синусов', get_topic_advice('math', 'Планиметрия').lower())


class TopicAnalyticsAndPdfTest(TestCase):
    def setUp(self):
        self.student = User.objects.create_user(
            username='ta_student', password=TEST_PWD, role='student',
            grade=11, track='ent', full_name='Асан Тестов',
        )
        self.subj = Subject.objects.create(name='Пробные от INTELLECT · ЕНТ 02', slug='ent-02', track='ent')
        self.t_math = Topic.objects.create(name='Пробный тест по Математике №2', subject=self.subj)
        self.t_hist = Topic.objects.create(name='История Казахстана', subject=self.subj)

        # Тригонометрия: 0/3 верно (проигрыш -3 б.)
        self.q_trig1, _, bad_t1 = _make_mc(self.t_math, 'Q1', 'Тригонометрия', 'Формула двойного угла')
        self.q_trig2, _, bad_t2 = _make_mc(self.t_math, 'Q2', 'Тригонометрия', 'Тригонометрическое уравнение')
        self.q_trig3, _, _ = _make_mc(self.t_math, 'Q3', 'Тригонометрия', 'Формула двойного угла')

        # Планиметрия: 2/2 верно (сильная тема)
        self.q_plan1, ok_p1, _ = _make_mc(self.t_math, 'Q4', 'Планиметрия', 'Площадь треугольника')
        self.q_plan2, ok_p2, _ = _make_mc(self.t_math, 'Q5', 'Планиметрия', 'Углы в окружности')

        # История Казахстана: 1/2 верно (-1 б.)
        self.q_hist1, ok_h1, _ = _make_mc(self.t_hist, 'Q6', 'Тюркские каганаты и средневековые государства', 'Столицы каганатов')
        self.q_hist2, _, bad_h2 = _make_mc(self.t_hist, 'Q7', 'Тюркские каганаты и средневековые государства', 'Правители Тюргешей')

        now = timezone.now()
        self.session = TestSession.objects.create(
            student=self.student,
            subject=self.subj,
            total_questions=7,
            correct_answers=3,
            total_points=7.0,
            earned_points=3.0,
            score_percent=42.9,
            is_completed=True,
            started_at=now - timezone.timedelta(minutes=25),
            completed_at=now,
        )
        issued = [
            (self.q_trig1, 1, 'profile1'),
            (self.q_trig2, 2, 'profile1'),
            (self.q_trig3, 3, 'profile1'),
            (self.q_plan1, 4, 'profile1'),
            (self.q_plan2, 5, 'profile1'),
            (self.q_hist1, 6, 'history'),
            (self.q_hist2, 7, 'history'),
        ]
        for q, pos, sec in issued:
            TestSessionQuestion.objects.create(session=self.session, question=q, position=pos, section=sec)

        TestSectionResult.objects.create(
            session=self.session, section='profile1', subject=self.subj, label='Математика №2',
            total_questions=5, answered=4, correct_answers=2, points_earned=2.0, points_max=5.0,
        )
        TestSectionResult.objects.create(
            session=self.session, section='history', subject=self.subj, label='История Казахстана',
            total_questions=2, answered=2, correct_answers=1, points_earned=1.0, points_max=2.0,
        )

        # Q3 специально пропущен, чтобы проверить и wrong, и skipped в рекомендациях
        AnswerRecord.objects.create(session=self.session, question=self.q_trig1, selected_answer=bad_t1, is_correct=False, points_earned=0, points_max=1)
        AnswerRecord.objects.create(session=self.session, question=self.q_trig2, selected_answer=bad_t2, is_correct=False, points_earned=0, points_max=1)
        AnswerRecord.objects.create(session=self.session, question=self.q_plan1, selected_answer=ok_p1, is_correct=True, points_earned=1, points_max=1)
        AnswerRecord.objects.create(session=self.session, question=self.q_plan2, selected_answer=ok_p2, is_correct=True, points_earned=1, points_max=1)
        AnswerRecord.objects.create(session=self.session, question=self.q_hist1, selected_answer=ok_h1, is_correct=True, points_earned=1, points_max=1)
        AnswerRecord.objects.create(session=self.session, question=self.q_hist2, selected_answer=bad_h2, is_correct=False, points_earned=0, points_max=1)

    def test_topic_breakdown_recommendations_insight_and_serializer(self):
        analytics = build_session_analytics(self.session)
        bd = analytics['topic_breakdown']
        self.assertEqual(len(bd), 3)

        recs = analytics['recommendations']
        self.assertEqual([r['subtopic'] for r in recs], [
            'Тригонометрия',
            'Тюркские каганаты и средневековые государства',
        ])
        self.assertEqual(recs[0]['priority'], 'high')
        self.assertEqual(recs[0]['lost_points'], 3)
        self.assertEqual(recs[0]['wrong'], 2)
        self.assertEqual(recs[0]['skipped'], 1)
        self.assertEqual(recs[0]['wrong_task_types'][0], 'Формула двойного угла')
        self.assertIn('окружности', recs[0]['advice'].lower())

        strong = analytics['strong_topics']
        self.assertEqual(len(strong), 1)
        self.assertEqual(strong[0]['subtopic'], 'Планиметрия')
        self.assertEqual(strong[0]['accuracy'], 100)

        self.assertIn('Тригонометрия', analytics['insight'])

        serialized = TestSessionDetailSerializer(self.session).data
        self.assertEqual(serialized['items'][0]['subtopic'], 'Тригонометрия')
        self.assertEqual(serialized['items'][0]['task_type'], 'Формула двойного угла')

    def test_pdf_renders_with_topic_diagnostics_and_dashboard_uses_subtopic(self):
        pdf_bytes = build_session_pdf(self.session)
        self.assertTrue(pdf_bytes.startswith(b'%PDF-'))
        self.assertGreater(len(pdf_bytes), 5000)

        weak = _weak_topics_for(self.student, limit=10, min_answers=2, max_accuracy=60.0)
        self.assertEqual([w['topic'] for w in weak], [
            'Тригонометрия',
            'Тюркские каганаты и средневековые государства',
        ])
        self.assertEqual(weak[0]['accuracy'], 0.0)
        self.assertEqual(weak[1]['accuracy'], 50.0)


class TagQuestionsCommandTest(TestCase):
    def setUp(self):
        self.subj = Subject.objects.create(name='ЕНТ 03', slug='ent-03', track='ent')
        self.t_hist = Topic.objects.create(name='История Казахстана', subject=self.subj)
        self.q_ok = Question.objects.create(topic=self.t_hist, text='В каком году образовалось Казахское ханство?')
        Answer.objects.create(question=self.q_ok, text='1465', is_correct=True)
        self.q_bad = Question.objects.create(topic=self.t_hist, text='Что такое нуклеус?')
        Answer.objects.create(question=self.q_bad, text='Каменный желвак', is_correct=True)

    def test_tags_valid_questions_and_skips_out_of_taxonomy(self):
        responses = [
            json.dumps({
                'subtopic': 'Образование и укрепление Казахского ханства',
                'task_type': 'Дата основания ханства',
                'difficulty': 'easy',
            }),
            json.dumps({
                'subtopic': 'Выдуманная тема вне списка',
                'task_type': 'Археология',
                'difficulty': 'medium',
            }),
        ]
        call_idx = {'i': 0}

        class _FakeResp:
            def __init__(self, txt):
                self._txt = txt

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                payload = {'candidates': [{'content': {'parts': [{'text': self._txt}]}}]}
                return json.dumps(payload).encode('utf-8')

        def fake_urlopen(req, timeout=60):
            # Убедимся, что порядок может быть любой: для нуклеуса возвращаем невалидную тему,
            # а для Казахского ханства — валидную.
            body = json.loads(req.data.decode('utf-8'))
            prompt_txt = body['contents'][0]['parts'][-1]['text']
            if 'Казахское ханство' in prompt_txt:
                return _FakeResp(responses[0])
            call_idx['i'] += 1
            return _FakeResp(responses[1])

        out = StringIO()
        err = StringIO()
        with patch('subjects.management.commands.tag_questions._load_gemini_key', return_value='test-key'), \
             patch('subjects.management.commands.tag_questions.urllib.request.urlopen', side_effect=fake_urlopen):
            call_command('tag_questions', '--scope', 'ent', '--workers', '2', stdout=out, stderr=err)

        self.q_ok.refresh_from_db()
        self.q_bad.refresh_from_db()
        self.assertEqual(self.q_ok.subtopic, 'Образование и укрепление Казахского ханства')
        self.assertEqual(self.q_ok.task_type, 'Дата основания ханства')
        self.assertEqual(self.q_ok.difficulty, 'easy')
        self.assertEqual(self.q_bad.subtopic, '')
        self.assertIn('размечено=1, ошибок=1', out.getvalue())
