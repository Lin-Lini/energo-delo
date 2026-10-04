# Реестр отчётов и результатов

Сверено 04.10.2026 после MR №3. Отчёты ниже описывают разные версии. Дата одинакова у нескольких прогонов, поэтому ориентируйтесь на профиль, scope и версию внутри файла. Исторические результаты не заменяют проверку нового промпта или модели.

## Текущая функциональная приёмка

| Материал | Что подтверждает |
| --- | --- |
| [documentation-verification.json](../artifacts/documentation-verification.json) | Повторная проверка при актуализации README: 285 тестов, Ruff, ссылки/конфиги, живые MCP/A2A и локальный копилот; не новая оценка accuracy |
| [product-workflow-verification.json](../artifacts/product-workflow-verification.json) | Последняя приёмка: 285 тестов, Ruff, Docker healthy; очередь SMTP, задания, связи, API-роли; полный локальный корпус 76 документов, 11 SMTP-писем, неизменные вложения, отсутствие дублей |
| [product-workflow.md](product-workflow.md) | Реализованные новые backend API и их ограничения; новые UI-экраны отдельно |
| [smtp-config-verification.json](../artifacts/smtp-config-verification.json) | Предыдущий этап: 266 тестов, TOML, SMTP/TLS, альтернативный порт и сохранность рабочего реестра |
| [case-compliance.md](case-compliance.md) | Матрица требований оригинального кейса и незакрытые вопросы |
| [case-compliance.json](../artifacts/case-compliance.json) | Предыдущая приёмка: 241 тест, материалы, локальный полный прогон и отдельная проверка крупного Qwen |

Количество тестов разных этапов не суммируется. Успешная обработка всех файлов не означает, что все поля распознаны правильно. Локальная SMTP-доставка подтверждает транспорт демо, а не получение реальным сотрудником через внешний сервис.

## Качество извлечения

| Материал | Профиль / смысл |
| --- | --- |
| [evaluation.json](../artifacts/evaluation.json), [results.json](../artifacts/results.json) | Зафиксированный локальный baseline и полный набор значений/несовпадений |
| [evaluation-gpt-oss.json](../artifacts/evaluation-gpt-oss.json), [results-gpt-oss.json](../artifacts/results-gpt-oss.json) | Исторический gpt-oss-120b; версия контекста/промпта указана в артефактах |
| [evaluation-qwen.json](../artifacts/evaluation-qwen.json), [results-qwen.json](../artifacts/results-qwen.json) | Исторический Qwen3.6 35B-A3B, не текущий 122B |
| [model-comparison.md](model-comparison.md), [model-comparison.json](../artifacts/model-comparison.json) | Сравнение соответствующих завершённых прогонов и ограничения выводов |
| [evaluation-method.md](evaluation-method.md) | Состав корпуса, нормализация, пустые эталоны, подсчёт ошибок и риск подгонки |
| [court-data-audit.md](court-data-audit.md), [xml-triage-audit.md](xml-triage-audit.md) | Разбор полей, XML, юридических маркеров и дефектов данных |

Baseline: 405/436 непустых судебных полей и 436/438 XML после описанной нормализации. Учебный корпус открыт при разработке, независимого holdout нет. Обучение/fine-tuning не выполнялось, но правила и промпты могли подстроиться под development set.

**Полного завершённого сравнительного отчёта для текущего Qwen122B и альтернативного 397B нет.** Прерванные прогоны не используются для рейтинга. Реальные preflight/сквозные запросы подтверждают подключение, а не прирост accuracy. Детали остановки сохранены в [журнале экспериментов](experiment-journal.md).

## Архитектура, промпты и продуктовый выбор

- [runtime-architecture.md](runtime-architecture.md): фактические компоненты, контракты, отказы и границы текущей системы.
- [experiment-journal.md](experiment-journal.md): гипотезы, альтернативы, причины выбора, измерения и неудачные исходы.
- [architecture-configurations.json](../artifacts/architecture-configurations.json): измеренные конфигурации архитектуры.
- [experiments-20261004/report.json](../artifacts/experiments-20261004/report.json), [experiments-grouped-20261004/report.json](../artifacts/experiments-grouped-20261004/report.json): отдельные эксперименты; приложенный code snapshot относится к конкретному прогону.
- [prompting.md](prompting.md), [qwen-prompt-review.json](../artifacts/qwen-prompt-review.json): структурированные контракты и отдельное обсуждение адаптации промпта моделью.
- [agent-architecture.md](agent-architecture.md), [architecture-review.md](architecture-review.md): оценка workflow, ограниченных ролей и свободного planner.
- [production-architecture.md](production-architecture.md): целевой план внедрения, не список уже готовых функций.

Исторические решения по интерфейсу и снимки описаны в журнале и [verification-report.md](verification-report.md). Новые backend-функции требуют отдельной адаптации фронтенда; исторические UI-проверки не подтверждают ещё не созданные экраны заданий и входа.

## Копилот, протоколы и безопасность

- [copilot-and-protocols.md](copilot-and-protocols.md): возможности и способы подключения MCP/A2A.
- [agent-interface-check.json](../artifacts/agent-interface-check.json): опубликованная проверка живых MCP/A2A, авторизации и неизменности документа.
- [copilot-model-run-ledger.json](../artifacts/copilot-model-run-ledger.json): все шесть диагностических вызовов прежней версии, один принятый ответ и пять fallback; это не рейтинг стабильности текущего профиля.
- [copilot-model-accepted.json](../artifacts/copilot-model-accepted.json): отдельный принятый ответ с источниками.
- [privacy-agent.md](privacy-agent.md), [security-review.md](security-review.md): устройство маскирования, проверки и ограничения. Реальный PII recall не измерен.
- [user-scenario-audit.md](user-scenario-audit.md), [user-scenario-verification.json](../artifacts/user-scenario-verification.json): историческая приёмка 237 тестов; новые процессы проверены позднейшим отчётом.

## Полученные файлы и воспроизведение

Образцы: [XLSX](../artifacts/energo-delo.xlsx), [CSV ZIP](../artifacts/energo-delo-csv.zip), [демонстрационные EML](../artifacts/mail). Входные материалы — `data/raw/` и `data/legal_acts/`. Новые прогоны сохраняйте в `tmp/verification/` или отдельный новый каталог: не переписывайте исторические доказательства.

Команды локальной проверки, отдельной оценки модели и проверки MCP/A2A приведены в [README](../README.md). Новый сырой лог не автоматически становится опубликованным отчётом: после просмотра в репозиторий добавляется проверенная сводка с профилем, scope, результатами и ограничениями.

Незакрытые проверки: внешнее получение письма сотрудником, завершённая оценка текущего крупного Qwen, независимый корпус, реальная модель Яндекса перед финалом. Промышленный пилот дополнительно требует OIDC, ACL, tenant boundaries и испытаний распределённой инфраструктуры.
