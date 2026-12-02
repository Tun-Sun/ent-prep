"""Тесты аналитики результатов, AI-разбора и прогноза ЕНТ по пробникам."""
from datetime import timedelta
from io import BytesIO
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from dashboard.views import _ent_forecast_for
from grant_calc.models import University
from subjects.models import Answer, Question, Subject, Topic
from tests.models import AnswerRecord, TestSectionResult, TestSession, TestSessionQuestion
from users.models import StudyGroup, User


class _FakeHttpResponse:
    def __init__(self, payload: bytes):
        self._buf = BytesIO(payload)

    def read(self):
        return self._buf.read()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class ResultAnalyticsAndReviewTests(TestCase):
    def setUp(self):
        self.student = User.objects.create_user(
            username='analytics-student', password='password', role='student',
            grade=11, track='ent', full_name='Асан Майданов',
        )
        self.peer1 = User.objects.create_user(
            username='analytics-peer1', password='password', role='student',
            grade=11, track='ent', full_name='Алия Серикова',
        )
        self.peer2 = User.objects.create_user(
            username='analytics-peer2', password='password', role='student',
            grade=11, track='ent', full_name='Дамир Ерланов',
        )
        self.teacher = User.objects.create_user(
            username='analytics-teacher', password='password', role='teacher',
        )
        self.group = StudyGroup.objects.create(name='11А', teacher=self.teacher)
        self.group.students.add(self.student)

        self.client = APIClient()
        self.client.force_authenticate(self.student)

        self.ent01 = Subject.objects.create(
            name='Пробные от INTELLECT · ЕНТ 01', slug='ent-01', track='ent',
            is_visible=True, question_count=10, time_limit=10800,
        )
        self.ent02 = Subject.objects.create(
            name='Пробные от INTELLECT · ЕНТ 02', slug='ent-02', track='ent',
            is_visible=True, question_count=10, time_limit=10800,
        )
        self.nuet01 = Subject.objects.create(
            name='Пробные от INTELLECT · NUET 01', slug='nuet-01', track='nuet',
            is_visible=True, question_count=4, time_limit=7200,
        )

        University.objects.create(
            name='Satbayev University', city='Алматы', uni_type='technical',
            min_score=75, specializations='IT, Инженерия',
        )
        University.objects.create(
            name='КБТУ', city='Алматы', uni_type='it',
            min_score=105, specializations='CS, Финансы',
        )
        University.objects.create(
            name='МУИТ', city='Алматы', uni_type='it',
            min_score=120, specializations='SE',
        )

    def _make_choice_questions(self, subject, topic_name, count, start_idx=1):
        topic = Topic.objects.create(name=topic_name, subject=subject)
        qs = []
        for i in range(count):
            q = Question.objects.create(
                text=f'{topic_name} #{start_idx + i}',
                topic=topic,
                question_type='single_choice',
                verification_status='verified',
                explanation=f'Пояснение к задаче {start_idx + i}\n\nИмпортировано из Google Forms: 1vFZEC/abc{i}',
            )
            Answer.objects.create(question=q, text='Верно', is_correct=True)
            Answer.objects.create(question=q, text='Неверно', is_correct=False)
            qs.append(q)
        return qs

    def _build_ent02_session(self):
        hist_qs = self._make_choice_questions(self.ent02, 'История Казахстана', 2)
        math_lit_qs = self._make_choice_questions(self.ent02, 'Математическая грамотность', 2)
        phys_qs = self._make_choice_questions(self.ent02, 'Физика', 6)
        all_qs = [
            *[(q, 'history') for q in hist_qs],
            *[(q, 'math_lit') for q in math_lit_qs],
            *[(q, 'profile1') for q in phys_qs],
        ]
        now = timezone.now()
        session = TestSession.objects.create(
            student=self.student,
            subject=self.ent02,
            started_at=now - timedelta(minutes=30),
            completed_at=now,
            total_questions=len(all_qs),
            correct_answers=7,
            score_percent=70.0,
            is_completed=True,
            time_limit=10800,
            total_points=10,
            earned_points=7,
        )
        for pos, (q, sec) in enumerate(all_qs, start=1):
            TestSessionQuestion.objects.create(session=session, question=q, position=pos, section=sec)

        # 2 верных истории, 2 верных матграм, в физике: 3 верных подряд (поз 5,6,7), 2 ошибки (поз 8,9), 1 пропуск (поз 10)
        correct_set = set(hist_qs + math_lit_qs + phys_qs[:3])
        wrong_set = set(phys_qs[3:5])
        for q, _ in all_qs:
            if q in correct_set:
                ans = q.answers.get(is_correct=True)
                AnswerRecord.objects.create(
                    session=session, question=q, selected_answer=ans,
                    is_correct=True, points_earned=1, points_max=1,
                )
            elif q in wrong_set:
                ans = q.answers.get(is_correct=False)
                AnswerRecord.objects.create(
                    session=session, question=q, selected_answer=ans,
                    is_correct=False, points_earned=0, points_max=1,
                )

        TestSectionResult.objects.create(
            session=session, section='history', subject=self.ent02, label='История Казахстана',
            total_questions=2, answered=2, correct_answers=2, points_earned=2, points_max=2,
        )
        TestSectionResult.objects.create(
            session=session, section='math_lit', subject=self.ent02, label='Математическая грамотность',
            total_questions=2, answered=2, correct_answers=2, points_earned=2, points_max=2,
        )
        TestSectionResult.objects.create(
            session=session, section='profile1', subject=self.ent02, label='Физика',
            total_questions=6, answered=5, correct_answers=3, points_earned=3, points_max=6,
        )
        return session, phys_qs

    def test_items_include_skipped_while_answers_keep_answered_only(self):
        session, phys_qs = self._build_ent02_session()
        skipped_q = phys_qs[5]

        res = self.client.get(f'/api/tests/{session.id}/result/')
        self.assertEqual(res.status_code, 200, res.data)

        self.assertEqual(len(res.data['answers']), 9)
        self.assertEqual(len(res.data['items']), 10)
        positions = [it['position'] for it in res.data['items']]
        self.assertEqual(positions, list(range(1, 11)))

        skipped_item = res.data['items'][-1]
        self.assertEqual(skipped_item['question_id'], skipped_q.id)
        self.assertTrue(skipped_item['is_skipped'])
        self.assertFalse(skipped_item['is_answered'])
        self.assertFalse(skipped_item['is_correct'])
        self.assertIsNone(skipped_item['answer_record_id'])
        self.assertEqual(skipped_item['correct_answer_text'], 'Верно')

    def test_matching_serialization_renders_readable_pairs(self):
        subj = Subject.objects.create(name='Соответствие', slug='matching-subj', is_visible=True)
        topic = Topic.objects.create(name='Логика', subject=subj)
        q = Question.objects.create(
            text='Соотнесите формулы', topic=topic,
            question_type='matching', points=2, verification_status='verified',
        )
        a1 = Answer.objects.create(question=q, text='Скорость → м/с', is_correct=True)
        a2 = Answer.objects.create(question=q, text='Ускорение → м/с²', is_correct=True)

        session = TestSession.objects.create(
            student=self.student, subject=subj, total_questions=1,
            total_points=2, earned_points=1, score_percent=50.0, is_completed=True,
            completed_at=timezone.now(),
        )
        TestSessionQuestion.objects.create(session=session, question=q, position=1)
        AnswerRecord.objects.create(
            session=session, question=q,
            matching_pairs={str(a1.id): 'м/с', str(a2.id): 'м/с'},
            is_correct=False, points_earned=1, points_max=2,
        )

        res = self.client.get(f'/api/tests/{session.id}/result/')
        self.assertEqual(res.status_code, 200, res.data)
        row = res.data['answers'][0]
        self.assertIn('Скорость → м/с', row['selected_answer_text'])
        self.assertNotIn(str(a1.id), row['selected_answer_text'])
        self.assertIn('Скорость → м/с', row['correct_answer_text'])
        self.assertIn('Ускорение → м/с²', row['correct_answer_text'])

    def test_analytics_ent_scaled_comparison_cohort_and_grants(self):
        # Предыдущий пробник ученика — ЕНТ 01 (55%)
        now = timezone.now()
        TestSession.objects.create(
            student=self.student, subject=self.ent01,
            started_at=now - timedelta(days=5, hours=1),
            completed_at=now - timedelta(days=5),
            total_questions=10, correct_answers=5, score_percent=55.0,
            is_completed=True, total_points=10, earned_points=5,
        )
        # Однокурсники в ЕНТ 02 (40% и 60%) -> наш 70% лучше обоих (rank=1, percentile=99)
        TestSession.objects.create(
            student=self.peer1, subject=self.ent02,
            completed_at=now - timedelta(hours=2),
            total_questions=10, correct_answers=4, score_percent=40.0, is_completed=True,
        )
        TestSession.objects.create(
            student=self.peer2, subject=self.ent02,
            completed_at=now - timedelta(hours=1),
            total_questions=10, correct_answers=6, score_percent=60.0, is_completed=True,
        )

        session, _ = self._build_ent02_session()
        res = self.client.get(f'/api/tests/{session.id}/result/')
        self.assertEqual(res.status_code, 200, res.data)

        an = res.data['analytics']
        self.assertEqual(an['exam_kind'], 'ent_trial')
        self.assertEqual(an['answered_count'], 9)
        self.assertEqual(an['skipped_count'], 1)
        self.assertEqual(an['wrong_count'], 2)
        self.assertGreaterEqual(an['duration_seconds'], 1790)
        self.assertEqual(an['max_correct_streak'], 7)

        comp = an['comparison']
        self.assertEqual(comp['prev_score_percent'], 55.0)
        self.assertEqual(comp['prev_label'], 'ЕНТ 01')
        self.assertEqual(comp['delta_percent'], 15.0)
        self.assertTrue(comp['is_personal_best'])
        self.assertEqual(len(comp['trend']), 2)

        cohort = an['cohort']
        self.assertIsNotNone(cohort)
        self.assertEqual(cohort['participants'], 3)
        self.assertEqual(cohort['rank'], 1)
        self.assertEqual(cohort['percentile'], 99)

        scaled = an['scaled_score']
        self.assertEqual(scaled['kind'], 'ent_trial')
        self.assertFalse(scaled['is_full_ent'])
        self.assertEqual(scaled['score'], 7)
        self.assertEqual(scaled['max'], 10)
        self.assertFalse(scaled['is_projected'])
        self.assertIsNone(scaled['grant_preview'])
        self.assertEqual(res.data['items'][0]['explanation'], 'Пояснение к задаче 1')

        self.assertTrue(len(an['badges']) >= 2)
        self.assertIn('Физика', an['insight'])

    def test_full_ent_simulation_uses_140_scale_and_grants(self):
        hist_qs = self._make_choice_questions(self.ent01, 'История КЗ', 2)
        phys_qs = self._make_choice_questions(self.ent01, 'Физика сим', 2)
        session = TestSession.objects.create(
            student=self.student, subject=None, is_ent=True,
            total_questions=4, correct_answers=3, score_percent=75.0,
            is_completed=True, time_limit=14400, total_points=4, earned_points=3,
            completed_at=timezone.now(),
        )
        TestSectionResult.objects.create(
            session=session, section='history', label='История Казахстана',
            total_questions=2, answered=2, correct_answers=2, points_earned=2, points_max=2,
        )
        TestSectionResult.objects.create(
            session=session, section='profile1', label='Физика',
            total_questions=2, answered=2, correct_answers=1, points_earned=1, points_max=2,
        )
        res = self.client.get(f'/api/tests/{session.id}/result/')
        self.assertEqual(res.status_code, 200, res.data)
        scaled = res.data['analytics']['scaled_score']
        self.assertEqual(scaled['kind'], 'ent')
        self.assertTrue(scaled['is_full_ent'])
        self.assertEqual(scaled['max'], 140)
        self.assertIsNotNone(scaled['grant_preview'])

    def test_nuet_live_fallback_handles_zeroed_section_results_and_empty_sq_sections(self):
        math_qs = self._make_choice_questions(self.nuet01, 'Математика', 2)
        ct_qs = self._make_choice_questions(self.nuet01, 'Критическое мышление', 2)
        now = timezone.now()
        # Имитируем сломанную старую NUET-сессию: sq.section='', points_max=0 на section_results, total_points занижен
        session = TestSession.objects.create(
            student=self.student, subject=self.nuet01,
            started_at=now - timedelta(minutes=20), completed_at=now,
            total_questions=4, correct_answers=3, score_percent=75.0,
            is_completed=True, time_limit=7200, total_points=3, earned_points=3,
        )
        for pos, q in enumerate(math_qs + ct_qs, start=1):
            TestSessionQuestion.objects.create(session=session, question=q, position=pos, section='')
        for q in math_qs:
            ans = q.answers.get(is_correct=True)
            AnswerRecord.objects.create(
                session=session, question=q, selected_answer=ans,
                is_correct=True, points_earned=1, points_max=1,
            )
        ans_ct = ct_qs[0].answers.get(is_correct=True)
        AnswerRecord.objects.create(
            session=session, question=ct_qs[0], selected_answer=ans_ct,
            is_correct=True, points_earned=1, points_max=1,
        )
        # ct_qs[1] оставляем пропущенным, а секции — с нулевым points_max
        TestSectionResult.objects.create(
            session=session, section='profile1', subject=self.nuet01, label='Математика',
            total_questions=2, answered=0, correct_answers=0, points_earned=0, points_max=0,
        )
        TestSectionResult.objects.create(
            session=session, section='profile2', subject=self.nuet01, label='Критическое мышление',
            total_questions=2, answered=0, correct_answers=0, points_earned=0, points_max=0,
        )

        res = self.client.get(f'/api/tests/{session.id}/result/')
        self.assertEqual(res.status_code, 200, res.data)
        scaled = res.data['analytics']['scaled_score']
        self.assertEqual(scaled['kind'], 'nuet')
        self.assertEqual(scaled['score'], 180)
        self.assertEqual(scaled['max'], 240)
        self.assertEqual(res.data['sections'][0]['points_max'], 2)
        self.assertEqual(res.data['sections'][0]['points_earned'], 2)
        self.assertEqual(res.data['sections'][1]['points_max'], 2)
        self.assertEqual(res.data['sections'][1]['points_earned'], 1)
        self.assertEqual(res.data['items'][0]['section'], 'profile1')
        self.assertEqual(res.data['items'][3]['section'], 'profile2')

    def test_analytics_nuet_240_scale(self):
        math_qs = self._make_choice_questions(self.nuet01, 'Mathematics', 2)
        ct_qs = self._make_choice_questions(self.nuet01, 'Critical Thinking', 2)
        now = timezone.now()
        session = TestSession.objects.create(
            student=self.student, subject=self.nuet01,
            started_at=now - timedelta(minutes=20), completed_at=now,
            total_questions=4, correct_answers=3, score_percent=75.0,
            is_completed=True, time_limit=7200, total_points=4, earned_points=3,
        )
        for pos, q in enumerate(math_qs + ct_qs, start=1):
            sec = 'profile1' if pos <= 2 else 'profile2'
            TestSessionQuestion.objects.create(session=session, question=q, position=pos, section=sec)
            ans = q.answers.get(is_correct=(pos != 4))
            AnswerRecord.objects.create(
                session=session, question=q, selected_answer=ans,
                is_correct=(pos != 4), points_earned=1 if pos != 4 else 0, points_max=1,
            )
        TestSectionResult.objects.create(
            session=session, section='profile1', subject=self.nuet01, label='Mathematics',
            total_questions=2, answered=2, correct_answers=2, points_earned=2, points_max=2,
        )
        TestSectionResult.objects.create(
            session=session, section='profile2', subject=self.nuet01, label='Critical Thinking',
            total_questions=2, answered=2, correct_answers=1, points_earned=1, points_max=2,
        )

        res = self.client.get(f'/api/tests/{session.id}/result/')
        self.assertEqual(res.status_code, 200, res.data)
        an = res.data['analytics']
        self.assertEqual(an['exam_kind'], 'nuet_trial')
        self.assertEqual(an['scaled_score']['kind'], 'nuet')
        self.assertEqual(an['scaled_score']['score'], 180)
        self.assertEqual(an['scaled_score']['max'], 240)
        self.assertTrue(an['scaled_score']['thresholds_passed'])

    def test_teacher_result_includes_items_analytics_and_student_meta(self):
        session, _ = self._build_ent02_session()
        teacher_client = APIClient()
        teacher_client.force_authenticate(self.teacher)

        res = teacher_client.get(f'/api/tests/teacher/result/{session.id}/')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data['student_id'], self.student.id)
        self.assertEqual(res.data['student_groups'], ['11А'])
        self.assertEqual(len(res.data['items']), 10)
        self.assertEqual(len(res.data['sections']), 3)
        self.assertIn('analytics', res.data)

    @override_settings(GEMINI_API_KEY='test-gemini-key', HF_API_TOKEN='')
    @patch('urllib.request.urlopen')
    def test_ai_explain_supports_skipped_question_and_caches(self, mock_urlopen):
        mock_urlopen.return_value = _FakeHttpResponse(
            b'{"candidates":[{"content":{"parts":[{"text":"Step-by-step explanation"}]}}]}'
        )
        session, phys_qs = self._build_ent02_session()
        skipped_q = phys_qs[5]

        first = self.client.post(
            f'/api/tests/{session.id}/ai-explain/',
            {'question_id': skipped_q.id},
            format='json',
        )
        self.assertEqual(first.status_code, 200, first.data)
        self.assertEqual(first.data['explanation'], 'Step-by-step explanation')
        self.assertFalse(first.data['cached'])
        self.assertEqual(mock_urlopen.call_count, 1)

        skipped_q.refresh_from_db()
        self.assertEqual(skipped_q.ai_explanation, 'Step-by-step explanation')

        second = self.client.post(
            f'/api/tests/{session.id}/ai-explain/',
            {'question_id': skipped_q.id},
            format='json',
        )
        self.assertEqual(second.status_code, 200, second.data)
        self.assertEqual(second.data['explanation'], 'Step-by-step explanation')
        self.assertTrue(second.data['cached'])
        self.assertEqual(mock_urlopen.call_count, 1)

    def test_ent_forecast_includes_ent_trial_sessions(self):
        self._build_ent02_session()
        forecast = _ent_forecast_for(self.student)
        self.assertTrue(forecast['has_ent_sessions'])
        # 2/2 истории (20) + 2/2 матграм (10) + 3/6 физики (25) = 55.0
        self.assertEqual(forecast['score'], 55.0)
        names = [s['name'] for s in forecast['sections']]
        self.assertIn('Физика', names)
