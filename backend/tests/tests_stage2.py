"""Тесты 2-го этапа: серверные флаги, синхронизация таймера и режим работы над ошибками."""
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from dashboard.views import _ent_forecast_for
from subjects.models import Answer, Question, Subject, Topic
from tests.models import AnswerRecord, TestSectionResult, TestSession, TestSessionQuestion
from users.models import User


class Stage2ExamFlowTests(TestCase):
    def setUp(self):
        self.student = User.objects.create_user(
            username='stage2-student', password='password', role='student',
            grade=11, track='ent', full_name='Алихан Тестов',
        )
        self.nuet_student = User.objects.create_user(
            username='stage2-nuet', password='password', role='student',
            grade=11, track='nuet', full_name='Мадина НУЕТ',
        )
        self.other = User.objects.create_user(
            username='stage2-other', password='password', role='student',
            grade=11, track='ent', full_name='Другой Ученик',
        )
        self.client = APIClient()
        self.client.force_authenticate(self.student)
        self.nuet_client = APIClient()
        self.nuet_client.force_authenticate(self.nuet_student)

        self.ent02 = Subject.objects.create(
            name='Пробные от INTELLECT · ЕНТ 02', slug='ent-02', track='ent',
            is_visible=True, question_count=4, time_limit=10800,
            available_from=timezone.now() - timedelta(days=2),
            available_until=timezone.now() + timedelta(days=1),
        )
        self.nuet01 = Subject.objects.create(
            name='Пробные от INTELLECT · NUET 01', slug='nuet-01', track='nuet',
            is_visible=True, question_count=2, time_limit=7200,
        )
        self.math = Subject.objects.create(name='Математика', slug='math', track='ent', is_visible=True)
        self.physics = Subject.objects.create(name='Физика', slug='physics', track='ent', is_visible=True)

        self.hist_qs = self._add_questions(self.ent02, 'История Казахстана', 20)
        self.ml_qs = self._add_questions(self.ent02, 'Пробный тест по Математической грамотности №2', 10)
        self.math_qs = self._add_questions(self.ent02, 'Пробный тест по Математике №2', 5)
        self.nuet_qs = self._add_questions(self.nuet01, 'Mathematics', 2)

    def _add_questions(self, subject, topic_name, count):
        topic = Topic.objects.create(name=topic_name, subject=subject)
        qs = []
        for i in range(count):
            q = Question.objects.create(
                text=f'{topic_name} задача {i + 1}',
                topic=topic,
                question_type='single_choice',
                verification_status='verified',
            )
            Answer.objects.create(question=q, text='Верно', is_correct=True)
            Answer.objects.create(question=q, text='Неверно', is_correct=False)
            qs.append(q)
        return qs

    def test_start_trial_resume_state_return_sync_metadata(self):
        start_trial = self.client.post('/api/tests/start-trial/', {
            'subject_id': self.ent02.id,
            'profile_ids': [self.math.id],
        }, format='json')
        self.assertEqual(start_trial.status_code, 200, start_trial.data)
        self.assertIn('expires_at', start_trial.data)
        self.assertIn('server_now', start_trial.data)
        self.assertEqual(start_trial.data['flagged'], [])
        self.assertEqual(start_trial.data['exam_track'], 'ent')

        nuet_start = self.nuet_client.post('/api/tests/start/', {'subject_id': self.nuet01.id}, format='json')
        self.assertEqual(nuet_start.status_code, 200, nuet_start.data)
        self.assertEqual(nuet_start.data['exam_track'], 'nuet')
        self.assertIn('expires_at', nuet_start.data)
        self.assertIn('server_now', nuet_start.data)

        resumed = self.nuet_client.get(f'/api/tests/resume/{self.nuet01.id}/')
        self.assertEqual(resumed.status_code, 200, resumed.data)
        self.assertEqual(resumed.data['exam_track'], 'nuet')
        self.assertIn('expires_at', resumed.data)

        state = self.nuet_client.get(f"/api/tests/{nuet_start.data['session_id']}/state/")
        self.assertEqual(state.status_code, 200, state.data)
        self.assertEqual(state.data['flagged'], [])
        self.assertIn('expires_at', state.data)

    def test_flag_toggle_persists_across_state_resume_and_result(self):
        start = self.nuet_client.post('/api/tests/start/', {'subject_id': self.nuet01.id}, format='json')
        sid = start.data['session_id']
        qid = start.data['questions'][0]['id']

        res = self.nuet_client.post(f'/api/tests/{sid}/flag/', {'question': qid, 'flagged': True}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertTrue(res.data['flagged'])

        # Чужой ученик не может ставить флаг
        other_client = APIClient()
        other_client.force_authenticate(self.other)
        forbidden = other_client.post(f'/api/tests/{sid}/flag/', {'question': qid}, format='json')
        self.assertEqual(forbidden.status_code, 404)

        state = self.nuet_client.get(f'/api/tests/{sid}/state/')
        self.assertEqual(state.data['flagged'], [qid])

        resumed = self.nuet_client.get(f'/api/tests/resume/{self.nuet01.id}/')
        self.assertEqual(resumed.data['flagged'], [qid])

        self.nuet_client.post(f'/api/tests/{sid}/finish/', format='json')

        # После завершения флаг менять нельзя
        after = self.nuet_client.post(f'/api/tests/{sid}/flag/', {'question': qid, 'flagged': False}, format='json')
        self.assertEqual(after.status_code, 400)

        result = self.nuet_client.get(f'/api/tests/{sid}/result/')
        flagged_items = [it for it in result.data['items'] if it['is_flagged']]
        self.assertEqual([it['question_id'] for it in flagged_items], [qid])

    def test_retry_mistakes_collects_wrong_and_skipped_and_works_after_deadline(self):
        start = self.client.post('/api/tests/start-trial/', {
            'subject_id': self.ent02.id,
            'profile_ids': [self.math.id],
        }, format='json')
        self.assertEqual(start.status_code, 200, start.data)
        sid = start.data['session_id']
        qs = start.data['questions']  # 20 history + 10 math_lit + 5 math = 35

        # Отвечаем верно на первые 33 вопроса, 34-й — неверно, 35-й — пропуск
        bulk = []
        for q in qs[:33]:
            correct_ans = next(a['id'] for a in q['answers'] if a['text'] == 'Верно')
            bulk.append({'question': q['id'], 'selected_answer': correct_ans})
        wrong_q = qs[33]
        wrong_ans = next(a['id'] for a in wrong_q['answers'] if a['text'] == 'Неверно')
        bulk.append({'question': wrong_q['id'], 'selected_answer': wrong_ans})
        skipped_q = qs[34]

        # Заодно 1-й вопрос истории сделаем неверным, чтобы в mistakes было 2 секции
        bulk[0]['selected_answer'] = next(a['id'] for a in qs[0]['answers'] if a['text'] == 'Неверно')

        self.client.post(f'/api/tests/{sid}/answers/bulk/', {'answers': bulk}, format='json')
        self.client.post(f'/api/tests/{sid}/finish/', format='json')

        # Закрываем окно расписания пробника — работа над ошибками всё равно обязана запускаться и сдаваться!
        self.ent02.available_until = timezone.now() - timedelta(minutes=5)
        self.ent02.save(update_fields=['available_until'])

        retry = self.client.post(f'/api/tests/{sid}/retry-mistakes/', format='json')
        self.assertEqual(retry.status_code, 200, retry.data)
        self.assertEqual(retry.data['mode'], 'mistakes')
        self.assertEqual(retry.data['source_session_id'], sid)
        retry_ids = [q['id'] for q in retry.data['questions']]
        self.assertEqual(retry_ids, [qs[0]['id'], wrong_q['id'], skipped_q['id']])
        self.assertEqual(len(retry.data['sections']), 2)

        # Можно отвечать, ставить флаг и завершать после закрытия дедлайна пробника
        retry_sid = retry.data['session_id']
        flag_res = self.client.post(f'/api/tests/{retry_sid}/flag/', {'question': wrong_q['id']}, format='json')
        self.assertEqual(flag_res.status_code, 200)
        correct_for_wrong = next(a['id'] for a in retry.data['questions'][1]['answers'] if a['text'] == 'Верно')
        ans_res = self.client.post(
            f'/api/tests/{retry_sid}/answer/',
            {'question': wrong_q['id'], 'selected_answer': correct_for_wrong},
            format='json',
        )
        self.assertEqual(ans_res.status_code, 200)
        fin = self.client.post(f'/api/tests/{retry_sid}/finish/', format='json')
        self.assertEqual(fin.status_code, 200)

        # Завершённый retry не портит сравнение/когорту настоящего пробника и прогноз ЕНТ
        retry_result = self.client.get(f'/api/tests/{retry_sid}/result/')
        self.assertEqual(retry_result.data['analytics']['exam_kind'], 'mistakes')
        self.assertIsNone(retry_result.data['analytics']['scaled_score'])
        self.assertIsNone(retry_result.data['analytics']['cohort'])

        # Прогноз ЕНТ видит только основной пробник, а не mistakes
        forecast = _ent_forecast_for(self.student)
        self.assertEqual(len(forecast['history']), 1)

    def test_retry_mistakes_returns_400_on_perfect_attempt(self):
        start = self.nuet_client.post('/api/tests/start/', {'subject_id': self.nuet01.id}, format='json')
        sid = start.data['session_id']
        bulk = [
            {'question': q['id'], 'selected_answer': next(a['id'] for a in q['answers'] if a['text'] == 'Верно')}
            for q in start.data['questions']
        ]
        self.nuet_client.post(f'/api/tests/{sid}/answers/bulk/', {'answers': bulk}, format='json')
        self.nuet_client.post(f'/api/tests/{sid}/finish/', format='json')

        retry = self.nuet_client.post(f'/api/tests/{sid}/retry-mistakes/', format='json')
        self.assertEqual(retry.status_code, 400)
        self.assertIn('нет ошибок', retry.data['error'])
