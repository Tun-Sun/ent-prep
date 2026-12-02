"""Сборка хаба пробных вариантов INTELLECT с личным прогрессом ученика."""
from __future__ import annotations

from datetime import timedelta

from django.db.models import Count
from django.utils import timezone

from core.tracks import filter_subjects_for_user

from .models import Question, Subject
from .serializers import SubjectSerializer
from .trial_variants import TRIAL_SLUGS, trial_topic_role


def build_trials_payload(user) -> list[dict]:
    """Метаданные пробных вариантов + персональный прогресс и ручной доступ."""
    from tests.models import AnswerRecord, TestSession, TestSessionQuestion, TrialAccess
    from tests.result_analytics import compute_scaled_score_fast

    qs = Subject.objects.filter(slug__in=TRIAL_SLUGS, is_visible=True)
    is_student = getattr(user, 'role', '') == 'student'
    if is_student:
        qs = filter_subjects_for_user(qs, user)
    subjects = list(qs.prefetch_related('topics').order_by('track', 'sort_order'))
    if not subjects:
        return []

    subject_ids = [s.id for s in subjects]
    personal_access_ids = (
        set(TrialAccess.objects.filter(student=user, subject_id__in=subject_ids).values_list('subject_id', flat=True))
        if is_student else set()
    )

    topic_counts = dict(
        Question.objects.filter(topic__subject_id__in=subject_ids)
        .answerable()
        .values('topic_id')
        .annotate(c=Count('id'))
        .values_list('topic_id', 'c')
    )

    sessions = list(
        TestSession.objects
        .filter(student=user, subject_id__in=subject_ids, mode='standard')
        .select_related('subject')
        .prefetch_related('section_results__subject')
        .order_by('-started_at', '-id')
    )
    sessions_by_subj = {}
    for sess in sessions:
        sessions_by_subj.setdefault(sess.subject_id, []).append(sess)

    now = timezone.now()
    active_ids = []
    for _sid, sess_list in sessions_by_subj.items():
        latest = sess_list[0]
        if not latest.is_completed and (latest.started_at + timedelta(seconds=latest.time_limit) > now):
            active_ids.append(latest.id)

    active_with_qs = (
        set(TestSessionQuestion.objects.filter(session_id__in=active_ids).values_list('session_id', flat=True).distinct())
        if active_ids else set()
    )
    active_answered = (
        dict(AnswerRecord.objects.filter(session_id__in=active_ids).values('session_id').annotate(c=Count('id')).values_list('session_id', 'c'))
        if active_ids else {}
    )

    data = []
    for subject in subjects:
        topics = list(subject.topics.all())
        subj_answerable = sum(topic_counts.get(t.id, 0) for t in topics)
        has_questions = subj_answerable > 0
        has_personal = subject.id in personal_access_ids

        if has_personal and has_questions:
            trial_status = 'open'
        elif subject.available_from and now < subject.available_from:
            trial_status = 'upcoming'
        elif subject.available_until and now > subject.available_until:
            trial_status = 'closed'
        elif not has_questions:
            trial_status = 'empty'
        else:
            trial_status = 'open'

        row = SubjectSerializer(subject).data
        row['status'] = trial_status
        row['has_personal_access'] = has_personal

        if subject.track == 'ent':
            pools = sorted(
                min(
                    sum(topic_counts.get(t.id, 0) for t in topics if trial_topic_role(t.name) == role),
                    40,
                )
                for role in ('math', 'physics', 'geography')
            )
            row['questions_min'] = 30 + pools[0] + pools[1]
            row['questions_max'] = 30 + pools[-1] + pools[-2]
        else:
            row['questions_min'] = None
            row['questions_max'] = None

        subj_sessions = sessions_by_subj.get(subject.id, [])
        completed = sorted(
            [s for s in subj_sessions if s.is_completed],
            key=lambda s: (s.completed_at or s.started_at, s.id),
            reverse=True,
        )
        scaled_map = {
            s.id: compute_scaled_score_fast(s, list(s.section_results.all()))
            for s in completed
        }
        best_pct = max((round(s.score_percent, 1) for s in completed), default=None)
        scaled_sessions = [s for s in completed if scaled_map[s.id] is not None]
        if scaled_sessions:
            best_sess = max(scaled_sessions, key=lambda s: (s.score_percent, scaled_map[s.id][0]))
            best_scaled_score, best_scaled_max = scaled_map[best_sess.id]
        else:
            best_scaled_score = None
            best_scaled_max = 240 if subject.track == 'nuet' else None

        last = completed[0] if completed else None
        last_mistakes = max(0, (last.total_questions or 0) - (last.correct_answers or 0)) if last else 0
        last_scaled = scaled_map.get(last.id) if last else None

        in_progress = None
        if subj_sessions and not subj_sessions[0].is_completed and subj_sessions[0].id in active_with_qs and trial_status == 'open':
            s0 = subj_sessions[0]
            in_progress = {
                'session_id': s0.id,
                'answered_count': active_answered.get(s0.id, 0),
                'total_questions': s0.total_questions,
                'expires_at': (s0.started_at + timedelta(seconds=s0.time_limit)).isoformat(),
            }

        row['user_progress'] = {
            'attempts': len(completed),
            'best_score_percent': best_pct,
            'best_scaled_score': best_scaled_score,
            'best_scaled_max': best_scaled_max,
            'last_session_id': last.id if last else None,
            'last_score_percent': round(last.score_percent, 1) if last else None,
            'last_scaled_score': last_scaled[0] if last_scaled else None,
            'last_scaled_max': last_scaled[1] if last_scaled else None,
            'last_completed_at': (last.completed_at or last.started_at).isoformat() if last else None,
            'last_mistakes_count': last_mistakes,
            'in_progress': in_progress,
        }
        data.append(row)

    return data
