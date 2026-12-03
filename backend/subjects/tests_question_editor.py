"""Тесты безопасного редактирования вопросов, картинок и пересчёта попыток."""
from __future__ import annotations

import io
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image
from rest_framework.test import APIClient

from subjects.models import Answer, Question, Subject, Topic
from tests.models import AnswerRecord, TestSectionResult, TestSession, TestSessionQuestion
from users.models import User

STRONG_PASSWORD = 'Str0ng-Test-Pass-2026'


def _png_bytes(color=(30, 80, 160)) -> bytes:
    buf = io.BytesIO()
    Image.new('RGB', (120, 80), color).save(buf, format='PNG')
    return buf.getvalue()


class QuestionEditorApiTest(TestCase):
    """Инлайн-редактирование вопросов разных типов, картинок и пересчёт попыток."""

    def setUp(self):
        self.teacher = User.objects.create_user(
            username='editor-teacher', password=STRONG_PASSWORD, role='teacher',
        )
        self.student = User.objects.create_user(
            username='editor-student', password=STRONG_PASSWORD, role='student',
            grade=11, track='ent',
        )
        self.api = APIClient()
        self.api.force_authenticate(self.teacher)

        self.subject = Subject.objects.create(
            name='Пробный ЕНТ 05', slug='ent-05', track='ent', is_visible=True,
        )
        self.topic = Topic.objects.create(name='География', subject=self.subject)

        self.q_single = Question.objects.create(
            text='Столица Казахстана',
            topic=self.topic,
            question_type='single_choice',
            points=1.0,
            verification_status='verified',
        )
        self.a_astana = Answer.objects.create(question=self.q_single, text='A', is_correct=True)
        self.a_almaty = Answer.objects.create(question=self.q_single, text='B', is_correct=False)

    def test_in_place_answer_update_preserves_answer_ids_and_student_records(self):
        session = TestSession.objects.create(
            student=self.student, subject=self.subject,
            total_questions=1, total_points=1, time_limit=600, is_completed=True,
        )
        TestSessionQuestion.objects.create(session=session, question=self.q_single, position=1)
        rec = AnswerRecord.objects.create(
            session=session, question=self.q_single, selected_answer=self.a_almaty,
            is_correct=False, points_earned=0, points_max=1,
        )

        # Меняем ключ с A на B, передавая id существующих вариантов.
        res = self.api.put(f'/api/questions/{self.q_single.id}/', {
            'text': 'Столица Казахстана',
            'topic': self.topic.id,
            'difficulty': 'medium',
            'question_type': 'single_choice',
            'points': 1,
            'answers': [
                {'id': self.a_astana.id, 'text': 'A', 'is_correct': False},
                {'id': self.a_almaty.id, 'text': 'B', 'is_correct': True},
            ],
        }, format='json')
        self.assertEqual(res.status_code, 200, res.data)

        # AnswerRecord не должен удалиться каскадом, а id ответов сохраняются.
        self.assertTrue(AnswerRecord.objects.filter(id=rec.id).exists())
        self.assertEqual([a['id'] for a in res.data['answers']], [self.a_astana.id, self.a_almaty.id])
        self.assertEqual(res.data['attempts_count'], 1)

    def test_multiple_choice_and_short_answer_and_single_guard(self):
        q_multi = Question.objects.create(
            text='Выберите два', topic=self.topic,
            question_type='single_choice', points=1.0, verification_status='draft',
        )
        m1 = Answer.objects.create(question=q_multi, text='A1', is_correct=False)
        m2 = Answer.objects.create(question=q_multi, text='B2', is_correct=False)
        m3 = Answer.objects.create(question=q_multi, text='C3', is_correct=False)

        # single_choice не пускает 2 правильных ответа
        bad = self.api.put(f'/api/questions/{q_multi.id}/', {
            'text': 'Выберите два',
            'topic': self.topic.id,
            'difficulty': 'medium',
            'question_type': 'single_choice',
            'answers': [
                {'id': m1.id, 'text': 'A1', 'is_correct': True},
                {'id': m2.id, 'text': 'B2', 'is_correct': True},
                {'id': m3.id, 'text': 'C3', 'is_correct': False},
            ],
        }, format='json')
        self.assertEqual(bad.status_code, 400)

        # multiple_choice сохраняет 2 правильных и переводит draft -> verified
        ok_multi = self.api.put(f'/api/questions/{q_multi.id}/', {
            'text': 'Выберите два',
            'topic': self.topic.id,
            'difficulty': 'hard',
            'question_type': 'multiple_choice',
            'points': 2,
            'subtopic': 'Экономическая география',
            'answers': [
                {'id': m1.id, 'text': 'A1', 'is_correct': True},
                {'id': m2.id, 'text': 'B2', 'is_correct': True},
                {'id': m3.id, 'text': 'C3', 'is_correct': False},
            ],
        }, format='json')
        self.assertEqual(ok_multi.status_code, 200, ok_multi.data)
        self.assertEqual(ok_multi.data['verification_status'], 'verified')
        self.assertEqual(ok_multi.data['points'], 2.0)
        self.assertEqual(ok_multi.data['subtopic'], 'Экономическая география')

        # short_answer работает с одним правильным эталоном
        q_short = Question.objects.create(
            text='Впишите число', topic=self.topic,
            question_type='short_answer', points=1.0, verification_status='verified',
        )
        s1 = Answer.objects.create(question=q_short, text='24-4.5pi', is_correct=True)
        ok_short = self.api.put(f'/api/questions/{q_short.id}/', {
            'text': 'Впишите число',
            'topic': self.topic.id,
            'difficulty': 'medium',
            'question_type': 'short_answer',
            'points': 1,
            'answers': [
                {'id': s1.id, 'text': '24-4.5pi', 'is_correct': False},
                {'text': '24 - 4.5 pi', 'is_correct': True},
            ],
        }, format='json')
        self.assertEqual(ok_short.status_code, 200, ok_short.data)
        self.assertTrue(all(a['is_correct'] for a in ok_short.data['answers']))

    def test_upload_and_delete_question_image(self):
        with tempfile.TemporaryDirectory() as media_dir:
            with override_settings(MEDIA_ROOT=media_dir):
                img_file = SimpleUploadedFile('fix.png', _png_bytes(), content_type='image/png')
                up = self.api.post(
                    f'/api/questions/{self.q_single.id}/image/',
                    {'file': img_file},
                    format='multipart',
                )
                self.assertEqual(up.status_code, 200, up.data)
                self.assertTrue(up.data['image'])

                deleted = self.api.delete(f'/api/questions/{self.q_single.id}/image/')
                self.assertEqual(deleted.status_code, 200, deleted.data)
                self.assertFalse(deleted.data['image'])

    def test_recalculate_updates_completed_sessions_and_sections(self):
        session = TestSession.objects.create(
            student=self.student, subject=self.subject,
            total_questions=1, total_points=1, correct_answers=0, earned_points=0,
            score_percent=0, time_limit=600, is_completed=True,
        )
        TestSessionQuestion.objects.create(
            session=session, question=self.q_single, position=1, section='geography',
        )
        sec = TestSectionResult.objects.create(
            session=session, section='geography', subject=self.subject, label='География',
            total_questions=1, answered=1, correct_answers=0, points_earned=0, points_max=1,
        )
        rec = AnswerRecord.objects.create(
            session=session, question=self.q_single, selected_answer=self.a_almaty,
            is_correct=False, points_earned=0, points_max=1,
        )

        # Переносим правильный ответ на выбор ученика и повышаем балл до 2.
        self.api.put(f'/api/questions/{self.q_single.id}/', {
            'text': self.q_single.text,
            'topic': self.topic.id,
            'difficulty': 'medium',
            'question_type': 'single_choice',
            'points': 2,
            'answers': [
                {'id': self.a_astana.id, 'text': 'A', 'is_correct': False},
                {'id': self.a_almaty.id, 'text': 'B', 'is_correct': True},
            ],
        }, format='json')

        r = self.api.post(f'/api/questions/{self.q_single.id}/recalculate/')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data['sessions_recalculated'], 1)
        self.assertEqual(r.data['completed_sessions'], 1)
        self.assertEqual(r.data['answers_changed'], 1)

        rec.refresh_from_db()
        session.refresh_from_db()
        sec.refresh_from_db()
        self.assertTrue(rec.is_correct)
        self.assertEqual(rec.points_earned, 2.0)
        self.assertEqual(rec.points_max, 2.0)
        self.assertEqual(session.correct_answers, 1)
        self.assertEqual(session.earned_points, 2.0)
        self.assertEqual(session.total_points, 2.0)
        self.assertEqual(session.score_percent, 100.0)
        self.assertEqual(sec.correct_answers, 1)
        self.assertEqual(sec.points_earned, 2.0)
        self.assertEqual(sec.points_max, 2.0)

    def test_has_issues_filter_and_protected_delete(self):
        # Черновик без ключа
        q_nokey = Question.objects.create(
            text='Без ключа', topic=self.topic, question_type='single_choice',
            source_type='authorial', verification_status='verified',
        )
        Answer.objects.create(question=q_nokey, text='A', is_correct=False)
        Answer.objects.create(question=q_nokey, text='B', is_correct=False)

        # Спойлер в заголовке
        q_spoiler = Question.objects.create(
            text='17. ОТВЕТ: Е', topic=self.topic, question_type='single_choice',
            source_type='authorial', verification_status='verified',
        )
        Answer.objects.create(question=q_spoiler, text='E', is_correct=True)

        # Верифицированный authorial с картинкой и ключом — НЕ должен попадать в has_issues
        with tempfile.TemporaryDirectory() as media_dir:
            with override_settings(MEDIA_ROOT=media_dir):
                q_ok = Question.objects.create(
                    text='Чистый вопрос', topic=self.topic, question_type='single_choice',
                    source_type='authorial', verification_status='verified',
                    image=SimpleUploadedFile('ok.png', _png_bytes(), content_type='image/png'),
                )
                Answer.objects.create(question=q_ok, text='A', is_correct=True)
                Answer.objects.create(question=q_ok, text='B', is_correct=False)

                res = self.api.get('/api/questions/', {'subject': self.subject.id, 'has_issues': '1'})
                self.assertEqual(res.status_code, 200, res.data)
                ids = {row['id'] for row in res.data['results']}
                self.assertIn(q_nokey.id, ids)
                self.assertIn(q_spoiler.id, ids)
                self.assertNotIn(q_ok.id, ids)

        # Защита от удаления вопроса, который уже выдавался в сессии
        session = TestSession.objects.create(
            student=self.student, subject=self.subject, total_questions=1, total_points=1, time_limit=600,
        )
        TestSessionQuestion.objects.create(session=session, question=self.q_single, position=1)
        del_res = self.api.delete(f'/api/questions/{self.q_single.id}/')
        self.assertEqual(del_res.status_code, 400)
        self.assertIn('используется', del_res.data['error'])
