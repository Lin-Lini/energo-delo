# Архив эксперимента с номерами дел

[Результаты и ограничения](../../docs/case-ocr-results-2026-10-13.md), [интерактивный отчёт](comparison.html), [проверка разметки](annotation-review.html).

- `pilot-run.zip`: 16 ранее изученных страниц; `holdout-run.zip`: 8 новых при запуске страниц. Каждый содержит manifest, неизменяемые predictions.jsonl и снимок исходников source.zip.
- `*-evaluation/`: исходная оценка до исправления учёта сбоев.
- `*-evaluation-v2/`: актуальная оценка, где OCR-сбой не считается правильным отсутствием. В обоих настоящих запусках сбоев 0; прежние метрики и все постраничные исходы идентичны. В каждой папке собственный снимок оценщика и его хэш.
- `comparison.html`: полностью автономный отчёт с изображениями, фильтрами и исходным OCR; интернет не требуется.
- `annotation-review.html`: новая предварительная разметка только номеров; человеческая проверка pending. Экспорт не изменяет замороженные файлы.

Зависимости и сборка Apple-адаптера описаны в [инструкции OCR](../../docs/independent-ocr-guide.md). Команды ниже выполняются из корня репозитория Python-окружением с этими зависимостями. Пути вывода должны быть новыми.

```bash
mkdir -p tmp/case-replay/pilot tmp/case-replay/holdout
unzip artifacts/case-ocr-2026-10-13/pilot-run.zip -d tmp/case-replay/pilot
unzip artifacts/case-ocr-2026-10-13/holdout-run.zip -d tmp/case-replay/holdout
python scripts/case_ocr.py evaluate --corpus data/benchmarks/vsrf-pilot-v1 \
  --run tmp/case-replay/pilot --output tmp/case-replay/pilot-evaluation
python scripts/case_ocr.py evaluate --corpus data/benchmarks/vsrf-case-holdout-v1 \
  --run tmp/case-replay/holdout --output tmp/case-replay/holdout-evaluation
```

Для нового OCR по зафиксированному протоколу нужен снимок именно исходного runner: текущий файл включает последующую правку оценщика и поэтому не совпадает с хэшем протокола. Защиту от подмены не отключать. Исходники из обоих `source.zip` содержат одинаковые политики; corpus/protocol должны оставаться оригинальными.

```bash
unzip tmp/case-replay/holdout/source.zip -d tmp/case-replay/frozen-code
python tmp/case-replay/frozen-code/scripts/case_ocr.py run \
  --corpus data/benchmarks/vsrf-case-holdout-v1 \
  --vision-binary tmp/research-independent/vision_ocr \
  --output tmp/case-replay/new-holdout-run
```

Для просмотра:

```bash
python -m http.server 8819 --bind 127.0.0.1 --directory artifacts/case-ocr-2026-10-13
```

Открыть `http://127.0.0.1:8819/comparison.html`. OCR/просмотр не обращаются к ProxyAPI и не требуют ключа. Новые акты взяты с официального сайта ВС РФ и сохранены в приватном GitHub; имена/данные в оригиналах дополнительно не обезличивались. Это не полностью слепой тест и не готовый публичный датасет.
