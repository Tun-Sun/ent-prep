"""Тесты извлечения и склейки отдельных контекстных imageItem из Google Forms."""
from __future__ import annotations

import io
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase
from PIL import Image

from subjects.google_forms.answers import (
    DEFAULT_CONTEXT_SPAN,
    _context_image_span,
    download_images_by_uri,
    get_form_images_via_api,
    get_questions_via_api,
    stitch_context_image,
)


def _png_bytes(width: int, height: int, color=(20, 40, 80), mode='RGB') -> bytes:
    buf = io.BytesIO()
    Image.new(mode, (width, height), color).save(buf, format='PNG')
    return buf.getvalue()


def _make_choice_item(item_id: str, title: str, img_uri: str | None = None) -> dict:
    qi: dict = {
        'question': {
            'choiceQuestion': {
                'type': 'RADIO',
                'options': [{'value': 'A'}, {'value': 'B'}],
            },
            'grading': {
                'pointValue': 1,
                'correctAnswers': {'answers': [{'value': 'A'}]},
            },
        },
    }
    if img_uri:
        qi['image'] = {'contentUri': img_uri}
    return {'itemId': item_id, 'title': title, 'questionItem': qi}


def _make_text_item(item_id: str, title: str) -> dict:
    return {
        'itemId': item_id,
        'title': title,
        'questionItem': {'question': {'textQuestion': {}}},
    }


def _fake_forms_service(form_payload: dict):
    class _Exec:
        def execute(self, num_retries=0):
            return form_payload

    class _Forms:
        def get(self, formId=''):
            return _Exec()

    return SimpleNamespace(forms=lambda: _Forms())


class ContextImageSpanTest(SimpleTestCase):
    def test_detects_context_and_optional_range(self):
        self.assertEqual(
            _context_image_span({
                'title': '1 контекст ',
                'imageItem': {'image': {'contentUri': 'https://img/ctx1'}},
            }),
            ('https://img/ctx1', DEFAULT_CONTEXT_SPAN),
        )
        self.assertEqual(
            _context_image_span({
                'title': 'КОНТЕКСТ : ',
                'imageItem': {'image': {'contentUri': 'https://img/ctx2'}},
            }),
            ('https://img/ctx2', DEFAULT_CONTEXT_SPAN),
        )
        self.assertEqual(
            _context_image_span({
                'title': 'Контекст (вопросы 29–32)',
                'imageItem': {'image': {'contentUri': 'https://img/ctx3'}},
            }),
            ('https://img/ctx3', 4),
        )
        self.assertIsNone(_context_image_span({
            'title': 'Логотип школы',
            'imageItem': {'image': {'contentUri': 'https://img/logo'}},
        }))
        self.assertIsNone(_context_image_span({
            'title': '1 контекст',
            'imageItem': {'image': {}},
        }))

    def test_detects_keyless_text_question_context_and_ignores_graded(self):
        self.assertEqual(
            _context_image_span({
                'title': 'Контекст',
                'questionItem': {
                    'question': {'textQuestion': {}},
                    'image': {'contentUri': 'https://img/ctx_text'},
                },
            }),
            ('https://img/ctx_text', DEFAULT_CONTEXT_SPAN),
        )
        # Настоящий короткий ответ с эталоном НЕ должен считаться контекстом.
        self.assertIsNone(_context_image_span({
            'title': 'Контекст',
            'questionItem': {
                'question': {
                    'textQuestion': {},
                    'grading': {
                        'pointValue': 1,
                        'correctAnswers': {'answers': [{'value': '42'}]},
                    },
                },
                'image': {'contentUri': 'https://img/real_short'},
            },
        }))
        # Картинка без контекстного заголовка также не перехватывается.
        self.assertIsNone(_context_image_span({
            'title': 'Опиши график',
            'questionItem': {
                'question': {'textQuestion': {}},
                'image': {'contentUri': 'https://img/chart'},
            },
        }))


class StitchContextImageTest(SimpleTestCase):
    def test_stitches_rgb_and_rgba_on_white_background(self):
        ctx_bytes = _png_bytes(400, 120, color=(15, 23, 42, 0), mode='RGBA')
        q_bytes = _png_bytes(300, 180, color=(250, 250, 250), mode='RGB')

        out = stitch_context_image(ctx_bytes, q_bytes)
        with Image.open(io.BytesIO(out)) as im:
            self.assertEqual(im.mode, 'RGB')
            self.assertEqual(im.size, (400 + 28, 120 + 180 + 54))
            # Прозрачный фон контекста должен стать белым, а не чёрным.
            self.assertEqual(im.getpixel((20, 20)), (255, 255, 255))
            # Между блоками — разделительная полоса #CBD5E1.
            self.assertEqual(im.getpixel((20, 14 + 120 + 12)), (203, 213, 225))


class FormsApiContextMappingTest(SimpleTestCase):
    def test_get_questions_via_api_maps_context_blocks_and_resets_on_page_break(self):
        items = [_make_text_item('meta_name', 'ФИО ')]
        for i in range(1, 11):
            items.append(_make_choice_item(f'q{i}', f'Вопрос {i}', f'https://img/q{i}'))
        items.append({'itemId': 'ctx1', 'title': '1 контекст ', 'imageItem': {'image': {'contentUri': 'https://img/ctx1'}}})
        for i in range(11, 16):
            items.append(_make_choice_item(f'q{i}', f'Вопрос {i}', f'https://img/q{i}'))
        items.append({'itemId': 'ctx2', 'title': '2 контекст ', 'imageItem': {'image': {'contentUri': 'https://img/ctx2'}}})
        for i in range(16, 21):
            items.append(_make_choice_item(f'q{i}', f'Вопрос {i}', f'https://img/q{i}'))
        items.append(_make_text_item('meta_track', 'Submission Tracking ID - DO NOT CHANGE'))

        svc = _fake_forms_service({'info': {'title': 'История'}, 'items': items})
        with patch('subjects.google_forms.answers.is_available', return_value=True), \
             patch('subjects.google_forms.answers._get_forms_service', return_value=svc):
            data = get_questions_via_api('FORM1')

        self.assertIsNotNone(data)
        self.assertEqual(len(data['questions']), 20)
        expected_ctx = {
            **{idx: 'https://img/ctx1' for idx in range(10, 15)},
            **{idx: 'https://img/ctx2' for idx in range(15, 20)},
        }
        self.assertEqual(data['context_image_uris'], expected_ctx)

    def test_page_break_clears_active_context(self):
        items = [
            {'itemId': 'ctx', 'title': 'Контекст', 'imageItem': {'image': {'contentUri': 'https://img/ctx'}}},
            _make_choice_item('q1', 'Вопрос 1', 'https://img/q1'),
            {'itemId': 'pb', 'title': 'Раздел 2', 'pageBreakItem': {}},
            _make_choice_item('q2', 'Вопрос 2', 'https://img/q2'),
        ]
        svc = _fake_forms_service({'info': {'title': 'Тест'}, 'items': items})
        with patch('subjects.google_forms.answers.is_available', return_value=True), \
             patch('subjects.google_forms.answers._get_forms_service', return_value=svc):
            data = get_questions_via_api('FORM2')

        self.assertEqual(data['context_image_uris'], {0: 'https://img/ctx'})

    def test_get_questions_via_api_maps_keyless_text_question_context(self):
        items = [
            _make_text_item('meta_name', 'ФИО'),
            _make_choice_item('q1', 'Вопрос 25', 'https://img/q25'),
            {
                'itemId': 'ctx_text',
                'title': 'Контекст',
                'questionItem': {
                    'question': {'textQuestion': {}},
                    'image': {'contentUri': 'https://img/ctx_map'},
                },
            },
        ]
        for i in range(26, 32):
            items.append(_make_choice_item(f'q{i}', f'Вопрос {i}', f'https://img/q{i}'))

        svc = _fake_forms_service({'info': {'title': 'География'}, 'items': items})
        with patch('subjects.google_forms.answers.is_available', return_value=True), \
             patch('subjects.google_forms.answers._get_forms_service', return_value=svc):
            data = get_questions_via_api('FORM_GEO')

        self.assertIsNotNone(data)
        self.assertEqual(len(data['questions']), 7)
        self.assertNotIn('Контекст', [q['title'] for q in data['questions']])
        self.assertEqual(
            data['context_image_uris'],
            {idx: 'https://img/ctx_map' for idx in range(1, 6)},
        )

    def test_download_images_by_uri_caches_context_and_stitches(self):
        ctx_bytes = _png_bytes(500, 100)
        q_bytes = _png_bytes(420, 150)
        calls: list[str] = []

        def fake_get(uri, **kwargs):
            calls.append(uri)
            content = ctx_bytes if 'ctx' in uri else q_bytes
            return SimpleNamespace(status_code=200, content=content)

        with patch('subjects.google_forms.answers.requests.get', side_effect=fake_get):
            images = download_images_by_uri(
                {i: f'https://img/q{i}' for i in range(5)},
                {i: 'https://img/ctx' for i in range(4)},
            )

        # Контекст качается один раз, вопросы — 5 раз.
        self.assertEqual(calls.count('https://img/ctx'), 1)
        self.assertEqual(len(calls), 6)
        self.assertEqual(len(images), 5)
        with Image.open(io.BytesIO(images[0][0])) as stitched, \
             Image.open(io.BytesIO(images[4][0])) as plain:
            self.assertEqual(stitched.height, 100 + 150 + 54)
            self.assertEqual(plain.height, 150)

    def test_get_form_images_via_api_fallback_stitches_context(self):
        ctx_bytes = _png_bytes(320, 90)
        q_bytes = _png_bytes(300, 110)
        items = [
            {'itemId': 'ctx', 'title': '1 контекст', 'imageItem': {'image': {'contentUri': 'https://img/ctx'}}},
            _make_choice_item('q1', 'Вопрос 1', 'https://img/q1'),
        ]
        svc = _fake_forms_service({'items': items})

        def fake_get(uri, **kwargs):
            return SimpleNamespace(status_code=200, content=ctx_bytes if 'ctx' in uri else q_bytes)

        with patch('subjects.google_forms.answers._get_forms_service', return_value=svc), \
             patch('subjects.google_forms.answers.requests.get', side_effect=fake_get):
            images = get_form_images_via_api('FORM3')

        self.assertIn(0, images)
        with Image.open(io.BytesIO(images[0][0])) as stitched:
            self.assertEqual(stitched.height, 90 + 110 + 54)

    def test_get_questions_via_api_keeps_untitled_image_question_with_answers(self):
        items = [
            _make_choice_item('q1', 'Вопрос 1', 'https://img/q1'),
            _make_choice_item('q2', '', 'https://img/q2'),
            _make_choice_item('q_no_img', ''),
        ]
        svc = _fake_forms_service({'info': {'title': 'NUET Math'}, 'items': items})
        with patch('subjects.google_forms.answers.is_available', return_value=True), \
             patch('subjects.google_forms.answers._get_forms_service', return_value=svc):
            data = get_questions_via_api('FORM_UNTITLED')

        self.assertIsNotNone(data)
        self.assertEqual(len(data['questions']), 2)
        self.assertEqual(data['questions'][1]['title'], 'Вопрос 2')
        self.assertEqual(data['image_uris'], {0: 'https://img/q1', 1: 'https://img/q2'})
