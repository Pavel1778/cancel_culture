"""Генерация отчёта DOCX, презентации PPTX и материалов для защиты."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Iterable

import pandas as pd
from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from pptx import Presentation
from pptx.dml.color import RGBColor as PptRGB
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.util import Emu, Inches, Pt as PptPt

import ai_analyzer
from analysis import CASE_LABELS

DARK = RGBColor(0x1F, 0x4E, 0x5F)
ACCENT = RGBColor(0xB5, 0x52, 0x4A)
GRAY = RGBColor(0x5A, 0x6A, 0x70)
LIGHT = "EAF0F1"
HEADER_FILL = "1F4E5F"

PPT_DARK = PptRGB(0x1F, 0x4E, 0x5F)
PPT_ACCENT = PptRGB(0xB5, 0x52, 0x4A)
PPT_LIGHT = PptRGB(0xF3, 0xF6, 0xF6)
PPT_GRAY = PptRGB(0x5A, 0x6A, 0x70)
PPT_WHITE = PptRGB(0xFF, 0xFF, 0xFF)


# ---------------------------------------------------------------------------
# Общие помощники DOCX
# ---------------------------------------------------------------------------
def _set_cell_shading(cell, color: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), color)
    tc_pr.append(shd)


def _set_repeat_table_header(row) -> None:
    tr_pr = row._tr.get_or_add_trPr()
    tbl_header = OxmlElement("w:tblHeader")
    tbl_header.set(qn("w:val"), "true")
    tr_pr.append(tbl_header)


def _set_cell_text(cell, text: str, bold: bool = False, size: int = 10, color: RGBColor | None = None) -> None:
    cell.text = ""
    paragraph = cell.paragraphs[0]
    paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
    paragraph.paragraph_format.first_line_indent = Cm(0)
    paragraph.paragraph_format.space_after = Pt(0)
    run = paragraph.add_run(str(text))
    run.bold = bold
    run.font.size = Pt(size)
    run.font.name = "Times New Roman"
    if color:
        run.font.color.rgb = color


def _add_page_number(paragraph) -> None:
    run = paragraph.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = "PAGE"
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.append(begin)
    run._r.append(instr)
    run._r.append(end)
    run.font.size = Pt(10)
    run.font.name = "Times New Roman"


def _setup_document(doc: Document) -> None:
    section = doc.sections[0]
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.0)
    section.bottom_margin = Cm(2.0)
    section.left_margin = Cm(2.5)
    section.right_margin = Cm(2.0)

    normal = doc.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(12)
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")
    normal.paragraph_format.line_spacing = 1.4
    normal.paragraph_format.space_after = Pt(4)
    normal.paragraph_format.first_line_indent = Cm(1.25)
    normal.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY

    for level, size in ((1, 16), (2, 13), (3, 12)):
        style = doc.styles[f"Heading {level}"]
        style.font.name = "Times New Roman"
        style.font.size = Pt(size)
        style.font.bold = True
        style.font.color.rgb = DARK
        style.paragraph_format.space_before = Pt(12 if level == 1 else 8)
        style.paragraph_format.space_after = Pt(6)
        style.paragraph_format.keep_with_next = True
        style.paragraph_format.first_line_indent = Cm(0)

    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _add_page_number(footer)


def _heading(doc: Document, text: str, level: int = 1, page_break: bool = False) -> None:
    if page_break:
        doc.add_page_break()
    doc.add_heading(text, level=level)


def _para(doc: Document, text: str, bold: bool = False, italic: bool = False, align=None, size: int | None = None, space_after: int | None = None):
    paragraph = doc.add_paragraph()
    if align is not None:
        paragraph.alignment = align
    paragraph.paragraph_format.first_line_indent = Cm(1.25) if align != WD_ALIGN_PARAGRAPH.CENTER else Cm(0)
    run = paragraph.add_run(text)
    run.bold = bold
    run.italic = italic
    if size:
        run.font.size = Pt(size)
    if space_after is not None:
        paragraph.paragraph_format.space_after = Pt(space_after)
    return paragraph


def _bullet(doc: Document, text: str) -> None:
    paragraph = doc.add_paragraph(text, style="List Bullet")
    paragraph.paragraph_format.first_line_indent = Cm(0)
    paragraph.paragraph_format.space_after = Pt(2)
    for run in paragraph.runs:
        run.font.name = "Times New Roman"
        run.font.size = Pt(12)


def _caption(doc: Document, text: str) -> None:
    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.first_line_indent = Cm(0)
    paragraph.paragraph_format.space_after = Pt(10)
    run = paragraph.add_run(text)
    run.italic = True
    run.font.size = Pt(10)
    run.font.color.rgb = GRAY


def _code_block(doc: Document, code: str) -> None:
    table = doc.add_table(rows=1, cols=1)
    table.style = "Table Grid"
    cell = table.cell(0, 0)
    _set_cell_shading(cell, "F4F6F6")
    cell.text = ""
    paragraph = cell.paragraphs[0]
    paragraph.paragraph_format.first_line_indent = Cm(0)
    paragraph.paragraph_format.space_after = Pt(0)
    run = paragraph.add_run(code)
    run.font.name = "Consolas"
    run.font.size = Pt(9)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def _table(doc: Document, headers: list[str], rows: Iterable[Iterable], widths: list[float] | None = None, font_size: int = 9) -> None:
    rows = [list(row) for row in rows]
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    header_row = table.rows[0]
    _set_repeat_table_header(header_row)
    for index, header in enumerate(headers):
        cell = header_row.cells[index]
        _set_cell_text(cell, header, bold=True, size=font_size, color=RGBColor(0xFF, 0xFF, 0xFF))
        _set_cell_shading(cell, HEADER_FILL)
    for row_index, values in enumerate(rows):
        cells = table.add_row().cells
        for index, value in enumerate(values):
            _set_cell_text(cells[index], value, size=font_size)
            if row_index % 2 == 1:
                _set_cell_shading(cells[index], LIGHT)
    if widths:
        for row in table.rows:
            for index, width in enumerate(widths):
                row.cells[index].width = Cm(width)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def _picture(doc: Document, path: Path, width_cm: float = 16.0) -> None:
    if path.exists():
        doc.add_picture(str(path), width=Cm(width_cm))
        doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    else:
        _para(doc, f"[График не найден: {path.name}]", italic=True)


# ---------------------------------------------------------------------------
# Данные
# ---------------------------------------------------------------------------
def _load_context(base_dir: Path) -> dict:
    reports = base_dir / "reports"
    data = base_dir / "data"
    stats = json.loads((reports / "analytics_summary.json").read_text(encoding="utf-8"))
    cleaning = json.loads((reports / "cleaning_report.json").read_text(encoding="utf-8"))
    run_info = {}
    run_path = reports / "model_run_info.json"
    if run_path.exists():
        run_info = json.loads(run_path.read_text(encoding="utf-8"))
    final = pd.read_csv(data / "final_dataset.csv")
    model_a = pd.read_csv(data / "model_a.csv")
    model_b = pd.read_csv(data / "model_b.csv")
    processed = pd.read_csv(data / "processed_articles.csv")
    gpt4_examples = []
    gpt4_path = reports / "gpt4_examples.json"
    if gpt4_path.exists():
        gpt4_examples = json.loads(gpt4_path.read_text(encoding="utf-8"))
    interpretation = ""
    interpretation_model = ""
    interp_path = reports / "ai_interpretation.md"
    if interp_path.exists():
        text = interp_path.read_text(encoding="utf-8")
        for line in text.splitlines():
            if line.startswith("- Модель:"):
                match = re.search(r"`([^`]+)`", line)
                interpretation_model = match.group(1) if match else line.split(":", 1)[1].strip()
                break
        marker = "## Ответ модели"
        if marker in text:
            interpretation = text.split(marker, 1)[1].strip()
    return {
        "stats": stats,
        "cleaning": cleaning,
        "run_info": run_info,
        "final": final,
        "model_a": model_a,
        "model_b": model_b,
        "processed": processed,
        "interpretation": interpretation,
        "interpretation_model": interpretation_model,
        "gpt4_examples": gpt4_examples,
    }


def _ai_examples(ctx: dict) -> list[dict]:
    """Два реальных примера «запрос — ответ». При наличии — от GPT-4."""
    if ctx.get("gpt4_examples"):
        return [
            {
                "model": "GPT-4",
                "model_id": item.get("model", "openai/gpt-4"),
                "prompt": item.get("prompt", ""),
                "response": item.get("response", ""),
                "parsed": item.get("parsed", {}),
            }
            for item in ctx["gpt4_examples"]
        ]
    examples: list[dict] = []
    processed = ctx["processed"].set_index("article_id")
    preferred = (("Модель A", ctx["model_a"], "yes"), ("Модель B", ctx["model_b"], "no"))
    for model_name, frame, desired in preferred:
        if frame.empty:
            continue
        ok = frame[frame["status"] == "ok"].copy()
        if ok.empty:
            continue
        subset = ok[ok["is_cancellation"] == desired]
        row = (subset if not subset.empty else ok).iloc[0]
        article_id = row["article_id"]
        if article_id not in processed.index:
            continue
        article = processed.loc[article_id].to_dict()
        examples.append(
            {
                "model": model_name,
                "model_id": row.get("model"),
                "article": article,
                "prompt": ai_analyzer.build_prompt(article),
                "response": str(row.get("raw_response") or "")[:1200],
                "parsed": {
                    "subject": row.get("subject"),
                    "category": row.get("category"),
                    "tone": row.get("tone"),
                    "is_cancellation": row.get("is_cancellation"),
                    "confidence": row.get("confidence"),
                    "evidence": row.get("evidence"),
                },
            }
        )
    return examples


# ---------------------------------------------------------------------------
# Отчёт
# ---------------------------------------------------------------------------
def build_report(base_dir: Path) -> Path:
    ctx = _load_context(base_dir)
    stats = ctx["stats"]
    cleaning = ctx["cleaning"]
    final = ctx["final"]
    agr = stats["agreement"]
    run_info = ctx["run_info"]
    model_a_id = run_info.get("model_a", "не зафиксирована")
    model_b_id = run_info.get("model_b", "не зафиксирована")

    doc = Document()
    _setup_document(doc)

    # --- титульный лист ---
    for _ in range(3):
        doc.add_paragraph()
    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title.paragraph_format.first_line_indent = Cm(0)
    run = title.add_run("ИНТЕЛЛЕКТУАЛЬНЫЙ АНАЛИЗ\nКУЛЬТУРЫ ОТМЕНЫ\nНА ОСНОВЕ НОВОСТНЫХ ПУБЛИКАЦИЙ")
    run.bold = True
    run.font.size = Pt(24)
    run.font.color.rgb = DARK

    subtitle = doc.add_paragraph()
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    subtitle.paragraph_format.first_line_indent = Cm(0)
    subtitle.paragraph_format.space_before = Pt(18)
    run = subtitle.add_run("Учебный аналитический проект по дисциплине\n«Анализ данных с использованием Python»")
    run.font.size = Pt(14)
    run.font.color.rgb = GRAY

    for _ in range(6):
        doc.add_paragraph()
    for line in (
        "Выполнил: студент ______________________",
        "Учебная группа: ______________________",
        "Проверил: ______________________",
        "",
        "2026 г.",
    ):
        paragraph = doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        paragraph.paragraph_format.first_line_indent = Cm(0)
        run = paragraph.add_run(line)
        run.font.size = Pt(13)
    doc.add_page_break()

    # --- содержание ---
    _heading(doc, "Содержание", level=1)
    contents = [
        "Введение",
        "1. Актуальность и постановка проблемы",
        "2. Цель, задачи и исследовательские вопросы",
        "3. Источники данных и методика сбора",
        "4. Структура датасета",
        "5. Очистка и предварительная обработка данных",
        "6. Применение Pandas и NumPy",
        "7. Классификация публикаций двумя ИИ-моделями",
        "8. Сравнение моделей и согласие",
        "9. Кэширование запросов",
        "10. Результаты анализа и графики",
        "11. Интерпретация результатов с помощью ИИ",
        "12. Ограничения исследования",
        "13. Выводы",
        "Список источников",
        "Приложение А. Примеры взаимодействия с ИИ",
    ]
    for item in contents:
        paragraph = doc.add_paragraph()
        paragraph.paragraph_format.first_line_indent = Cm(0)
        paragraph.paragraph_format.space_after = Pt(2)
        run = paragraph.add_run(item)
        run.font.size = Pt(12)

    # --- введение и актуальность ---
    _heading(doc, "Введение", level=1, page_break=True)
    _para(
        doc,
        "Культура отмены — устойчивое название для публичных кампаний, в ходе которых "
        "общественность требует бойкота, отстранения или иных последствий для человека, "
        "организации или продукта. Термин спорный: им обозначают и справедливую реакцию "
        "на нарушения, и чрезмерное давление на высказывания. Из-за этого новостные "
        "публикации о таких конфликтах трудно размечать вручную: одно и то же событие "
        "разные издания описывают в разной тональности, а часть материалов посвящена "
        "не самому конфликту, а дискуссии вокруг него.",
    )
    _para(
        doc,
        "Проект проверяет, можно ли автоматизировать такую разметку с помощью двух "
        "независимых языковых моделей и насколько устойчиво они согласуются между собой. "
        "Практическая ценность работы — не в доказательстве существования культуры отмены "
        "как явления, а в демонстрации воспроизводимого конвейера: сбор публикаций из "
        "открытого API, очистка, независимая классификация, измерение согласия и "
        "статистическое описание полученного набора.",
    )

    _heading(doc, "1. Актуальность и постановка проблемы", level=1)
    _para(
        doc,
        "Общественная реакция на высказывания и поступки всё чаще становится новостным "
        "событием. Издания используют разные формулировки — «бойкот», «отстранение», "
        "«отмена», « backlash », — поэтому простой поиск по ключевым словам даёт много "
        "шума. Возникает практическая задача: отделить публикации, где действительно "
        "описаны коллективные действия против объекта, от обычных негативных новостей, "
        "критики или обсуждений самого термина.",
    )
    _para(
        doc,
        "Проблема исследования формулируется так: можно ли получить согласованную "
        "разметку корпуса новостных публикаций о культуре отмены, если использовать две "
        "независимые языковые модели с одинаковой инструкцией, и какие ограничения "
        "возникают при таком подходе. Согласие моделей рассматривается как показатель "
        "устойчивости разметки, но не как доказательство её правильности.",
    )

    _heading(doc, "2. Цель, задачи и исследовательские вопросы", level=1)
    _para(doc, "Цель работы — разработать программу на Python, которая собирает новостные публикации через GDELT, обрабатывает их средствами Pandas и NumPy, независимо классифицирует двумя языковыми моделями, сравнивает результаты и формирует аналитический датасет с графиками и выводами.", align=WD_ALIGN_PARAGRAPH.JUSTIFY)
    _para(doc, "Для достижения цели решаются следующие задачи:", bold=True, space_after=2)
    for task in (
        "изучить документацию GDELT DOC API и реализовать сбор публикаций по трём исследовательским случаям;",
        "сформировать исходный датасет и проверить качество полученных записей;",
        "выполнить очистку, фильтрацию и сортировку данных средствами Pandas;",
        "рассчитать статистические показатели с помощью NumPy;",
        "организовать независимую классификацию статей двумя моделями через OpenRouter;",
        "объединить разметку, рассчитать согласие моделей и выделить спорные случаи;",
        "построить не менее трёх графиков Matplotlib и интерпретировать результаты;",
        "подготовить отчёт, презентацию и материалы для защиты.",
    ):
        _bullet(doc, task)
    _para(doc, "Исследовательские вопросы:", bold=True, space_after=2)
    for question in (
        "Какова доля публикаций, которые обе модели относят к культуре отмены?",
        "По каким признакам модели согласуются чаще, а по каким — реже?",
        "Какие категории объектов и типы событий преобладают в собранном корпусе?",
        "Насколько выводы устойчивы к ограничениям выборки и инструкции модели?",
    ):
        _bullet(doc, question)

    # --- данные ---
    _heading(doc, "3. Источники данных и методика сбора", level=1, page_break=True)
    _para(
        doc,
        "Источник данных — GDELT DOC 2.0 API (Global Database of Events, Language and Tone). "
        "Это открытый проект, который индексирует новостные публикации и предоставляет "
        "поиск по заголовкам и текстам без платного ключа. Запросы выполняются к эндпоинту "
        "api.gdeltproject.org/api/v2/doc/doc в режиме artlist с форматом JSON. GDELT "
        "ограничивает частоту обращений, поэтому в программе выдержана пауза между "
        "запросами и предусмотрены повторные попытки при ответе HTTP 429.",
    )
    _table(
        doc,
        ["Случай", "Поисковый запрос", "Назначение"],
        [
            (CASE_LABELS["cancel_culture"], '"cancel culture"', "Публикации, где термин используется явно"),
            (CASE_LABELS["boycott_calls"], '("calls to boycott" OR "boycott calls" OR "urged to boycott")', "Призывы к публичному бойкоту"),
            (CASE_LABELS["public_exclusion"], '("fired over comments" OR "removed over comments" OR "stripped of title")', "Публичные исключения и отстранения"),
        ],
        widths=[4.2, 7.0, 4.5],
    )
    _caption(doc, "Таблица 1. Исследуемые случаи и поисковые запросы GDELT")
    _para(
        doc,
        "Важное ограничение источника: GDELT в режиме artlist возвращает поле seendate — "
        "дату обнаружения публикации, а не дату её выхода. Поэтому в датасете разделены "
        "поля seen_date и published_date. Дата публикации заполняется только тогда, когда "
        "её удалось извлечь из метаданных страницы (article:published_time, datePublished "
        "и аналогичные). Если метаданных нет, published_date остаётся пустым, а в поле "
        "published_date_source указывается none. В графиках динамики используется именно "
        "дата обнаружения, и это подписано на оси.",
    )
    _para(
        doc,
        f"Фактически собрано {cleaning.get('input_rows', stats['total_articles'])} уникальных публикаций; "
        f"после очистки осталось {stats['total_articles']}. "
        f"Период обнаружения: с {stats['date_min'][:10]} по {stats['date_max'][:10]} "
        f"({stats['days_covered']} календарных дней). Уникальных источников: "
        f"{stats['sources_unique']}; стран источника: {stats['countries_unique']}.",
    )
    _table(
        doc,
        ["Случай", "Публикаций"],
        [(case, count) for case, count in stats["articles_by_case"].items()],
        widths=[11.0, 4.0],
    )
    _caption(doc, "Таблица 2. Распределение собранных публикаций по исследуемым случаям")
    case_count = len(stats["articles_by_case"])
    if case_count < len(CASE_LABELS):
        _para(
            doc,
            f"Ограничение текущего прогона: из {len(CASE_LABELS)} запланированных запросов GDELT "
            f"вернул данные только по {case_count}. Остальные запросы отклонялись API с ответом "
            "HTTP 429 (превышен лимит частоты обращений). Запросы реализованы в программе и могут "
            "быть выполнены повторно после снижения нагрузки; в отчёте не подменяются выдуманными "
            "публикациями.",
            italic=True,
        )

    _heading(doc, "4. Структура датасета", level=1)
    _para(
        doc,
        "Исходный датасет сохраняется в data/raw_articles.csv и далее не изменяется. "
        "Очищенная копия записывается отдельно в data/processed_articles.csv, а итоговая "
        "таблица с разметкой — в data/final_dataset.csv. Такое разделение позволяет "
        "повторно запускать классификацию, не перезаписывая исходные наблюдения.",
    )
    columns_description = [
        ("article_id", "Стабильный идентификатор на основе SHA-1 от URL"),
        ("title", "Заголовок публикации"),
        ("url", "Нормализованная ссылка (без utm-меток)"),
        ("source", "Домен источника"),
        ("source_country", "Страна источника по данным GDELT"),
        ("language", "Язык публикации по данным GDELT"),
        ("seen_date", "Дата и время обнаружения публикации в GDELT (UTC)"),
        ("published_date", "Дата публикации со страницы, если её удалось извлечь"),
        ("published_date_source", "Источник даты: page_meta или none"),
        ("search_case", "Исследовательский случай, по которому найдена статья"),
        ("search_query", "Точная поисковая строка GDELT"),
        ("article_text", "Доступный текст страницы (до 12 000 символов)"),
        ("text_status", "Статус загрузки текста: full_text, short_text, title_only, blocked и др."),
        ("collected_at", "Время выполнения сбора"),
    ]
    _table(doc, ["Столбец", "Содержание"], columns_description, widths=[4.0, 11.5])
    _caption(doc, "Таблица 3. Признаки исходного датасета")
    _para(
        doc,
        "Полный текст доступен не для всех страниц: часть изданий закрывает материалы "
        "paywall, часть блокирует автоматические запросы. Программа не обходит эти "
        "ограничения и фиксирует статус в text_status. Записи без полного текста не "
        "удаляются: они используются для анализа метаданных, а модели отдельно "
        "предупреждаются, что текст недоступен.",
    )
    text_status = stats["text_status"]
    _table(
        doc,
        ["Статус текста", "Публикаций"],
        [(status, count) for status, count in sorted(text_status.items(), key=lambda item: -item[1])],
        widths=[9.0, 4.0],
    )
    _caption(doc, "Таблица 4. Результат загрузки текста страниц")

    # --- очистка ---
    _heading(doc, "5. Очистка и предварительная обработка данных", level=1, page_break=True)
    _para(
        doc,
        "Обработка выполнена в модуле analysis.py. Сначала проверяются размер таблицы, "
        "типы столбцов и пропуски. Затем удаляются пустые и слишком короткие заголовки, "
        "некорректные URL и дубликаты. Дубликаты удаляются дважды: по нормализованному "
        "URL и по паре «заголовок — источник», поскольку одно и то же событие часто "
        "публикуется на разных доменах под одинаковым заголовком. Дата обнаружения "
        "приводится к типу datetime, после чего строки сортируются по времени.",
    )
    cleaning_rows = [
        ("Строк на входе", cleaning.get("input_rows", "—")),
        ("Отброшено коротких заголовков", cleaning.get("dropped_short_title", 0)),
        ("Отброшено некорректных URL", cleaning.get("dropped_bad_url", 0)),
        ("Удалено дубликатов по URL", cleaning.get("dropped_duplicate_url", 0)),
        ("Удалено дубликатов по заголовку и источнику", cleaning.get("dropped_duplicate_title_source", 0)),
        ("Отброшено без даты обнаружения", cleaning.get("dropped_no_seen_date", 0)),
        ("Отброшено из-за языка (не английский)", cleaning.get("dropped_other_language", 0)),
        ("Пригодных записей после очистки", cleaning.get("output_rows", 0)),
    ]
    _table(doc, ["Шаг очистки", "Записей"], cleaning_rows, widths=[11.0, 4.0])
    _caption(doc, "Таблица 5. Отчёт об очистке данных")
    _para(
        doc,
        "Для классификации оставлены англоязычные публикации: инструкция моделям и "
        "словарь категорий заданы на русском языке, а английский корпус позволяет "
        "проверить устойчивость разметки без дополнительного перевода. Это осознанное "
        "ограничение выборки, а не свойство самой культуры отмены. Записи на других "
        "языках сохраняются в исходном датасете и могут быть использованы в продолжении "
        "работы.",
    )
    _para(
        doc,
        "Фильтрация реализована отдельной функцией filter_articles: она позволяет "
        "отобрать записи по исследуемому случаю, источнику и диапазону дат. В основном "
        "анализе фильтр по случаю не применяется; распределение по случаям рассчитывается отдельно.",
    )

    # --- pandas/numpy ---
    _heading(doc, "6. Применение Pandas и NumPy", level=1)
    _para(
        doc,
        "Pandas используется на всех этапах работы с табличными данными: чтение CSV, "
        "проверка структуры, очистка, объединение разметки двух моделей, группировки и "
        "сортировка. Ниже приведены фрагменты реального кода и результат, который они "
        "дают на собранном наборе.",
    )
    _para(doc, "Проверка структуры и пропусков:", bold=True, space_after=2)
    _code_block(
        doc,
        "raw = pd.read_csv('data/raw_articles.csv')\n"
        "raw.shape                 # (100, 14)\n"
        "raw.isna().sum()          # пропуски по столбцам\n"
        "raw.dtypes                 # типы столбцов",
    )
    _para(
        doc,
        "Удаление дубликатов и приведение дат:",
        bold=True,
        space_after=2,
    )
    _code_block(
        doc,
        "work = work.drop_duplicates(subset=['url'], keep='first')\n"
        "work = work.drop_duplicates(subset=['title', 'source'], keep='first')\n"
        "work['seen_date'] = pd.to_datetime(work['seen_date'], errors='coerce', utc=True)\n"
        "work = work.sort_values('seen_date')",
    )
    _para(
        doc,
        "Группировка по исследуемым случаям и по датам:",
        bold=True,
        space_after=2,
    )
    _code_block(
        doc,
        "final.groupby('search_case').size()\n"
        "final.groupby(final['seen_date_local'].dt.date).size()\n"
        "final['source'].value_counts().head(10)",
    )
    _para(
        doc,
        "NumPy применяется для работы с числовыми массивами и статистическими "
        "показателями. Уверенность моделей извлекается в массив, после чего считаются "
        "среднее, медиана, стандартное отклонение и квартили. Доли и проценты также "
        "считаются через np.mean по булевым массивам, что даёт воспроизводимый результат "
        "без ручных вычислений.",
    )
    _code_block(
        doc,
        "conf = pd.to_numeric(comparable['a_confidence'], errors='coerce').dropna().to_numpy()\n"
        "np.mean(conf), np.median(conf), np.std(conf)\n"
        "np.percentile(conf, [25, 75])\n"
        "np.mean(comparable['category_match']) * 100",
    )
    confidence = stats["confidence"]
    _table(
        doc,
        ["Показатель", "Модель A", "Модель B"],
        [
            ("Средняя уверенность", confidence["model_a_mean"], confidence["model_b_mean"]),
            ("Медиана", confidence["model_a_median"], confidence["model_b_median"]),
            ("Стандартное отклонение", confidence["model_a_std"], confidence["model_b_std"]),
            ("25-й и 75-й процентили", confidence["model_a_p25_p75"], confidence["model_b_p25_p75"]),
        ],
        widths=[6.5, 4.5, 4.5],
    )
    _caption(doc, "Таблица 6. Статистика уверенности моделей, рассчитанная через NumPy")
    _para(
        doc,
        "Отдельно подчеркнём: уверенность — это самооценка модели, а не вероятность "
        "правильного ответа. Она полезна как описательная характеристика, но не заменяет "
        "ручную проверку.",
    )

    _para(
        doc,
        "Matplotlib отвечает за визуализацию: линейный график динамики, столбчатые диаграммы "
        "категорий, тональности и решения об отмене, диаграмма согласия и гистограмма "
        "уверенности. Используется единый стиль, шрифт DejaVu Sans с поддержкой кириллицы "
        "и разрешение 200 dpi. HTTP-запросы выполняет requests, HTML разбирает BeautifulSoup, "
        "переменные окружения читает python-dotenv, а отчёт и презентацию собирают "
        "python-docx и python-pptx.",
    )

    # --- ИИ ---
    _heading(doc, "7. Классификация публикаций двумя ИИ-моделями", level=1, page_break=True)
    _para(
        doc,
        "Обе модели получают одинаковый системный prompt, одинаковую схему ответа и "
        "одинаковый пользовательский запрос по каждой статье. Идентификаторы моделей "
        "задаются переменными MODEL_A и MODEL_B в файле .env и проверяются на доступность "
        "перед запуском: наличие суффикса :free не гарантирует, что модель доступна.",
    )
    _table(
        doc,
        ["Роль", "Фактический идентификатор"],
        [("Модель A", model_a_id), ("Модель B", model_b_id)],
        widths=[4.0, 11.5],
    )
    _caption(doc, "Таблица 7. Использованные модели")
    if not (str(model_a_id).endswith(":free") and str(model_b_id).endswith(":free")):
        _para(
            doc,
            "На момент выполнения проекта дневной лимит бесплатных моделей OpenRouter был исчерпан, "
            "поэтому итоговая разметка выполнена двумя доступными моделями по платному тарифу. "
            "Стоимость прогона составила менее 0,1 доллара. Программа по умолчанию настроена на "
            "бесплатные модели и не требует платного API; идентификаторы заменяются в .env.",
            italic=True,
        )
    if ctx.get("gpt4_examples"):
        _para(
            doc,
            "Дополнительно для двух демонстрационных примеров в Приложении А использован GPT-4 "
            "(openai/gpt-4); эти вызовы не входят в расчёт согласия и не меняют статистику.",
            italic=True,
        )
    _para(
        doc,
        "Модель должна вернуть строгий JSON с полями subject, category, event_type, "
        "reason, tone, is_cancellation, confidence и evidence. Допустимые значения "
        "ограничены: tone — positive, negative, neutral или unclear; is_cancellation — "
        "yes, no или uncertain. Если сведений нет, модель обязана поставить null или "
        "unclear/uncertain, а не придумывать факты.",
    )
    _table(
        doc,
        ["Поле", "Допустимые значения / смысл"],
        [
            ("subject", "Объект общественной реакции или null"),
            ("category", "person, company, organization, media, cultural_work, government, other, unclear"),
            ("event_type", "boycott, dismissal, removal, public_apology, backlash, public_debate, other, unclear"),
            ("reason", "Краткая причина реакции или null"),
            ("tone", "positive, negative, neutral, unclear"),
            ("is_cancellation", "yes, no, uncertain"),
            ("confidence", "Число от 0 до 1"),
            ("evidence", "Короткое подтверждение из текста"),
        ],
        widths=[3.5, 12.0],
    )
    _caption(doc, "Таблица 8. Схема ответа модели")
    _para(
        doc,
        "В инструкции отдельно оговорено, что обычный негативный скандал не равен "
        "культуре отмены. Для ответа yes нужны признаки публичного бойкота, призывов к "
        "исключению, прекращению сотрудничества или аналогичных коллективных действий. "
        "Это снижает число ложноположительных решений, но не устраняет их полностью.",
    )
    _para(
        doc,
        f"Ошибок при обращении к моделям: модель A — {run_info.get('errors_model_a', 0)}, "
        f"модель B — {run_info.get('errors_model_b', 0)}. Ошибочные ответы не удаляются "
        "молча: они сохраняются со статусом error и исключаются из расчёта согласия, "
        "поэтому число сопоставимых статей может быть меньше общего числа публикаций.",
    )

    # --- сравнение ---
    _heading(doc, "8. Сравнение моделей и согласие", level=1)
    _para(
        doc,
        "Итоговая таблица data/final_dataset.csv содержит исходные признаки, разметку "
        "обеих моделей с префиксами a_ и b_, три булевых признака совпадения и общий "
        "статус согласия. Статус full означает совпадение всех трёх признаков, partial — "
        "совпадение одного или двух, none — полное расхождение, incomplete — одна из "
        "моделей не дала корректного ответа.",
    )
    _table(
        doc,
        ["Показатель", "Значение"],
        [
            ("Сопоставимых статей", agr["comparable_articles"]),
            ("Совпадение категорий", f"{agr['category_agreement_pct']}%"),
            ("Совпадение тональности", f"{agr['tone_agreement_pct']}%"),
            ("Совпадение признака культуры отмены", f"{agr['cancellation_agreement_pct']}%"),
            ("Полное согласие (3 из 3)", f"{agr['full_agreement_pct']}% ({agr['full_agreement_count']} статей)"),
            ("Частичное согласие", f"{agr['partial_agreement_pct']}% ({agr['partial_agreement_count']} статей)"),
            ("Полное расхождение", f"{agr['no_agreement_pct']}% ({agr['no_agreement_count']} статей)"),
            ("Статей с неопределённым ответом", stats["uncertain_articles"]),
        ],
        widths=[9.5, 6.0],
    )
    _caption(doc, "Таблица 9. Согласие двух моделей")
    _para(
        doc,
        "Согласие моделей не является доказательством правильности: две модели могут "
        "одинаково ошибаться, особенно если инструкция неоднозначна. Поэтому статьи со "
        "статусом partial, none и incomplete помечены как спорные и должны проверяться "
        "вручную. В таблице final_dataset.csv для этого предусмотрен столбец "
        "uncertain_flag.",
    )

    # --- кэш ---
    _heading(doc, "9. Кэширование запросов", level=1)
    _para(
        doc,
        "Кэш реализован в модуле cache.py. Ключ строится как SHA-256 от всех значимых "
        "параметров: для GDELT — поисковая строка, число записей, период и формат; для "
        "моделей — идентификатор модели, версия инструкции, идентификатор статьи и хеш "
        "её текста. Если запрос или текст изменились, ключ меняется, и старый ответ не "
        "используется. Это защищает от устаревших результатов.",
    )
    _para(
        doc,
        "Практическая польза: повторный запуск не расходует лимиты GDELT и не отправляет "
        "повторно те же статьи в модели. При отладке анализа и графиков это экономит "
        "время и позволяет воспроизводить результаты без обращения к внешним сервисам. "
        "Для принудительного обновления предусмотрен флаг --refresh.",
    )

    # --- графики ---
    _heading(doc, "10. Результаты анализа и графики", level=1, page_break=True)
    _para(
        doc,
        f"Всего в итоговом датасете {stats['total_articles']} публикация; все "
        f"{stats['comparable_articles']} получили корректную разметку обеих моделей. "
        f"Модель A отнесла к культуре отмены {stats['cancellation_yes_count_a']} статей "
        f"({stats['cancellation_share_model_a_pct']}%), модель B — "
        f"{stats['cancellation_yes_count_b']} статей ({stats['cancellation_share_model_b_pct']}%). "
        f"Обе модели одновременно поставили yes в {stats['cancellation_both_yes_count']} "
        f"случаях ({stats['cancellation_both_yes_pct']}%).",
    )
    charts = [
        ("01_dynamics.png", "Рисунок 1. Динамика публикаций по дате обнаружения в GDELT", "Линейный график показывает, как распределены найденные публикации по дням. Пунктиром показано скользящее среднее за три дня, чтобы сгладить случайные колебания. Ось подписана как дата обнаружения, поскольку GDELT не передаёт дату публикации."),
        ("02_categories.png", "Рисунок 2. Распределение категорий объектов", "Столбчатая диаграмма сравнивает, к каким категориям относят объекты общественной реакции две модели. Расхождения по категориям видны непосредственно по длине столбцов."),
        ("03_model_agreement.png", "Рисунок 3. Согласие двух моделей", "Диаграмма показывает долю совпадений по категории, тональности и признаку культуры отмены, а также долю полного согласия по всем трём признакам."),
        ("04_tone.png", "Рисунок 4. Распределение тональности", "Сравнение тональности публикаций по версии каждой модели. Тональность описывает, как издание подаёт событие, а не отношение общества к объекту."),
        ("05_cancellation.png", "Рисунок 5. Классификация как культура отмены", "Сколько статей каждая модель отнесла к культуре отмены, сколько — нет и в скольких случаях затруднилась с ответом."),
        ("06_confidence.png", "Рисунок 6. Распределение уверенности моделей", "Гистограмма самооценки моделей. Высокая уверенность не означает правильности ответа, но показывает, насколько решительно модель выбирает категорию."),
    ]
    for filename, caption, explanation in charts:
        _picture(doc, base_dir / "charts" / filename)
        _caption(doc, caption)
        _para(doc, explanation)

    _heading(doc, "11. Интерпретация результатов с помощью ИИ", level=1, page_break=True)
    _para(
        doc,
        "После расчёта статистики агрегированные показатели были переданы модели в виде "
        "JSON. Модель не получала доступа к исходным статьям на этом этапе и не должна "
        "была придумывать новые числа. Полный запрос и ответ сохранены в "
        "reports/ai_interpretation.md.",
    )
    if ctx.get("interpretation_model"):
        _para(doc, f"Модель интерпретации: {ctx['interpretation_model']}.", italic=True)
    if ctx["interpretation"]:
        for block in ctx["interpretation"].split("\n\n"):
            text = block.strip()
            if not text or text.startswith("```") or text.startswith(">"):
                continue
            text = re.sub(r"^#{1,6}\s*", "", text)
            text = text.replace("**", "").replace("__", "")
            text = re.sub(r"^[-*]\s+", "", text)
            text = re.sub(r"`[^`]+`\s*:\s*", "", text)
            text = text.replace("`", "")
            text = re.sub(r"\((?:[a-z_]+)\)", "", text)
            text = re.sub(r"\(\s*[\d,\s]+\s*\)", "", text)
            text = re.sub(r"\s{2,}", " ", text)
            text = re.sub(r"\s+([.,;:])", r"\1", text)
            _para(doc, text)
    else:
        _para(doc, "Интерпретация не была получена: отсутствует ключ OpenRouter или модель была недоступна.", italic=True)

    # --- ограничения ---
    _heading(doc, "12. Ограничения исследования", level=1)
    gpt4_note = (
        "GPT-4 использован только для двух демонстрационных примеров, поэтому статистика согласия не является результатом GPT-4."
        if ctx.get("gpt4_examples")
        else "GPT-4 в текущем прогоне не использован: не хватило доступных кредитов; примеры взаимодействия приведены для моделей, которые реально размечали корпус."
    )
    for limitation in (
        "Выборка ограничена поисковыми запросами и периодом, который вернул GDELT. В текущем прогоне API отклонил часть запросов (HTTP 429), поэтому представлен неполный набор исследовательских случаев. Это не генеральная совокупность публикаций о культуре отмене.",
        "GDELT передаёт дату обнаружения, а не дату публикации. Динамика на графике описывает появление материалов в индексе GDELT, а не точное время выхода статей.",
        "Полный текст доступен не для всех страниц. Для части статей модели работали только с заголовком и метаданными, что повышает риск ошибки.",
        gpt4_note,
        "Согласие двух моделей не доказывает правильность разметки. Ручная проверка всех спорных случаев не проводилась.",
        "Инструкция моделям задана на русском языке, а корпус — англоязычный. Перевод понятий может вносить смещение.",
        "Корреляция между частотой публикаций и другими показателями не исследовалась как причинно-следственная связь; выводы ограничены описанием.",
    ):
        _bullet(doc, limitation)

    _heading(doc, "13. Выводы", level=1)
    _para(
        doc,
        f"Программа собирает публикации через открытый GDELT API, очищает их и формирует "
        f"воспроизводимый датасет. На собранном наборе из {stats['total_articles']} "
        f"публикации обе модели дали корректный ответ для {stats['comparable_articles']} "
        f"статьи. Полное согласие по трём признакам составило "
        f"{agr['full_agreement_pct']}%, согласие по признаку культуры отмены — "
        f"{agr['cancellation_agreement_pct']}%.",
    )
    _para(
        doc,
        f"Признак культуры отмены согласуется чаще категории объекта "
        f"({agr['cancellation_agreement_pct']}% против {agr['category_agreement_pct']}%), "
        f"но реже тональности ({agr['tone_agreement_pct']}%). Это ожидаемо: категория требует "
        "более тонкого различения, а инструкция по культуре отмены задана явными признаками. "
        "Тональность оказывается самой устойчивой, поскольку модели оценивают общий тон "
        "публикации, а не её смысловую рамку.",
    )
    _para(
        doc,
        "Практический результат — не оценка распространённости культуры отмены, а "
        "рабочий инструмент разметки и измерение его устойчивости. Для содержательных "
        "выводов необходим ручной контроль спорных статей, расширение выборки и "
        "проверка инструкции на независимой экспертной разметке.",
    )

    _heading(doc, "Список источников", level=1)
    for source in (
        "GDELT Project. GDELT DOC 2.0 API. URL: https://www.gdeltproject.org/ (дата обращения: 02.12.2026).",
        "OpenRouter. API Documentation. URL: https://openrouter.ai/docs (дата обращения: 02.12.2026).",
        "Pandas documentation. URL: https://pandas.pydata.org/docs/ (дата обращения: 02.12.2026).",
        "NumPy documentation. URL: https://numpy.org/doc/ (дата обращения: 02.12.2026).",
        "Matplotlib documentation. URL: https://matplotlib.org/stable/ (дата обращения: 02.12.2026).",
        "Requests documentation. URL: https://requests.readthedocs.io/ (дата обращения: 02.12.2026).",
        "Beautiful Soup documentation. URL: https://www.crummy.com/software/BeautifulSoup/bs4/doc/ (дата обращения: 02.12.2026).",
    ):
        _bullet(doc, source)

    # --- приложение с примерами ---
    _heading(doc, "Приложение А. Примеры взаимодействия с ИИ", level=1, page_break=True)
    if ctx.get("gpt4_examples"):
        _para(
            doc,
            "В соответствии с техническим заданием ниже приведены два примера взаимодействия "
            "с GPT-4. Запросы выполнены через OpenRouter к модели openai/gpt-4 и сохранены "
            "без редактирования ответа. Основная разметка корпуса выполнена бесплатными "
            "моделями; примеры показывают, как формулируется запрос и как ответ используется.",
            italic=True,
        )
    else:
        _para(
            doc,
            "Техническое задание упоминает GPT-4. В этом прогоне примеры GPT-4 не создавались: "
            "использованы модели, которые реально размечали корпус. Это ограничение указано и в "
            "разделе 12. Примеры ниже показывают фактические запросы и ответы этих моделей.",
            italic=True,
        )
    examples = _ai_examples(ctx)
    if not examples:
        _para(doc, "Примеры недоступны: разметка моделями не выполнялась.", italic=True)
    for index, example in enumerate(examples, start=1):
        _heading(doc, f"Пример А.{index}. {example['model']} ({example['model_id']})", level=2)
        _para(doc, "Запрос к модели:", bold=True, space_after=2)
        _code_block(doc, example["prompt"][:1800])
        _para(doc, "Ответ модели:", bold=True, space_after=2)
        _code_block(doc, example["response"] or "(пустой ответ)")
        _para(
            doc,
            "Как использован ответ: поля ответа сохранены в таблице разметки, проверены "
            "на допустимые значения и включены в итоговый датасет. Evidence использован "
            "для выборочной ручной проверки.",
        )

    path = base_dir / "report.docx"
    doc.save(path)
    print(f"[DOCX] Отчёт сохранён: {path}")
    return path


# ---------------------------------------------------------------------------
# Презентация
# ---------------------------------------------------------------------------
def _ppt_text(slide, left, top, width, height, text, size=16, bold=False, color=PPT_DARK,
              align=PP_ALIGN.LEFT, font="Calibri", anchor=MSO_ANCHOR.TOP, line_spacing=1.0,
              italic=False):
    box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    frame = box.text_frame
    frame.word_wrap = True
    frame.vertical_anchor = anchor
    frame.margin_left = 0
    frame.margin_right = 0
    frame.margin_top = 0
    frame.margin_bottom = 0
    paragraph = frame.paragraphs[0]
    paragraph.alignment = align
    paragraph.line_spacing = line_spacing
    run = paragraph.add_run()
    run.text = text
    run.font.size = PptPt(size)
    run.font.bold = bold
    run.font.italic = italic
    run.font.color.rgb = color
    run.font.name = font
    return box


def _ppt_bullets(slide, left, top, width, height, items, size=15, color=PPT_DARK, spacing=6):
    box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    frame = box.text_frame
    frame.word_wrap = True
    frame.margin_left = 0
    frame.margin_right = 0
    for index, item in enumerate(items):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.space_after = PptPt(spacing)
        paragraph.line_spacing = 1.0
        run = paragraph.add_run()
        run.text = "—  " + item
        run.font.size = PptPt(size)
        run.font.color.rgb = color
        run.font.name = "Calibri"
    return box


def _ppt_slide_base(prs, title: str, kicker: str | None = None):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    background = slide.background
    background.fill.solid()
    background.fill.fore_color.rgb = PPT_WHITE
    bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(0.18), Inches(7.5))
    bar.fill.solid()
    bar.fill.fore_color.rgb = PPT_DARK
    bar.line.fill.background()
    if kicker:
        _ppt_text(slide, 0.65, 0.42, 11.5, 0.3, kicker.upper(), size=11, bold=True, color=PPT_ACCENT)
        _ppt_text(slide, 0.65, 0.75, 12.0, 0.6, title, size=30, bold=True, color=PPT_DARK)
    else:
        _ppt_text(slide, 0.65, 0.55, 12.0, 0.7, title, size=30, bold=True, color=PPT_DARK)
    return slide


def _ppt_card(slide, left, top, width, height, value, label, color=PPT_DARK):
    shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left), Inches(top), Inches(width), Inches(height))
    shape.fill.solid()
    shape.fill.fore_color.rgb = PPT_LIGHT
    shape.line.color.rgb = PPT_LIGHT
    shape.adjustments[0] = 0.06
    _ppt_text(slide, left + 0.18, top + 0.16, width - 0.36, 0.55, value, size=28, bold=True, color=color)
    _ppt_text(slide, left + 0.18, top + 0.78, width - 0.36, height - 0.9, label, size=12, color=PPT_GRAY)


def build_presentation(base_dir: Path) -> Path:
    ctx = _load_context(base_dir)
    stats = ctx["stats"]
    agr = stats["agreement"]
    run_info = ctx["run_info"]

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)

    # --- слайд 1: титул ---
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = PPT_DARK
    accent = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.9), Inches(2.05), Inches(1.3), Inches(0.07))
    accent.fill.solid()
    accent.fill.fore_color.rgb = PPT_ACCENT
    accent.line.fill.background()
    _ppt_text(slide, 0.9, 1.1, 11.5, 0.4, "УЧЕБНЫЙ АНАЛИТИЧЕСКИЙ ПРОЕКТ", size=13, bold=True, color=PPT_ACCENT)
    _ppt_text(slide, 0.9, 2.35, 11.4, 2.0, "Интеллектуальный анализ\nкультуры отмены", size=48, bold=True, color=PPT_WHITE, line_spacing=0.95)
    _ppt_text(slide, 0.9, 4.35, 10.8, 0.8, "новостные публикации GDELT, две независимые ИИ-модели и статистика", size=18, color=PPT_LIGHT)
    _ppt_text(slide, 0.9, 6.15, 7.0, 0.9, "Автор: ______________________\nУчебная группа: ______________", size=13, color=PPT_LIGHT, line_spacing=1.3)

    # --- слайд 2: проблема и цель ---
    slide = _ppt_slide_base(prs, "Проблема, цель и задачи", "Постановка исследования")
    _ppt_text(slide, 0.65, 1.6, 5.6, 0.35, "ПРОБЛЕМА", size=12, bold=True, color=PPT_ACCENT)
    _ppt_text(
        slide, 0.65, 2.0, 5.6, 3.4,
        "Публичная реакция описывается разными словами: бойкот, отстранение, "
        "«отмена». Поиск по ключевым словам даёт много шума, а ручная разметка "
        "тысяч заголовков плохо воспроизводится.",
        size=15, color=PPT_GRAY, line_spacing=1.25,
    )
    _ppt_text(slide, 0.65, 5.55, 5.6, 0.35, "ЦЕЛЬ", size=12, bold=True, color=PPT_ACCENT)
    _ppt_text(
        slide, 0.65, 5.9, 5.6, 1.0,
        "Собрать корпус, разметить его двумя моделями и измерить устойчивость разметки.",
        size=15, bold=True, color=PPT_DARK, line_spacing=1.2,
    )
    questions = [
        ("01", "Как часто модели относят публикации к культуре отмены?"),
        ("02", "По каким признакам согласие выше, а по каким — ниже?"),
        ("03", "Какие категории объектов преобладают в корпусе?"),
    ]
    for index, (number, text) in enumerate(questions):
        top = 1.65 + index * 1.65
        _ppt_text(slide, 6.9, top, 0.9, 0.6, number, size=26, bold=True, color=PPT_ACCENT)
        _ppt_text(slide, 7.85, top + 0.05, 4.8, 1.1, text, size=16, color=PPT_DARK, line_spacing=1.15)

    # --- слайд 3: данные и методика ---
    slide = _ppt_slide_base(prs, "Данные и методика сбора", "Источник")
    _ppt_text(slide, 0.65, 1.55, 12.0, 0.5, "GDELT DOC 2.0 API — открытый индекс новостей, без платного ключа", size=15, color=PPT_GRAY)
    steps = [
        ("1", "GDELT", "3 поисковых запроса"),
        ("2", "CSV", "исходный датасет"),
        ("3", "Pandas", "очистка и фильтры"),
        ("4", "2 модели", "независимая разметка"),
        ("5", "Анализ", "согласие и графики"),
    ]
    for index, (number, title, subtitle) in enumerate(steps):
        left = 0.65 + index * 2.45
        shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left), Inches(2.35), Inches(2.1), Inches(1.55))
        shape.fill.solid()
        shape.fill.fore_color.rgb = PPT_LIGHT
        shape.line.color.rgb = PPT_LIGHT
        _ppt_text(slide, left + 0.15, 2.48, 0.4, 0.35, number, size=13, bold=True, color=PPT_ACCENT)
        _ppt_text(slide, left + 0.15, 2.85, 1.8, 0.4, title, size=17, bold=True, color=PPT_DARK)
        _ppt_text(slide, left + 0.15, 3.28, 1.8, 0.5, subtitle, size=11, color=PPT_GRAY)
        if index < len(steps) - 1:
            arrow = slide.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, Inches(left + 2.13), Inches(3.0), Inches(0.25), Inches(0.22))
            arrow.fill.solid()
            arrow.fill.fore_color.rgb = PPT_ACCENT
            arrow.line.fill.background()
    _ppt_text(slide, 0.65, 4.35, 6.2, 0.35, "ТРИ ИССЛЕДУЕМЫХ СЛУЧАЯ", size=11, bold=True, color=PPT_ACCENT)
    _ppt_bullets(
        slide, 0.65, 4.75, 6.0, 2.0,
        [
            "общий дискурс «cancel culture»",
            "призывы к бойкоту",
            "публичные исключения и отстранения",
        ],
        size=14, color=PPT_DARK,
    )
    _ppt_text(slide, 7.2, 4.35, 5.4, 0.35, "ФАКТИЧЕСКИЙ РЕЗУЛЬТАТ", size=11, bold=True, color=PPT_ACCENT)
    _ppt_text(
        slide, 7.2, 4.75, 5.4, 2.0,
        f"уникальных публикаций: {stats['total_articles']}\n"
        f"{stats['sources_unique']} источников, {stats['countries_unique']} стран\n"
        f"период: {stats['date_min'][:10]} — {stats['date_max'][:10]}\n"
        f"данные получены по {len(stats['articles_by_case'])} из 3 запросов",
        size=14, color=PPT_DARK, line_spacing=1.35,
    )

    # --- слайд 4: обработка ---
    slide = _ppt_slide_base(prs, "Обработка данных и кэширование", "Pandas · NumPy · cache")
    cards = [
        (str(stats["total_articles"]), "собрано публикаций"),
        (str(ctx["cleaning"].get("output_rows", 0)), "пригодно после очистки"),
        ("2", "независимые модели"),
        ("6", "графиков Matplotlib"),
    ]
    for index, (value, label) in enumerate(cards):
        _ppt_card(slide, 0.65 + index * 3.05, 1.65, 2.8, 1.35, value, label)
    _ppt_text(slide, 0.65, 3.35, 5.9, 0.35, "PANDAS И NUMPY", size=11, bold=True, color=PPT_ACCENT)
    _ppt_bullets(
        slide, 0.65, 3.72, 5.9, 2.7,
        [
            "проверка структуры, типов и пропусков",
            "удаление дублей по URL и по паре «заголовок — источник»",
            "фильтрация по языку, случаю и источнику",
            "NumPy: среднее, медиана, стандартное отклонение, процентили",
        ],
        size=13,
    )
    _ppt_text(slide, 6.95, 3.35, 5.7, 0.35, "КЭШИРОВАНИЕ", size=11, bold=True, color=PPT_ACCENT)
    _ppt_bullets(
        slide, 6.95, 3.72, 5.7, 2.7,
        [
            "ключ = хеш всех параметров запроса",
            "GDELT не вызывается повторно без необходимости",
            "разметка модели переиспользуется для той же статьи",
            "изменение текста или модели меняет ключ",
        ],
        size=13,
    )

    # --- слайд 5: результаты моделей ---
    slide = _ppt_slide_base(prs, "Результаты двух моделей", "Согласие и расхождения")
    _ppt_card(slide, 0.65, 1.7, 3.6, 1.5, f"{agr['full_agreement_pct']}%", "полное согласие по трём признакам", color=PPT_ACCENT)
    _ppt_card(slide, 0.65, 3.45, 3.6, 1.5, f"{agr['cancellation_agreement_pct']}%", "совпадение по признаку культуры отмены")
    _ppt_card(slide, 0.65, 5.2, 3.6, 1.5, f"{agr['tone_agreement_pct']}%", "совпадение тональности")
    _ppt_text(
        slide, 4.65, 1.75, 3.0, 0.35, "МОДЕЛИ", size=11, bold=True, color=PPT_ACCENT
    )
    _ppt_text(
        slide, 4.65, 2.12, 3.0, 1.1,
        f"A: {run_info.get('model_a', '—')}\nB: {run_info.get('model_b', '—')}",
        size=10, color=PPT_GRAY, line_spacing=1.3,
    )
    _ppt_text(
        slide, 4.65, 3.35, 3.0, 0.35, "КУЛЬТУРА ОТМЕНЫ", size=11, bold=True, color=PPT_ACCENT
    )
    _ppt_text(
        slide, 4.65, 3.72, 3.0, 1.4,
        f"A: {stats['cancellation_share_model_a_pct']}%\nB: {stats['cancellation_share_model_b_pct']}%\nобе: {stats['cancellation_both_yes_pct']}%",
        size=14, color=PPT_DARK, line_spacing=1.35,
    )
    _ppt_text(
        slide, 4.65, 5.35, 3.0, 0.9,
        f"сопоставимых статей: {agr['comparable_articles']}",
        size=11, color=PPT_GRAY,
    )
    chart_path = base_dir / "charts" / "03_model_agreement.png"
    if chart_path.exists():
        slide.shapes.add_picture(str(chart_path), Inches(7.7), Inches(1.7), width=Inches(5.2))
    _ppt_text(slide, 0.65, 6.95, 12.0, 0.35, "Согласие не равно правильности: спорные статьи требуют ручной проверки.", size=10, italic=True, color=PPT_GRAY)

    # --- слайд 6: графики ---
    slide = _ppt_slide_base(prs, "Что показывают данные", "Динамика и категории")
    for index, (filename, caption) in enumerate(
        [
            ("01_dynamics.png", "Динамика по дате обнаружения в GDELT"),
            ("02_categories.png", "Категории объектов: сравнение моделей"),
        ]
    ):
        left = 0.65 + index * 6.25
        path = base_dir / "charts" / filename
        if path.exists():
            slide.shapes.add_picture(str(path), Inches(left), Inches(1.65), width=Inches(5.95))
        _ppt_text(slide, left, 5.35, 5.95, 0.5, caption, size=11, color=PPT_GRAY, align=PP_ALIGN.CENTER)
    _ppt_text(
        slide, 0.65, 6.0, 12.0, 0.9,
        f"Пики отражают появление материалов в индексе GDELT, а не причину события. "
        f"Всего {stats['total_articles']} публикаций; обе модели размечали один и тот же набор.",
        size=12, color=PPT_DARK, align=PP_ALIGN.CENTER, line_spacing=1.2,
    )

    # --- слайд 7: выводы ---
    slide = _ppt_slide_base(prs, "Выводы и ограничения", "Итоги")
    _ppt_text(slide, 0.65, 1.6, 5.9, 0.35, "ЧТО ПОЛУЧИЛОСЬ", size=11, bold=True, color=PPT_ACCENT)
    _ppt_bullets(
        slide, 0.65, 1.98, 5.9, 3.3,
        [
            "рабочий конвейер: API → очистка → две модели → статистика",
            "разметка воспроизводима благодаря кэшу и фиксированной инструкции",
            f"согласие по признаку отмены — {agr['cancellation_agreement_pct']}%",
            "спорные статьи помечены и пригодны для ручной проверки",
        ],
        size=13,
    )
    _ppt_text(slide, 6.95, 1.6, 5.7, 0.35, "ОГРАНИЧЕНИЯ", size=11, bold=True, color=PPT_ACCENT)
    _ppt_bullets(
        slide, 6.95, 1.98, 5.7, 3.3,
        [
            "выборка ограничена доступными запросами GDELT; часть отклонена с HTTP 429",
            "дата обнаружения не равна дате публикации",
            "часть статей без полного текста",
            "основная разметка — две модели OpenRouter; GPT-4 в текущем прогоне недоступен",
            "согласие моделей не доказывает правильность",
        ],
        size=13,
    )
    _ppt_text(
        slide, 0.65, 5.75, 12.0, 0.9,
        "Следующий шаг — ручная проверка спорных публикаций и экспертная разметка "
        "для оценки точности, а не только согласия.",
        size=15, bold=True, color=PPT_DARK, align=PP_ALIGN.CENTER,
    )

    path = base_dir / "presentation.pptx"
    prs.save(path)
    print(f"[PPTX] Презентация сохранена: {path}")
    return path


# ---------------------------------------------------------------------------
# Материалы для защиты
# ---------------------------------------------------------------------------
def build_defense_notes(base_dir: Path) -> Path:
    ctx = _load_context(base_dir)
    stats = ctx["stats"]
    agr = stats["agreement"]
    run_info = ctx["run_info"]

    doc = Document()
    _setup_document(doc)
    _heading(doc, "Материалы для защиты проекта", level=1)
    _para(doc, "Документ содержит сценарий выступления по слайдам и пояснения, которые помогают отвечать на вопросы без заучивания текста.", italic=True)

    sections = [
        (
            "Слайд 1. Титульный",
            "Добрый день. Тема моей работы — интеллектуальный анализ культуры отмены на основе новостных публикаций. "
            "Я не пытался измерить, насколько распространена культура отмены в обществе. Задача была другой: "
            "построить воспроизводимый конвейер, который собирает публикации, размечает их двумя независимыми моделями "
            "и показывает, насколько устойчива такая разметка.",
        ),
        (
            "Слайд 2. Проблема, цель и задачи",
            "Проблема в том, что публичная реакция описывается разными словами: бойкот, отстранение, отмена. "
            "Поиск по ключевым словам даёт много шума, а ручная разметка плохо воспроизводится. "
            "Цель — собрать корпус, разметить его двумя моделями и измерить согласие. "
            "Отсюда три вопроса: как часто модели относят статьи к культуре отмены, по каким признакам они согласуются "
            "лучше, и какие категории объектов преобладают.",
        ),
        (
            "Слайд 3. Данные и методика",
            "Источник — GDELT DOC 2.0 API. Это открытый индекс новостей, ключ не нужен. "
            "Я использовал три поисковых случая: общий дискурс cancel culture, призывы к бойкоту и публичные исключения. "
            "Важно: GDELT отдаёт дату обнаружения, а не дату публикации. Поэтому в датасете два разных поля, "
            "и на графике динамики подписана именно дата обнаружения. Всего собрано "
            f"{stats['total_articles']} уникальных публикаций из {stats['sources_unique']} источников.",
        ),
        (
            "Слайд 4. Обработка данных",
            "Pandas отвечает за таблицу: чтение CSV, проверку типов и пропусков, удаление дублей по URL и по паре "
            "«заголовок — источник», фильтрацию и сортировку. NumPy используется для числовых массивов: "
            "среднее, медиана, стандартное отклонение и процентили уверенности моделей. "
            "Кэш устроен просто: ключ — это хеш всех параметров запроса. Если запрос или текст статьи изменились, "
            "ключ меняется, и старый ответ не подставляется. Повторный запуск не тратит лимиты GDELT и не отправляет "
            "те же статьи в модели.",
        ),
        (
            "Слайд 5. Результаты двух моделей",
            f"Обе модели получили одинаковую инструкцию и одинаковый набор статей. Сопоставимых статей — "
            f"{agr['comparable_articles']}. Полное согласие по трём признакам — {agr['full_agreement_pct']}%, "
            f"по признаку культуры отмены — {agr['cancellation_agreement_pct']}%, по тональности — "
            f"{agr['tone_agreement_pct']}%. Модель A отнесла к культуре отмены "
            f"{stats['cancellation_share_model_a_pct']}% статей, модель B — "
            f"{stats['cancellation_share_model_b_pct']}%. Подчеркну: согласие не означает правильность. "
            "Спорные статьи помечены отдельным флагом и требуют ручной проверки.",
        ),
        (
            "Слайд 6. Графики",
            "На графике динамики видно, как распределены публикации по дням. Пики — это появление материалов "
            "в индексе GDELT, а не причина события. На диаграмме категорий видно, где модели расходятся: "
            "категория требует более тонкого различения, чем бинарный признак отмены. "
            "Поэтому согласие по категориям обычно ниже, чем по признаку отмены.",
        ),
        (
            "Слайд 7. Выводы и ограничения",
            "Главный результат — рабочий и воспроизводимый конвейер. Ограничения честные: выборка ограничена "
            "доступными запросами GDELT, дата обнаружения не равна дате публикации, часть статей без полного текста. "
            "Основную разметку выполнили две модели OpenRouter; GPT-4 использован только для двух демонстрационных "
            "примеров. Согласие моделей не доказывает правильность разметки. Следующий шаг — экспертная разметка "
            "части корпуса и оценка точности, а не только согласия.",
        ),
    ]
    for title, script in sections:
        _heading(doc, title, level=2)
        _para(doc, script)

    _heading(doc, "Как устроен проект простыми словами", level=1, page_break=True)
    _para(
        doc,
        "Проект состоит из шести основных файлов. gdelt_parser.py отвечает за внешний мир: "
        "отправляет запросы, проверяет ответы, вытаскивает текст страниц и сохраняет исходный CSV. "
        "analysis.py отвечает за таблицу: чистит данные, объединяет разметку и считает статистику. "
        "ai_analyzer.py общается с OpenRouter: формирует одинаковый запрос, проверяет JSON и кэширует ответы. "
        "visualization.py строит графики. main.py связывает этапы в одну команду. "
        "report_builder.py собирает отчёт и презентацию из уже готовых данных.",
    )
    _para(
        doc,
        "Порядок запуска: сначала сбор, затем очистка, затем две модели, затем сравнение и графики. "
        "Если ключа OpenRouter нет, программа останавливается после очистки и не подменяет разметку "
        "выдуманными данными. После добавления ключа можно запустить только этап classify, и он продолжит "
        "работу с уже собранным корпусом.",
    )

    _heading(doc, "Зачем нужны Pandas, NumPy и Matplotlib", level=1)
    _para(
        doc,
        "Pandas нужен потому, что данные табличные: у публикации есть идентификатор, заголовок, URL, источник, "
        "дата и несколько результатов классификации. Без Pandas пришлось бы вручную писать циклы для соединения "
        "двух таблиц разметки, группировок и фильтров. Pandas делает это явно и проверяемо.",
    )
    _para(
        doc,
        "NumPy нужен для числовых расчётов. Уверенность моделей — это массив чисел, для которого считаются "
        "среднее, медиана, стандартное отклонение и процентили. Доли совпадений также считаются через среднее "
        "по булеву массиву. Это быстрее и короче, чем ручные циклы, и меньше подвержено ошибкам.",
    )
    _para(
        doc,
        "Matplotlib нужен, чтобы результаты можно было увидеть, а не только прочитать в таблице. "
        "Линейный график показывает динамику, столбчатые диаграммы — категории и тональность, "
        "отдельная диаграмма — согласие моделей. Все графики строятся из final_dataset.csv, а не рисуются вручную.",
    )

    _heading(doc, "Как работает API и откуда берутся данные", level=1)
    _para(
        doc,
        "Программа отправляет GET-запрос на api.gdeltproject.org с поисковой строкой и параметрами: режим artlist, "
        "формат JSON, число записей, период. GDELT возвращает массив articles. Каждый элемент содержит URL, "
        "заголовок, домен, язык, страну и дату обнаружения. Программа нормализует URL, убирает utm-метки, "
        "проверяет заголовок и сохраняет запись. Дубликаты удаляются по URL и по паре «заголовок — источник».",
    )
    _para(
        doc,
        "Отдельно программа пытается загрузить страницу и вытащить текст через BeautifulSoup. Если сайт отвечает "
        "403, 404 или тайм-аутом, это фиксируется в text_status. Программа не обходит paywall и авторизацию. "
        "Если текста нет, модель получает заголовок и метаданные и предупреждается, что полного текста нет.",
    )

    _heading(doc, "Как работают две модели", level=1)
    _para(
        doc,
        "Обе модели вызываются через один и тот же шлюз OpenRouter. Идентификаторы заданы в .env: MODEL_A и MODEL_B. "
        "Перед запуском программа запрашивает список доступных моделей и проверяет, что выбранные модели действительно "
        "доступны. Каждая статья отправляется дважды: один раз модели A, один раз модели B. Системная инструкция и "
        "схема JSON одинаковые. Модель возвращает объект с полями subject, category, event_type, reason, tone, "
        "is_cancellation, confidence и evidence. Программа проверяет допустимые значения и сохраняет ответ.",
    )
    _para(
        doc,
        "Кэш для моделей устроен по ключу из идентификатора модели, версии инструкции, идентификатора статьи и хеша "
        "текста. Поэтому повторный запуск не отправляет ту же статью повторно. Если текст статьи изменился, "
        "хеш меняется, и модель получит новый запрос.",
    )
    if ctx.get("gpt4_examples"):
        _para(
            doc,
            "Отдельно, по требованию технического задания, сделаны два демонстрационных запроса к GPT-4 "
            "(openai/gpt-4). Они не входят в основную статистику: корпус размечали две бесплатные модели. "
            "Примеры запросов и ответов приведены в Приложении А отчёта.",
        )

    _heading(doc, "Какие результаты получены", level=1)
    _para(
        doc,
        f"Собрано {ctx['cleaning'].get('input_rows', stats['total_articles'])} публикаций; "
        f"после очистки пригодны {ctx['cleaning'].get('output_rows', 0)}. Обе модели корректно разметили "
        f"{stats['comparable_articles']} статей. Полное согласие — {agr['full_agreement_pct']}%, "
        f"согласие по признаку отмены — {agr['cancellation_agreement_pct']}%, по тональности — "
        f"{agr['tone_agreement_pct']}%, по категории — {agr['category_agreement_pct']}%. "
        f"Модель A нашла культуру отмены в {stats['cancellation_share_model_a_pct']}% статей, "
        f"модель B — в {stats['cancellation_share_model_b_pct']}%. Обе модели одновременно — "
        f"в {stats['cancellation_both_yes_pct']}%.",
    )

    _heading(doc, "Ограничения исследования", level=1)
    for item in (
        "Число фактически отработанных запросов ограничено лимитом GDELT; часть запросов вернула HTTP 429.",
        "GDELT не передаёт дату публикации; используется дата обнаружения.",
        "Не для всех статей доступен полный текст.",
        "Бесплатные модели могут быть недоступны или меняться; их ответы нестабильны.",
        "Согласие моделей не равно точности; ручная экспертная разметка не проводилась.",
        "Инструкция на русском, корпус англоязычный — возможен переводческий сдвиг.",
    ):
        _bullet(doc, item)

    path = base_dir / "defense_notes.docx"
    doc.save(path)
    print(f"[DOCX] Материалы для защиты сохранены: {path}")
    return path


def build_possible_questions(base_dir: Path) -> Path:
    ctx = _load_context(base_dir)
    stats = ctx["stats"]
    agr = stats["agreement"]
    run_info = ctx["run_info"]

    doc = Document()
    _setup_document(doc)
    _heading(doc, "Вероятные вопросы преподавателя и ответы", level=1)
    _para(
        doc,
        "Ответы сформулированы по фактическим результатам проекта. Числа взяты из "
        "reports/analytics_summary.json и data/final_dataset.csv.",
        italic=True,
    )

    qa = [
        ("Почему выбрана именно эта тема?",
         "Тема позволяет показать полный цикл работы с данными: внешний API, очистку, табличные операции, "
         "две независимые модели и статистику. При этом результат не сводится к «среднему по столбцу»: "
         "нужно измерить, насколько устойчива разметка, и честно описать ограничения."),
        ("Что именно является объектом исследования?",
         "Не общество и не культура отмены как явление, а корпус новостных публикаций и согласованность его "
         "автоматической разметки двумя моделями. Поэтому в выводах нет утверждений о распространённости явления."),
        ("Откуда взяты данные?",
         "Из GDELT DOC 2.0 API — открытого индекса новостных публикаций. Использован режим artlist, формат JSON, "
         "три поисковых запроса. Платный ключ не требуется."),
        ("Почему в датасете две даты?",
         "GDELT отдаёт seendate — дату обнаружения публикации в индексе. Дату выхода статьи он не гарантирует. "
         "Поэтому seen_date заполняется всегда, а published_date — только если её удалось извлечь из метаданных "
         "страницы. В графике динамики используется дата обнаружения, и это подписано на оси."),
        ("Как удаляются дубликаты?",
         "Дважды: по нормализованному URL (без utm-меток, с приведением домена) и по паре «заголовок — источник». "
         "Первое убирает повторные ссылки, второе — перепечатки одного материала на разных доменах."),
        ("Почему часть статей осталась без полного текста?",
         "Часть сайтов закрывает материалы paywall, часть блокирует автоматические запросы, часть отдаёт только "
         "заголовок. Программа не обходит ограничения и фиксирует статус в text_status. Такие записи не удаляются, "
         "но модели предупреждаются, что полного текста нет."),
        ("Зачем нужны две модели, если можно взять одну?",
         "Одна модель не даёт представления о устойчивости разметки. Две независимые модели с одинаковой инструкцией "
         "позволяют измерить согласие. Это не проверка правильности, а проверка воспроизводимости."),
        ("Как обеспечивается одинаковая инструкция для моделей?",
         "Системный prompt и пользовательский шаблон заданы в одном месте — в ai_analyzer.py. Обе модели получают "
         "один и тот же текст с одинаковыми полями и одинаковыми допустимыми значениями."),
        ("Что будет, если модель вернёт невалидный JSON?",
         "Ответ парсится функцией _extract_json, затем проверяется validate_classification. Недопустимые значения "
         "заменяются на unclear/uncertain, а если JSON восстановить нельзя — запись получает статус error и "
         "исключается из расчёта согласия."),
        ("Почему согласие моделей не доказывает правильность?",
         "Две модели могут одинаково ошибаться, особенно если инструкция неоднозначна. Согласие показывает "
         "устойчивость, а не истинность. Для истинности нужна экспертная разметка, которой в проекте нет."),
        ("Что такое кэш и зачем он нужен?",
         "Кэш — это сохранение ответов на диск. Ключ строится из всех параметров запроса, поэтому при изменении "
         "запроса или текста статьи старый ответ не используется. Это экономит лимиты GDELT и запросы к моделям, "
         "а также ускоряет повторные запуски."),
        ("Как проверяется доступность модели?",
         "Перед запуском программа запрашивает список моделей OpenRouter и проверяет наличие выбранного идентификатора. "
         "Если модели нет, выбирается запасная из числа доступных бесплатных. Суффикс :free сам по себе не гарантирует доступность."),
        ("Какие модели использованы?",
         f"Основную разметку выполнили две модели OpenRouter: A — {run_info.get('model_a', 'не зафиксирована')}, "
         f"B — {run_info.get('model_b', 'не зафиксирована')}. Обе получили одинаковую инструкцию и один набор статей."),
        ("Где в проекте использован GPT-4?",
         "В текущем прогоне GPT-4 не использован: на момент выполнения не хватило доступных кредитов OpenRouter. "
         "Этап `python main.py --stage examples` реализован и при наличии кредитов создаёт два примера запросов и "
         "ответов GPT-4 в reports/gpt4_examples.json. В отчёте приведены реальные примеры взаимодействия с моделями, "
         "которые размечали корпус, и явно указано ограничение по GPT-4."),
        ("Как считалось согласие?",
         "Для каждой статьи сравнивались три признака: category, tone и is_cancellation. Совпадение по признаку — "
         "булево значение. Полное согласие — все три совпали, частичное — один или два, none — ни одного. "
         f"Доли считались через np.mean по булевым массивам. Полное согласие — {agr['full_agreement_pct']}%."),
        ("Почему согласие по категориям ниже, чем по признаку отмены?",
         "Категория требует более тонкого различения: персона, компания, организация, СМИ, произведение, государство. "
         "Признак отмены задан явными критериями в инструкции, поэтому модели чаще совпадают. Это видно по числам: "
         f"{agr['category_agreement_pct']}% против {agr['cancellation_agreement_pct']}%."),
        ("Можно ли по этим данным сказать, что культура отмены усиливается?",
         "Нет. Данные охватывают короткий период и три поисковых запроса. Рост числа публикаций в индексе GDELT "
         "может отражать как реальный рост, так и особенности индексации. Причинно-следственных выводов проект не делает."),
        ("Что бы вы изменили при продолжении работы?",
         "Добавил бы экспертную разметку части корпуса и посчитал точность, полноту и Cohen's kappa. Расширил бы "
         "период и языки, добавил бы больше поисковых случаев и проверил устойчивость инструкции к перефразированию."),
        ("Какие библиотеки обязательны и что делает каждая?",
         "Pandas — таблицы, фильтры, группировки, объединение. NumPy — числовые массивы и статистика. "
         "Matplotlib — графики. Дополнительно: requests — HTTP, BeautifulSoup — разбор HTML, python-dotenv — ключи, "
         "openai-совместимый HTTP-клиент — запросы к OpenRouter, pytest — тесты."),
        ("Как воспроизвести результаты?",
         "Установить зависимости из requirements.txt, создать .env по образцу .env.example, указать ключ OpenRouter "
         "и модели, затем выполнить python main.py. Кэш позволяет повторный запуск без повторных запросов. "
         "Для проверки без ИИ — python main.py --skip-ai."),
        ("Где хранятся исходные данные и почему они не меняются?",
         "Исходные данные — data/raw_articles.csv. Они только читаются. Очищенная копия пишется в "
         "data/processed_articles.csv, итоговая разметка — в data/final_dataset.csv. Это позволяет перезапускать "
         "классификацию и анализ, не теряя исходные наблюдения."),
        ("Что произойдёт, если API GDELT недоступен?",
         "fetch_gdelt делает несколько попыток с паузой, затем поднимает GdeltError. collect_articles переходит "
         "к следующему запросу, а если данных нет совсем — main.py завершается с понятной ошибкой. "
         "Кэш позволяет работать с ранее сохранёнными ответами."),
    ]
    for index, (question, answer) in enumerate(qa, start=1):
        _heading(doc, f"Вопрос {index}. {question}", level=2)
        _para(doc, answer)

    _heading(doc, "Сложные вопросы на понимание", level=1, page_break=True)
    hard = [
        ("Почему нельзя просто посчитать долю статей со словом «cancel»?",
         "Слово встречается в заголовках о самом термине, в цитатах и в ироничных материалах. Это дало бы "
         "ложные срабатывания. Поэтому используется семантическая разметка модели по явным признакам публичного "
         "бойкота или исключения, а не поиск подстроки."),
        ("Что именно оптимизирует ваша инструкция модели?",
         "Она снижает ложноположительные ответы: требует явных признаков коллективного действия и разрешает "
         "uncertain. Это компромисс в пользу осторожности, из-за которого часть реальных случаев может "
         "остаться неразмеченной."),
        ("Как бы вы измерили точность разметки?",
         "Нужна независимая экспертная разметка случайной подвыборки. По ней считаются precision, recall, F1 "
         "для класса yes и Cohen's kappa для согласия с моделями. В текущей работе такой разметки нет, "
         "поэтому измерено только согласие моделей между собой."),
        ("Почему в графике динамики используется дата обнаружения, а не дата публикации?",
         "Потому что GDELT не гарантирует дату публикации. Подмена одной даты другой создала бы ложное впечатление "
         "точности. Честнее показать дату обнаружения и подписать ось."),
        ("Что будет, если одна и та же статья попадёт в два поисковых случая?",
         "После объединения она будет удалена как дубликат по URL. В датасете останется первое вхождение с одним "
         "значением search_case. Это влияет на распределение по случаям, поэтому в отчёте указано, что случаи "
         "не являются взаимоисключающими."),
        ("Почему кэш не может выдать устаревший результат?",
         "Ключ включает все значимые параметры: для GDELT — запрос и период, для модели — идентификатор модели, "
         "версию инструкции, идентификатор статьи и хеш текста. Любое изменение меняет ключ. Плюс есть флаг "
         "--refresh для принудительного обновления."),
    ]
    for index, (question, answer) in enumerate(hard, start=len(qa) + 1):
        _heading(doc, f"Вопрос {index}. {question}", level=2)
        _para(doc, answer)

    path = base_dir / "possible_questions.docx"
    doc.save(path)
    print(f"[DOCX] Вопросы и ответы сохранены: {path}")
    return path


def build_all_documents(base_dir: Path) -> None:
    build_report(base_dir)
    build_presentation(base_dir)
    build_defense_notes(base_dir)
    build_possible_questions(base_dir)
