"""Запись действий администратора/тренера для истории."""
from .models import AuditLog


def client_ip(request):
    forwarded = request.META.get('HTTP_X_FORWARDED_FOR', '')
    if forwarded:
        return forwarded.split(',')[0].strip()[:64]
    return (request.META.get('REMOTE_ADDR') or '')[:64]


def log_action(request, action, *, target_type='', target_id='',
               target_name='', details=''):
    actor = getattr(request, 'user', None)
    if actor is None or not getattr(actor, 'is_authenticated', False):
        return None
    return AuditLog.objects.create(
        actor=actor,
        action=action[:80],
        target_type=target_type[:40],
        target_id=str(target_id or '')[:40],
        target_name=str(target_name or '')[:200],
        details=str(details or ''),
        ip=client_ip(request),
    )
