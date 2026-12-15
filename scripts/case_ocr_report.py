"""Build a standalone, offline report for the case-number OCR experiment."""

import argparse
import base64
import html
import json
from pathlib import Path

NAMES = {
    "tesseract-page": "Tesseract: страница",
    "tesseract-heading": "Tesseract + повтор шапки",
    "tesseract-heading-canonical": "+ явная замена A → А",
    "selective-apple-crop": "+ Apple: спорная шапка",
    "selective-apple-page": "+ Apple: спорная страница",
    "apple-page-canonical": "Apple: все страницы + A → А",
}
OUTCOMES = {"correct": "Верно", "abstained": "Нужна проверка", "wrong": "Ошибка номера",
            "correct-absence": "Верное отсутствие", "false-positive": "Лишний номер", "failed": "Сбой OCR", "unscored": "Вне оценки"}


def read(path):
    return json.loads(path.read_text())


def esc(value):
    return html.escape(str(value), quote=True)


def build(groups, output):
    summaries, cards = [], []
    for key, corpus, run, evaluation in groups:
        report = read(evaluation / "evaluation.json")
        predictions = {p["id"]: p for p in map(json.loads, (run / "predictions.jsonl").read_text().splitlines())}
        labels = {p["id"]: p for p in read(corpus / "annotations.json")["pages"]}
        title = "Новые при запуске: 4 дела / 8 страниц" if key == "holdout" else "Ранее изученный пилот: 8 дел / 16 страниц"
        rows = []
        for name, summary in report["summary"].items():
            rows.append(f'<tr><th>{esc(NAMES[name])}</th><td>{summary["correct"]}/{summary["present"]}</td>'
                        f'<td>{summary["abstained"]}</td><td>{summary["wrong"]}</td>'
                        f'<td>{summary["false-positive"]}</td><td>{summary["failed"]}</td><td>{summary["apple_calls"]}</td>'
                        f'<td>{summary["seconds"]:.2f}</td></tr>')
        summaries.append(f'<section><h2>{title}</h2><div class="scroll"><table><thead><tr><th>Вариант</th>'
                         '<th>Верные номера</th><th>Отказы</th><th>Неверные номера</th><th>Лишние номера</th>'
                         '<th>Сбои</th><th>Вызовы Apple</th><th>OCR, с</th></tr></thead><tbody>' + ''.join(rows) + '</tbody></table></div></section>')
        for scored in report["pages"]:
            pid = scored["id"]
            row, label = predictions[pid], labels[pid]
            image = base64.b64encode((corpus / label["preview"]).read_bytes()).decode()
            expected = scored["expected"]["value"] or "отсутствует на странице"
            policy_rows, evidence = [], []
            for name, value in scored["policies"].items():
                bad = value["outcome"] not in {"correct", "correct-absence"}
                policy_rows.append(f'<tr class="{"bad" if bad else "ok"}"><th>{esc(NAMES[name])}</th>'
                                   f'<td>{esc(value["value"] or "—")}</td><td>{esc(OUTCOMES[value["outcome"]])}</td></tr>')
            seen = set()
            for policy, decision in row["policies"].items():
                for candidate in decision["candidates"]:
                    identity = (candidate["raw"], candidate["value"])
                    if identity in seen or not candidate["changes"]:
                        continue
                    seen.add(identity)
                    evidence.append(f'<li><code>{esc(candidate["raw"])}</code> → <code>{esc(candidate["value"])}</code>'
                                    f' <small>({esc(NAMES[policy])}; {esc("; ".join(candidate["changes"]))})</small></li>')
            evidence_html = '<ul>' + ''.join(evidence) + '</ul>' if evidence else '<p>Преобразований кандидатов нет.</p>'
            observations = []
            for name, value in row["observations"].items():
                text = '\n'.join(line['text'] for line in value['lines'])
                observations.append(f'<details><summary>{esc(name)} · {value["seconds"]:.2f} с</summary><pre>{esc(text)}</pre></details>')
            overlay = '<div class="crop"><span>Область повтора: верхние 35%</span></div>' if row["page"] == 1 else ''
            failing = any(v["outcome"] in {"wrong", "false-positive", "abstained", "failed"} for v in scored["policies"].values())
            cards.append(f'<article data-group="{key}" data-trigger="{int(row["trigger"])}" data-error="{int(failing)}">'
                         f'<h2>{esc(pid)}</h2><p>Эталон: <strong>{esc(expected)}</strong> · {esc(scored["stratum"])}'
                         f' · повтор Apple: <strong>{"да" if row["trigger"] else "нет"}</strong></p><div class="grid">'
                         f'<div class="page"><img alt="Оригинал {esc(pid)}" src="data:image/png;base64,{image}">{overlay}</div>'
                         '<div><table><tbody>' + ''.join(policy_rows) + '</tbody></table><h3>Журнал изменений</h3>' + evidence_html +
                         '<h3>Исходное распознавание</h3>' + ''.join(observations) + '</div></div></article>')
    document = '''<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Номера дел: повторное OCR · ЭнергоДело</title><style>
body{font:16px/1.5 system-ui;color:#183047;background:#f4f6f8;margin:24px}main{max-width:1450px;margin:auto}
h1{font-size:30px;line-height:1.2}h2{font-size:21px}h3{font-size:17px}section,article{background:white;border:1px solid #ced8df;border-radius:12px;padding:22px;margin:24px 0}
table{border-collapse:collapse;width:100%;font-size:14px}th,td{text-align:left;padding:10px;border-bottom:1px solid #dde4e9}th{font-weight:500}
.grid{display:grid;grid-template-columns:42% 1fr;gap:24px}.page{position:relative;align-self:start}.page img{width:100%;display:block}.crop{position:absolute;inset:0 0 auto;height:35%;border:2px dashed #2c799f;box-sizing:border-box;pointer-events:none}.crop span{font-size:11px;color:#176085;background:#e8f7ff;padding:3px}
.bad{background:#fff3e4}.ok{background:#f2f9f5}code{font-size:13px}small{color:#526674}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:13px/1.5 monospace;background:#f2f4f6;padding:12px}details{margin:12px 0}select{font:inherit;padding:8px}label{margin-right:18px;display:inline-block}.scroll{overflow:auto}[hidden]{display:none!important}
@media(max-width:900px){body{margin:12px}.grid{grid-template-columns:1fr}section,article{padding:14px}h1{font-size:25px}}
</style><main><h1>Номера дел: где достаточно перечитать шапку</h1>
<p>Шесть вариантов, два отдельных набора. Все исходные строки и замены сохранены; цифры автоматически не исправляются.
Повтор включается по отсутствию или конфликту кандидатов на первой странице. Конфликт двух корректных по формату номеров остаётся на проверку.</p>
<p><strong>Предварительное исследование.</strong> Разметка сверена ассистентом, человеческая проверка ещё не выполнена.
Автор правил видел исходники при подготовке; это не полностью слепой тест. Новые 4 дела теперь также раскрыты для анализа. Это малая выборка одного суда; результаты не являются оценкой всей системы.</p>
<p>Время — сумма наблюдавшихся OCR-вызовов без рендеринга и инициализации. Для выборочных вариантов учтены только нужные вызовы;
полностраничный Apple дополнительно запускался для сравнения. Это не изолированный тест производительности. Платных API-вызовов: 0.</p>''' + ''.join(summaries) + '''
<section><h2>Разбор страниц</h2><label>Набор <select id="group"><option value="holdout">Новые 4 дела</option><option value="pilot">Предыдущий пилот</option><option value="all">Все 12 дел</option></select></label>
<label>Показать <select id="mode"><option value="all">Все страницы</option><option value="trigger">С повтором Apple</option><option value="error">Ошибки / отказы хотя бы одного варианта</option></select></label><p id="count" role="status"></p></section>''' + ''.join(cards) + '''
<script>function filter(){let count=0;const group=document.querySelector('#group').value,mode=document.querySelector('#mode').value;
document.querySelectorAll('article').forEach(a=>{a.hidden=!((group==='all'||a.dataset.group===group)&&(mode==='all'||a.dataset[mode]==='1'));if(!a.hidden)count++;});document.querySelector('#count').textContent='Показано страниц: '+count;}
document.querySelectorAll('select').forEach(s=>s.addEventListener('change',filter));filter();</script></main></html>'''
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(document, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pilot-corpus", type=Path, required=True)
    parser.add_argument("--pilot-run", type=Path, required=True)
    parser.add_argument("--pilot-evaluation", type=Path, required=True)
    parser.add_argument("--holdout-corpus", type=Path, required=True)
    parser.add_argument("--holdout-run", type=Path, required=True)
    parser.add_argument("--holdout-evaluation", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    build([("holdout", args.holdout_corpus, args.holdout_run, args.holdout_evaluation),
           ("pilot", args.pilot_corpus, args.pilot_run, args.pilot_evaluation)], args.output)
