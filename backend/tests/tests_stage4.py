"""Автотесты 4-го этапа: Telegram-уведомления, PDF-протокол сессии, рейтинг без N+1 и настройки."""
from io import BytesIO
import tempfile
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from PIL import Image as PILImage
from rest_framework.test import APIClient

from gamification.models import Duel, UserAchievement
from subjects.models import Answer, Question, Subject, Topic
from tests.models import AnswerRecord, TestSectionResult, TestSession, TestSessionQuestion
from tests.session_pdf import build_session_pdf
from tests.telegram_notify import format_session_telegram_message, notify_session_completed
from users.models import StudyGroup

User = get_user_model()
STRONG_PASSWORD = 'Stage4!StrongPassword99'


def _create_mc_question(topic, text, correct_text='Правильный', wrong_text='Неверный', points=1.0):
    q = Question.objects.create(
        topic=topic,
        text=text,
        question_type='single_choice',
        points=points,
        verification_status='verified',
    )
    a_ok = Answer.objects.create(question=q, text=correct_text, is_correct=True)
    a_bad = Answer.objects.create(question=q, text=wrong_text, is_correct=False)
    return q, a_ok, a_bad


class Stage4SessionPdfAndTelegramTest(TestCase):
    def setUp(self):
        self.teacher = User.objects.create_user(
            username='s4_teacher',
            password=STRONG_PASSWORD,
            role='teacher',
            full_name='Болатхан Ахметов',
            telegram_id=900001,
            telegram_username='mr_axmetov',
            telegram_notifications=True,
        )
        self.student = User.objects.create_user(
            username='s4_student',
            password=STRONG_PASSWORD,
            role='student',
            grade=11,
            track='nuet',
            full_name='Копбай Айша',
            telegram_id=900002,
            telegram_username='aisha_nuet',
            telegram_notifications=True,
        )
        self.other_student = User.objects.create_user(
            username='s4_other',
            password=STRONG_PASSWORD,
            role='student',
            grade=11,
            track='ent',
            full_name='Другой Ученик',
        )
        self.group = StudyGroup.objects.create(name='NU-2/S26-27', teacher=self.teacher)
        self.group.students.add(self.student)

        self.nuet_subj = Subject.objects.create(
            name='Пробные от INTELLECT · NUET 01',
            slug='nuet-01',
            track='nuet',
            is_visible=True,
        )
        self.math_topic = Topic.objects.create(name='Математика', subject=self.nuet_subj)
        self.crit_topic = Topic.objects.create(name='Критическое мышление', subject=self.nuet_subj)

        self.q1, self.q1_ok, self.q1_bad = _create_mc_question(
            self.math_topic, 'Решите $x < 5 & y > 2$', correct_text='x = 3 < 5', wrong_text='x = 9 > 5',
        )
        self.q2, self.q2_ok, self.q2_bad = _create_mc_question(
            self.crit_topic, 'Найдите вывод аргумента', correct_text='Вывод A & B', wrong_text='Вывод C',
        )

        self.session = TestSession.objects.create(
            student=self.student,
            subject=self.nuet_subj,
            total_questions=2,
            correct_answers=1,
            total_points=2.0,
            earned_points=1.0,
            score_percent=50.0,
            is_completed=True,
            completed_at=timezone.now(),
        )
        TestSessionQuestion.objects.create(session=self.session, question=self.q1, position=1, section='profile1')
        TestSessionQuestion.objects.create(session=self.session, question=self.q2, position=2, section='profile2')
        AnswerRecord.objects.create(
            session=self.session, question=self.q1, selected_answer=self.q1_bad,
            is_correct=False, points_earned=0.0, points_max=1.0,
        )
        AnswerRecord.objects.create(
            session=self.session, question=self.q2, selected_answer=self.q2_ok,
            is_correct=True, points_earned=1.0, points_max=1.0,
        )
        TestSectionResult.objects.create(
            session=self.session, section='profile1', subject=self.nuet_subj, label='Математика',
            total_questions=1, answered=1, correct_answers=0, points_earned=0.0, points_max=1.0,
        )
        TestSectionResult.objects.create(
            session=self.session, section='profile2', subject=self.nuet_subj, label='Критическое мышление',
            total_questions=1, answered=1, correct_answers=1, points_earned=1.0, points_max=1.0,
        )

    def test_build_session_pdf_escapes_math_symbols(self):
        pdf = build_session_pdf(self.session)
        self.assertTrue(pdf.startswith(b'%PDF-'))
        self.assertGreater(len(pdf), 3000)

    def test_build_session_pdf_full_breakdown_with_images_skipped_and_long_text(self):
        # Добавляем длинный текст вопроса (>= 800 симв.) + пропущенный вопрос + картинку PNG RGBA
        q_long, _ok, _bad = _create_mc_question(
            self.crit_topic,
            'Длинный аргумент. ' + ('Анализ фактов и аргументации в тесте NUET. ' * 22),
            correct_text='Вариант A',
            wrong_text='Вариант B',
        )
        TestSessionQuestion.objects.create(session=self.session, question=q_long, position=3, section='profile2')

        # Генерируем временный прозрачный PNG и привязываем к q1
        img_buf = BytesIO()
        PILImage.new('RGBA', (640, 180), (240, 244, 248, 255)).save(img_buf, format='PNG')
        png_bytes = img_buf.getvalue()

        with tempfile.TemporaryDirectory() as tmp_media, override_settings(MEDIA_ROOT=tmp_media):
            self.q1.image.save('test_q1.png', SimpleUploadedFile('test_q1.png', png_bytes, content_type='image/png'))
            pdf_full = build_session_pdf(self.session, only='all')
            pdf_wrong = build_session_pdf(self.session, only='wrong')

        self.assertTrue(pdf_full.startswith(b'%PDF-'))
        self.assertTrue(pdf_wrong.startswith(b'%PDF-'))
        self.assertGreater(len(pdf_full), len(pdf_wrong))

        client = APIClient()
        client.force_authenticate(self.student)
        res_wrong = client.get(f'/api/tests/{self.session.id}/report.pdf/?only=wrong')
        self.assertEqual(res_wrong.status_code, 200)
        self.assertTrue(res_wrong.content.startswith(b'%PDF-'))

    def test_session_pdf_endpoints_permissions_and_headers(self):
        client = APIClient()

        # Владелец сессии скачивает свой протокол
        client.force_authenticate(self.student)
        res = client.get(f'/api/tests/{self.session.id}/report.pdf/')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res['Content-Type'], 'application/pdf')
        self.assertIn(f'intellect_protocol_{self.session.id}.pdf', res['Content-Disposition'])
        self.assertTrue(res.content.startswith(b'%PDF-'))

        # Преподаватель скачивает протокол любого ученика
        client.force_authenticate(self.teacher)
        t_res = client.get(f'/api/tests/teacher/result/{self.session.id}/report.pdf/')
        self.assertEqual(t_res.status_code, 200)
        self.assertTrue(t_res.content.startswith(b'%PDF-'))

        # Чужой ученик не имеет доступа
        client.force_authenticate(self.other_student)
        o_res = client.get(f'/api/tests/{self.session.id}/report.pdf/')
        self.assertEqual(o_res.status_code, 404)

    def test_telegram_message_formatting_nuet_without_duplicate_raw_points(self):
        text, markup = format_session_telegram_message(self.session, for_teacher=True)
        self.assertIn('NUET', text)
        self.assertIn('Копбай Айша', text)
        self.assertIn('NU-2/S26-27', text)
        self.assertIn('120 / 240 б. NUET', text)
        self.assertIn('Математика', text)
        self.assertIn('120/120 б.', text)
        self.assertNotIn('Баллы:', text)
        self.assertEqual(
            markup['inline_keyboard'][0][0]['url'],
            f'https://ent.pmci.kz/teacher/tests/{self.session.id}',
        )

    @override_settings(TELEGRAM_BOT_TOKEN='123:test-token')
    @patch('tests.telegram_notify._post_telegram_message', return_value=(True, ''))
    def test_notify_session_completed_sends_to_student_and_teacher_respects_toggle(self, mock_post):
        count = notify_session_completed(self.session, async_send=False)
        self.assertEqual(count, 2)
        sent_chat_ids = [call.args[0] for call in mock_post.call_args_list]
        self.assertEqual(set(sent_chat_ids), {900001, 900002})

        # Отключаем уведомления у ученика — получает только учитель
        mock_post.reset_mock()
        self.student.telegram_notifications = False
        self.student.save(update_fields=['telegram_notifications'])
        count = notify_session_completed(self.session, async_send=False)
        self.assertEqual(count, 1)
        self.assertEqual(mock_post.call_args_list[0].args[0], 900001)

        # Режим работы над ошибками не триггерит автоуведомление
        mock_post.reset_mock()
        self.session.mode = 'mistakes'
        self.assertEqual(notify_session_completed(self.session, async_send=False), 0)
        self.assertEqual(mock_post.call_count, 0)

    @override_settings(TELEGRAM_BOT_TOKEN='123:test-token')
    @patch('tests.telegram_notify._post_telegram_message', return_value=(True, ''))
    def test_manual_send_telegram_endpoint(self, mock_post):
        client = APIClient()
        client.force_authenticate(self.student)
        res = client.post(f'/api/tests/{self.session.id}/send-telegram/')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertTrue(res.data['sent'])
        self.assertEqual(mock_post.call_count, 1)

        # У ученика без telegram_id возвращает 400
        self.student.telegram_id = None
        self.student.save(update_fields=['telegram_id'])
        res_err = client.post(f'/api/tests/{self.session.id}/send-telegram/')
        self.assertEqual(res_err.status_code, 400)

    def test_profile_toggle_telegram_notifications(self):
        client = APIClient()
        client.force_authenticate(self.student)
        p1 = client.get('/api/auth/profile/')
        self.assertEqual(p1.status_code, 200)
        self.assertTrue(p1.data['telegram_connected'])
        self.assertTrue(p1.data['telegram_notifications'])

        p2 = client.patch('/api/auth/profile/', {'telegram_notifications': False}, format='json')
        self.assertEqual(p2.status_code, 200)
        self.assertFalse(p2.data['telegram_notifications'])
        self.student.refresh_from_db()
        self.assertFalse(self.student.telegram_notifications)


class Stage4OptimizedLeaderboardTest(TestCase):
    def setUp(self):
        self.teacher = User.objects.create_user(username='lb_teacher', password=STRONG_PASSWORD, role='teacher')
        self.math = Subject.objects.create(name='Математика', slug='lb-math', track='ent', is_visible=True)
        self.trial_ent = Subject.objects.create(
            name='Пробные от INTELLECT · ЕНТ 01', slug='ent-01', track='ent', is_visible=True,
        )
        self.group = StudyGroup.objects.create(name='ENT-1', teacher=self.teacher)

        self.ent_students = []
        for idx in range(10):
            u = User.objects.create_user(
                username=f'lb_ent_{idx}',
                password=STRONG_PASSWORD,
                role='student',
                grade=11,
                track='ent',
                full_name=f'ENT Ученик {idx}',
            )
            self.ent_students.append(u)
            TestSession.objects.create(
                student=u,
                subject=self.trial_ent if idx % 2 == 0 else self.math,
                total_questions=10,
                correct_answers=idx,
                score_percent=float(idx * 10),
                is_completed=True,
                completed_at=timezone.now(),
            )
            UserAchievement.objects.create(user=u, code='first_test')

        self.group.students.add(self.ent_students[0], self.ent_students[1])
        Duel.objects.create(
            challenger=self.ent_students[9],
            opponent=self.ent_students[0],
            winner=self.ent_students[9],
            status='completed',
        )

        self.nuet_students = []
        for idx in range(5):
            u = User.objects.create_user(
                username=f'lb_nuet_{idx}',
                password=STRONG_PASSWORD,
                role='student',
                grade=11,
                track='nuet',
                full_name=f'NUET Ученик {idx}',
            )
            self.nuet_students.append(u)
            TestSession.objects.create(
                student=u,
                subject=self.math,
                total_questions=10,
                correct_answers=8,
                score_percent=80.0,
                is_completed=True,
                completed_at=timezone.now(),
            )

    def test_leaderboard_constant_queries_no_n_plus_one(self):
        client = APIClient()
        client.force_authenticate(self.ent_students[0])
        # Агрегированный рейтинг + 3 пакетных запроса XP/уровня = ровно 4 запроса при любом числе учеников
        with self.assertNumQueries(4):
            res = client.get('/api/dashboard/leaderboard/')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.data), 15)
        first = res.data[0]
        self.assertEqual(first['rank'], 1)
        self.assertEqual(first['id'], self.ent_students[9].id)
        self.assertGreater(first['xp'], 0)
        self.assertGreaterEqual(first['level'], 1)
        self.assertTrue(any(r['is_me'] and r['id'] == self.ent_students[0].id for r in res.data))

    def test_leaderboard_track_scope_and_mode_filters(self):
        client = APIClient()
        client.force_authenticate(self.ent_students[0])

        # Трек ENT
        r_ent = client.get('/api/dashboard/leaderboard/?track=ent')
        self.assertEqual(r_ent.status_code, 200)
        self.assertEqual(len(r_ent.data), 10)
        self.assertTrue(all(r['track'] == 'ent' for r in r_ent.data))

        # Трек NUET
        r_nuet = client.get('/api/dashboard/leaderboard/?track=nuet')
        self.assertEqual(r_nuet.status_code, 200)
        self.assertEqual(len(r_nuet.data), 5)
        self.assertTrue(all(r['track'] == 'nuet' for r in r_nuet.data))

        # Только своя группа
        r_grp = client.get('/api/dashboard/leaderboard/?scope=group')
        self.assertEqual(r_grp.status_code, 200)
        self.assertEqual(
            {r['id'] for r in r_grp.data},
            {self.ent_students[0].id, self.ent_students[1].id},
        )

        # Только пробники
        r_trials = client.get('/api/dashboard/leaderboard/?mode=trials')
        self.assertEqual(r_trials.status_code, 200)
        self.assertEqual(len(r_trials.data), 5)
