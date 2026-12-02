"""Бэкфилл NUET-секций (points_max=0, пустой sq.section), total_points и чистка Google Forms пометок."""
import re

from django.db import migrations
from django.db.models import Sum

_GFORMS_IMPORT_RE = re.compile(r'(?im)^\s*Импортировано из Google Forms:[^\r\n]*$')


def backfill_sessions_and_explanations(apps, schema_editor):
    TestSession = apps.get_model('tests', 'TestSession')
    TestSectionResult = apps.get_model('tests', 'TestSectionResult')
    TestSessionQuestion = apps.get_model('tests', 'TestSessionQuestion')
    AnswerRecord = apps.get_model('tests', 'AnswerRecord')
    Question = apps.get_model('subjects', 'Question')

    # 1. Восстановление секций TestSessionQuestion и нулевых TestSectionResult
    affected_ids = set(
        TestSectionResult.objects.filter(points_max=0).values_list('session_id', flat=True)
    ) | set(
        TestSessionQuestion.objects.filter(section='', session__section_results__isnull=False)
        .values_list('session_id', flat=True)
    )

    for session in TestSession.objects.filter(id__in=affected_ids).prefetch_related('section_results'):
        sq_rows = list(
            TestSessionQuestion.objects.filter(session_id=session.id).select_related('question__topic')
        )
        if not sq_rows:
            continue

        srs = list(session.section_results.all())
        label_to_sec = {
            (sr.label or '').strip().casefold(): sr.section
            for sr in srs
            if sr.label and sr.section
        }

        to_update = []
        for sq in sq_rows:
            if not sq.section and sq.question_id and sq.question.topic_id:
                tname = (sq.question.topic.name or '').strip().casefold()
                mapped = label_to_sec.get(tname, '')
                if mapped:
                    sq.section = mapped
                    to_update.append(sq)
        if to_update:
            TestSessionQuestion.objects.bulk_update(to_update, ['section'])

        ans_by_qid = {r.question_id: r for r in AnswerRecord.objects.filter(session_id=session.id)}

        for sr in srs:
            matching = [sq for sq in sq_rows if sr.section and sq.section == sr.section]
            if not matching and sr.label:
                lbl = sr.label.strip().casefold()
                matching = [
                    sq for sq in sq_rows
                    if sq.question_id and sq.question.topic_id
                    and (sq.question.topic.name or '').strip().casefold() == lbl
                ]
            if not matching:
                continue
            recs = [ans_by_qid[sq.question_id] for sq in matching if sq.question_id in ans_by_qid]
            sr.total_questions = len(matching)
            sr.points_max = sum(sq.question.points for sq in matching)
            sr.answered = len(recs)
            sr.correct_answers = sum(1 for r in recs if r.is_correct)
            sr.points_earned = sum(r.points_earned for r in recs)
            sr.save(update_fields=[
                'total_questions', 'points_max', 'answered', 'correct_answers', 'points_earned',
            ])

    # 2. Восстановление заниженного total_points (раньше считалось только по answered)
    for row in (
        TestSession.objects.filter(is_completed=True)
        .annotate(real_pts=Sum('session_questions__question__points'))
        .values('id', 'total_points', 'real_pts')
    ):
        real_pts = row['real_pts']
        if real_pts and real_pts > 0 and abs(float(row['total_points'] or 0) - float(real_pts)) > 1e-6:
            TestSession.objects.filter(pk=row['id']).update(total_points=real_pts)

    # 3. Удаление служебной строки импорта Google Forms из explanation вопросов
    for q in (
        Question.objects.filter(explanation__icontains='Импортировано из Google Forms:')
        .only('id', 'explanation')
        .iterator()
    ):
        cleaned = _GFORMS_IMPORT_RE.sub('', q.explanation or '')
        cleaned = re.sub(r'\n{3,}', '\n\n', cleaned).strip()
        if cleaned != q.explanation:
            Question.objects.filter(pk=q.pk).update(explanation=cleaned)


class Migration(migrations.Migration):

    dependencies = [
        ('tests', '0011_testsessionquestion_is_flagged_and_more'),
        ('subjects', '0020_subject_available_from_subject_available_until'),
    ]

    operations = [
        migrations.RunPython(backfill_sessions_and_explanations, migrations.RunPython.noop),
    ]
