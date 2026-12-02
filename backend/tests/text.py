"""Очистка текста вопроса от номера из исходного файла.

В Google Forms и старых PDF вопросы часто подписаны «Вопрос 27» / «question 7».
В тесте мы нумеруем вопросы сами и перемешиваем их, поэтому старый номер
только сбивает ученика с толку.
"""
import re

SOURCE_NUMBER = re.compile(
    r'^(\s*(?:<p>\s*)?)(?:вопрос|question)\s*[\w\-]+\s*[.)]?\s*',
    re.IGNORECASE,
)
SOURCE_PARAGRAPH = re.compile(
    r'^\s*<p>\s*(?:вопрос|question)\s*[\w\-]+\s*[.)]?\s*</p>\s*',
    re.IGNORECASE,
)


def strip_source_number(text: str) -> str:
    text = text or ''
    text = SOURCE_PARAGRAPH.sub('', text, count=1)
    return SOURCE_NUMBER.sub(lambda match: match.group(1), text, count=1).strip()
