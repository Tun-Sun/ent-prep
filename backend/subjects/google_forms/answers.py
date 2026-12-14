"""
Получение правильных ответов из Google Forms API.

Использует тот же Service Account, что и Drive API.
Форма должна быть расшарена на email Service Account.

Google Forms API v1: forms.get()
https://developers.google.com/forms/api/reference/rest/v1/forms/get
"""
from __future__ import annotations

import io
import json as _json
import logging
import re
import threading
import time as _time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Optional

import requests
from django.conf import settings

try:
    import httplib2
    import google_auth_httplib2
    from google.auth.transport.requests import Request as _AuthRequest
    from google.oauth2.service_account import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError
    GOOGLE_API_AVAILABLE = True
except ImportError:
    GOOGLE_API_AVAILABLE = False
    httplib2 = None

logger = logging.getLogger(__name__)
FORMS_SCOPES = [
    'https://www.googleapis.com/auth/forms.body.readonly',
    'https://www.googleapis.com/auth/drive.readonly',
]

# Публичный responder-ID (ссылка /d/e/1FAIpQLS...) Forms API не принимает.
_RESPONDER_PREFIX = '1FAIpQLS'

# Полный обратный кеш: responder-ID → внутренний ID. Один скан покрывает
# ВСЕ расшаренные формы (их могут быть сотни), дальше — мгновенный lookup.
_RESPONDER_CACHE: dict[str, str] = {}
_NOT_FOUND_UNTIL: dict[str, float] = {}
_NOT_FOUND_TTL = 600  # сек: негативный результат живёт 10 минут
_SCAN_LOCK = threading.Lock()
_SA_CREDS: Any = None


def is_available() -> bool:
    """Доступен ли Forms API (Service Account)."""
    if not GOOGLE_API_AVAILABLE:
        return False
    creds_path = getattr(settings, 'GOOGLE_SERVICE_ACCOUNT_FILE', None)
    if creds_path and Path(creds_path).exists():
        return True
    return False


def get_service_account_email() -> str:
    """Email сервисного аккаунта из ключевого файла (для подсказок юзеру)."""
    creds_path = getattr(settings, 'GOOGLE_SERVICE_ACCOUNT_FILE', None)
    if creds_path and Path(creds_path).exists():
        try:
            with open(creds_path, encoding='utf-8') as f:
                return _json.load(f).get('client_email', '')
        except (OSError, _json.JSONDecodeError):
            pass
    return ''


def resolve_form_id(form_id: str) -> str:
    """
    Публичный responder-ID (1FAIpQLS...) → внутренний ID формы.

    Forms API принимает только внутренний ID (из /edit-ссылки). Внутренний ID
    находится сканом форм, расшаренных на сервисный аккаунт (Drive
    files.list + параллельный forms.get), с точным матчингом по responderUri.
    Результаты кешируются: один полный скан покрывает все расшаренные формы.

    Возвращает внутренний ID либо исходный ID, если разрешить не удалось
    (форма не расшарена на сервисный аккаунт).
    """
    if not form_id or not form_id.startswith(_RESPONDER_PREFIX):
        return form_id
    if form_id in _RESPONDER_CACHE:
        return _RESPONDER_CACHE[form_id]
    if _time.time() < _NOT_FOUND_UNTIL.get(form_id, 0):
        return form_id

    with _SCAN_LOCK:
        # могли отсканировать, пока ждали блокировку
        if form_id in _RESPONDER_CACHE:
            return _RESPONDER_CACHE[form_id]
        _scan_shared_forms(stop_on=form_id)

    if form_id in _RESPONDER_CACHE:
        return _RESPONDER_CACHE[form_id]
    _NOT_FOUND_UNTIL[form_id] = _time.time() + _NOT_FOUND_TTL
    return form_id


def _scan_shared_forms(stop_on: str = '') -> None:
    """Параллельно собирает responder-ID → внутренний ID по Drive files.list."""
    token = _get_access_token()
    if not token:
        return

    drive_service = _get_drive_service()
    if not drive_service:
        return

    candidates: list[str] = []
    page_token: Optional[str] = None
    try:
        while True:
            res = drive_service.files().list(
                q="mimeType='application/vnd.google-apps.form'",
                fields='nextPageToken, files(id)',
                pageSize=1000,
                pageToken=page_token,
            ).execute(num_retries=2)
            candidates.extend(f['id'] for f in res.get('files', []))
            page_token = res.get('nextPageToken')
            if not page_token:
                break
    except Exception as e:
        logger.error(f'resolve_form_id: Drive files.list error: {e}')
        return

    if not candidates:
        return

    logger.info(f'resolve_form_id: сканирую {len(candidates)} расшаренных форм')
    session = requests.Session()
    headers = {'Authorization': f'Bearer {token}'}
    pool = ThreadPoolExecutor(max_workers=12)
    try:
        futures = {
            pool.submit(_fetch_responder_id, session, headers, cid): cid
            for cid in candidates
        }
        for fut in as_completed(futures):
            pair = fut.result()
            if pair:
                _RESPONDER_CACHE[pair[0]] = pair[1]
            if stop_on and stop_on in _RESPONDER_CACHE:
                break
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    logger.info(
        f'resolve_form_id: просканировано, в кеше {len(_RESPONDER_CACHE)} форм'
    )


def _fetch_responder_id(
    session: requests.Session, headers: dict, form_id: str
) -> Optional[tuple[str, str]]:
    """Одинарный forms.get: (responder_id, internal_id) или None."""
    try:
        resp = session.get(
            f'https://forms.googleapis.com/v1/forms/{form_id}',
            headers=headers,
            params={'fields': 'responderUri'},
            timeout=20,
        )
        if resp.status_code != 200:
            return None
        uri = resp.json().get('responderUri', '')
        m = uri.rsplit('/e/', 1)
        if len(m) == 2:
            responder = m[1].split('/')[0]
            if responder:
                return (responder, form_id)
    except Exception:
        pass
    return None


def _get_access_token() -> Optional[str]:
    """Access token сервисного аккаунта (с автопродлением)."""
    global _SA_CREDS
    if not GOOGLE_API_AVAILABLE:
        return None
    creds_path = getattr(settings, 'GOOGLE_SERVICE_ACCOUNT_FILE', None)
    if not (creds_path and Path(creds_path).exists()):
        return None
    try:
        if _SA_CREDS is None:
            _SA_CREDS = Credentials.from_service_account_file(
                creds_path, scopes=FORMS_SCOPES
            )
        if not _SA_CREDS.valid:
            _SA_CREDS.refresh(_AuthRequest())
        return _SA_CREDS.token
    except Exception as e:
        logger.error(f'resolve_form_id: ошибка авторизации: {e}')
        return None


def get_form_quiz_data(form_id: str) -> Optional[dict]:
    """
    Получает правильные ответы и баллы из Google Forms API.

    Аргументы:
        form_id: ID формы из редактора (https://docs.google.com/forms/d/{ID}/edit)

    Возвращает:
        Словарь:
        {
            'answers': ['C', 'D', 'D', ...],  # правильные ответы
            'questions': [
                {'external_id': '...', 'points': 1.0},
                ...
            ]
        }
        или None при ошибке.
    """
    if not is_available():
        logger.warning('Google Forms API недоступен (нет Service Account)')
        return None

    service = _get_forms_service()
    if not service:
        return None

    try:
        form = service.forms().get(formId=form_id).execute(num_retries=2)
    except HttpError as e:
        logger.error(f'Forms API error ({form_id}): {e}')
        return None

    items = form.get('items', [])
    if not items:
        logger.warning('Нет items в форме')
        return None

    result_answers: list[str] = []
    result_questions: list[dict] = []

    for item in items:
        question_item = item.get('questionItem')
        if not question_item:
            continue

        question = question_item.get('question')
        if not question:
            continue

        choice = question.get('choiceQuestion')
        if not choice:
            continue

        grading = question.get('grading')
        if not grading:
            continue

        # Извлекаем баллы
        points = float(grading.get('pointValue', 1.0) or 1.0)

        correct_answers = grading.get('correctAnswers', {}).get('answers', [])
        if not correct_answers:
            continue

        correct_value = correct_answers[0].get('value', '')
        if correct_value:
            result_answers.append(correct_value)

        # item ID используем как external_id часть
        item_id = item.get('itemId', '')
        result_questions.append({
            'external_id': f'{form_id}/{item_id}',
            'points': points,
        })

    logger.info(
        f'Получено {len(result_answers)} правильных ответов, '
        f'{len(result_questions)} с баллами из Forms API'
    )
    if not result_answers:
        return None
    return {
        'answers': result_answers,
        'questions': result_questions,
    }


DEFAULT_CONTEXT_SPAN = 5
_CONTEXT_TITLE_RE = re.compile(r'контекст|context|мәтін|мэт[іi]н', re.IGNORECASE)
_CONTEXT_RANGE_RE = re.compile(
    r'(?:вопрос\w*|тапсырма\w*|questions?|№)\s*(\d+)\s*[-–—]\s*(\d+)',
    re.IGNORECASE,
)


def _context_image_span(item: dict) -> Optional[tuple[str, int]]:
    """Распознаёт отдельный блок с общим контекстом (imageItem или
    textQuestion-заглушку без ключа с картинкой) и число вопросов под ним."""
    uri = ''
    image_item = item.get('imageItem')
    if image_item:
        uri = ((image_item.get('image') or {}).get('contentUri') or '').strip()
    else:
        question_item = item.get('questionItem') or {}
        question = question_item.get('question') or {}
        if 'textQuestion' in question and not question.get('choiceQuestion'):
            grading = question.get('grading') or {}
            correct = [
                str(a.get('value', '')).strip()
                for a in (grading.get('correctAnswers') or {}).get('answers', [])
                if str(a.get('value', '')).strip()
            ]
            if not correct:
                uri = (
                    (question_item.get('image') or {}).get('contentUri')
                    or (question.get('image') or {}).get('contentUri')
                    or ''
                ).strip()
    if not uri:
        return None
    label = f"{item.get('title') or ''} {item.get('description') or ''}".strip()
    m = _CONTEXT_RANGE_RE.search(label)
    if m:
        span = int(m.group(2)) - int(m.group(1)) + 1
        if 1 <= span <= 10:
            return uri, span
    if _CONTEXT_TITLE_RE.search(label):
        return uri, DEFAULT_CONTEXT_SPAN
    return None


def _to_rgb_white(img):
    """Переводит изображение в RGB, заменяя прозрачность белым фоном."""
    from PIL import Image

    if img.mode in ('RGBA', 'LA', 'P'):
        rgba = img.convert('RGBA')
        bg = Image.new('RGB', rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.split()[3])
        return bg
    return img.convert('RGB')


def stitch_context_image(context_bytes: bytes, question_bytes: bytes) -> bytes:
    """Склеивает картинку контекста (сверху) и вопроса (снизу) на белом фоне."""
    if not question_bytes:
        return context_bytes
    if not context_bytes:
        return question_bytes
    try:
        from PIL import Image, ImageDraw

        with Image.open(io.BytesIO(context_bytes)) as raw_ctx:
            ctx_im = _to_rgb_white(raw_ctx)
        with Image.open(io.BytesIO(question_bytes)) as raw_q:
            q_im = _to_rgb_white(raw_q)

        pad = 14
        gap = 12
        line_h = 2
        w = max(ctx_im.width, q_im.width) + 2 * pad
        h = pad + ctx_im.height + gap + line_h + gap + q_im.height + pad

        canvas = Image.new('RGB', (w, h), (255, 255, 255))
        canvas.paste(ctx_im, (pad, pad))
        draw = ImageDraw.Draw(canvas)
        line_y = pad + ctx_im.height + gap
        draw.rectangle(
            [pad, line_y, w - pad, line_y + line_h - 1],
            fill=(203, 213, 225),
        )
        canvas.paste(q_im, (pad, line_y + line_h + gap))

        buf = io.BytesIO()
        canvas.save(buf, format='PNG', optimize=True)
        return buf.getvalue()
    except Exception as e:  # noqa: BLE001 — сбой склейки не должен терять сам вопрос
        logger.warning(f'Forms API: ошибка склейки контекста и вопроса: {e}')
        return question_bytes


def stitch_option_images(
    question_bytes: Optional[bytes],
    option_items: list[tuple[str, bytes]],
) -> Optional[bytes]:
    """Склеивает условие вопроса (сверху) и сетку графиков вариантов A–E (снизу)."""
    if not option_items:
        return question_bytes
    try:
        from PIL import Image, ImageDraw, ImageFont

        q_im = None
        if question_bytes:
            with Image.open(io.BytesIO(question_bytes)) as raw_q:
                q_im = _to_rgb_white(raw_q)

        opts: list[tuple[str, Any]] = []
        for label, raw in option_items:
            with Image.open(io.BytesIO(raw)) as raw_o:
                opts.append((label, _to_rgb_white(raw_o)))

        pad = 16
        gap = 18
        cols = 2
        label_h = 34
        max_opt_w = max(im.width for _, im in opts)
        q_w = q_im.width if q_im else 0
        col_w = max(max_opt_w, (q_w - gap) // 2 if q_w else 0, 420)
        canvas_w = max(q_w, cols * col_w + (cols - 1) * gap) + 2 * pad

        font = None
        for fp in (
            '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',
            'C:/Windows/Fonts/arialbd.ttf',
        ):
            if Path(fp).exists():
                font = ImageFont.truetype(fp, 24)
                break
        if font is None:
            font = ImageFont.load_default()

        # Масштабируем только слишком широкие графики, чтобы влезли в col_w
        scaled_opts: list[tuple[str, Any]] = []
        for label, im in opts:
            if im.width > col_w:
                ratio = col_w / im.width
                im = im.resize((col_w, max(1, int(im.height * ratio))), Image.LANCZOS)
            scaled_opts.append((label, im))

        rows = (len(scaled_opts) + cols - 1) // cols
        row_heights = []
        for r in range(rows):
            chunk = scaled_opts[r * cols:(r + 1) * cols]
            row_heights.append(label_h + max(im.height for _, im in chunk))

        top_h = (q_im.height + gap + 2 + gap) if q_im else 0
        total_h = pad + top_h + sum(row_heights) + max(0, rows - 1) * gap + pad

        canvas = Image.new('RGB', (canvas_w, total_h), (255, 255, 255))
        draw = ImageDraw.Draw(canvas)

        y = pad
        if q_im:
            canvas.paste(q_im, ((canvas_w - q_im.width) // 2, y))
            y += q_im.height + gap
            draw.rectangle([pad, y, canvas_w - pad, y + 1], fill=(203, 213, 225))
            y += 2 + gap

        for r in range(rows):
            chunk = scaled_opts[r * cols:(r + 1) * cols]
            for c, (label, im) in enumerate(chunk):
                x0 = pad + c * (col_w + gap)
                lbl = label.strip()
                # Центрируем букву варианта над его графиком
                bbox = draw.textbbox((0, 0), lbl, font=font)
                tw = bbox[2] - bbox[0]
                draw.text((x0 + (col_w - tw) // 2, y + 2), lbl, fill=(15, 23, 42), font=font)
                canvas.paste(im, (x0 + (col_w - im.width) // 2, y + label_h))
            y += row_heights[r] + gap

        buf = io.BytesIO()
        canvas.save(buf, format='PNG', optimize=True)
        return buf.getvalue()
    except Exception as e:  # noqa: BLE001
        logger.warning(f'Forms API: ошибка склейки графиков вариантов: {e}')
        return question_bytes


def _fetch_image_bytes(uri: str, timeout: int = 20) -> Optional[bytes]:
    """Скачивает картинку по contentUri с проверкой валидности ответа."""
    try:
        resp = requests.get(
            uri,
            headers={
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                              'AppleWebKit/537.36 (KHTML, like Gecko) '
                              'Chrome/125.0.0.0 Safari/537.36',
            },
            timeout=timeout,
        )
        if resp.status_code == 200 and len(resp.content) > 100:
            return resp.content
        logger.warning(f'Forms API: ошибка скачивания картинки: status={resp.status_code}')
    except Exception as e:  # noqa: BLE001 — картинка не должна валить импорт
        logger.warning(f'Forms API: ошибка скачивания картинки: {e}')
    return None


def get_questions_via_api(form_id: str) -> Optional[dict]:
    """Полный список вопросов формы из Forms API — без скрапинга.

    Обычный путь `merge_into_questions` сшивает вопросы, выдранные из HTML, с
    ответами по порядку. Короткие ответы (textQuestion) в HTML дают пункт
    «other», и скрапер их выбрасывает, поэтому 3 вопроса из 30 терялись.

    Здесь форма берётся целиком из API: у каждого item есть и текст, и тип,
    и эталон. Возвращает dict:
        {'form_title': str,
         'questions': [{external_id, title, type, answers, help_text,
                        image_urls, order_index, points}, ...],
         'image_uris': {index: contentUri},
         'context_image_uris': {index: contextContentUri}}

    Мета-поля (имя, tracking ID) отфильтровываются до нумерации, чтобы индексы
    картинок совпадали с индексами вопросов. Отдельные `imageItem` с контекстом
    привязываются к следующему блоку вопросов (по умолчанию 5 или по диапазону).
    """
    if not is_available():
        return None
    service = _get_forms_service()
    if not service:
        return None

    try:
        form = service.forms().get(formId=form_id).execute(num_retries=2)
    except HttpError as e:
        logger.error(f'Forms API error ({form_id}): {e}')
        return None

    # Импорт здесь, а не наверху модуля: parser импортирует dto, а answers.py
    # тянет googleapiclient — не хочется связывать их на уровне импорта.
    from .parser import _is_meta_question

    info = form.get('info') or {}
    # У старых ENT-форм заголовок лежит в documentTitle, а не в title.
    title = (info.get('title') or info.get('documentTitle')
             or f'Form {form_id}').strip()
    questions: list[dict] = []
    image_uris: dict[int, str] = {}
    context_image_uris: dict[int, str] = {}
    option_image_uris: dict[tuple[int, int], str] = {}
    active_ctx_uri: Optional[str] = None
    ctx_remaining = 0

    for item in form.get('items', []):
        if 'pageBreakItem' in item:
            active_ctx_uri = None
            ctx_remaining = 0
            continue

        ctx = _context_image_span(item)
        if ctx:
            active_ctx_uri, ctx_remaining = ctx
            continue

        question_item = item.get('questionItem')
        if not question_item:
            continue
        question = question_item.get('question') or {}
        # Пустой dict — это нормальный short answer: `textQuestion: {}`.
        # Проверять na truthiness нельзя, иначе такие вопросы пропадают
        # (ровно те 3 из 30, которые ученик вписывает вручную).
        choice = question.get('choiceQuestion')
        has_text = 'textQuestion' in question
        if choice is None and not has_text:
            # Сетки (questionGroupItem) и прочие типы не поддерживаются тестами.
            continue

        grading = question.get('grading') or {}
        correct_values = [
            str(a.get('value', '')).strip()
            for a in (grading.get('correctAnswers') or {}).get('answers', [])
            if str(a.get('value', '')).strip()
        ]
        points = float(grading.get('pointValue', 1.0) or 1.0)

        raw_opt_uris: list[Optional[str]] = []
        if choice:
            qtype = _CHOICE_TYPE_MAP.get(choice.get('type'), 'multiple_choice')
            answers = []
            for o in choice.get('options', []):
                value = str(o.get('value', '')).strip()
                if not value:
                    continue
                answers.append({'text': value, 'is_correct': value in correct_values})
                raw_opt_uris.append((o.get('image') or {}).get('contentUri'))
        else:
            qtype = 'text'
            answers = [{'text': value, 'is_correct': True}
                       for value in correct_values]

        image_uri = ((question_item.get('image') or {}).get('contentUri')
                     or (question.get('image') or {}).get('contentUri'))
        title_text = (item.get('title') or '').strip()
        if not title_text and image_uri and answers:
            title_text = f'Вопрос {len(questions) + 1}'

        raw = {
            'external_id': f"{form_id}/{item.get('itemId', '')}",
            'title': title_text,
            'type': qtype,
            'answers': answers,
            'help_text': (item.get('description') or '').strip(),
            'image_urls': [],
            'order_index': len(questions),
            'points': points,
        }
        if not raw['title'] or _is_meta_question(raw):
            continue
        if qtype == 'text' and not answers:
            logger.info(f'Форма {form_id}: короткий ответ без эталона — '
                        f'останется черновиком')

        q_idx = len(questions)
        if image_uri:
            image_uris[q_idx] = image_uri
        for a_idx, opt_uri in enumerate(raw_opt_uris):
            if opt_uri:
                option_image_uris[(q_idx, a_idx)] = opt_uri

        if active_ctx_uri and ctx_remaining > 0:
            context_image_uris[q_idx] = active_ctx_uri
            ctx_remaining -= 1
            if ctx_remaining == 0:
                active_ctx_uri = None

        questions.append(raw)

    if not questions:
        logger.warning(f'Forms API ({form_id}): нет поддерживаемых вопросов')
        return None

    logger.info(f'Forms API ({form_id}): {len(questions)} вопросов, '
                f'{len(image_uris)} с картинками, {len(context_image_uris)} с контекстом')
    return {
        'form_title': title,
        'questions': questions,
        'image_uris': image_uris,
        'context_image_uris': context_image_uris,
        'option_image_uris': option_image_uris,
    }


def download_option_images_by_uri(
    option_image_uris: dict[tuple[int, int], str],
) -> dict[tuple[int, int], bytes]:
    """Скачивает картинки к вариантам ответов из Forms API."""
    images: dict[tuple[int, int], bytes] = {}
    for key, uri in sorted(option_image_uris.items()):
        img_bytes = _fetch_image_bytes(uri)
        if img_bytes:
            images[key] = img_bytes
    return images


def download_images_by_uri(
    image_uris: dict[int, str],
    context_image_uris: Optional[dict[int, str]] = None,
) -> dict[int, list[bytes]]:
    """Скачивает картинки вопросов (и приклеивает общий контекст, если он есть)."""
    ctx_map = context_image_uris or {}
    ctx_cache: dict[str, Optional[bytes]] = {}
    for ctx_uri in set(ctx_map.values()):
        ctx_cache[ctx_uri] = _fetch_image_bytes(ctx_uri)

    images: dict[int, list[bytes]] = {}
    for index in sorted(set(image_uris.keys()) | set(ctx_map.keys())):
        q_bytes = _fetch_image_bytes(image_uris[index]) if index in image_uris else None
        ctx_uri = ctx_map.get(index)
        ctx_bytes = ctx_cache.get(ctx_uri) if ctx_uri else None

        if ctx_bytes and q_bytes:
            images[index] = [stitch_context_image(ctx_bytes, q_bytes)]
        elif q_bytes:
            images[index] = [q_bytes]
        elif ctx_bytes:
            images[index] = [ctx_bytes]
    return images


_CHOICE_TYPE_MAP = {
    'RADIO': 'multiple_choice',
    'CHECKBOX': 'checkbox',
    'DROP_DOWN': 'list',
}


def merge_into_questions(
    questions: list[dict[str, Any]],
    correct_answers: list[str],
    quiz_questions: Optional[list[dict]] = None,
) -> list[dict[str, Any]]:
    """
    Встраивает правильные ответы и баллы в список вопросов.

    Матчит по порядку: answers[i] → questions[i].
    quiz_questions — список {'external_id': ..., 'points': ...} для простановки баллов.
    """
    updated = 0
    points_set = 0

    # Строим карту баллов по external_id
    points_map = {}
    if quiz_questions:
        for qq in quiz_questions:
            eid = qq.get('external_id', '')
            if eid:
                points_map[eid] = qq.get('points', 1.0)

    for idx, q in enumerate(questions):
        # Проставляем правильные ответы
        if idx < len(correct_answers):
            correct_value = correct_answers[idx]
            if correct_value:
                for answer in q.get('answers', []):
                    if answer.get('text', '').strip() == correct_value.strip():
                        answer['is_correct'] = True
                        updated += 1
                        break

        # Проставляем баллы по external_id
        eid = q.get('external_id', '')
        if eid in points_map:
            q['points'] = points_map[eid]
            points_set += 1

    if updated:
        logger.info(f'Проставлено {updated} правильных ответов')
    if points_set:
        logger.info(f'Проставлено баллов для {points_set} вопросов')
    return questions


def get_form_images_via_api(form_id: str) -> Optional[dict[int, list[bytes]]]:
    """
    Получает картинки вопросов через Google Forms API.

    Использует forms.get() → questionItem.image.contentUri — прямые URL
    на Google CDN, не требующие авторизации, а также отдельные imageItem
    контекста, приклеивая их сверху к следующему блоку вопросов.

    Возвращает {question_index: [bytes]} — маппинг, совместимый с
    FetchResult.images / download_batch().
    """
    service = _get_forms_service()
    if not service:
        return None

    try:
        form = service.forms().get(formId=form_id).execute(num_retries=2)
    except HttpError as e:
        logger.error(f'Forms API error ({form_id}): {e}')
        return None

    image_uris: dict[int, str] = {}
    context_image_uris: dict[int, str] = {}
    active_ctx_uri: Optional[str] = None
    ctx_remaining = 0
    choice_idx = 0

    for item in form.get('items', []):
        if 'pageBreakItem' in item:
            active_ctx_uri = None
            ctx_remaining = 0
            continue

        ctx = _context_image_span(item)
        if ctx:
            active_ctx_uri, ctx_remaining = ctx
            continue

        qi = item.get('questionItem', {})
        if not qi:
            continue

        q = qi.get('question', {})
        if not q.get('choiceQuestion'):
            continue

        img = qi.get('image', {}).get('contentUri', '') or q.get('image', {}).get('contentUri', '')
        if img:
            image_uris[choice_idx] = img

        if active_ctx_uri and ctx_remaining > 0:
            context_image_uris[choice_idx] = active_ctx_uri
            ctx_remaining -= 1
            if ctx_remaining == 0:
                active_ctx_uri = None

        choice_idx += 1

    result = download_images_by_uri(image_uris, context_image_uris)
    if result:
        logger.info(f'Forms API: скачано {len(result)} картинок из {choice_idx} вопросов')
    else:
        logger.warning('Forms API: картинки не найдены')

    return result


def _get_forms_service():
    """Возвращает авторизованный Google Forms service или None."""
    return _build_service('forms', 'v1')


def _get_drive_service():
    """Возвращает авторизованный Google Drive service или None."""
    return _build_service('drive', 'v3')


def _build_service(service_name: str, version: str):
    """
    Собирает googleapiclient-сервис с явным socket-timeout.

    По умолчанию httplib2 висит бесконечно при отвале соединения —
    из-за этого сканирование форм в resolve_form_id могло подвисать.
    """
    if not GOOGLE_API_AVAILABLE:
        return None
    try:
        creds_path = getattr(settings, 'GOOGLE_SERVICE_ACCOUNT_FILE', None)
        if creds_path and Path(creds_path).exists():
            creds = Credentials.from_service_account_file(
                creds_path, scopes=FORMS_SCOPES
            )
            http = google_auth_httplib2.AuthorizedHttp(
                creds, http=httplib2.Http(timeout=30)
            )
            return build(
                service_name, version, http=http, cache_discovery=False,
                static_discovery=False,
            )
        logger.warning('GOOGLE_SERVICE_ACCOUNT_FILE не настроен')
        return None
    except Exception as e:
        logger.error(f'Ошибка подключения к {service_name} API: {e}')
        return None
