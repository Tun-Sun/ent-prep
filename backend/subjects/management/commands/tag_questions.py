"""Пакетная разметка вопросов (subtopic, task_type, difficulty) через Gemini Vision."""
from __future__ import annotations

import base64
import concurrent.futures as cf
import io
import json
import os
import re
import time
import urllib.error
import urllib.request
from typing import Any, Optional

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q
from PIL import Image

from subjects.models import Question
from subjects.taxonomy import (
    DOMAIN_LABELS,
    allowed_subtopics,
    detect_question_domain,
)

GEMINI_ENDPOINT = 'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent'
_PLACEHOLDER_TEXT_RE = re.compile(r'^(?:вопрос|question|№|#)?\s*\d+\s*\.?$|^\d+\s+вопрос$', re.IGNORECASE)


def _load_gemini_key() -> str:
    env_key = (getattr(settings, 'GEMINI_API_KEY', '') or os.environ.get('GEMINI_API_KEY', '')).strip()
    if env_key:
        return env_key
    key_file = getattr(settings, 'GEMINI_KEY_FILE', '') or ''
    for path in (key_file, '/opt/entprep/secrets/gemini_key.txt'):
        if path and os.path.isfile(path):
            val = open(path, encoding='utf-8').read().strip()
            if val:
                return val
    return ''


def _prepare_image_part(image_field) -> Optional[dict]:
    if not image_field or not getattr(image_field, 'name', ''):
        return None
    try:
        path = image_field.path
    except Exception:
        return None
    if not path or not os.path.isfile(path):
        return None

    try:
        with Image.open(path) as im:
            rgb = im.convert('RGB')
            max_side = max(rgb.width, rgb.height)
            if max_side > 1600:
                scale = 1600.0 / max_side
                rgb = rgb.resize(
                    (max(1, int(rgb.width * scale)), max(1, int(rgb.height * scale))),
                    Image.Resampling.LANCZOS,
                )
            buf = io.BytesIO()
            ext = os.path.splitext(path)[1].lower()
            if ext in ('.jpg', '.jpeg'):
                rgb.save(buf, format='JPEG', quality=88)
                mime = 'image/jpeg'
            else:
                rgb.save(buf, format='PNG', optimize=True)
                mime = 'image/png'
            return {
                'inline_data': {
                    'mime_type': mime,
                    'data': base64.b64encode(buf.getvalue()).decode('ascii'),
                }
            }
    except Exception:
        return None


def _build_job_payload(question: Question) -> Optional[dict[str, Any]]:
    domain = detect_question_domain(question)
    choices = allowed_subtopics(domain)
    if not choices:
        return None

    raw_text = (question.latex or question.text or '').strip()
    is_placeholder = bool(_PLACEHOLDER_TEXT_RE.match(raw_text))
    text_block = '' if is_placeholder else raw_text

    answers_lines = [
        f"{'* ' if a.is_correct else '- '}{a.text}"
        for a in question.answers.all()[:8]
        if (a.text or '').strip()
    ]

    image_part = _prepare_image_part(question.image)
    if not image_part and not text_block:
        return None

    domain_title = DOMAIN_LABELS.get(domain, question.topic.subject.name)
    parts_desc = [
        f'Ты методист-эксперт по предмету «{domain_title}» (экзамены ЕНТ / NUET в Казахстане).',
        'Проанализируй задание (картинку и/или текст с вариантами) и строго классифицируй его.',
        '1) Выбери ОДНУ самую точную тему (`subtopic`) строго из разрешённого списка:',
        '\n'.join(f'- {c}' for c in choices),
        '2) Укажи `task_type`: коротко (2–6 слов на русском) конкретный тип/навык задачи, '
        'не повторяя дословно название темы (примеры: «Площадь сектора и длина дуги», '
        '«Линейное неравенство с модулем», «Восстание Кенесары Касымова», '
        '«Поиск скрытого допущения в аргументе», «Чтение круговой диаграммы»).',
        '3) Укажи `difficulty`: easy, medium или hard.',
    ]
    if text_block:
        parts_desc.append(f'Текст задания:\n{text_block[:1500]}')
    if answers_lines:
        parts_desc.append('Варианты / эталон (* — правильный):\n' + '\n'.join(answers_lines))

    contents_parts: list[dict] = []
    if image_part:
        contents_parts.append(image_part)
    contents_parts.append({'text': '\n\n'.join(parts_desc)})

    schema = {
        'type': 'OBJECT',
        'properties': {
            'subtopic': {'type': 'STRING', 'enum': choices},
            'task_type': {'type': 'STRING'},
            'difficulty': {'type': 'STRING', 'enum': ['easy', 'medium', 'hard']},
        },
        'required': ['subtopic', 'task_type', 'difficulty'],
    }

    return {
        'question_id': question.id,
        'domain': domain,
        'choices': choices,
        'contents': [{'role': 'user', 'parts': contents_parts}],
        'schema': schema,
    }


def _call_gemini_classify(job: dict[str, Any], api_key: str, model: str) -> dict[str, str]:
    url = GEMINI_ENDPOINT.format(model=model)
    use_thinking = True
    use_enum_schema = True
    last_err = ''

    for attempt in range(4):
        schema = dict(job['schema'])
        if not use_enum_schema:
            schema = {
                'type': 'OBJECT',
                'properties': {
                    'subtopic': {'type': 'STRING'},
                    'task_type': {'type': 'STRING'},
                    'difficulty': {'type': 'STRING'},
                },
                'required': ['subtopic', 'task_type', 'difficulty'],
            }

        gen_cfg: dict[str, Any] = {
            'temperature': 0.0,
            'maxOutputTokens': 1024 if use_thinking else 2048,
            'responseMimeType': 'application/json',
            'responseSchema': schema,
        }
        if use_thinking:
            gen_cfg['thinkingConfig'] = {'thinkingBudget': 0}

        body = json.dumps({'contents': job['contents'], 'generationConfig': gen_cfg}).encode('utf-8')
        req = urllib.request.Request(
            url,
            data=body,
            method='POST',
            headers={'x-goog-api-key': api_key, 'content-type': 'application/json'},
        )

        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                raw = json.loads(resp.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            err_body = e.read().decode('utf-8', 'replace')[:300]
            last_err = f'HTTP {e.code}: {err_body}'
            if e.code == 400:
                if use_thinking and 'thinkingConfig' in err_body:
                    use_thinking = False
                    continue
                if use_enum_schema and ('enum' in err_body or 'Schema' in err_body):
                    use_enum_schema = False
                    continue
                raise RuntimeError(last_err) from e
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(2 ** (attempt + 1))
                continue
            raise RuntimeError(last_err) from e
        except Exception as e:  # noqa: BLE001
            last_err = f'{type(e).__name__}: {e}'
            time.sleep(2 ** (attempt + 1))
            continue

        cands = raw.get('candidates') or []
        parts = ((cands[0].get('content') or {}).get('parts') or []) if cands else []
        txt = ''.join(p.get('text', '') for p in parts if isinstance(p, dict)).strip()
        if not txt:
            last_err = f'Empty candidate parts: {cands[:1]}'
            time.sleep(1.5)
            continue

        try:
            parsed = json.loads(txt)
        except json.JSONDecodeError as e:
            last_err = f'Invalid JSON {txt[:120]!r}: {e}'
            time.sleep(1.5)
            continue

        raw_sub = str(parsed.get('subtopic') or '').strip()
        canonical = _match_choice(raw_sub, job['choices'])
        if not canonical:
            raise ValueError(f'Out-of-taxonomy subtopic {raw_sub!r} for {job["domain"]}')

        task_type = re.sub(r'\s+', ' ', str(parsed.get('task_type') or '')).strip(' .')[:120]
        diff = str(parsed.get('difficulty') or 'medium').strip().lower()
        if diff not in ('easy', 'medium', 'hard'):
            diff = 'medium'

        return {
            'subtopic': canonical,
            'task_type': task_type,
            'difficulty': diff,
        }

    raise RuntimeError(f'Gemini classification failed after retries: {last_err}')


def _match_choice(value: str, choices: list[str]) -> Optional[str]:
    if value in choices:
        return value
    cf_val = value.casefold()
    for ch in choices:
        if ch.casefold() == cf_val:
            return ch
    return None


class Command(BaseCommand):
    help = 'Размечает вопросы (subtopic, task_type, difficulty) через Gemini Vision.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--scope',
            choices=['trials', 'ent', 'nuet', 'all'],
            default='trials',
            help='Какие вопросы размечать: trials (ent-* + nuet-*), ent, nuet или all',
        )
        parser.add_argument('--slug', default='', help='Конкретный slug предмета (например, ent-02)')
        parser.add_argument('--force', action='store_true', help='Переразметить даже уже размеченные вопросы')
        parser.add_argument('--only-empty', action='store_true', help='Только вопросы с пустым subtopic (по умолчанию)')
        parser.add_argument('--limit', type=int, default=0, help='Максимум вопросов за один запуск')
        parser.add_argument('--workers', type=int, default=8, help='Число параллельных потоков (по умолчанию 8)')
        parser.add_argument('--model', default='', help='Модель Gemini (по умолчанию settings.INGEST_MODEL)')
        parser.add_argument('--dry-run', action='store_true', help='Показать выборку без вызовов API и записи в БД')

    def handle(self, *args, **options):
        qs = Question.objects.select_related('topic__subject').prefetch_related('answers').order_by('id')

        slug = (options['slug'] or '').strip()
        if slug:
            qs = qs.filter(topic__subject__slug=slug)
        elif options['scope'] == 'trials':
            qs = qs.filter(Q(topic__subject__slug__startswith='ent-') | Q(topic__subject__slug__startswith='nuet-'))
        elif options['scope'] == 'ent':
            qs = qs.filter(topic__subject__slug__startswith='ent-')
        elif options['scope'] == 'nuet':
            qs = qs.filter(topic__subject__slug__startswith='nuet-')

        if not options['force'] or options['only_empty']:
            qs = qs.filter(Q(subtopic='') | Q(subtopic__isnull=True))

        questions = list(qs[: options['limit']] if options['limit'] > 0 else qs)
        self.stdout.write(f'Найдено вопросов для разметки: {len(questions)}')

        jobs: list[dict[str, Any]] = []
        by_id: dict[int, Question] = {}
        skipped = 0
        for q in questions:
            job = _build_job_payload(q)
            if job is None:
                skipped += 1
                continue
            jobs.append(job)
            by_id[q.id] = q

        self.stdout.write(f'Подготовлено заданий к классификации: {len(jobs)} (пропущено без схемы/контента: {skipped})')
        if not jobs:
            return

        if options['dry_run']:
            for j in jobs[:5]:
                self.stdout.write(
                    f"  [dry-run] Q#{j['question_id']} domain={j['domain']} "
                    f"has_img={any('inline_data' in p for p in j['contents'][0]['parts'])} "
                    f"choices={len(j['choices'])}"
                )
            return

        api_key = _load_gemini_key()
        if not api_key:
            raise CommandError('Не найден ключ Gemini API (GEMINI_API_KEY или GEMINI_KEY_FILE).')

        model = (options['model'] or getattr(settings, 'INGEST_MODEL', 'gemini-3.7-flash')).strip()
        workers = max(1, min(16, int(options['workers'] or 8)))
        self.stdout.write(f'Запуск Gemini Vision ({model}) в {workers} потоков...')

        done_ok = 0
        done_err = 0
        t_start = time.time()

        with cf.ThreadPoolExecutor(max_workers=workers) as pool:
            future_map = {
                pool.submit(_call_gemini_classify, job, api_key, model): job['question_id']
                for job in jobs
            }
            for fut in cf.as_completed(future_map):
                qid = future_map[fut]
                try:
                    res = fut.result()
                except Exception as exc:  # noqa: BLE001
                    done_err += 1
                    self.stderr.write(f'  ✗ Q#{qid}: {exc}')
                    continue

                q = by_id[qid]
                q.subtopic = res['subtopic']
                q.task_type = res['task_type']
                q.difficulty = res['difficulty']
                q.save(update_fields=['subtopic', 'task_type', 'difficulty'])
                done_ok += 1

                if done_ok <= 5 or done_ok % 50 == 0 or (done_ok + done_err) == len(jobs):
                    self.stdout.write(
                        f"  [{done_ok + done_err}/{len(jobs)}] Q#{qid}: "
                        f"{res['subtopic']} · {res['task_type']} ({res['difficulty']})"
                    )

        elapsed = time.time() - t_start
        self.stdout.write(
            self.style.SUCCESS(f'Готово за {elapsed:.1f}с: размечено={done_ok}, ошибок={done_err}')
        )
