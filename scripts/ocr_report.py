"""Offline page-by-page report for an independent OCR evaluation."""

import argparse
import base64
import html
import json
from pathlib import Path


def percent(value):
    return "—" if value is None else f"{value * 100:.2f}%"


def table(engines, stratum=None):
    rows = []
    for name, engine in engines.items():
        score = engine["summary"] if stratum is None else engine["strata"][stratum]
        retained = score["value_retention"]
        rows.append(f'''<tr><th>{html.escape(name)}</th><td>{score['pages']}</td>
<td>{percent(score['cer']['micro'])}</td><td>{percent(score['wer']['micro'])}</td>
<td>{percent(score['compact_cer']['micro'])}</td><td>{percent(score['digit_error_rate']['micro'])}</td>
<td>{retained['retained']}/{retained['total']}</td><td>{score['seconds']:.1f} с</td><td>{score['failed']}</td></tr>''')
    return '''<div class="scroll"><table><thead><tr><th>Движок</th><th>Страниц</th><th>CER ↓</th>
<th>WER ↓</th><th>CER без пробелов ↓</th><th>Ошибки цифр ↓</th><th>Значения</th><th>Время</th>
<th>Сбоев</th></tr></thead><tbody>''' + "".join(rows) + "</tbody></table></div>"


def build(corpus, evaluation, output):
    report = json.loads(evaluation.read_text())
    annotation = json.loads((corpus / "annotations.json").read_text())
    manifest = json.loads((corpus / "manifest.json").read_text())
    counts = (f"{len(manifest['documents'])} дел · {len(manifest['pages'])} выбранных страниц из "
              f"{sum(d['pages'] for d in manifest['documents'])}")
    labels = {p["id"]: p for p in annotation["pages"]}
    engines = report["engines"]
    rows = {name: {p["id"]: p for p in engine["pages"]} for name, engine in engines.items()}
    pages = []
    for pid, label in labels.items():
        reference = (corpus / label["reference"]).read_text()
        image = base64.b64encode((corpus / label["preview"]).read_bytes()).decode()
        cards = [f'<section><h3>Предварительный эталон</h3><pre>{html.escape(reference)}</pre></section>']
        stratum = next(iter(rows.values()))[pid]["stratum"]
        for name, predictions in rows.items():
            page = predictions[pid]
            values = " · ".join(f"{f['field']}: {'✓' if f['retained'] else '✗'} {f['surface']}"
                                for f in page["fields"] if f["state"] == "present")
            cards.append(f'''<section><h3>{html.escape(name)}</h3>
<p>CER {percent(page['metrics']['cer']['rate'])} · WER {percent(page['metrics']['wer']['rate'])}
 · {page['seconds']:.2f} с</p><p>{html.escape(values or 'Размеченных непустых значений нет')}</p>
<pre>{html.escape(page.get('error') or page['text'])}</pre></section>''')
        pages.append(f'''<details class="page" data-stratum="{html.escape(stratum)}"><summary>
{html.escape(pid)} · {html.escape(stratum)}</summary><div class="page-grid">
<img loading="lazy" alt="Исходная страница" src="data:image/png;base64,{image}">
<div class="texts">{''.join(cards)}</div></div></details>''')
    sections = "".join(f"<h2>{html.escape(s)}</h2>" + table(engines, s)
                       for s in sorted(next(iter(engines.values()))["strata"]))
    document = '''<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Независимый OCR-пилот · ЭнергоДело</title>
<style>body{font:16px/1.5 system-ui;background:#f4f6f9;color:#192a3d;margin:24px}main{max-width:1450px;margin:auto}
h1{font-size:32px;line-height:1.2}h2{margin-top:32px}.note{border-left:4px solid #bc8127;padding:14px;background:#fff7e9}
table{border-collapse:collapse;width:100%;min-width:850px;background:white}th,td{padding:12px;text-align:left;border-bottom:1px solid #d4dce6}
.scroll{overflow:auto}th{font-weight:600}details{margin:14px 0;background:white;border:1px solid #c9d3e0;border-radius:8px}
summary{cursor:pointer;padding:16px;font-weight:600}.page-grid{display:grid;grid-template-columns:40% 1fr;gap:20px;padding:16px}
img{width:100%;height:auto;align-self:start}.texts{min-width:0}section{border-bottom:1px solid #ddd;padding:0 10px 18px}
pre{font:14px/1.5 monospace;white-space:pre-wrap;overflow-wrap:anywhere;max-height:400px;overflow:auto;background:#f5f7fa;padding:14px}
select{font:inherit;padding:8px}a{color:#14579a}@media(max-width:800px){body{margin:12px}.page-grid{grid-template-columns:1fr}h1{font-size:26px}}
</style><main><p>ЭНЕРГОДЕЛО · 13 ОКТЯБРЯ 2026</p><h1>Три OCR на новых судебных документах</h1>
<p>PAGE_COUNTS · одинаковые изображения 300 dpi · только локальные вычисления</p>
<p class="note">Предварительная оценка: эталоны сверены ассистентом с изображениями, человеческая проверка ожидается.
Опубликованные сканы и принудительно распознанные текстовые PDF показаны отдельно.
Выборка из одного суда не представляет все судебные документы.</p><h2>Все выбранные страницы</h2>''' + table(engines) + sections + '''
<p>CER/WER — число операций редактирования, делённое на число символов/слов эталона; меньше лучше.
Это micro-метрики: длинные страницы весят больше. Ошибки цифр оценивают последовательность цифр, не юридический смысл.
«Значения» — присутствие заранее размеченных непустых значений в OCR-тексте, не точность извлечения полей.
Время включает рендеринг и OCR; загрузка модели исключена. Каждый движок запускался один раз.</p>
<p><a href="evaluation.json">Полный JSON с macro-метриками и версиями</a> ·
<a href="annotation-review.html">Проверить разметку</a></p>
<h2>Страницы и распознанный текст</h2><label>Показать <select id="stratum">
<option value="all">Все страницы</option><option value="published-scan">Опубликованные сканы</option>
<option value="born-digital-forced-ocr">Текстовые PDF через OCR</option></select></label>
<p id="count"></p>''' + "".join(pages) + '''<script>
function filter(){let count=0;const selected=document.querySelector('#stratum').value;
document.querySelectorAll('.page').forEach(p=>{p.hidden=selected!=='all'&&p.dataset.stratum!==selected;if(!p.hidden)count++;});
document.querySelector('#count').textContent='Показано страниц: '+count+'. Таблицы выше сохраняют свои указанные выборки.';}
document.querySelector('#stratum').addEventListener('change',filter);filter();</script></main></html>'''
    document = document.replace("PAGE_COUNTS", counts)
    # Trim display-only trailing spaces; raw predictions remain unchanged in JSON.
    document = "\n".join(line.rstrip() for line in document.splitlines()) + "\n"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(document, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--evaluation", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    build(args.corpus, args.evaluation, args.output)
