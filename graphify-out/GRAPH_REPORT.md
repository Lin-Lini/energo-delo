# Graph Report - app  (2026-10-04)

## Corpus Check
- Corpus is ~12,337 words - fits in a single context window. You may not need a graph.

## Summary
- 279 nodes · 567 edges · 13 communities (10 shown, 3 thin omitted)
- Extraction: 85% EXTRACTED · 15% INFERRED · 0% AMBIGUOUS · INFERRED: 83 edges (avg confidence: 0.92)
- Token cost: 0 input · 0 output

## Community Hubs (Navigation)
- API и интеграция
- Судебные реквизиты
- Проверка модельных фактов
- Воркеры и транспорт
- OCR и контекст
- Хранение и ревизии
- Парсинг ФССП
- Прикладные маршруты
- Конфигурация моделей
- Экспорт таблиц
- Локальный SMTP

## God Nodes (most connected - your core abstractions)
1. `create_app()` - 31 edges
2. `Store` - 27 edges
3. `CourtDocument` - 21 edges
4. `ExtractionResult` - 19 edges
5. `extract_fssp()` - 15 edges
6. `process_file()` - 14 edges
7. `Settings` - 13 edges
8. `extract_court()` - 13 edges
9. `extract_fssp_pdf()` - 13 edges
10. `PageText` - 12 edges

## Surprising Connections (you probably didn't know these)
- `create_app()` --uses--> `Settings`  [INFERRED]
  main.py → config.py
- `extract_fssp()` --uses--> `PageText`  [INFERRED]
  extraction/fssp.py → domain.py
- `extract_fssp_pdf()` --uses--> `PageText`  [INFERRED]
  extraction/fssp.py → domain.py
- `read_pdf()` --uses--> `PageText`  [INFERRED]
  pdf_reader.py → domain.py
- `process_file()` --uses--> `PageText`  [INFERRED]
  pipeline.py → domain.py

## Import Cycles
- None detected.

## Communities (13 total, 3 thin omitted)

### Community 0 - "API и интеграция"
Cohesion: 0.05
Nodes (43): aiosmtpd_controller, app_config, app_export, app_extraction_court, app_extraction_fssp, app_extraction_triage, app_mail, app_model (+35 more)

### Community 1 - "Судебные реквизиты"
Cohesion: 0.12
Nodes (34): collections, difflib, Evidence, ExtractedField, MarkerMatch, PageText, BaseModel, Shared extraction contracts. Values always retain their source evidence. (+26 more)

### Community 2 - "Проверка модельных фактов"
Cohesion: 0.09
Nodes (26): app_domain, app_model_client, app_prompting, app_review_policy, app_validation, datetime, Decimal, Explainable routing rules for the ten markers supplied with the case. Only the… (+18 more)

### Community 3 - "Воркеры и транспорт"
Cohesion: 0.12
Nodes (12): BaseSettings, Settings, MailService, ModelClient, ModelError, Exception, Public error code only: never retain provider bodies or credentials., Explicit small, billable probe. No actual documents are sent. (+4 more)

### Community 4 - "OCR и контекст"
Cohesion: 0.10
Nodes (22): dataclasses, functools, hashlib, page(), os, Path, Page-wise text-layer/OCR routing with a content-addressed local cache., MuPDF is not thread-safe; API previews and the worker share this lock. (+14 more)

### Community 5 - "Хранение и ревизии"
Cohesion: 0.20
Nodes (4): now(), Path, Store, summary()

### Community 6 - "Парсинг ФССП"
Cohesion: 0.22
Nodes (20): defusedxml, ExtractionResult, Issue, _address_details(), _date(), _debt_details(), extract_fssp(), extract_fssp_pdf() (+12 more)

### Community 7 - "Прикладные маршруты"
Cohesion: 0.11
Nodes (8): create_app(), correct(), document(), get_document(), original(), retry(), Exception, RevisionConflict

### Community 8 - "Конфигурация моделей"
Cohesion: 0.15
Nodes (10): Path, load_models(), ModelProfile, ModelRegistry, BaseModel, field_validator, Path, Fail explicitly on malformed configuration, without echoing input or… (+2 more)

### Community 9 - "Экспорт таблиц"
Cohesion: 0.20
Nodes (13): csv, export_csv_zip(), export_xlsx(), Exact task templates plus separate provenance and quality sheets., safe_cell(), tables(), io, export() (+5 more)

## Knowledge Gaps
- **3 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `create_app()` connect `Прикладные маршруты` to `API и интеграция`, `Судебные реквизиты`, `Воркеры и транспорт`, `OCR и контекст`, `Хранение и ревизии`, `Парсинг ФССП`, `Экспорт таблиц`?**
  _High betweenness centrality (0.201) - this node is a cross-community bridge._
- **Why does `Store` connect `Хранение и ревизии` to `API и интеграция`, `Воркеры и транспорт`, `Парсинг ФССП`, `Прикладные маршруты`?**
  _High betweenness centrality (0.137) - this node is a cross-community bridge._
- **Why does `ExtractionResult` connect `Парсинг ФССП` to `Судебные реквизиты`, `Проверка модельных фактов`, `Воркеры и транспорт`, `Хранение и ревизии`, `Прикладные маршруты`?**
  _High betweenness centrality (0.120) - this node is a cross-community bridge._
- **Are the 9 inferred relationships involving `create_app()` (e.g. with `lifespan()` and `Settings`) actually correct?**
  _`create_app()` has 9 INFERRED edges - model-reasoned connections that need verification._
- **Are the 4 inferred relationships involving `Store` (e.g. with `MailService` and `create_app()`) actually correct?**
  _`Store` has 4 INFERRED edges - model-reasoned connections that need verification._
- **Are the 5 inferred relationships involving `CourtDocument` (e.g. with `PageText` and `ExtractedField`) actually correct?**
  _`CourtDocument` has 5 INFERRED edges - model-reasoned connections that need verification._
- **Are the 14 inferred relationships involving `ExtractionResult` (e.g. with `_address_details()` and `_debt_details()`) actually correct?**
  _`ExtractionResult` has 14 INFERRED edges - model-reasoned connections that need verification._