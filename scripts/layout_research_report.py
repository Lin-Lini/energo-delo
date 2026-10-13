"""Build a local, self-contained review page for the frozen layout experiments."""

import argparse
import json
import shutil
from pathlib import Path

from scan_layout_research import read, sha

HTML = r"""<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ЭнергоДело — структура страницы и надёжность анализа</title>
<style>
:root{font-family:system-ui,sans-serif;color:#192d36;background:#f0f3f4;font-size:15px}body{max-width:1440px;margin:auto;padding:26px}h1{font-size:30px;margin:8px 0}h2{font-size:20px}p{line-height:1.55}small,.muted{color:#53656d}a{color:#086c81}.bar,.card{background:white;border:1px solid #d2dfe4;border-radius:12px;padding:18px;margin:16px 0}.bar{display:flex;flex-wrap:wrap;gap:16px}label{display:flex;flex-direction:column;gap:6px}select{font:inherit;padding:8px;max-width:380px;border:1px solid #aabec7;border-radius:5px}.panes{display:grid;grid-template-columns:1fr 1fr;gap:18px}.panes .card{margin:0;min-width:0}img{width:100%;background:#fff;border:1px solid #e5ebee}pre{white-space:pre-wrap;word-break:break-word;line-height:1.5;font-family:ui-monospace,monospace;font-size:13px;max-height:780px;overflow:auto}table{border-collapse:collapse;width:100%;font-size:13px}th,td{text-align:left;padding:10px;border-bottom:1px solid #dbe5e8;vertical-align:top}td{overflow-wrap:anywhere}.scroll{overflow:auto}.ok{color:#12694d}.bad{color:#a32035}.uncertain{color:#815c0b}.notice{border-left:4px solid #2e8490;padding-left:14px}.crops{display:flex;gap:10px}.crops img{width:48%;object-fit:contain;align-self:start}.tag{font-size:12px;font-weight:600;color:#107182;letter-spacing:.08em}details{margin:14px 0}summary{cursor:pointer}@media(max-width:800px){.panes{grid-template-columns:1fr}body{padding:14px}h1{font-size:24px}}
</style>
<div class="tag">ЭНЕРГОДЕЛО / ИССЛЕДОВАНИЯ / 13.10.2026</div>
<h1>Когда порядок чтения меняет смысл</h1>
<p>Сравнение OCR целой страницы, перестановки блоков, распознавания половин и увеличения масштаба. Рядом — исходная страница, текст и проверка пяти фактов.</p>
<p class="notice">Прежние 8 дел используются для разработки. Новые 4 дела: два скана и два текстовых PDF, пропущенных через OCR; три новых суда и повторный Ачинск. Разметка ассистента, независимая проверка человеком впереди. Свежих разворотов и положительных примеров основного долга в этой серии нет. Платных вызовов: <b>0</b>.</p>
<div class="bar"><label>Набор<select id="dataset" aria-label="Набор"></select></label><label>Дело<select id="doc" aria-label="Дело"></select></label><label>OCR<select id="engine" aria-label="OCR"></select></label><label>Анализ<select id="method" aria-label="Анализ"><option>rules-v1</option><option selected>rules-v2</option></select></label><label>Физическая страница<select id="page" aria-label="Физическая страница"></select></label></div>
<div class="card"><h2 id="court"></h2><p id="provenance"></p><p id="note" class="muted"></p><div class="scroll"><table><thead><tr><th>Поле</th><th>Эталон</th><th>Предсказание</th><th>Итог</th><th>Цитата / страница</th></tr></thead><tbody id="fields"></tbody></table></div><details><summary>Диагностика и журнал нормализации</summary><pre id="diagnostics"></pre></details></div>
<div class="panes"><div class="card"><h2>Исходная физическая страница</h2><img id="scan" alt="Опубликованный судебный акт"><div id="crops" class="crops"></div></div><div class="card"><h2>Текст OCR</h2><p id="layout" class="muted"></p><pre id="text"></pre></div></div>
<div class="card"><h2>Все варианты на выбранном наборе</h2><p class="muted">Число полей, не процент символов. Правильный отказ при удалённом годе считается отдельно. Воздержание при читаемом значении — пропуск. Цитата необходима, но сама по себе не доказывает правильную роль даты или суммы.</p><div class="scroll"><table><thead><tr><th>Вариант</th><th>Значение верно</th><th>Отсутствие верно</th><th>Отказ по нечитаемому</th><th>Пропуск</th><th>Ошибка</th><th>Сбой</th></tr></thead><tbody id="totals"></tbody></table></div></div>
<p class="muted">Масштаб 4096 — дополнительный поисковый опыт на прежних делах. Время не сравнивается: локальные процессы выполнялись одновременно. Основное приложение не переключено на экспериментальные правила.</p>
<script id="payload" type="application/json">PAYLOAD</script><script>
const data=JSON.parse(document.querySelector('#payload').textContent),$=id=>document.getElementById(id);
const names={case_number:'Номер дела',act_date:'Дата акта',disposition:'Результат',awarded_fee_rub:'Пошлина, ₽',awarded_principal_rub:'Основной долг, ₽'};
const states={correct_present:'Верно',correct_absence:'Отсутствие верно',correct_abstention:'Правильный отказ',abstained:'Воздержание',wrong:'Ошибка',false_positive:'Ложное значение',failed:'Сбой OCR'};
function options(id,values){const old=$(id).value;$(id).replaceChildren(...values.map(([v,label])=>{const o=document.createElement('option');o.value=v;o.textContent=label;return o}));if(values.some(v=>v[0]===old))$(id).value=old}
function cell(row,value,cls){const c=document.createElement('td');c.textContent=value??'—';if(cls)c.className=cls;row.append(c)}
function current(){return data[$('dataset').value]}
function documentOptions(){const d=current();options('doc',d.documents.map(x=>[x.id,x.court]));options('engine',Object.keys(d.ocr).map(x=>[x,x]));pageOptions();totals()}
function pageOptions(){const d=current(),doc=d.documents.find(x=>x.id===$('doc').value);options('page',doc.selected_pages.map(x=>[String(x),String(x)]));draw()}
function totals(){const d=current();$('totals').replaceChildren();for(const [key,v]of Object.entries(d.evaluation.summary)){const r=document.createElement('tr');cell(r,key);for(const k of ['correct_present','correct_absence','correct_abstention','abstained'])cell(r,v[k]||0);cell(r,(v.wrong||0)+(v.false_positive||0));cell(r,v.failed||0);$('totals').append(r)}}
function draw(){const d=current(),id=$('doc').value,e=$('engine').value,m=$('method').value,n=Number($('page').value),doc=d.documents.find(x=>x.id===id),p=d.ocr[e].find(x=>x.document_id===id&&x.page===n);$('court').textContent=doc.court;$('note').textContent=doc.note;$('provenance').replaceChildren();const a=document.createElement('a');a.href=doc.card_url;a.textContent='Официальная публикация';a.target='_blank';a.rel='noreferrer';$('provenance').append(a,document.createTextNode(' · '+doc.stratum+' · '+doc.pages+' исходных страниц'));$('fields').replaceChildren();for(const f of d.evaluation.fields.filter(x=>x.document_id===id&&x.engine===e&&x.method===m)){const r=document.createElement('tr');cell(r,names[f.field]);cell(r,f.gold.value??f.gold.state);cell(r,f.prediction.value??f.prediction.state);cell(r,states[f.outcome]||f.outcome,f.outcome.startsWith('correct')?'ok':['wrong','false_positive','failed'].includes(f.outcome)?'bad':'uncertain');cell(r,(f.prediction.quote||'—')+(f.prediction.page?' / стр. '+f.prediction.page:''));$('fields').append(r)}const result=d.predictions.find(x=>x.document_id===id&&x.engine===e&&x.method===m);$('diagnostics').textContent=JSON.stringify({diagnostics:result.diagnostics,normalization:result.normalization_audit||[]},null,2);$('scan').src=doc.preview_root+'/'+p.id+'.png';$('text').textContent=p.text||'(пусто)';$('layout').textContent=p.layout?JSON.stringify(p.layout):p.scale_ablation?JSON.stringify(p.scale_ablation):'Исходный порядок движка';$('crops').replaceChildren();for(const path of p.crop_previews||[]){const im=document.createElement('img');im.src=path;im.alt='Логическая половина после автоматического поворота';$('crops').append(im)}}
options('dataset',Object.entries(data).map(([k,v])=>[k,v.title]));$('dataset').onchange=documentOptions;$('doc').onchange=pageOptions;for(const k of ['engine','method','page'])$(k).onchange=draw;documentOptions();
</script></html>"""


def build(root):
    data = {}
    for name, corpus, title in [
        ("development", Path("data/benchmarks/regional-hard-scans-v1"), "Разработка: прежние 8 дел"),
        ("fresh", Path("data/benchmarks/layout-transfer-v1"), "Перенос: новые 4 дела"),
    ]:
        analysis = root / name / "analysis"
        metadata = read(analysis / "manifest.json")
        docs = read(corpus / "manifest.json")["documents"]
        previews = root / "previews" / name
        shutil.copytree(corpus / "previews", previews, dirs_exist_ok=True)
        for doc in docs:
            doc["preview_root"] = str(previews.relative_to(root))
        ocr = {}
        for engine, info in metadata["runs"].items():
            run = Path(info["path"])
            if sha(run / "predictions.jsonl") != info["predictions_sha256"]:
                raise ValueError("OCR changed")
            rows = [json.loads(line) for line in (run / "predictions.jsonl").read_text().splitlines()]
            for row in rows:
                row["crop_previews"] = []
                for p in sorted((run / "previews").glob(row["id"] + "-region-*.png")):
                    target = root / "previews" / name / engine / p.name
                    target.parent.mkdir(exist_ok=True)
                    shutil.copyfile(p, target)
                    row["crop_previews"].append(str(target.relative_to(root)))
            ocr[engine] = rows
        data[name] = {
            "title": title,
            "documents": docs,
            "ocr": ocr,
            "predictions": read(analysis / "predictions.json"),
            "evaluation": read(root / name / "evaluation/evaluation.json"),
        }
    (root / "comparison.html").write_text(
        HTML.replace("PAYLOAD", json.dumps(data, ensure_ascii=False).replace("</", "<\\/")), encoding="utf-8"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    build(parser.parse_args().root)
