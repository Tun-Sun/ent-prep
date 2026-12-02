import json

from django.db import models
from django.conf import settings
from django.utils import timezone
from subjects.models import Question


class TrialAccess(models.Model):
    """Ручной доступ к пробному тесту вне расписания.

    Окно доступности закрывается само, но ученик мог не успеть сдать.
    Тренер открывает ему доступ персонально — на конкретный вариант,
    а не на все пробники сразу.
    """
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='trial_accesses')
    subject = models.ForeignKey(
        'subjects.Subject', on_delete=models.CASCADE, related_name='trial_accesses')
    granted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='granted_trial_accesses')
    created_at = models.DateTimeField(default=timezone.now)
    note = models.TextField(blank=True, default='', verbose_name='Причина')

    class Meta:
        verbose_name = 'Ручной доступ к пробнику'
        verbose_name_plural = 'Ручной доступ к пробникам'
        unique_together = ['student', 'subject']

    def __str__(self):
        return f'{self.student.username} → {self.subject.slug}'


class TestSession(models.Model):
    MODE_CHOICES = [
        ('standard', 'Обычный тест'),
        ('rush', 'Question Rush'),
        ('duel', 'Дуэль'),
        ('mistakes', 'Работа над ошибками'),
    ]

    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='test_sessions')
    subject = models.ForeignKey('subjects.Subject', on_delete=models.CASCADE, related_name='test_sessions', null=True, blank=True)
    started_at = models.DateTimeField(default=timezone.now)
    completed_at = models.DateTimeField(null=True, blank=True)
    total_questions = models.IntegerField(default=0)
    correct_answers = models.IntegerField(default=0)
    score_percent = models.FloatField(default=0)
    is_completed = models.BooleanField(default=False)
    time_limit = models.IntegerField(default=14400, verbose_name='Лимит времени (сек)')
    total_points = models.FloatField(default=0, verbose_name='Всего баллов')
    earned_points = models.FloatField(default=0, verbose_name='Набрано баллов')
    is_ent = models.BooleanField(default=False, verbose_name='ЕНТ тест')
    ent_data = models.JSONField(default=dict, blank=True, verbose_name='Данные ЕНТ (секции, предметы)')
    mode = models.CharField(
        max_length=10, choices=MODE_CHOICES, default='standard',
        verbose_name='Режим теста',
    )
    duel = models.ForeignKey(
        'gamification.Duel', on_delete=models.SET_NULL,
        related_name='sessions', null=True, blank=True, verbose_name='Дуэль',
    )

    class Meta:
        verbose_name = 'Тестовая сессия'
        verbose_name_plural = 'Тестовые сессии'
        ordering = ['-started_at']

    def __str__(self):
        status_str = 'Завершён' if self.is_completed else 'В процессе'
        if self.is_ent:
            return f'{self.student.username} — ЕНТ ({status_str})'
        subj = self.subject.name if self.subject else '—'
        return f'{self.student.username} — {subj} ({status_str})'

    def calculate_score(self):
        if self.total_questions > 0:
            self.score_percent = round((self.correct_answers / self.total_questions) * 100, 1)
        self.save()


class TestSessionQuestion(models.Model):
    """Immutable list of questions issued when a test session starts."""
    session = models.ForeignKey(TestSession, on_delete=models.CASCADE, related_name='session_questions')
    question = models.ForeignKey(Question, on_delete=models.PROTECT)
    position = models.PositiveIntegerField()
    section = models.CharField(max_length=12, choices=Question.SECTION_CHOICES, blank=True, default='')
    is_flagged = models.BooleanField(default=False, verbose_name='Отмечен флагом')

    class Meta:
        ordering = ['position']
        constraints = [
            models.UniqueConstraint(fields=['session', 'question'], name='unique_session_question'),
            models.UniqueConstraint(fields=['session', 'position'], name='unique_session_question_position'),
        ]


class TestSectionResult(models.Model):
    session = models.ForeignKey(TestSession, on_delete=models.CASCADE, related_name='section_results')
    section = models.CharField(max_length=12, choices=Question.SECTION_CHOICES)
    subject = models.ForeignKey('subjects.Subject', on_delete=models.CASCADE, null=True, blank=True)
    label = models.CharField(max_length=200, blank=True, default='',
                             verbose_name='Название блока')
    total_questions = models.IntegerField(default=0)
    answered = models.IntegerField(default=0)
    correct_answers = models.IntegerField(default=0)
    points_earned = models.FloatField(default=0)
    points_max = models.FloatField(default=0)

    class Meta:
        verbose_name = 'Результат секции'
        verbose_name_plural = 'Результаты секций'
        unique_together = ['session', 'section']

    def __str__(self):
        return f'{self.get_section_display()}: {self.points_earned}/{self.points_max}'


class AnswerRecord(models.Model):
    session = models.ForeignKey(TestSession, on_delete=models.CASCADE, related_name='answers')
    question = models.ForeignKey(Question, on_delete=models.CASCADE)
    selected_answer = models.ForeignKey('subjects.Answer', on_delete=models.CASCADE, null=True, blank=True)
    selected_answers = models.JSONField(default=list, blank=True, verbose_name='Выбранные ответы (ID)')
    matching_pairs = models.JSONField(default=dict, blank=True, verbose_name='Пары соответствия')
    # Короткий ответ: то, что ученик напечатал. Храним как есть, а сверяем
    # нормализованно — иначе «B = 76» и «b=76» считались бы разными ответами.
    text_answer = models.CharField(max_length=500, blank=True, default='',
                                   verbose_name='Ответ текстом')
    is_correct = models.BooleanField(default=False)
    points_earned = models.FloatField(default=0, verbose_name='Получено баллов')
    points_max = models.FloatField(default=0, verbose_name='Макс. баллов')

    class Meta:
        verbose_name = 'Запись ответа'
        verbose_name_plural = 'Записи ответов'
        unique_together = ['session', 'question']

    def __str__(self):
        return f'{self.question.text[:40]} → {"✓" if self.is_correct else "✗"}'
