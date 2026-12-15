"""Self-contained, escaped HTML reports. No external assets or document execution."""

import html
from pathlib import Path


def esc(value):
    return html.escape("—" if value is None else str(value), quote=True)


def write_comparison_html(path: Path, report: dict):
    labels = {"fixed": "Исправлено", "regressed": "Регрессия", "changed": "Изменено"}
    rows = []
    for change in report["changes"]:
        before, after = change["before"], change["after"]
        rows.append(
            f'<tr data-kind="{esc(change["transition"])}">'
            f'<td><span class="tag {esc(change["transition"])}">{labels[change["transition"]]}</span>'
            f"<br>{'Критическое поле' if change['critical'] else ''}</td>"
            f"<td>{esc(change['file'])}<br><strong>{esc(change['field'])}</strong></td>"
            f"<td>{esc(change['expected'])}</td><td>{esc(before['actual'])}"
            f"<br><small>Статус: {esc(before['status'])}</small></td>"
            f"<td>{esc(after['actual'])}<br><small>Статус: {esc(after['status'])}</small></td><td>"
            f"<details><summary>До · стр. {esc(before['evidence'].get('page'))}</summary>"
            f"{esc(before['evidence'].get('quote'))}</details>"
            f"<details><summary>После · стр. {esc(after['evidence'].get('page'))}</summary>"
            f"{esc(after['evidence'].get('quote'))}</details></td></tr>"
        )
    metrics = []
    for group, before in report["groups"]["before"].items():
        after = report["groups"]["after"][group]
        for metric, label in (
            ("nonempty_accuracy", "Полнота непустых"),
            ("populated_precision", "Точность заполненных"),
            ("missing_expected", "Пропуски"),
            ("unexpected_populated", "Лишние заполнения"),
        ):

            def value(v):
                return f"{v:.2%}" if isinstance(v, float) else esc(v)

            metrics.append(
                f"<tr><td>{esc(group)}</td><td>{label}</td>"
                f"<td>{value(before[metric])}</td><td>{value(after[metric])}</td></tr>"
            )
    documents = [
        f"<li><strong>{esc(d['file'])}</strong>: "
        f"{esc(', '.join(d['changed_outputs']) or 'изменился текст / исход обработки')}; "
        f"до: {esc(d['before_error'])}; после: {esc(d['after_error'])}</li>"
        for d in report["document_changes"]
    ]
    summary = report["summary"]
    content = """<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ЭнергоДело — сравнение экспериментов</title>
<style>
:root{font-family:system-ui,sans-serif;color:#14283e;background:#f4f7fb}
body{max-width:1420px;margin:32px auto;padding:0 24px}h1{letter-spacing:-.035em;font-size:34px}
p{line-height:1.6}.sub{color:#536579}.cards{display:flex;gap:16px;flex-wrap:wrap;margin:24px 0}
.card{background:white;padding:20px 28px;border-radius:12px;border:1px solid #dce4ed;min-width:135px}
.card strong{display:block;font-size:30px}.scroll{overflow:auto;background:white;border-radius:10px;
border:1px solid #dce4ed;margin:16px 0 28px}table{border-collapse:collapse;width:100%;min-width:600px;text-align:left}
#changes{min-width:1060px}
td,th{padding:12px;vertical-align:top;border-bottom:1px solid #e2e8f0;max-width:340px;overflow-wrap:anywhere}
th{background:#eaf0f7;font-size:13px}td{font-size:14px;line-height:1.5}details{margin:4px 0}summary{cursor:pointer}
.tag{display:inline-block;padding:2px 8px;border-radius:5px;font-weight:600}.fixed{background:#d8f1e4}
.regressed{background:#ffe0dd}.changed{background:#e8ebf2}select,input{padding:10px;border:1px solid #b9c7d6;
border-radius:6px;font:inherit;margin:6px 8px 6px 0}input{min-width:240px}li{margin-bottom:10px}
.note{background:#e9eff7;border-left:4px solid #54779c;padding:12px 16px}label{font-size:14px}
</style><body><p class="sub">ЭНЕРГОДЕЛО / ИССЛЕДОВАНИЯ</p><h1>Сравнение двух прогонов</h1>
"""
    content += f"<p>{esc(report['before']['profile'])} → {esc(report['after']['profile'])} · "
    content += f'{report["documents"]} документов · одинаковые входы и эталоны</p><div class="cards">'
    for key, label in (
        ("fixed", "Исправлено полей"),
        ("regressed", "Регрессий"),
        ("critical_regressions", "Критических регрессий"),
        ("changed", "Других изменений"),
    ):
        content += f'<div class="card"><strong>{summary[key]}</strong>{label}</div>'
    content += '</div><p class="note">Разработческий корпус, использованный при создании правил. '
    content += "Эти результаты не являются независимой оценкой. Улучшения определены по текущему эталону; "
    content += "расхождения требуют проверки по оригиналу.</p><h2>Качество полей</h2>"
    content += '<div class="scroll"><table><thead><tr><th>Набор</th><th>Метрика</th><th>До</th>'
    content += "<th>После</th></tr></thead><tbody>" + "".join(metrics) + "</tbody></table></div>"
    content += '<h2>Изменения полей</h2><label>Показать <select id="kind"><option value="all">Все</option>'
    content += '<option value="regressed">Регрессии</option><option value="fixed">Исправления</option>'
    content += '<option value="changed">Другие изменения</option></select></label>'
    content += '<label>Поиск <input id="query" placeholder="Документ или поле"></label>'
    content += '<p id="count" aria-live="polite"></p><div class="scroll"><table id="changes"><thead><tr>'
    content += "<th>Результат</th><th>Документ / поле</th><th>Эталон</th><th>До</th><th>После</th>"
    content += "<th>Источники</th></tr></thead><tbody>" + "".join(rows) + "</tbody></table></div>"
    content += "<h2>Изменения текста, классификации и событий</h2><ul>"
    content += "".join(documents) or "<li>Изменений нет</li>"
    content += "</ul><h2>Обработка</h2><p>"
    for side, label in (("before", "До"), ("after", "После")):
        inference = report["inference"][side]
        content += f"{label}: {inference['succeeded']} успешно, {inference['failed']} ошибок; "
        content += f"{inference['seconds']} с. "
        if "model_failures" in inference:
            content += f"Отказов модели: {inference['model_failures']}; локальный fallback включён в оценку. "
        if "model_not_sent" in inference:
            content += f"Запросов не отправлено из-за ограничений: {inference['model_not_sent']}. "
    content += "Это одиночные прогоны с зафиксированным состоянием кеша, не рейтинг скорости.</p>"
    content += """<script>
const kind=document.getElementById('kind'),query=document.getElementById('query');
function filter(){let visible=0;const rows=[...document.querySelectorAll('#changes tbody tr')];
for(const row of rows){row.hidden=!(kind.value==='all'||row.dataset.kind===kind.value)||
!row.textContent.toLocaleLowerCase().includes(query.value.toLocaleLowerCase());if(!row.hidden)visible++;}
document.getElementById('count').textContent=`Показано ${visible} из ${rows.length} изменений`;}
kind.addEventListener('change',filter);query.addEventListener('input',filter);filter();
</script></body></html>"""
    path.write_text(content, encoding="utf-8")
