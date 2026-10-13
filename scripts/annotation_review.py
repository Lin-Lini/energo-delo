"""Build an offline annotation review sheet; exports revisions without changing frozen gold."""

import argparse
import base64
import hashlib
import html
import json
from pathlib import Path


def build(corpus, output):
    manifest = json.loads((corpus / "manifest.json").read_text())
    annotation = json.loads((corpus / "annotations.json").read_text())
    field_only = json.loads((corpus / "protocol.json").read_text()).get("annotation_scope") == "case-field-only"
    reference_title = "Проверенная выдержка (эталон только поля)" if field_only else "Транскрипция"
    count_text = f"{len(manifest['pages'])} страниц · {len(manifest['documents'])} дел"
    base = {"corpus_sha256": hashlib.sha256((corpus / "manifest.json").read_bytes()).hexdigest(),
            "annotations_sha256": hashlib.sha256((corpus / "annotations.json").read_bytes()).hexdigest(),
            "annotation_version": annotation["version"]}
    labels = {p["id"]: p for p in annotation["pages"]}
    sections = []
    for page in manifest["pages"]:
        label = labels[page["id"]]
        image = base64.b64encode((corpus / label["preview"]).read_bytes()).decode()
        text = (corpus / label["reference"]).read_text()
        sections.append(f'''<article data-id="{html.escape(page['id'], quote=True)}">
<h2>{html.escape(page['id'])} · {html.escape(page['stratum'])}</h2>
<div class="grid"><img alt="Оригинальная страница" src="data:image/png;base64,{image}">
<div><label>{reference_title}<textarea class="transcript" spellcheck="false">{html.escape(text)}</textarea></label>
<label>Поля: JSON с состояниями present / absent / unreadable / ambiguous
<textarea class="fields" spellcheck="false">{html.escape(json.dumps(label['fields'], ensure_ascii=False, indent=2))}</textarea></label>
<label>Результат проверки<select><option value="pending">Не проверено человеком</option>
<option value="reviewed">Проверено, исправления внесены</option><option value="ambiguous">Есть неясные места</option></select></label>
<label>Комментарий<textarea class="note"></textarea></label></div></div></article>''')
    document = '''<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Проверка разметки · ЭнергоДело</title>
<style>body{font:16px system-ui;background:#f5f6f8;color:#17263a;margin:24px}main{max-width:1500px;margin:auto}
h1{font-size:28px}article{background:white;padding:20px;margin:24px 0;border:1px solid #ccd3dd;border-radius:12px}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:24px}img{width:100%;height:auto;align-self:start}
label{display:block;margin:12px 0}textarea{display:block;width:100%;box-sizing:border-box;font:14px/1.5 monospace;padding:12px}
.transcript{height:650px}.fields{height:200px}.note{height:75px}input,select,button{font:inherit;padding:8px}
button{background:#173b61;color:white;border:0;border-radius:6px}#status{margin:12px 0}
@media(max-width:850px){.grid{grid-template-columns:1fr}body{margin:12px}.transcript{height:400px}}</style>
<main><h1>Проверка предварительной разметки</h1>
<p>PAGE_COUNTS · PDF слева, транскрипция и поля справа. Текущую разметку сверил ассистент;
человеческая проверка не выполнена. Сохраняйте опечатки оригинала; не восстанавливайте скрытые символы.
Поля относятся только к показанной странице. Решение суда и упомянутый чужой акт — разные сущности.</p>
<p>Изменения живут в этой вкладке до закрытия. Кнопка выгружает отдельный JSON и не меняет зафиксированные эталоны.
Второму разметчику выдайте исходную версию независимо от исправлений первого.</p>
<label>Имя или код разметчика <input id="reviewer" autocomplete="off"></label>
<button id="export">Скачать разметку JSON</button><p id="status" role="status"></p>''' + "".join(sections) + '''
<script>
document.querySelector('#export').addEventListener('click',()=>{
 const reviewer=document.querySelector('#reviewer').value.trim();
 if(!reviewer){document.querySelector('#status').textContent='Укажите код разметчика.';return;}
 try{
 const pages=[...document.querySelectorAll('article')].map(a=>({id:a.dataset.id,
 text:a.querySelector('.transcript').value,fields:JSON.parse(a.querySelector('.fields').value),
 review_state:a.querySelector('select').value,note:a.querySelector('.note').value}));
 const data={schema:'energo-human-review/1',base:BASE_FINGERPRINT,reviewer,created_at:new Date().toISOString(),pages};
 const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));
 const link=document.createElement('a');link.href=url;link.download='annotation-review.json';link.click();
 setTimeout(()=>URL.revokeObjectURL(url),1000);
 document.querySelector('#status').textContent='Выгружено '+pages.length+' страниц. Сохраните файл отдельно.';
 }catch(e){document.querySelector('#status').textContent='Проверьте JSON полей: '+e.message;}
});
</script></main></html>'''
    document = document.replace("BASE_FINGERPRINT", json.dumps(base))
    document = document.replace("PAGE_COUNTS", count_text)
    if field_only:
        document = document.replace("PDF слева, транскрипция и поля справа.",
                                    "PDF слева, короткая выдержка и поле номера дела справа. Полной транскрипции нет; CER/WER по этому набору не считаются.")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(document, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    build(args.corpus, args.output)
