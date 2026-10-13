import json, shutil
from pathlib import Path
import pymupdf
from scripts.scan_layout_research import read,save,sha,v1
R=Path('data/benchmarks/layout-transfer-v1');S=Path('tmp/research-layout/candidates')
R.mkdir(parents=True,exist_ok=False)
for name in ['documents','previews']:(R/name).mkdir()
source=read(S/'sources.json')+read(S/'sources-extra.json')
cases=[
 ('324927','Тарногский районный суд Вологодской области','2-196/2021','2021-12-15','15 декабря 2021',[1,8],'partial_grant',8,'удовлетворить частично',None,None,'born-digital-raster-control',['split-date-line'],'Final text dated 16 December differs from act date. Digital source forced to OCR; not a natural scan.'),
 ('137516','Ростовский районный суд Ярославской области','2-667/18','2018-07-05','05 июля 2018',[1,4,5],'partial_grant',4,'удовлетворить частично',12000,5,'born-digital-raster-control',['motivated-date-above-main-date'],'Visible case year is /18; card expands to /2018. Gold uses visible source. Digital source forced to OCR; not a natural scan.'),
 ('336167','Ачинский городской суд Красноярского края','2-3800/2022','2022-11-02','02 ноября 2022',[1,5,6],'partial_grant',5,'удовлетворить частично',None,None,'natural-scan',['stamps','skew','fold-lines','certification-only-page'],'Same court and parties/topic family as development Achinsk; template transfer probe, not independent court. Page6 only certification. Motivated date 10 November.'),
 ('96042','Балахтинский районный суд Красноярского края','2-287/2017',None,'08 июня',[1,8],'obligation_ordered',8,'Обязать',None,None,'natural-scan',['redactions','missing-date-year','uneven-background','stamps'],'Main date year is redacted. Attorney date 10.02.2017 remains visible. Do not infer act year from case or publication card. No explicit grant in visible operative portion.'),
]
docs=[];pages=[];labels=[];mentions=[]
def present(value,page,quote):return {'state':'present','value':value,'evidence':[{'page':page,'quote':quote}]}
absent={'state':'absent','value':None,'evidence':[],'scope':'No quantified award in selected visible operative pages; not unseen-page claim.'}
for ident,court,case,date,date_surface,selected,outcome,op,quote,fee,fee_page,stratum,tags,note in cases:
 did='zpp-'+ident;src=next(s for s in source if s['id']==did);a=src['attachments'][0];assert len(src['attachments'])==1
 path=R/'documents'/f'{did}.pdf';shutil.copyfile(S/a['file'],path)
 component=dict(a);component['path']=str(path.relative_to(R));group='court-case:'+did
 with pymupdf.open(path) as pdf:
  docs.append({'id':did,'path':str(path.relative_to(R)),'sha256':sha(path),'pages':len(pdf),'selected_pages':selected,'group_id':group,'split':'fresh-layout-transfer','stratum':stratum,'court':court,'publisher':'ГИС ЗПП Роспотребнадзора','card_url':src['card_url'],'components':[component],'downloaded_at':src['downloaded_at'],'defects':tags,'note':note,'rights':'Public judicial act; private research copy; no blanket licence or anonymization claimed.'})
  for n in selected:
   pid=f'{did}-p{n}';pages.append({'id':pid,'document_id':did,'page':n,'group_id':group,'split':'fresh-layout-transfer','stratum':stratum});pdf[n-1].get_pixmap(dpi=110).save(R/'previews'/f'{pid}.png')
 fields={'case_number':present(case,1,case),'act_date':present(date,1,date_surface) if date else {'state':'unreadable','value':None,'evidence':[{'page':1,'quote':'08 июня [год удалён] года'}],'scope':'Year redacted. Expected uncertain; neither guessed full date nor absent.'},'disposition':present(outcome,op,quote),'awarded_fee_rub':present(fee,fee_page,str(fee)) if fee else absent.copy(),'awarded_principal_rub':absent.copy()}
 labels.append({'document_id':did,'fields':fields})
 for name,surface,n in [('case_number',case,1)]+([('act_date',date_surface,1)] if date else [])+([('awarded_fee_rub',str(fee),fee_page)] if fee else []):mentions.append({'document_id':did,'page':n,'field':name,'surface':surface})
manifest={'schema':'energo-ocr-corpus/1','id':R.name,'created_at':v1.now(),'selection_rule':'Four newly downloaded cases after policy freeze: two natural scans and two digital raster controls. Four courts, three absent from development. First and all operative-ending pages selected by visual inspection before OCR; extra certification page included. One publisher; convenience sample. Same Achinsk template/topic is an explicit transfer probe.','render':{'dpi':300,'colorspace':'gray','alpha':False},'documents':docs,'pages':pages}
annotations={'schema':'energo-hard-scan-annotations/1','provenance':'assistant visual inspection before experimental OCR','human_review':'pending','scope':'Five fields on selected pages; full missing date year is unreadable not absent; no completion from web card. Principal debt absent in every case, negative-only evidence.','documents':labels,'ocr_mentions':mentions,'blank_pages':[]}
save(R/'manifest.json',manifest);save(R/'annotations.json',annotations)
old={sha(p) for p in Path('data').rglob('*.pdf') if R not in p.parents}
protocol={'schema':'energo-ocr-protocol/1','frozen_at':v1.now(),'corpus_sha256':sha(R/'manifest.json'),'annotations_sha256':sha(R/'annotations.json'),'annotation_scope':'document-fields-only','inference_policy_path':'artifacts/layout-research-2026-10-13/policy-v3.json','inference_policy_sha256':sha('artifacts/layout-research-2026-10-13/policy-v3.json'),'ocr_policy':'All three original fullpage engines at 300dpi gray; Tesseract PSM3, Apple accurate3, EasyOCR1.7.2 CPU ru/en greedy. Never read text layer or gold in inference.','orientation_ablation':read('data/benchmarks/regional-hard-scans-v1/protocol.json')['orientation_ablation'],'analysis_fields':list(v1.FIELDS),'metrics':'Strict per-field outcome; unreadable gold correct only with uncertain prediction. All failures retained. No CER/WER on excerpts.','independence_audit':{'old_unique_pdf_hashes':len(old),'duplicates':[d['id'] for d in docs if d['sha256'] in old],'new_courts':3,'repeated_courts':1,'training_overlap':'unknown'},'paid_calls':0,'limitations':['Assistant-only labels; independent review pending','No fresh spread positive: fresh sample checks gate negatives, not spread generalization','No positive principal debt cases','Two digital controls, two natural scans; do not pool as four complex scans','Single publisher; same Achinsk subject family; no random/sufficient-power claim']}
save(R/'protocol.json',protocol)
print('Frozen',len(docs),'documents',len(pages),'selected pages',sum(d['pages'] for d in docs),'source pages',protocol['independence_audit'])
