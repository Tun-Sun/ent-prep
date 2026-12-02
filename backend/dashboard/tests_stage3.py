"""Тесты 3-го этапа: дашборд ЕНТ/NUET, хаб пробников, реальные XP/уровни/серия и target_score."""
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from gamification.models import UserAchievement
from gamification.services import check_achievements, gamification_summary
from grant_calc.models import University
from subjects.models import Answer, Question, Subject, Topic
from tests.models import (
    AnswerRecord, TestSectionResult, TestSession, TestSessionQuestion, TrialAccess,
)
from users.models import SystemSetting, User

STRONG_PASSWORD = 'Str0ng-Test-Pass-2026'


def _add_questions(subject, topic_name, count):
    topic = Topic.objects.create(name=topic_name, subject=subject)
    qs = []
    for i in range(count):
        q = Question.objects.create(
            text=f'{topic_name} вопрос {i + 1}',
            topic=topic,
            question_type='single_choice',
            verification_status='verified',
        )
        Answer.objects.create(question=q, text='Верно', is_correct=True)
        Answer.objects.create(question=q, text='Неверно', is_correct=False)
        qs.append(q)
    return qs


class Stage3DashboardAndTrialHubTests(TestCase):
    def setUp(self):
        self.ent_student = User.objects.create_user(
            username='s3-ent', password=STRONG_PASSWORD, role='student',
            grade=11, track='ent', full_name='Алихан ЕНТ',
        )
        self.nuet_student = User.objects.create_user(
            username='s3-nuet', password=STRONG_PASSWORD, role='student',
            grade=11, track='nuet', full_name='Мадина НУЕТ',
        )
        self.school_student = User.objects.create_user(
            username='s3-school', password=STRONG_PASSWORD, role='student',
            grade=8, track='school', full_name='Айбек Школьник',
        )
        self.ent_client = APIClient()
        self.ent_client.force_authenticate(self.ent_student)
        self.nuet_client = APIClient()
        self.nuet_client.force_authenticate(self.nuet_student)
        self.school_client = APIClient()
        self.school_client.force_authenticate(self.school_student)

        self.ent01 = Subject.objects.create(
            name='Пробные от INTELLECT · ЕНТ 01', slug='ent-01', track='ent',
            is_visible=True, question_count=20, time_limit=10800,
        )
        self.ent02 = Subject.objects.create(
            name='Пробные от INTELLECT · ЕНТ 02', slug='ent-02', track='ent',
            is_visible=True, question_count=10, time_limit=10800,
            available_until=timezone.now() - timedelta(days=1),
        )
        self.nuet01 = Subject.objects.create(
            name='Пробные от INTELLECT · NUET 01', slug='nuet-01', track='nuet',
            is_visible=True, question_count=10, time_limit=7200,
        )

        self.ent_qs = _add_questions(self.ent01, 'История Казахстана', 10)
        self.ent02_qs = _add_questions(self.ent02, 'История Казахстана', 5)
        self.nuet_math_qs = _add_questions(self.nuet01, 'Mathematics', 4)
        self.nuet_ct_qs = _add_questions(self.nuet01, 'Critical Thinking', 4)

        University.objects.create(name='КазНУ', city='Алматы', min_score=95)
        University.objects.create(name='КБТУ', city='Алматы', min_score=120)

    def _complete_ent_trial(self, student, subject, questions, correct_count, days_ago=0, mode='standard'):
        completed_ts = timezone.now() - timedelta(days=days_ago)
        sess = TestSession.objects.create(
            student=student,
            subject=subject,
            mode=mode,
            total_questions=len(questions),
            correct_answers=correct_count,
            total_points=len(questions),
            earned_points=correct_count,
            score_percent=round(correct_count / len(questions) * 100, 1),
            time_limit=10800,
            is_completed=True,
            started_at=completed_ts - timedelta(minutes=20),
            completed_at=completed_ts,
        )
        TestSessionQuestion.objects.bulk_create([
            TestSessionQuestion(session=sess, question=q, position=i + 1, section='history')
            for i, q in enumerate(questions)
        ])
        TestSectionResult.objects.create(
            session=sess, section='history', subject=subject,
            label='История Казахстана', total_questions=len(questions),
            answered=len(questions), correct_answers=correct_count,
            points_earned=correct_count, points_max=len(questions),
        )
        return sess

    def test_gamification_xp_level_streak_and_14d_activity(self):
        # Вчера: полный пробник ЕНТ (10/10 -> 100%)
        self._complete_ent_trial(self.ent_student, self.ent01, self.ent_qs, 10, days_ago=1)
        # Сегодня: работа над ошибками (5/5 -> 100%)
        self._complete_ent_trial(self.ent_student, self.ent01, self.ent_qs[:5], 5, days_ago=0, mode='mistakes')

        newly = check_achievements(self.ent_student)
        self.assertIn('first_test', newly)
        self.assertIn('trial_done', newly)
        self.assertIn('ent_warrior', newly)
        self.assertIn('mistakes_crusher', newly)

        summary = gamification_summary(self.ent_student)
        self.assertGreater(summary['xp'], 100)
        self.assertGreaterEqual(summary['level'], 2)
        self.assertEqual(summary['streak']['current'], 2)
        self.assertTrue(summary['streak']['active_today'])
        self.assertTrue(summary['daily_goal_done'])
        self.assertEqual(summary['today_tests'], 1)
        self.assertEqual(len(summary['activity_14d']), 14)
        self.assertTrue(summary['activity_14d'][-1]['is_today'])
        self.assertTrue(summary['activity_14d'][-1]['active'])
        self.assertTrue(UserAchievement.objects.filter(user=self.ent_student, code='mistakes_crusher').exists())

    def test_ent_and_nuet_student_dashboards_track_isolation(self):
        # ENT: завершённая попытка с ошибками + активный незавершённый пробник
        completed = self._complete_ent_trial(self.ent_student, self.ent01, self.ent_qs, 8, days_ago=0)
        active = TestSession.objects.create(
            student=self.ent_student,
            subject=self.ent01,
            mode='standard',
            total_questions=5,
            time_limit=3600,
            is_completed=False,
        )
        TestSessionQuestion.objects.bulk_create([
            TestSessionQuestion(session=active, question=q, position=i + 1, section='history')
            for i, q in enumerate(self.ent_qs[:5])
        ])
        AnswerRecord.objects.create(
            session=active, question=self.ent_qs[0],
            selected_answer=self.ent_qs[0].answers.filter(is_correct=True).first(),
            is_correct=True, points_earned=1, points_max=1,
        )

        ent_res = self.ent_client.get('/api/dashboard/student/')
        self.assertEqual(ent_res.status_code, 200, ent_res.data)
        self.assertIsNotNone(ent_res.data['ent_forecast'])
        self.assertFalse(ent_res.data['ent_forecast']['is_full_ent'])
        self.assertIsNone(ent_res.data['ent_forecast']['grant_preview'])
        self.assertEqual(ent_res.data['ent_forecast']['trial_avg_percent'], 80.0)
        self.assertEqual(len(ent_res.data['ent_forecast']['trial_sections']), 1)
        self.assertIsNone(ent_res.data['nuet_forecast'])
        self.assertEqual(ent_res.data['exam_countdown']['exam'], 'ent')
        self.assertEqual(ent_res.data['best_score'], 80.0)
        self.assertEqual(ent_res.data['last_mistakes']['session_id'], completed.id)
        self.assertEqual(ent_res.data['last_mistakes']['mistakes_count'], 2)
        self.assertEqual(ent_res.data['active_session']['id'], active.id)
        self.assertEqual(ent_res.data['active_session']['answered_count'], 1)
        ent_trial_slugs = {t['slug'] for t in ent_res.data['trials']}
        self.assertEqual(ent_trial_slugs, {'ent-01', 'ent-02'})

        # NUET: завершённый пробник (2/4 Mathematics = 60/120 + 3/4 CT = 90/120 -> 150/240 -> Foundation)
        nuet_sess = TestSession.objects.create(
            student=self.nuet_student,
            subject=self.nuet01,
            mode='standard',
            total_questions=8,
            correct_answers=5,
            total_points=8,
            earned_points=5,
            score_percent=62.5,
            time_limit=7200,
            is_completed=True,
            completed_at=timezone.now(),
        )
        TestSectionResult.objects.create(
            session=nuet_sess, section='profile1', subject=self.nuet01,
            label='Mathematics', total_questions=4, answered=4,
            correct_answers=2, points_earned=2, points_max=4,
        )
        TestSectionResult.objects.create(
            session=nuet_sess, section='profile2', subject=self.nuet01,
            label='Critical Thinking', total_questions=4, answered=4,
            correct_answers=3, points_earned=3, points_max=4,
        )

        nuet_res = self.nuet_client.get('/api/dashboard/student/')
        self.assertEqual(nuet_res.status_code, 200, nuet_res.data)
        self.assertIsNone(nuet_res.data['ent_forecast'])
        self.assertIsNotNone(nuet_res.data['nuet_forecast'])
        self.assertEqual(nuet_res.data['nuet_forecast']['score'], 150)
        self.assertEqual(nuet_res.data['nuet_forecast']['max_score'], 240)
        self.assertEqual(nuet_res.data['nuet_forecast']['zone']['label'], 'Foundation')
        self.assertEqual(nuet_res.data['nuet_forecast']['next_zone']['label'], 'Конкурентный')
        self.assertEqual(nuet_res.data['nuet_forecast']['next_zone']['gap'], 20)
        self.assertEqual(nuet_res.data['exam_countdown']['exam'], 'nuet')
        self.assertEqual({t['slug'] for t in nuet_res.data['trials']}, {'nuet-01'})

        nf_endpoint = self.nuet_client.get('/api/dashboard/student/nuet-forecast/')
        self.assertEqual(nf_endpoint.status_code, 200)
        self.assertEqual(nf_endpoint.data['score'], 150)

        # School: без обратного отсчёта и без ЕНТ/NUET прогнозов, но с реальным gamification
        school_res = self.school_client.get('/api/dashboard/student/')
        self.assertEqual(school_res.status_code, 200)
        self.assertIsNone(school_res.data['exam_countdown'])
        self.assertIsNone(school_res.data['ent_forecast'])
        self.assertIsNone(school_res.data['nuet_forecast'])
        self.assertIn('xp', school_res.data['gamification'])

    def test_trials_endpoint_personal_progress_and_trial_access_override(self):
        # Без TrialAccess закрытый ent-02 имеет status='closed'
        before = self.ent_client.get('/api/subjects/trials/')
        self.assertEqual(before.status_code, 200)
        by_slug = {r['slug']: r for r in before.data}
        self.assertEqual(by_slug['ent-02']['status'], 'closed')
        self.assertFalse(by_slug['ent-02']['has_personal_access'])

        # После персонального открытия от тренера ent-02 открыт и виден с прогрессом
        TrialAccess.objects.create(student=self.ent_student, subject=self.ent02)
        completed = self._complete_ent_trial(self.ent_student, self.ent01, self.ent_qs, 7)

        in_prog = TestSession.objects.create(
            student=self.ent_student, subject=self.ent02, mode='standard',
            total_questions=5, time_limit=3600, is_completed=False,
        )
        TestSessionQuestion.objects.bulk_create([
            TestSessionQuestion(session=in_prog, question=q, position=i + 1, section='history')
            for i, q in enumerate(self.ent02_qs)
        ])
        AnswerRecord.objects.create(
            session=in_prog, question=self.ent02_qs[0],
            selected_answer=self.ent02_qs[0].answers.filter(is_correct=True).first(),
            is_correct=True, points_earned=1, points_max=1,
        )

        after = self.ent_client.get('/api/subjects/trials/')
        self.assertEqual(after.status_code, 200)
        rows = {r['slug']: r for r in after.data}

        self.assertEqual(rows['ent-01']['user_progress']['attempts'], 1)
        self.assertEqual(rows['ent-01']['user_progress']['last_session_id'], completed.id)
        self.assertEqual(rows['ent-01']['user_progress']['last_mistakes_count'], 3)
        self.assertEqual(rows['ent-01']['user_progress']['best_scaled_max'], 10)
        self.assertEqual(rows['ent-01']['user_progress']['best_scaled_score'], 7)

        self.assertEqual(rows['ent-02']['status'], 'open')
        self.assertTrue(rows['ent-02']['has_personal_access'])
        self.assertIsNotNone(rows['ent-02']['user_progress']['in_progress'])
        self.assertEqual(rows['ent-02']['user_progress']['in_progress']['session_id'], in_prog.id)
        self.assertEqual(rows['ent-02']['user_progress']['in_progress']['answered_count'], 1)

    def test_target_score_profile_update_validation(self):
        ok_ent = self.ent_client.patch('/api/auth/profile/', {'target_score': 125}, format='json')
        self.assertEqual(ok_ent.status_code, 200, ok_ent.data)
        self.assertEqual(ok_ent.data['target_score'], 125)

        dash = self.ent_client.get('/api/dashboard/student/')
        self.assertEqual(dash.data['target_score'], 125)

        bad_high = self.ent_client.patch('/api/auth/profile/', {'target_score': 200}, format='json')
        self.assertEqual(bad_high.status_code, 400)
        bad_bool = self.ent_client.patch('/api/auth/profile/', {'target_score': True}, format='json')
        self.assertEqual(bad_bool.status_code, 400)

        ok_nuet = self.nuet_client.patch('/api/auth/profile/', {'target_score': 190}, format='json')
        self.assertEqual(ok_nuet.status_code, 200, ok_nuet.data)
        self.assertEqual(ok_nuet.data['target_score'], 190)

        bad_nuet = self.nuet_client.patch('/api/auth/profile/', {'target_score': 40}, format='json')
        self.assertEqual(bad_nuet.status_code, 400)

    def test_exam_countdown_respects_system_setting(self):
        today = timezone.localdate()
        SystemSetting.objects.create(key='ent_exam_date', value=(today + timedelta(days=42)).isoformat())
        SystemSetting.objects.create(key='nuet_exam_date', value=(today + timedelta(days=15)).isoformat())

        ent_res = self.ent_client.get('/api/dashboard/student/')
        self.assertEqual(ent_res.data['exam_countdown']['days_left'], 42)
        self.assertEqual(ent_res.data['exam_countdown']['label'], 'до ЕНТ')

        nuet_res = self.nuet_client.get('/api/dashboard/student/')
        self.assertEqual(nuet_res.data['exam_countdown']['days_left'], 15)
        self.assertEqual(nuet_res.data['exam_countdown']['label'], 'до NUET')

    def test_start_nuet_sets_total_points_and_orders_sections_math_first(self):
        start = self.nuet_client.post('/api/tests/start/', {'subject_id': self.nuet01.id}, format='json')
        self.assertEqual(start.status_code, 200, start.data)
        self.assertEqual(start.data['total_points'], 8.0)
        self.assertEqual(len(start.data['sections']), 2)
        self.assertEqual(start.data['sections'][0]['label'], 'Mathematics')
        self.assertEqual(start.data['sections'][1]['label'], 'Critical Thinking')

        sess = TestSession.objects.get(id=start.data['session_id'])
        self.assertEqual(sess.total_points, 8.0)
        sq_secs = set(sess.session_questions.values_list('section', flat=True))
        self.assertEqual(sq_secs, {'profile1', 'profile2'})
        self.assertEqual(sess.section_results.count(), 2)
