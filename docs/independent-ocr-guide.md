# Независимый корпус и сравнение OCR на Mac

Дата: 13 октября 2026 года. [Описание и источники корпуса](../data/benchmarks/vsrf-pilot-v1/README.md). [Протокол до распознавания](../data/benchmarks/vsrf-pilot-v1/protocol.json).

## Среда и модели

Пилот выполнен на Apple M4, 16 GiB RAM, macOS 26.5.2. Tesseract работает локально; EasyOCR 1.7.2 использует CPU и четыре потока PyTorch; Apple Vision использует системный backend accurate revision 3 с `ru-RU`, `en-US` и включённой языковой коррекцией. Веса Apple управляются операционной системой: их отдельный хеш недоступен, поэтому сохранены build macOS, код адаптера и хеш бинарника. Для Tesseract и EasyOCR записаны SHA-256 используемых весов.

Модель EasyOCR: CRAFT `craft_mlt_25k.pth` + кириллический распознаватель `cyrillic_g2.pth`. Код проекта опубликован под Apache-2.0; веса загружены из официальных GitHub Releases по ссылкам пакета. Сами веса в этот репозиторий не включены. Apple Vision — системный компонент macOS, не переносимый Linux OCR.

Официальные источники, проверенные при выборе:

- [EasyOCR README: языки, CPU, структура результатов](https://github.com/JaidedAI/EasyOCR).
- [Документация EasyOCR: decoder, canvas_size, paragraph и остальные параметры](https://www.jaided.ai/easyocr/documentation/).
- [Конфигурация моделей и URL весов EasyOCR](https://github.com/JaidedAI/EasyOCR/blob/v1.7.2/easyocr/config.py).
- [Apple VNRecognizeTextRequest](https://developer.apple.com/documentation/vision/vnrecognizetextrequest). Поддержка русского дополнительно проверена вызовом `supportedRecognitionLanguages()` на данном Mac.
- [Режимы сегментации Tesseract](https://tesseract-ocr.github.io/tessdoc/Command-Line-Usage.html).

Для сравнения не нужны API-ключи, платные запросы или отправка страниц в облако. ProxyAPI остаётся настроенным в прежнем стенде; эта серия целиком локальная и не расходует его баланс.

## Установка отдельно от приложения

Из корня репозитория:

```bash
uv venv tmp/research-independent/.venv --python 3.12
uv pip install --python tmp/research-independent/.venv/bin/python -r config/requirements-ocr-macos-arm64.txt
swiftc -O scripts/vision_ocr.swift -o tmp/research-independent/vision_ocr
```

Файл зависимостей фиксирует фактически установленную macOS arm64 среду пилота; это не универсальный lock для всех платформ. Основные `pyproject.toml` и `uv.lock` приложения не менялись.

Загрузить официальные веса EasyOCR один раз (порядка 100 MiB вместе с детектором):

```bash
tmp/research-independent/.venv/bin/python - <<'PY'
import easyocr
easyocr.Reader(['ru', 'en'], gpu=False,
               model_storage_directory='tmp/research-independent/models', verbose=False)
PY
```

Tesseract и языки `rus`, `eng` должны быть установлены отдельно, как для основного приложения. Сам benchmark отключает скачивание моделей EasyOCR: при отсутствующих весах останавливается до запуска серии.

## Прогон и оценка

Каждый движок получает только PNG страницы, отрендеренный MuPDF в 300 dpi, gray, без alpha. Скрытый текстовый слой PDF не передаётся в OCR. Сравниваются полностраничные транскрипции; повтор заголовка из продуктового конвейера отключён, поскольку повторённые строки нельзя считать частью эталонной транскрипции. Поэтому эта оценка не заменяет полную оценку реквизитов штатного `DocumentWorkflow`.

Команды выполняются последовательно, с новыми выходными каталогами:

```bash
tmp/research-independent/.venv/bin/python scripts/ocr_benchmark.py run --engine tesseract --output tmp/ocr-new/tesseract
tmp/research-independent/.venv/bin/python scripts/ocr_benchmark.py run --engine apple-vision --output tmp/ocr-new/apple-vision
tmp/research-independent/.venv/bin/python scripts/ocr_benchmark.py run --engine easyocr --output tmp/ocr-new/easyocr
tmp/research-independent/.venv/bin/python scripts/ocr_benchmark.py evaluate --runs tmp/ocr-new/tesseract tmp/ocr-new/apple-vision tmp/ocr-new/easyocr --output tmp/ocr-new/evaluation
python scripts/ocr_report.py --corpus data/benchmarks/vsrf-pilot-v1 --evaluation tmp/ocr-new/evaluation/evaluation.json --output tmp/ocr-new/evaluation/comparison.html
python scripts/annotation_review.py --corpus data/benchmarks/vsrf-pilot-v1 --output tmp/ocr-new/evaluation/annotation-review.html
```

Распознавание не открывает файлы разметки. Сначала сохраняются все 16 исходов, затем отдельная команда читает эталоны. Ошибка страницы сохраняется с пустым текстом и входит в знаменатель ошибок. Повреждение PDF, эталонов, результата или архива исходников блокирует сравнение. Разные хеши отрендеренных изображений запрещают парное сравнение. Прогон в уже существующий выходной каталог запрещён.

`predictions.jsonl` хранит текст, координаты строк/блоков в пикселях от левого верхнего угла, сырую уверенность движка, размеры растра и время. Порядок блоков сохранён таким, как его вернул движок. Уверенности разных моделей не калиброваны и напрямую не сравниваются.

## Метрики

Перед оценкой применяются Unicode NFKC, сведение пробельных последовательностей к одному пробелу, удаление мягкого переноса, унификация кавычек и длинного тире. Регистр, ё/е, цифры и латинские/кириллические омографы не исправляются. `№` при NFKC становится `No`, что симметрично применяется к гипотезе и эталону; при проверке наличия значения сохраняется граница исходного знака номера. Разрывы слов дефисом не угадываются.

- CER: точное расстояние Левенштейна между строками, делённое на длину эталона.
- WER: то же расстояние между токенами, разделёнными пробелом, с пунктуацией внутри токена.
- Compact CER: дополнительная оценка после удаления пробелов, чтобы видеть вклад сегментации.
- Digit error rate: расстояние между последовательностями всех цифр. Это диагностическая метрика; она не проверяет принадлежность суммы или даты нужному лицу.
- Micro: сумма ошибок / сумма единиц эталона. Macro: среднее показателей страниц. Страты сканов и текстовых PDF приводятся отдельно.
- Value retention: наличие 21 заранее размеченного непустого значения с игнорированием пробелов и проверкой границ. Это сохранность значений в OCR, а не правильность их извлечения или юридической роли. 43 состояния `absent` не превращаются в «правильные поля» и не увеличивают этот показатель.

Все показатели предварительны до человеческой проверки разметки. Небольшое число дел не позволяет надёжно оценить перенос на другие суды и сканеры. CER/WER могут превышать 100% при большом числе вставок; это не вероятность ошибки отдельного символа.

## Разметка человеком

Откройте локальный `annotation-review.html`. Каждая страница содержит изображение, транскрипцию, поля, статус и комментарий. Экспорт требует код разметчика и записывает SHA-256 исходной версии. HTML не изменяет репозиторий и не загружает данные в сеть; правки надо выгрузить до закрытия вкладки.

Два независимых экспортированных набора нужно сопоставить и разрешить разногласия. До этого в данных сохраняется `human_review: pending`. Не помечать проверку ассистентом как человеческую. Новую разметку фиксировать новой версией корпуса/протокола; текущий файл эталонов задним числом не менять.
