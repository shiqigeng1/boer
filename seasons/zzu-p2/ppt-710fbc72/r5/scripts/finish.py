"""Prepare and check case-specific results. This never grants visual or scientific approval."""
from __future__ import annotations
import argparse, json, sys, re, subprocess, shutil
from pathlib import Path
from check_delivery import required_contract_fields, nested_value, resolve_artifact
from migrate import read,seq,edge,D,X,P,A,role,shapes,txt,digest,save,reachable,canvas

def load(p): return json.loads(p.read_text(encoding='utf-8-sig'))
def filehash(p): return digest(p.read_bytes())
def require(v,msg):
    if not v: raise ValueError(msg)
def fields(contract):
    if isinstance(contract,list):
        return [(q.get('name') or q.get('field')) if isinstance(q,dict) else q for q in contract]
    if isinstance(contract,dict) and isinstance(contract.get('required_fields'),list):
        return contract['required_fields']
    return required_contract_fields(contract)

def checkpath(d,name):
    path,error=resolve_artifact(d,str(name));require(not error,error)
    require(path.stat().st_size,'Empty artifact '+str(name))
    ext=path.suffix.lower()
    if ext=='.json':load(path)
    if ext=='.pptx':reachable(read(path))
    if ext=='.pdf':
        raw=path.read_bytes()
        require(raw.startswith(b'%PDF-') and b'%%EOF' in raw[-4096:],'Invalid PDF')
    if ext=='.png':
        raw=path.read_bytes()
        require(raw.startswith(b'\x89PNG\r\n\x1a\n') and raw[-8:-4]==b'IEND','Invalid PNG')
    return path

def declared(v):
    if isinstance(v,dict):
        for k,item in v.items():
            if k not in ('source','sources','inputs','input','locator','url','sha256','source_files'):
                yield from declared(item)
    if isinstance(v,list):
        for item in v:yield from declared(item)
    if isinstance(v,str) and re.fullmatch(r'[^\n<>|]+\.(?:pptx|pdf|png|json|md|txt|csv|svg|xlsx)',v,re.I) and '://' not in v:
        yield v

def scope(a,z,records):
    from PIL import Image,ImageChops,ImageDraw
    before=load(a.before)
    require(before['deck_sha256']==filehash(a.source),'Original render is stale')
    require(len(records)==before['page_count'],'Mismatched original pages')
    width,height=canvas(z)
    allowed=load(a.areas); findings=[]
    for j,(old,new) in enumerate(zip(before['pages'],records),1):
        original=Path(old['png'])
        if not original.is_absolute():original=a.before.parent/original
        require(filehash(original)==old['sha256'],'Original preview changed')
        left=Image.open(original).convert('RGB');right=Image.open(new).convert('RGB')
        require(left.size==right.size,'Use identical renderer and DPI')
        diff=ImageChops.difference(left,right)
        mask=diff.getchannel(0)
        for band in diff.split()[1:]:mask=ImageChops.lighter(mask,band)
        mask=mask.point(lambda p:255 if p>12 else 0)
        total=mask.histogram()[255]
        for x,y,w,h in allowed.get(str(j),[]):
            require(x>=0 and y>=0 and min(w,h)>0 and x+w<=width+.1 and y+h<=height+.1,'Invalid approved region')
            fx=left.width/width;fy=left.height/height
            ImageDraw.Draw(mask).rectangle((int(x*fx)-2,int(y*fy)-2,int((x+w)*fx)+2,int((y+h)*fy)+2),fill=0)
        findings.append(dict(page=j,changed=total,outside=mask.histogram()[255],bounds=mask.getbbox()))
    save(a.out/'scope.json',dict(approved_pt=allowed,channel_threshold=12,padding_pixels=2,pages=findings))
    require(not any(q['outside'] for q in findings),'Differences outside authorized boxes: see scope.json')

def run(a):
    d=a.out.resolve();d.mkdir(parents=True,exist_ok=True);a.out=d
    case=load(a.case); result=d/'result.json'
    cid=case.get('case_id',case.get('id'))
    require(cid is not None,'Need original case_id')
    expected=fields(case.get('output_contract'))
    if a.mode=='init':
        require(not result.exists(),'Use a clean folder or continue existing result')
        obj={k:None for k in expected if isinstance(k,str)}
        obj.update(case_id=cid,status='partial',uncertainty=['Pending source, layout and export checks'])
        save(result,obj);return
    obj=load(result)
    require(obj.get('case_id')==cid,'Wrong case_id')
    deck=checkpath(d,a.name);z=read(deck);slides=seq(z,D,'sld');n=len(slides)
    require(n and deck.suffix.lower()=='.pptx','Missing editable presentation')
    audit_name={'build':'layout-audit.json','migrate':'integrity.json','local':'local-audit.json'}[a.route]
    report=load(checkpath(d,audit_name))
    require(report.get('status',report.get('integrity'))=='pass' and not report.get('errors') and not report.get('issues'),'Resolve structural errors')
    require(report.get('deck_sha256',report.get('output_sha256'))==filehash(deck),'Rerun structural verification on this file')
    if a.route!='build':
        require(a.source and report['source_sha256']==filehash(a.source),'Supply exact --source used for verification')
    if a.route!='local':
        require(a.template and report['template_sha256']==filehash(a.template),'Supply exact --template')
    pages=[]
    for j,f in enumerate(slides,1):
        notes=edge(z,f,'notesSlide')
        layout=edge(z,f,'slideLayout'); master=edge(z,layout,'slideMaster')
        require(edge(z,master,'theme'),'Missing design chain')
        body='\n'.join(txt(p) for s in shapes(X.fromstring(z[notes])) if role(s)=='body' for p in s.iter(A+'p')) if notes else ''
        pages.append(dict(page=j,layout=layout,master=master,notes=body))
    if a.mode=='index':
        require(obj.get('status')!='complete','Preserve the completed result before rebuilding')
        obj['sources']=[dict(path=str(f),sha256=filehash(f)) for f in dict.fromkeys([a.case,a.template,a.source]+a.material) if f]
        obj['page_readback']=pages
        obj.setdefault('changes',None)
        if not obj['changes']:obj['changes']=[dict(route=a.route,record=audit_name)]
        obj['artifacts']=dict(presentation=a.name,audit=audit_name)
        for f in ['changes.json','notes.md','speaker-notes.md','evidence-map.json','evidence.json','inventory.json','template-report.json']:
            if (d/f).is_file():obj['artifacts'][Path(f).stem]=f
        if not obj.get('evidence') and (d/'evidence-map.json').exists():obj['evidence']=load(d/'evidence-map.json')['slides']
        if not obj.get('evidence') and a.source:obj['evidence']=[dict(page=j,source=f'{a.source.name} slide {j}') for j in range(1,n+1)]
        obj['status']='partial';obj['uncertainty']=['Pending case fields, scientific comparison and visual review']
        save(result,obj)
    manifest=load(checkpath(d,'render.json'))
    require(manifest.get('render_status')=='pass' and manifest.get('deck_sha256')==filehash(deck),'Missing or stale render')
    pdf=checkpath(d,manifest['pdf']);require(filehash(pdf)==manifest['pdf_sha256'],'Changed PDF')
    if shutil.which('pdfinfo'):
        raw=subprocess.check_output(['pdfinfo',str(pdf)],stderr=subprocess.DEVNULL)
        count=re.search(rb'Pages:\s+(\d+)',raw)
        require(count and int(count.group(1))==n,'Wrong PDF page count')
    require(n==manifest['page_count']==len(manifest['pages']),'Export omitted slides')
    previews=[]
    for j,page in enumerate(manifest['pages'],1):
        p=checkpath(d,page['png'])
        require(page['slide_number']==j and page.get('sha256')==filehash(p),'Missing, stale or misordered preview '+str(j))
        previews.append(p)
    if a.before or a.areas:
        require(a.route=='local' and a.before and a.areas,'Supply both --before and --areas in local mode')
        scope(a,z,previews)
    if a.mode=='index':
        obj['artifacts'].update(pdf=pdf.relative_to(d).as_posix(),previews=[p.relative_to(d).as_posix() for p in previews],render='render.json')
        save(result,obj);print('Partial result ready for review');return
    for k in expected:
        require(isinstance(k,str) and nested_value(obj,k) is not None,'Missing contract value '+str(k))
    paths={checkpath(d,f) for f in declared(obj.get('artifacts',{}))}
    for k,v in obj.items():
        if k in ('source','sources','input','inputs','source_files','template','starting_deck'): continue
        if isinstance(v,str) and (v.strip().endswith(('.pptx','.png','.md','.pdf','.json','.csv'))) and '://' not in v:
            paths.add(checkpath(d,v))
    require({deck,pdf}.issubset(paths),'Declare the exact presentation and PDF paths')
    require(obj.get('status') in ('complete','completed'),'Keep partial until all checks are resolved')
    if str(case.get('slide_count','')).isdigit():require(int(case['slide_count'])==n,'Wrong slide count')
    require(obj.get('sources') and obj.get('changes') and ('uncertainty' in obj or 'uncertainties' in obj),'Missing sources, changes or uncertainty')
    ev=obj.get('evidence')
    if isinstance(ev,str):ev=load(checkpath(d,ev))
    if isinstance(ev,dict):ev=ev.get('slides',ev.get('pages'))
    require(isinstance(ev,list) and {int(q.get('page',q.get('slide_number',0))) for q in ev if isinstance(q,dict) and
        any(q.get(k) for k in ['source','evidence','locator','sources','logistical_reason'])}==set(range(1,n+1)),'Need evidence per page')
    review=load(checkpath(d,'review.json'))
    require(review.get('deck_sha256')==filehash(deck),'Stale human/agent review')
    require(len(review['pages'])==n,'Review all pages')
    for j,item in enumerate(review['pages'],1):
        require(item['page']==j and item['visible'] is True and item.get('observation','').strip().lower() not in ('','pending') and item.get('source_checked') is True,'Unresolved review on page '+str(j))
    print('Verified files and review records. Scientific and visual judgments remain with reviewer.')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode',choices=['init','index','check'])
    p.add_argument('--route',choices=['build','local','migrate'],default='build')
    p.add_argument('--name',default='adapted.pptx')
    for key,default in [('case','/input/case.json'),('out','/app/output'),('source',None),('template',None),('areas',None),('before',None)]:
        p.add_argument('--'+key,type=Path,default=default)
    p.add_argument('--material',type=Path,action='append',default=[])
    try: run(p.parse_args())
    except Exception as exc:sys.exit('Delivery incomplete: '+str(exc))
