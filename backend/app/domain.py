"""Shared extraction contracts. Values always retain their source evidence."""

from typing import Any, Literal

from pydantic import BaseModel, Field


class SourceWord(BaseModel):
    """Offsets into PageText.text; box is relative to the displayed, rotated page."""

    start: int = Field(ge=0)
    end: int = Field(gt=0)
    box: tuple[float, float, float, float]


class PageText(BaseModel):
    number: int
    text: str
    method: Literal["text", "ocr", "xml"] = "text"
    confidence: float | None = None
    words: list[SourceWord] = Field(default_factory=list)


class Evidence(BaseModel):
    page: int | None = None
    quote: str = ""
    locator: str | None = None
    method: str = "rule"


class ExtractedField(BaseModel):
    value: Any = None
    confidence: float = 0.0
    status: Literal["extracted", "missing", "uncertain", "corrected"] = "missing"
    evidence: Evidence = Field(default_factory=Evidence)


class Issue(BaseModel):
    code: str
    message: str
    field: str | None = None
    severity: Literal["info", "warning", "error"] = "warning"


class MarkerMatch(BaseModel):
    marker_id: int
    phrase: str
    quote: str
    page: int
    confidence: float = 1.0
    context: str = "operative"


class ExtractionResult(BaseModel):
    document_type: Literal["court_order", "execution_writ", "fssp", "legal_act", "unknown"] = "unknown"
    table: Literal["ocr", "xml", "legal", "unknown"] = "unknown"
    fields: dict[str, ExtractedField] = Field(default_factory=dict)
    issues: list[Issue] = Field(default_factory=list)
    markers: list[MarkerMatch] = Field(default_factory=list)
    needs_lawyer: bool = False
    pages: list[PageText] = Field(default_factory=list)
    engine: str = "local"
    model_run: dict[str, Any] | None = None
    workflow_trace: list[dict[str, Any]] = Field(default_factory=list)


OCR_COLUMNS = [
    "тип документа",
    "Файл",
    "улица",
    "дом",
    "кв",
    "фамилия",
    "имя",
    "отчетство",
    "фио",
    "дата рождения",
    "паспорт",
    "снилс",
    "инн",
    "дело_номер",
    "дело_дата",
    "период_дз_начало",
    "период_дз_оконч",
    "дз_осн",
    "дз_пени",
    "дз_пошлина",
    "соответчики_кол-во",
    "соответчики_фио",
]
XML_COLUMNS = [
    "FileName",
    "DocType",
    "DocType2",
    "DebtorType",
    "DocDate",
    "IdDebtText",
    "IdDocNo",
    "IdDocDate",
    "IdDeloNo",
    "IdDeloDate",
    "IdDebtSum",
    "IpNo",
    "IdType",
    "DbtrAdr",
    "street",
    "dom",
    "kv",
    "DbtrName",
    "date_start",
    "date_end",
    "rub_deb",
    "rub_peni",
    "rub_poshlina",
    "rub_post",
]
