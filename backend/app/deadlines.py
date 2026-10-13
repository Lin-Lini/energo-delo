"""Versioned day-based deadlines; receipt and applicability are supplied by a human."""

import re
from datetime import date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

VERSION = "2026-10-14.1"
YEARS = (2026, 2027)
TIMEZONES = {
    "Europe/Kaliningrad": "Калининград (UTC+2)",
    "Europe/Moscow": "Москва (UTC+3)",
    "Europe/Samara": "Самара (UTC+4)",
    "Asia/Yekaterinburg": "Екатеринбург (UTC+5)",
    "Asia/Omsk": "Омск (UTC+6)",
    "Asia/Novosibirsk": "Новосибирск (UTC+7)",
    "Asia/Krasnoyarsk": "Красноярск (UTC+7)",
    "Asia/Irkutsk": "Иркутск (UTC+8)",
    "Asia/Yakutsk": "Якутск (UTC+9)",
    "Asia/Vladivostok": "Владивосток (UTC+10)",
    "Asia/Magadan": "Магадан (UTC+11)",
    "Asia/Kamchatka": "Камчатка (UTC+12)",
}
GPK = "http://pravo.gov.ru/proxy/ips/?docbody=&nd=102078828"
FSSP = "https://www.consultant.ru/document/cons_doc_LAW_71450/"
SOURCES = [
    {"title": "ГПК РФ, статьи 107, 108, 128, 237", "url": GPK},
    {"title": "229-ФЗ, статьи 15, 16, 30, 122 (текст закона)", "url": FSSP},
    {"title": "ТК РФ, статья 112", "url": "https://www.consultant.ru/document/cons_doc_LAW_34683/"},
    {
        "title": "Переносы 2026: постановление Правительства РФ от 24.09.2025 № 1466",
        "url": "https://static.government.ru/media/files/4jeB8hNKm69ggOa9yDiYOli6YoAyM21i.pdf",
    },
    {
        "title": "Переносы 2027: постановление Правительства РФ от 17.09.2026 № 1187",
        "url": "https://www.consultant.ru/document/cons_doc_LAW_544706/",
    },
]
RULES = {
    "gpk_order_objection": {
        "id": "gpk_order_objection",
        "label": "Возражения на судебный приказ · ГПК · 10 рабочих дней",
        "days": 10,
        "basis": "Ст. 128, ч. 3 ст. 107, ст. 108 ГПК РФ",
        "anchor_label": "Дата получения копии судебного приказа должником",
        "condition": "Приказ по ГПК РФ. Дата фактического получения копии подтверждена. "
        "Истечение хранения почты, предполагаемое вручение и восстановление срока требуют отдельной проверки.",
    },
    "gpk_default_cancellation": {
        "id": "gpk_default_cancellation",
        "label": "Отмена заочного решения · ГПК · 7 рабочих дней",
        "days": 7,
        "basis": "Ч. 1 ст. 237, ч. 3 ст. 107, ст. 108 ГПК РФ",
        "anchor_label": "Дата вручения ответчику копии заочного решения",
        "condition": "Заявление ответчика об отмене заочного решения в принявший его суд. "
        "Это правило не определяет срок апелляции и не решает вопрос восстановления срока.",
    },
    "fssp_voluntary": {
        "id": "fssp_voluntary",
        "label": "Добровольное исполнение · ФССП · 5 рабочих дней",
        "days": 5,
        "basis": "Ч. 11–14 ст. 30, ч. 2–3 ст. 15, ст. 16 закона № 229-ФЗ",
        "anchor_label": "Дата получения должником постановления о возбуждении ИП",
        "condition": "Общий пятидневный срок установлен в постановлении; исключения ч. 14 ст. 30 "
        "и немедленное исполнение отсутствуют. Для электронного извещения отдельно проверьте "
        "момент доставки и надлежащее уведомление по ч. 12 ст. 30.",
    },
    "fssp_complaint_knowledge": {
        "id": "fssp_complaint_knowledge",
        "label": "Жалоба в порядке подчинённости · ФССП · 10 рабочих дней",
        "days": 10,
        "basis": "Ст. 122, ч. 2–3 ст. 15, ст. 16 закона № 229-ФЗ",
        "anchor_label": "Дата, когда лицо узнало или должно было узнать о постановлении / действии",
        "condition": "Только для лица, не извещённого о времени и месте совершения действий. "
        "Получение документа может подтверждать эту дату, но не всегда определяет её. "
        "Для извещённого лица ст. 122 предусматривает иной исходный момент. "
        "Это правило не рассчитывает срок обращения в суд по КАС или АПК.",
    },
}
HOLIDAYS = {
    **{f"01-{d:02d}": "Новогодние каникулы / Рождество" for d in range(1, 9)},
    "02-23": "День защитника Отечества",
    "03-08": "Международный женский день",
    "05-01": "Праздник Весны и Труда",
    "05-09": "День Победы",
    "06-12": "День России",
    "11-04": "День народного единства",
}
# Includes automatic transfers under Art. 112 TK as well as the annual decrees.
TRANSFERS = {
    "2026-01-09": "Перенос с 03.01.2026 · № 1466",
    "2026-03-09": "Перенос с 08.03.2026 · ст. 112 ТК РФ",
    "2026-05-11": "Перенос с 09.05.2026 · ст. 112 ТК РФ",
    "2026-12-31": "Перенос с 04.01.2026 · № 1466",
    "2027-02-22": "Перенос с 20.02.2027 · № 1187",
    "2027-05-03": "Перенос с 01.05.2027 · ст. 112 ТК РФ",
    "2027-05-10": "Перенос с 09.05.2027 · ст. 112 ТК РФ",
    "2027-06-14": "Перенос с 12.06.2027 · ст. 112 ТК РФ",
    "2027-11-05": "Перенос с 02.01.2027 · № 1187",
    "2027-12-31": "Перенос с 03.01.2027 · № 1187",
}
WORKING_WEEKENDS = {"2027-02-20": "Рабочая суббота · перенос на 22.02.2027 · № 1187"}
LIMITS = [
    "Федеральный календарь РФ при пятидневной неделе, 2026–2027; региональные и специальные нерабочие дни добавьте с основанием.",
    "Дата акта и дата его загрузки не заменяют дату получения. Правило и исходное событие подтверждает сотрудник.",
    "Расчёт определяет последний день. При личной подаче учитывайте часы работы суда или органа; "
    "время окончания операций и правила электронной подачи проверяются отдельно.",
    "Приостановление, продление, восстановление и специальные исключения автоматически не определяются.",
]


def iso_date(value):
    if not isinstance(value, (str, date)) or isinstance(value, datetime):
        raise ValueError("Введите календарную дату в формате ГГГГ-ММ-ДД")
    if isinstance(value, str) and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("Введите календарную дату в формате ГГГГ-ММ-ДД")
    return value


class ExtraDay(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    date: date
    reason: str = Field(min_length=3, max_length=200)
    _date = field_validator("date", mode="before")(iso_date)


class DeadlineInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    rule_id: Literal[
        "gpk_order_objection", "gpk_default_cancellation", "fssp_voluntary", "fssp_complaint_knowledge"
    ]
    received_on: date
    timezone: str = "Europe/Moscow"
    receipt_note: str = Field(min_length=3, max_length=500)
    confirmed: bool = False
    additional_nonworking: list[ExtraDay] = Field(default_factory=list, max_length=30)
    _date = field_validator("received_on", mode="before")(iso_date)

    @field_validator("timezone")
    @classmethod
    def known_timezone(cls, value):
        if value not in TIMEZONES:
            raise ValueError("Выберите часовой пояс суда или органа из списка")
        return value

    @field_validator("additional_nonworking")
    @classmethod
    def unique_dates(cls, values):
        if len({item.date for item in values}) != len(values):
            raise ValueError("Дополнительные нерабочие даты не должны повторяться")
        return values


def check_year(day):
    if day.year not in YEARS:
        raise HTTPException(
            422,
            "Календарь подтверждён только для 2026–2027 годов. "
            "Расчёт за пределами этого периода недоступен; задайте срок вручную.",
        )


def day_info(day, extra=None):
    check_year(day)
    key = day.isoformat()
    if extra and key in extra:
        return False, "Дополнительный нерабочий день: " + extra[key]
    if day.strftime("%m-%d") in HOLIDAYS:
        return False, HOLIDAYS[day.strftime("%m-%d")]
    if key in TRANSFERS:
        return False, TRANSFERS[key]
    if key in WORKING_WEEKENDS:
        return True, WORKING_WEEKENDS[key]
    if day.weekday() >= 5:
        return False, "Суббота" if day.weekday() == 5 else "Воскресенье"
    return True, "Рабочий день"


def calculate_deadline(payload: DeadlineInput, *, for_save=False):
    if for_save and not payload.confirmed:
        raise HTTPException(422, "Подтвердите исходную дату, календарь и применимость правила")
    check_year(payload.received_on)
    for item in payload.additional_nonworking:
        check_year(item.date)
    rule = RULES[payload.rule_id]
    extra = {item.date.isoformat(): item.reason for item in payload.additional_nonworking}
    current = payload.received_on
    trace, counted = [], 0
    while counted < rule["days"]:
        current += timedelta(days=1)
        working, reason = day_info(current, extra)
        counted += int(working)
        trace.append(
            {
                "date": current.isoformat(),
                "counted": working,
                "number": counted if working else None,
                "reason": reason,
            }
        )
    return {
        "input": payload.model_dump(mode="json"),
        "rule": dict(rule),
        "version": VERSION,
        "calendar_version": "rf-federal-2026-2027.v1",
        "verified_on": "2026-10-14",
        "starts_on": trace[0]["date"],
        "first_counted_on": next(d["date"] for d in trace if d["counted"]),
        "due_date": current.isoformat(),
        "due_at": datetime.combine(current, time.max, ZoneInfo(payload.timezone)).isoformat(),
        "counted_days": counted,
        "skipped_days": len(trace) - counted,
        "trace": trace,
        "sources": SOURCES,
        "limits": LIMITS,
    }


def deadline_router():
    router = APIRouter()

    @router.get("/api/deadlines/options")
    def options():
        return {
            "rules": list(RULES.values()),
            "years": YEARS,
            "timezones": TIMEZONES,
            "version": VERSION,
            "sources": SOURCES,
            "limits": LIMITS,
        }

    @router.post("/api/deadlines/calculate")
    def calculate(payload: DeadlineInput):
        return calculate_deadline(payload)

    return router
