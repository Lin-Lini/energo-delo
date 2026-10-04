"""Exact task templates plus separate provenance and quality sheets."""

import csv
import io
import json
import math
import re
from zipfile import ZIP_DEFLATED, ZipFile

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.domain import OCR_COLUMNS, XML_COLUMNS


def safe_cell(value):
    # CSV and Excel must never execute formulas originating in uploaded documents.
    if isinstance(value, str):
        value = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", value)
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


def tables(documents: list[dict]):
    result = {
        "Судебные документы": [OCR_COLUMNS],
        "ФССП": [XML_COLUMNS],
        "Акты юристу": [["Файл", "Маркер", "Страница", "Цитата"]],
        "Контроль качества": [["Файл", "Поле", "Статус", "Причина"]],
        "Источники": [["Файл", "Поле", "Значение", "Страница", "Путь XML", "Метод", "Цитата", "Уверенность"]],
    }
    for doc in documents:
        extracted = json.loads(doc["result"]) if isinstance(doc.get("result"), str) else doc.get("result")
        if not extracted:
            result["Контроль качества"].append(
                [doc["filename"], "", "ошибка", doc.get("error") or "Не обработан"]
            )
            continue
        fields = extracted["fields"]
        if extracted["table"] in ("ocr", "xml"):
            title, columns = (
                ("Судебные документы", OCR_COLUMNS) if extracted["table"] == "ocr" else ("ФССП", XML_COLUMNS)
            )
            result[title].append([fields.get(c, {}).get("value") for c in columns])
        for key, field in fields.items():
            evidence = field["evidence"]
            if field["value"] is None:
                result["Контроль качества"].append(
                    [
                        doc["filename"],
                        key,
                        "не найдено",
                        "Нет достоверного значения; пустая ячейка отличается от нуля",
                    ]
                )
            elif field["status"] in ("uncertain", "corrected"):
                result["Контроль качества"].append(
                    [
                        doc["filename"],
                        key,
                        field["status"],
                        "Проверьте источник"
                        if field["status"] == "uncertain"
                        else "Исправлено оператором; исходное значение в журнале",
                    ]
                )
            if field["value"] is not None:
                result["Источники"].append(
                    [
                        doc["filename"],
                        key,
                        field["value"],
                        evidence.get("page"),
                        evidence.get("locator"),
                        evidence["method"],
                        evidence["quote"],
                        field["confidence"],
                    ]
                )
        for issue in extracted["issues"]:
            result["Контроль качества"].append(
                [doc["filename"], issue.get("field"), issue["severity"], issue["message"]]
            )
        for marker in extracted["markers"]:
            result["Акты юристу"].append([doc["filename"], marker["phrase"], marker["page"], marker["quote"]])
    return result


def export_xlsx(documents: list[dict]) -> bytes:
    workbook = Workbook()
    workbook.remove(workbook.active)
    for name, rows in tables(documents).items():
        sheet = workbook.create_sheet(name)
        for row in rows:
            sheet.append([safe_cell(value) for value in row])
        sheet.freeze_panes = "C2" if name in ("Судебные документы", "ФССП") else "B2"
        sheet.auto_filter.ref = sheet.dimensions
        sheet.row_dimensions[1].height = 34
        for cell in sheet[1]:
            cell.fill = PatternFill("solid", fgColor="14343E")
            cell.font = Font(name="Calibri", color="FFFFFF", bold=True, size=11)
            cell.alignment = Alignment(wrap_text=True, vertical="center")
        for column in sheet.columns:
            letter = get_column_letter(column[0].column)
            sheet.column_dimensions[letter].width = min(
                48, max(16, max(len(str(c.value or "")) for c in list(column)[:24]) * 0.85)
            )
            if column[0].value in ("IdDebtText", "Цитата"):
                sheet.column_dimensions[letter].width = 105
        for row in sheet.iter_rows(min_row=2):
            lines = max(
                sum(
                    max(1, math.ceil(len(line) / (sheet.column_dimensions[cell.column_letter].width * 0.85)))
                    for line in str(cell.value or "").split("\n")
                )
                for cell in row
            )
            sheet.row_dimensions[row[0].row].height = min(409, max(32, lines * 15 + 10))
            for cell in row:
                cell.font = Font(name="Calibri", size=11, color="173C45")
                cell.alignment = Alignment(vertical="top", wrap_text=True)
                if cell.value is None:
                    cell.fill = PatternFill("solid", fgColor="FFF0D6")
                elif cell.row % 2 == 0:
                    cell.fill = PatternFill("solid", fgColor="F0F6F5")
                if isinstance(cell.value, float):
                    cell.number_format = "0.00"
                elif isinstance(cell.value, str):
                    cell.number_format = "@"
        sheet.sheet_view.zoomScale = 85
    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


def export_csv_zip(documents: list[dict]) -> bytes:
    output = io.BytesIO()
    filenames = {
        "Судебные документы": "ocr.csv",
        "ФССП": "xml.csv",
        "Акты юристу": "legal.csv",
        "Контроль качества": "quality.csv",
        "Источники": "evidence.csv",
    }
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for title, rows in tables(documents).items():
            stream = io.StringIO(newline="")
            csv.writer(stream).writerows(
                [[safe_cell(v) if v is not None else "" for v in row] for row in rows]
            )
            archive.writestr(filenames[title], stream.getvalue().encode("utf-8-sig"))
    return output.getvalue()
