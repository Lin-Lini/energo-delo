# Независимый OCR-пилот, 13 октября 2026

- [Интерпретация результатов](../../docs/independent-ocr-results-2026-10-13.md).
- [Сравнение страниц](comparison.html): метрики, страты, изображение и тексты всех движков.
- [Лист разметки](annotation-review.html): предварительные эталоны и экспорт независимой человеческой проверки.
- [Все метрики и предсказания](evaluation.json).
- `tesseract.zip`, `apple-vision.zip`, `easyocr.zip`: исходные неизменённые прогоны (манифест, предсказания, архив кода).
- `evaluator-source.zip`: версия оценщика, которой получен JSON.

HTML автономен, внешних скриптов и сетевых запросов нет. GitHub показывает исходник; скачайте файл и откройте браузером либо используйте локальный HTTP-сервер. Для переходов между файлами скачайте всю папку.

Распаковка и пересчёт из корня репозитория:

```bash
python -m zipfile -e artifacts/independent-ocr-2026-10-13/tesseract.zip tmp/ocr-replay
python -m zipfile -e artifacts/independent-ocr-2026-10-13/apple-vision.zip tmp/ocr-replay
python -m zipfile -e artifacts/independent-ocr-2026-10-13/easyocr.zip tmp/ocr-replay
uv run python scripts/ocr_benchmark.py evaluate --runs tmp/ocr-replay/tesseract tmp/ocr-replay/apple-vision tmp/ocr-replay/easyocr --output tmp/ocr-replay/evaluation
```

Повторная оценка не запускает OCR и не требует EasyOCR/Apple Vision. Для нового распознавания нужна [отдельная среда](../../docs/independent-ocr-guide.md). Предварительные эталоны находятся в [корпусе](../../data/benchmarks/vsrf-pilot-v1/README.md); их человеческая верификация ещё не выполнена. Исходные официальные PDF содержат опубликованные судом имена и реквизиты, поэтому набор сохраняется в приватном репозитории.
