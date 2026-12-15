import json,subprocess,hashlib,re
from datetime import datetime,timezone
from pathlib import Path
from html.parser import HTMLParser
import pymupdf
root=Path('tmp/research-layout/candidates');rows=[]
sources=[('regional','324927'),('regional','137516'),('regional','336167')]
class Links(HTMLParser):
 def __init__(self):super().__init__();self.links=[];self.text=[]
 def handle_starttag(self,tag,attrs):
  href=dict(attrs).get('href','')
  if tag=='a' and '/show/file/' in href.lower():self.links.append(href)
 def handle_data(self,data):self.text.append(data)
def fetch(url,path,max_size):
 if not path.exists():subprocess.run(['curl','--fail','--location','--proto','=https','--proto-redir','=https','--retry','1','--retry-all-errors','--max-time','50','--max-filesize',str(max_size),'-A','Mozilla/5.0','-sS',url,'-o',str(path)],check=True)
 return path.read_bytes()
for route,ident in sources:
 url=f'https://zpp.rospotrebnadzor.ru/adjudications/{route}/{ident}'
 try:
  raw=fetch(url,root/(ident+'.html'),3000000).decode('utf-8');parser=Links();parser.feed(raw)
  assert parser.links,'no attached PDFs'
  (root/(ident+'-card.txt')).write_text('\n'.join(t.strip() for t in parser.text if t.strip()))
  row={'id':'zpp-'+ident,'card_url':url,'attachments':[],'downloaded_at':datetime.now(timezone.utc).isoformat()}
  for i,link in enumerate(parser.links,1):
   pdfurl='https://zpp.rospotrebnadzor.ru'+link if link.startswith('/') else link
   assert pdfurl.startswith('https://zpp.rospotrebnadzor.ru/Show/File/')
   path=root/f'zpp-{ident}-{i}.pdf';blob=fetch(pdfurl,path,20000000);assert blob.startswith(b'%PDF-')
   with pymupdf.open(path) as pdf:
    item={'url':pdfurl,'file':path.name,'sha256':hashlib.sha256(blob).hexdigest(),'pages':len(pdf),'text_chars':[len(p.get_text().strip()) for p in pdf],'page_images':[len(p.get_images()) for p in pdf]}
    for n in sorted({1,len(pdf)}):
     page=pdf[n-1];pid=f'zpp-{ident}-{i}-p{n}'
     page.get_pixmap(dpi=110).save(root/(pid+'.png'))
     (root/(pid+'.txt')).write_text(page.get_text())
    row['attachments'].append(item)
  rows.append(row)
  print(ident,[(a['pages'],sum(a['text_chars']),a['page_images']) for a in row['attachments']],flush=True)
 except Exception as e:
  rows.append({'id':'zpp-'+ident,'card_url':url,'error':type(e).__name__+': '+str(e)})
  print(ident,'failed',type(e).__name__,flush=True)
 (root/'sources.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2)+'\n')
