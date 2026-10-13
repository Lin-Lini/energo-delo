"""Build a local inspection page from archived regional-scan experiment artifacts."""

import argparse
import html
import json
import shutil
from pathlib import Path


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def build(corpus, experiment, evaluation):
    report = read(evaluation / "evaluation.json")
    manifest = read(corpus / "manifest.json")
    labels = read(corpus / "annotations.json")
    asset = experiment / "previews"
    asset.mkdir(exist_ok=True)
    for page in manifest["pages"]:
        shutil.copyfile(corpus / "previews" / (page["id"] + ".png"), asset / (page["id"] + ".png"))
    runs = {}
    for path in (experiment / "ocr").iterdir():
        if (path / "predictions.jsonl").is_file():
            runs[path.name] = [
                json.loads(line) for line in (path / "predictions.jsonl").read_text().splitlines()
            ]
    data = {"report": report, "manifest": manifest, "labels": labels, "ocr": runs}
    encoded = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    page = """<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>ЭнергоДело · Сложные региональные сканы</title>
<style>
:root{font-family:system-ui,sans-serif;color:#18283c;background:#f3f5f7}body{margin:0}main{max-width:1450px;margin:auto;padding:28px}h1{font-size:30px;margin:10px 0}h2{font-size:20px;margin:28px 0 14px}p{line-height:1.6;max-width:1100px}.eyebrow{font-size:13px;font-weight:700;color:#356d70;letter-spacing:.1em}.note{background:#fff6db;border-left:4px solid #dfb650;padding:12px 18px;border-radius:4px}.grid{display:grid;grid-template-columns:repeat(4,1fr);gap:14px}.card,.panel{background:white;border:1px solid #dce2e8;border-radius:12px;padding:18px}.card strong{display:block;font-size:26px}.muted{color:#586a7d;font-size:14px}table{width:100%;border-collapse:collapse;background:white;font-size:14px}th,td{text-align:left;padding:11px;border-bottom:1px solid #e1e6ec;vertical-align:top}th{background:#eaf0f3}.scroll{overflow:auto}select,button{font:inherit;padding:9px 11px;border:1px solid #bbc8d5;border-radius:7px;background:white}label{display:inline-flex;flex-direction:column;gap:5px;font-size:13px;margin:0 12px 12px 0}.inspection{display:grid;grid-template-columns:1fr 1fr;gap:16px}.inspection img{width:100%;height:690px;object-fit:contain;background:#e9edf0}.inspection pre{height:655px;overflow:auto;white-space:pre-wrap;font-size:14px;line-height:1.65;margin:0;background:#fafcfd;padding:16px;border-radius:8px}.good{color:#147954}.bad{color:#b43b34}.warn{color:#947015}a{color:#166a92}td q{display:block;margin-top:5px;color:#586a7d;font-size:12px}details{margin:10px 0}summary{cursor:pointer}#sourceNote{min-height:36px}.footer{margin-top:28px;font-size:13px;color:#64748b}@media(max-width:850px){main{padding:16px}.grid{grid-template-columns:1fr 1fr}.inspection{grid-template-columns:1fr}.inspection img{height:auto}.inspection pre{height:450px}}
</style><main>
<div class="eyebrow">ЭНЕРГОДЕЛО / ИССЛЕДОВАНИЕ · 13.10.2026</div>
<h1>Сложные сканы из региональных судов</h1>
<p>Сравнение OCR и извлечения фактов на новых опубликованных копиях: печати, просвечивание, перекосы, повёрнутые развороты и пустой лист.</p>
<div class="grid"><div class="card"><strong>8</strong>дел из 8 судов</div><div class="card"><strong>51 → 18</strong>исходных → проверяемых страниц</div><div class="card"><strong>3 + OSD</strong>OCR и опыт с ориентацией</div><div class="card"><strong id="cost">—</strong>ProxyAPI, оценка по токенам</div></div>
<p class="note">Разметка проверена ассистентом по изображениям; независимая проверка человеком ещё нужна. Это небольшая выборка одного издателя. Полные страницы не транскрибированы: CER/WER не рассчитываются. Восьмикратное отсутствие основного долга проверяет ложные находки, но не качество распознавания реального долга.</p>
<h2>Распознавание и анализ — разные проверки</h2>
<div class="scroll"><table><thead><tr><th>Вариант OCR</th><th>Сохранены фрагменты</th><th>Найденные поля верны</th><th>Верное отсутствие</th><th>Воздержался</th><th>Ошибки</th></tr></thead><tbody id="summary"></tbody></table></div>
<p class="muted">20 контрольных упоминаний: номера дел, даты и суммы пошлины. Анализ: 28 заполненных и 12 отсутствующих значений, пять полей на дело. Ошибки и отказы остаются в знаменателе. Все правила исследовательские; рабочий конвейер приложения не переключён.</p>
<p class="note">EasyOCR + OSD — дополнительный опыт после просмотра основной оценки: два новых верных ответа, но также две ошибки интерпретации. Автопереключение не внедрено. Метрика фрагментов v2 учитывает примыкающее к году «г.»; первая оценка сохранена отдельно, тексты OCR и разметка не менялись.</p><h2>Источник и текст OCR</h2>
<label>Дело<select id="document"></select></label><label>Физическая страница<select id="page"></select></label><label>Распознаватель<select id="engine"></select></label>
<p id="sourceNote" class="muted"></p>
<div class="inspection"><div class="panel"><img id="scan" alt="Исходный скан выбранной страницы"></div><div class="panel"><pre id="ocrText"></pre></div></div>
<h2>Проверка пяти фактов</h2>
<label>Способ анализа<select id="method"></select></label>
<div class="scroll"><table><thead><tr><th>Поле</th><th>Разметка</th><th>Предсказание и цитата</th><th>Исход</th></tr></thead><tbody id="facts"></tbody></table></div>
<h2>ProxyAPI: два дела с максимальным расхождением OCR</h2>
<div class="scroll"><table><thead><tr><th>OCR на входе модели</th><th>Верно / всего</th><th>Отказы</th><th>Ошибки или сбои / не запускался</th></tr></thead><tbody id="paid"></tbody></table></div>
<p id="paidStatus" class="note"></p><p class="muted">Было запланировано по две версии OCR на выбранное дело. Выбор сделан без чтения разметки; это диагностическая подвыборка. Маскирование выполняется локально и не гарантирует полного удаления персональных данных. Повторных запросов нет; 30 ₽ — локальный лимит резервирования, не ограничение счёта провайдера.</p>
<details><summary>Ограничения и происхождение</summary><ul id="limits"></ul></details>
<p class="footer">Сохранены оригиналы PDF, ссылки, SHA-256, замороженный протокол, ответы OCR, исходники измеренного кода, запросы модели, оценки и стоимость. Для публикации статьи нужны независимая разметка и новая выборка после доработки правил.</p>
</main><script id="data" type="application/json">DATA</script><script>
const d=JSON.parse(document.getElementById('data').textContent), $=id=>document.getElementById(id);
const names={case_number:'Номер текущего дела',act_date:'Дата текущего акта',disposition:'Результат рассмотрения',awarded_fee_rub:'Присуждённая госпошлина, ₽',awarded_principal_rub:'Присуждённый основной долг, ₽'};
const outcomes={not_run:'Не запускался',correct_present:'Верно',correct_absence:'Верное отсутствие',abstained:'Воздержался',wrong:'Ошибка',false_positive:'Ложная находка',failed:'Сбой'};
const values={upheld:'Оставлено без изменения',partial_grant:'Удовлетворено частично',grant:'Удовлетворено',obligation_ordered:'Суд обязал совершить действие',deny:'Отказ'};
const show=v=>v===null?'—':(values[v]||String(v));
function cell(row,text,cls=''){const t=document.createElement('td');t.textContent=text;t.className=cls;row.appendChild(t);return t}
function option(sel,value,label){const o=document.createElement('option');o.value=value;o.textContent=label;sel.appendChild(o)}
for(const [engine,v] of Object.entries(d.report.ocr)){const r=document.createElement('tr'),c=d.report.analysis['rules:'+engine];cell(r,engine);cell(r,`${v.retained}/${v.total}`);cell(r,`${c.correct_present||0}/28`);cell(r,`${c.correct_absence||0}/12`);cell(r,c.abstained||0,'warn');cell(r,(c.wrong||0)+(c.false_positive||0)+(c.failed||0),'bad');$('summary').appendChild(r);option($('engine'),engine,engine)}
for(const doc of d.manifest.documents)option($('document'),doc.id,doc.court);
for(const method of Object.keys(d.report.analysis))option($('method'),method,method);
for(const [method,c] of Object.entries(d.report.analysis)){if(!method.startsWith('proxy-'))continue;const r=document.createElement('tr');cell(r,method);cell(r,`${(c.correct_present||0)+(c.correct_absence||0)}/${Object.values(c).reduce((a,b)=>a+b,0)}`);cell(r,c.abstained||0);cell(r,`${(c.wrong||0)+(c.false_positive||0)+(c.failed||0)} / ${c.not_run||0}`);$('paid').appendChild(r)}
const budget=d.report.api_budget;if(budget){const unknown=budget.reservations.some(r=>r.usage_unknown);$('cost').textContent=budget.estimated_usage_cost_rub.toFixed(2)+(unknown?' ₽ + ?':' ₽');$('paidStatus').textContent=`Отправлено ${budget.requests_sent} из ${budget.planned_requests} запросов. По полученным usage: ${budget.estimated_usage_cost_rub.toFixed(2)} ₽. Локально зарезервировано ${budget.reserved_rub.toFixed(2)} ₽.`+(unknown?' Один тайм-аут: его стоимость неизвестна. Платная серия остановлена без повторов; парное сравнение модели не завершено.':'');}
for(const txt of d.report.limitations){const li=document.createElement('li');li.textContent=txt;$('limits').appendChild(li)}
function facts(){const rows=d.report.rows.filter(r=>r.document_id===$('document').value&&r.method===$('method').value);$('facts').replaceChildren();for(const row of rows){const tr=document.createElement('tr');cell(tr,names[row.field]);cell(tr,show(row.gold.value));const p=cell(tr,show(row.prediction.value));if(row.prediction.quote){const q=document.createElement('q');q.textContent=`Стр. ${row.prediction.page}: ${row.prediction.quote}`;p.appendChild(q)}cell(tr,outcomes[row.outcome],row.outcome.startsWith('correct')?'good':row.outcome==='abstained'?'warn':'bad');$('facts').appendChild(tr)}if(!rows.length){const tr=document.createElement('tr');cell(tr,'Для этого дела платный вызов не выполнялся.');$('facts').appendChild(tr)}}
function scan(){const id=$('page').value,engine=$('engine').value,r=d.ocr[engine].find(p=>p.id===id);$('scan').src='previews/'+id+'.png';$('ocrText').textContent=(r?.orientation?`OSD: ${r.orientation.rotate}°, ${r.orientation.status}\n\n`:'')+(r?.text||'[Пустой текст OCR]')}
function documentChanged(){const doc=d.manifest.documents.find(x=>x.id===$('document').value);$('page').replaceChildren();for(const p of d.manifest.pages.filter(p=>p.document_id===doc.id))option($('page'),p.id,'Страница '+p.page);$('sourceNote').replaceChildren();const a=document.createElement('a');a.href=doc.card_url;a.target='_blank';a.rel='noreferrer';a.textContent='Официальная карточка источника';$('sourceNote').append(a,document.createTextNode(' · '+doc.defects.join(', ')+'. '+doc.note));scan();facts()}
$('document').addEventListener('change',documentChanged);$('page').addEventListener('change',scan);$('engine').addEventListener('change',scan);$('method').addEventListener('change',facts);documentChanged();
</script></html>""".replace("DATA", encoded)
    (experiment / "comparison.html").write_text(page, encoding="utf-8")
    # Static human-readable audit remains usable without JavaScript.
    lines = ["# Regional scan experiment", "", "Assistant labels; independent human review pending.", ""]
    for method, counts in report["analysis"].items():
        lines.append("- " + html.escape(method) + ": " + json.dumps(counts, ensure_ascii=False))
    (experiment / "summary.md").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--corpus", type=Path, required=True)
    p.add_argument("--experiment", type=Path, required=True)
    p.add_argument("--evaluation", type=Path, required=True)
    a = p.parse_args()
    build(a.corpus, a.experiment, a.evaluation)
