"""Evidence-led briefing. Python 3.9+, standard library, transitional PPTX."""
import argparse, datetime, hashlib, io, json, os, posixpath as pp, re, shutil
import subprocess, sys, tempfile, unicodedata, zipfile
from pathlib import Path
from xml.etree import ElementTree as E
from xml.sax.saxutils import escape

NS = dict(p='http://schemas.openxmlformats.org/presentationml/2006/main',
          a='http://schemas.openxmlformats.org/drawingml/2006/main',
          r='http://schemas.openxmlformats.org/officeDocument/2006/relationships')
REL='http://schemas.openxmlformats.org/package/2006/relationships'
CT='http://schemas.openxmlformats.org/package/2006/content-types'
HEAD=' '.join('xmlns:%s="%s"'%kv for kv in NS.items())
for k,v in NS.items(): E.register_namespace(k,v)
def xml(s):
    if isinstance(s,bytes) and b'Ignorable' in s:
        for _,(prefix,uri) in E.iterparse(io.BytesIO(s),events=['start-ns']):
            if prefix and prefix not in NS and not re.match('ns[0-9]+$',prefix): E.register_namespace(prefix,uri)
    return E.fromstring(s)
def blob(x): return E.tostring(x,encoding='utf-8',xml_declaration=True)
def find(x,path): return x.find(path, NS)
def allof(x,path): return x.findall(path, NS)
def words(x): return ' '.join((a.text or '') for a in allof(x,'.//a:t')).strip()
def read(p): return json.loads(p.read_text('utf-8-sig'))
def save(p,obj):
    tmp=p.with_suffix(p.suffix+'.new')
    tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2) if not isinstance(obj,str) else obj,'utf-8')
    tmp.replace(p)
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def record(msg):
    if msg not in issues: issues.append(msg)
def text(v): return '' if v is None else str(v).strip()
def norm(s): return re.sub(r'\s+','',unicodedata.normalize('NFKC',s)).casefold()
def aslist(v): return v if isinstance(v,list) else ([v] if v else [])
def inpath(s):
    f=(root/s).resolve()
    if not f.is_file(): raise ValueError('Missing input: '+s)
    return f
def run(cmd,timeout=20):
    r=subprocess.run(cmd,capture_output=True,timeout=timeout)
    if r.returncode: raise RuntimeError((r.stderr or r.stdout)[-400:].decode('utf8','replace'))
    return r.stdout
def relfile(f): return pp.join(pp.dirname(f),'_rels',pp.basename(f)+'.rels')
def rels(f): return xml(data.get(relfile(f),('<Relationships xmlns="%s"/>'%REL).encode()))
def target(f,el): return pp.normpath(pp.join(pp.dirname(f),el.get('Target'))).lstrip('/')
def linked(f,kind): return {r.get('Id'):target(f,r) for r in rels(f) if r.get('Type').endswith('/'+kind)}
def link(f,kind,t):
    rr=rels(f)
    if kind in ('notesSlide','notesMaster','slideLayout'):
        for node in list(rr):
            if node.get('Type').endswith('/'+kind): rr.remove(node)
    i=1
    while any(r.get('Id')=='rId%d'%i for r in rr): i+=1
    rid='rId%d'%i
    E.SubElement(rr,'{'+REL+'}Relationship',Id=rid,Type=NS['r']+'/'+kind,Target=pp.relpath(t,pp.dirname(f)))
    data[relfile(f)]=blob(rr)
    return rid
def register(f,kind):
    if not any(e.get('PartName')=='/'+f for e in types):
        E.SubElement(types,'{'+CT+'}Override',PartName='/'+f,ContentType='application/vnd.openxmlformats-officedocument.presentationml.'+kind+'+xml')
def shapeinfo(x):
    meta=find(x,'p:nvSpPr/p:cNvPr')
    ph=find(x,'p:nvSpPr/p:nvPr/p:ph')
    return (meta.get('name','') if meta is not None else '', ph.get('type','obj') if ph is not None else '', ph.get('idx','0') if ph is not None else '')
def shapes(x): return allof(x,'./p:cSld/p:spTree/p:sp')
def layouts():
    return {k:find(xml(v),'p:cSld').get('name','') for k,v in data.items() if re.fullmatch('ppt/slideLayouts/slideLayout[0-9]+.xml',k)}
def load(f):
    global data,pres,types,ids,slides,W,H
    with zipfile.ZipFile(f) as z: data={n:z.read(n) for n in z.namelist()}
    pres=xml(data[P]); types=xml(data['[Content_Types].xml'])
    sz=find(pres,'p:sldSz')
    W,H=int(sz.get('cx')),int(sz.get('cy'))
    ids=find(pres,'p:sldIdLst')
    if ids is None:
        ids=xml('<p:sldIdLst '+HEAD+'/>');pres.insert(list(pres).index(sz),ids)
    sm=linked(P,'slide')
    slides=[sm[s.get('{'+NS['r']+'}id')] for s in ids]
def inspect(f):
    load(f)
    def brief(x): return [list(shapeinfo(s))+[words(s)[:70]] for s in shapes(x)]
    print(json.dumps({'file':f.name,'size_pt':[W/12700,H/12700],
      'layouts':{k.split('/')[-1]:[v,[shapeinfo(s)[:2] for s in shapes(xml(data[k]))]] for k,v in layouts().items()},
      'slides':[[next(iter(linked(f,'slideLayout').values()),''),brief(xml(data[f])),[find(a,'.//p:cNvPr').get('name') for a in allof(xml(data[f]),'.//p:graphicFrame')],note_lines(f)] for f in slides]},ensure_ascii=False))
P='ppt/presentation.xml'
GROUP='<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/>'
def notes(f,n,script):
    nm=next(iter(linked(P,'notesMaster').values()),None)
    if not nm:
        nm='ppt/notesMasters/notesMaster1.xml'
        rid=link(P,'notesMaster',nm)
        pres.insert(list(pres).index(find(pres,'p:sldMasterIdLst'))+1,xml(
          f'<p:notesMasterIdLst {HEAD}><p:notesMasterId r:id="{rid}"/></p:notesMasterIdLst>'))
        register(nm,'notesMaster')
        data[nm]=blob(xml(f'<p:notesMaster {HEAD}><p:cSld><p:spTree>{GROUP}</p:spTree></p:cSld><p:clrMap accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" bg1="lt1" bg2="lt2" tx1="dk1" tx2="dk2" hlink="hlink" folHlink="folHlink"/></p:notesMaster>'))
        link(nm,'theme',next(k for k in data if re.fullmatch('ppt/theme/theme[0-9]+.xml',k)))
    nf=next(iter(linked(f,'notesSlide').values()),None)
    if not nf:
        nf='ppt/notesSlides/notesSlide%d.xml'%n
        while nf in data: n+=1;nf='ppt/notesSlides/notesSlide%d.xml'%n
        register(nf,'notesSlide');link(f,'notesSlide',nf);link(nf,'slide',f);link(nf,'notesMaster',nm)
        nx=xml(f'<p:notes {HEAD}><p:cSld><p:spTree>{GROUP}<p:sp><p:nvSpPr><p:cNvPr id="2" name="Slide"/><p:cNvSpPr/><p:nvPr><p:ph type="sldImg"/></p:nvPr></p:nvSpPr><p:spPr/></p:sp></p:spTree></p:cSld></p:notes>')
    else: nx=xml(data[nf])
    obj=next((s for s in shapes(nx) if shapeinfo(s)[1]=='body'),None)
    if obj is None:
        obj=xml(f'<p:sp {HEAD}><p:nvSpPr><p:cNvPr id="{newid(nx)}" name="Speaker notes"/><p:cNvSpPr/><p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr><p:spPr/></p:sp>')
        find(nx,'p:cSld/p:spTree').append(obj)
    tx=find(obj,'p:txBody')
    if tx is not None: obj.remove(tx)
    ps=''.join('<a:p><a:r><a:t>'+escape(s)+'</a:t></a:r></a:p>' for s in script.splitlines())
    obj.append(xml(f'<p:txBody {HEAD}><a:bodyPr/><a:lstStyle/>{ps}</p:txBody>'))
    data[nf]=blob(nx)
def newid(x): return max([int(e.get('id')) for e in allof(x,'.//p:cNvPr')]+[1])+1
def boxgeom(x):
    if x is None: return None
    a=find(x,'p:spPr/a:xfrm/a:off');b=find(x,'p:spPr/a:xfrm/a:ext')
    if a is None or b is None:return None
    return tuple(int(t.get(k)) for t,k in [(a,'x'),(a,'y'),(b,'cx'),(b,'cy')])
def geom(b):
    return '<a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/>'%b
def area(b,u,v): return (b[0],int(b[1]+b[3]*u),b[2],int(b[3]*(v-u)))
def style(size,bold=False,ink='tx1'):
    font=plan.get('font','')
    face='' if not font else '<a:latin typeface="%s"/><a:ea typeface="%s"/>'%((escape(font, {'"':'&quot;'}),)*2)
    color=('<a:srgbClr val="%s"/>'%ink if re.fullmatch('[0-9a-fA-F]{6}',ink) else '<a:schemeClr val="%s"/>'%ink)
    return '<a:rPr sz="%d" b="%s"><a:solidFill>%s</a:solidFill>%s</a:rPr>'%(size*100,int(bold),color,face)
def para(line,size,bold=False,ink='tx1',align='l',gap=0):
    return f'<a:p><a:pPr marL="0" indent="0" algn="{align}"><a:spcBef><a:spcPts val="{gap*100}"/></a:spcBef><a:buNone/></a:pPr><a:r>{style(size,bold,ink)}<a:t>{escape(str(line))}</a:t></a:r></a:p>'
def box(s,role,old,ph,b,lines,size,bold=False,ink='tx1',gap=0):
    if old is None:
        old=xml(f'<p:sp {HEAD}><p:nvSpPr><p:cNvPr id="{newid(s)}" name="{role}"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr><p:spPr/></p:sp>')
        if ph is not None:
            find(old,'p:nvSpPr/p:nvPr').append(ph)
            find(old,'p:nvSpPr/p:cNvSpPr').attrib.pop('txBox',None)
        find(s,'p:cSld/p:spTree').append(old)
    prop=find(old,'p:spPr');xf=find(prop,'a:xfrm')
    if xf is not None:prop.remove(xf)
    prop.insert(0,xml(f'<a:xfrm {HEAD}>{geom(b)}</a:xfrm>'))
    tx=find(old,'p:txBody')
    if tx is not None: old.remove(tx)
    lead=role=='Explanation' and len(lines)>1 and plan.get('emphasis',True)
    ps=''.join(para(v,size+(2 if lead and not i else 0),bold or (lead and not i),
        plan.get('accent',ink) if lead and not i else ink,gap=gap if i else 0) for i,v in enumerate(lines))
    old.append(xml(f'<p:txBody {HEAD}><a:bodyPr lIns="0" rIns="0" tIns="0" bIns="0" anchor="ctr" wrap="square"><a:noAutofit/></a:bodyPr><a:lstStyle/>{ps}</p:txBody>'))
def table(s,b,rows):
    cols=len(rows[0])
    if not cols or any(len(row)!=cols for row in rows): raise ValueError('Ragged table')
    grid=('<a:gridCol w="%d"/>'%(b[2]//cols))*cols
    tr=''
    for i,row in enumerate(rows):
        fill='accent1' if i==0 else 'bg1'
        body=''
        for j,v in enumerate(row):
            p=para(v,plan.get('cell_pt',16),not i or not j,'lt1' if not i else 'tx1','ctr')
            body+=f'<a:tc><a:txBody><a:bodyPr/><a:lstStyle/>{p}</a:txBody><a:tcPr anchor="ctr"><a:lnB w="9000"><a:solidFill><a:schemeClr val="accent1"/></a:solidFill></a:lnB><a:solidFill><a:schemeClr val="{fill}"/></a:solidFill></a:tcPr></a:tc>'
        tr+='<a:tr h="%d">%s</a:tr>'%(b[3]//len(rows),body)
    find(s,'p:cSld/p:spTree').append(xml(f'<p:graphicFrame {HEAD}><p:nvGraphicFramePr><p:cNvPr id="{newid(s)}" name="Evidence"/><p:cNvGraphicFramePr/><p:nvPr/></p:nvGraphicFramePr><p:xfrm>{geom(b)}</p:xfrm><a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table"><a:tbl><a:tblPr/><a:tblGrid>{grid}</a:tblGrid>{tr}</a:tbl></a:graphicData></a:graphic></p:graphicFrame>'))
def image(s,f,b,img):
    p=inpath(img);raw=p.read_bytes()
    if raw.startswith(b'\x89PNG'):
        w,h=int.from_bytes(raw[16:20],'big'),int.from_bytes(raw[20:24],'big')
    else: raise ValueError('Use an actual PNG crop')
    w0,h0=w,h
    scale=min(b[2]/w,b[3]/h)
    w,h=round(w*scale),round(h*scale)
    if w0/(w/914400)<100:record('Check image resolution: '+img)
    b=(b[0]+(b[2]-w)//2,b[1]+(b[3]-h)//2,w,h)
    path='ppt/media/brief-'+sha(p)[:20]+'.png';data[path]=raw
    if not any(n.get('Extension')=='png' for n in types):types.insert(0,xml(f'<Default xmlns="{CT}" Extension="png" ContentType="image/png"/>'))
    rid=link(f,'image',path)
    find(s,'p:cSld/p:spTree').append(xml(f'<p:pic {HEAD}><p:nvPicPr><p:cNvPr id="{newid(s)}" name="Source figure"/><p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr><p:nvPr/></p:nvPicPr><p:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></p:blipFill><p:spPr><a:xfrm>{geom(b)}</a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>'))
def native_table(s,g):
    frames=allof(s,'./p:cSld/p:spTree/p:graphicFrame')
    name=g.get('table_shape','Evidence')
    old=[obj for obj in frames if find(obj,'.//a:tbl') is not None and find(obj,'.//p:cNvPr').get('name')==name]
    if len(old)>1 or not old and 'table_shape' in g:raise ValueError('Need one original table named '+name)
    if not old:return False
    rows=allof(old[0],'.//a:tr')
    if [len(allof(r,'a:tc')) for r in rows]!=list(map(len,g['table'])):
        raise ValueError('Retain original native table dimensions for in-place editing')
    for row,values in zip(rows,g['table']):
        for cell,v in zip(allof(row,'a:tc'),values):
            if words(cell)==str(v):continue
            texts=allof(cell,'.//a:t')
            if not texts:
                para0=find(cell,'a:txBody/a:p')
                if para0 is None:raise ValueError('Check original empty cell')
                para0.insert(0,xml(f'<a:r {HEAD}><a:t/></a:r>'))
                texts=allof(cell,'.//a:t')
            texts[0].text=str(v)
            for nxt in texts[1:]:nxt.text=''
    return True

def note_lines(f):
    nf=next(iter(linked(f,'notesSlide').values()),None)
    return [] if not nf else [e.text or '' for sp in shapes(xml(data[nf])) if shapeinfo(sp)[1]=='body' for e in allof(sp,'.//a:t')]

def local_edit(s,g):
    for name,val in g.get('replace',{}).items():
        opts=[x for x in shapes(s) if shapeinfo(x)[0]==name]
        if len(opts)!=1:raise ValueError('Choose one text object: '+name)
        runs=allof(opts[0],'.//a:t')
        if len(runs)!=1:raise ValueError('replace requires a single text run: '+name)
        runs[0].text=str(val)
    if g.get('table') and not native_table(s,g):raise ValueError('Specify table_shape for original table')

def gen():
    if not edit:
        rr=rels(P)
        for e in list(rr):
            if e.get('Type').endswith('/slide'):rr.remove(e)
        data[relfile(P)]=blob(rr)
        for e in list(ids):ids.remove(e)
    elif len(pages)!=len(slides):
        record('In edit mode page count differs. Unaddressed originals retained. Check requested changes.')
    ll=layouts()
    for i,g in enumerate(pages,1):
        if edit and i<=len(slides):
            f=slides[i-1];s=xml(data[f]);layout=next(iter(linked(f,'slideLayout').values()))
        else:
            name=g.get('layout',plan.get('layout'))
            layout=next((a for a,b in ll.items() if name and name in (b,pp.basename(a))),None)
            if not layout:
                if name: record('No such layout: '+str(name))
                layout=next((a for a in ll if any(shapeinfo(sp)[1] in ('body','obj') for sp in shapes(xml(data[a])))),next(iter(ll)))
            n=i
            while 'ppt/slides/slide%d.xml'%n in data:n+=1
            f='ppt/slides/slide%d.xml'%n
            s=xml(f'<p:sld {HEAD}><p:cSld><p:spTree>{GROUP}</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>')
            register(f,'slide');link(f,'slideLayout',layout)
            rid=link(P,'slide',f);uid=max([int(c.get('id')) for c in ids]+[255])+1
            ids.append(xml(f'<p:sldId {HEAD} id="{uid}" r:id="{rid}"/>'))
        g['used_layout']=ll[layout]
        if g.get('keep'):
            if not edit: raise ValueError('keep needs starter')
            continue
        if g.get('local'):
            if not edit:raise ValueError('local needs starter')
            local_edit(s,g)
            if not g.get('keep_notes'):notes(f,i,g['notes'])
            data[f]=blob(s)
            continue
        ls=shapes(xml(data[layout]))
        def region(role,kinds,default):
            name=g.get(role+'_shape')
            fallback='Claim' if role=='title' else 'Explanation'
            orig=next((x for x in shapes(s) if (shapeinfo(x)[0]==name if name else (shapeinfo(x)[1] in kinds or shapeinfo(x)[0]==fallback))),None)
            if name and orig is None: raise ValueError('No editable shape named '+name)
            ph=next((x for x in ls if shapeinfo(x)[1] in kinds and (orig is None or shapeinfo(x)[2]==shapeinfo(orig)[2])),None)
            b=boxgeom(orig) or boxgeom(ph) or default
            if role+'_rect' in g or role+'_rect' in plan:
                b=tuple(int(v*12700) for v in g.get(role+'_rect',plan.get(role+'_rect')))
            return orig,find(ph,'p:nvSpPr/p:nvPr/p:ph') if ph is not None else None,b
        title=region('title',('title','ctrTitle'),(int(W*.06),int(H*.05),int(.88*W),int(.19*H)))
        body=region('body',('body','obj','subTitle'),(int(W*.06),int(H*.28),int(.88*W),int(.62*H)))
        origin=next((sp for sp in shapes(s) if shapeinfo(sp)[0]=='Source'),None)
        reuse=bool(g.get('table') and native_table(s,g))
        if origin is not None and body[0] is not None and not g.get('body_rect') and not plan.get('body_rect'):
            a,b0=body[2],boxgeom(origin)
            if b0 and b0[1]>a[1]:
                body=(*body[:2],(a[0],a[1],a[2],b0[1]+b0[3]-a[1]))
        b=body[2]
        if title[2][1]+title[2][3]>b[1]+2000:record('Check title/body regions on slide %s'%i)
        if title[0] is not None and title[0] is body[0]:raise ValueError('Choose distinct shapes')
        tx=plan.get('ink','tx1')
        box(s,'Claim',*title,[g['title']],g.get('title_pt',plan.get('title_pt',30 if W/H>1.6 else 26)),True,plan.get('title_ink',tx))
        visual=g.get('table') or g.get('image')
        split=g.get('split',.37)
        box(s,'Explanation',*body[:2],area(b,0,split if visual else .84),g['body'],g.get('body_pt',plan.get('body_pt',21 if W/H>1.6 else 19)),False,tx,10)
        if g.get('table') and not reuse:table(s,area(b,split+.02,.85),g['table'])
        elif g.get('image'):image(s,f,area(b,split+.01,.86),g['image'])
        box(s,'Source',origin,None,area(b,.89,1),[g['cite']],plan.get('cite_pt',12),False,tx)
        notes(f,i,g['notes'])
        data[f]=blob(s)
    data[P]=blob(pres);data['[Content_Types].xml']=blob(types)
    tmp=out/'brief.pptx.new'
    with zipfile.ZipFile(tmp,'w',zipfile.ZIP_DEFLATED) as z:
        for f,raw in data.items():z.writestr(f,raw)
    tmp.replace(deck)
def validate():
    load(deck)
    if len(slides)!=len(pages):record('Actual slide count mismatch')
    for i,(f,g) in enumerate(zip(slides,pages),1):
        if g.get('keep'):
            if sha_bytes(data[f])!=g.get('locked_slide') or note_lines(f)!=g.get('original_notes'):
                record(f'Page {i}: locked original changed')
            continue
        s=xml(data[f]);t=[e.text or '' for e in allof(s,'.//a:t')]
        exp=[g['title'],*g['body']] + ([] if g.get('local') else [g['cite']])
        if any(e not in t and norm(e) not in norm(' '.join(t)) for e in exp):record(f'Page {i}: text mismatch')
        for frame in list(shapes(s))+allof(s,'.//p:graphicFrame')+allof(s,'.//p:pic'):
            a=find(frame,'p:xfrm/a:off');b=find(frame,'p:xfrm/a:ext')
            geom0=boxgeom(frame)
            if a is not None and b is not None:geom0=(int(a.get('x')),int(a.get('y')),int(b.get('cx')),int(b.get('cy')))
            if geom0:
                x,y,w,h=geom0
                if x<0 or y<0 or w<=0 or h<=0 or x+w>W+12700 or y+h>H+12700:record(f'Page {i}: check off-canvas object')
        if g.get('table'):
            tblpath='.//a:graphicData[@uri="http://schemas.openxmlformats.org/drawingml/2006/table"]/a:tbl'
            grids=[[[words(tc) for tc in allof(row,'a:tc')] for row in allof(tbl,'a:tr')] for tbl in allof(s,tblpath)]
            if [[str(v) for v in r] for r in g['table']] not in grids:record(f'Page {i}: table mismatch')
        nf=next(iter(linked(f,'notesSlide').values()),None)
        lines=[] if not nf else [e.text or '' for sp in shapes(xml(data[nf])) if shapeinfo(sp)[1]=='body' for e in allof(sp,'.//a:t')]
        if (lines!=g['notes'].splitlines() if not g.get('keep_notes') else lines!=g.get('original_notes')):record(f'Page {i}: notes mismatch')
def contains_token(s,t):
    t=unicodedata.normalize('NFKC',str(t)).strip()
    if not t: return False
    pat=(r'(?<![\d.,])' if t[0].isdigit() else '')+re.escape(t)+(r'(?!\d|[.,]\d)' if t[-1].isdigit() else '')
    return bool(re.search(pat,unicodedata.normalize('NFKC',s)))
import csv
def readrows(p):
    with p.open('r', encoding='utf-8-sig', newline='') as f:
        rows=list(csv.reader(f, delimiter='\t' if p.suffix.lower()=='.tsv' else ',', strict=True))
    if not rows or not rows[0] or len(set(map(norm,rows[0])))!=len(rows[0]):
        raise ValueError('Missing or repeated column names: '+p.name)
    return rows

def rownums(loc):
    m=re.search(r'(?:\b(?:rows?|records?)\s*[#:]?\s*|第\s*)(\d+)(?:\s*[-–至:]\s*(\d+))?',loc,re.I)
    if m:return (int(m[1]),int(m[2] or m[1]))

def materialize(g,i):
    spec=g.get('grid')
    if not spec:return
    p=inpath(spec['file'])
    rows=readrows(p)
    keys=spec.get('columns',rows[0])
    cols=[rows[0].index(k) for k in keys]
    table0=[spec.get('labels',keys)]
    refs=g.setdefault('refs',[])
    for n in spec['records']:
        if not 2<=n<=len(rows):raise ValueError('grid records start at 2, header is 1')
        row=rows[n-1]
        cells=[row[c] for c in cols]
        table0.append(cells)
        buf=io.StringIO()
        csv.writer(buf,delimiter='\t' if p.suffix.lower()=='.tsv' else ',').writerow(row)
        ref=[spec['file'],'record '+str(n),buf.getvalue().rstrip('\r\n')]
        if ref not in refs:refs.append(ref)
    if 'table' in g and g['table']!=table0:record(f'Page {i}: supplied table conflicts with source grid')
    g['table']=table0
    g['cell_sources']={'file':spec['file'],'headers':keys,'records':spec['records']}

def checkgrid(g,i,tables):
    """Compare whole records, never a bag of numbers. No fuzzy label matching."""
    table0=g.get('table')
    hits=[]
    if table0 and not g.get('grid'):
        for fn,(head,records) in tables.items():
            names=list(map(norm,head))
            cols=[names.index(norm(str(h))) if norm(str(h)) in names else None for h in table0[0]]
            if None in cols:
                if len(head)!=len(cols):continue
                cols=list(range(len(head)))
            for r,row in enumerate(table0[1:],2):
                if len(row)!=len(cols):continue
                wanted=[str(v).strip() for v in row]
                found=[n for n,raw in records.items() if len(raw)==len(head) and [raw[c].strip() for c in cols]==wanted]
                if found:hits.append([r,fn,found,[head[c] for c in cols]])
        for r in range(2,len(table0)+1):
            match=[h for h in hits if h[0]==r]
            if not match:record(f'Page {i}: table row {r} does not match a cited source record (keys, columns or units). Use grid for a projection.')
            elif sum(len(h[2]) for h in match)>1:record(f'Page {i}: ambiguous record for table row {r}, specify grid')
        g['cell_sources']=hits
    # Detect literal label-value pairs in claims and speech for keyed two-column series.
    for fn,(head,records) in tables.items():
        if len(head)!=2:continue
        for label,val in [v for v in records.values() if len(v)==2]:
            if not label or not re.fullmatch(r'[-+]?\d+(?:\.\d+)?%?',val.strip()):continue
            pat=r'(?<![A-Za-z0-9_])'+re.escape(label.strip())+r'(?:\s*(?:[:=：]|was|is|为|达到)\s*|\s+)([-+]?\d+(?:\.\d+)?%?)(?![\d%])'
            for line in [g.get('title',''),*aslist(g.get('body')),g.get('talk','')]:
                for vv in re.findall(pat,str(line)):
                    if vv!=val.strip() and any(len(x)==2 and x[0]!=label and x[1].strip()==vv for x in records.values()) and not any(len(x)==2 and x[0]==label and x[1].strip()==vv for x in records.values()):
                        record(f'Page {i}: check {label} {vv} against {fn}')


def sourcecheck(g,i):
    refs=g.get('refs',[])
    if not refs: record(f'Page {i}: missing evidence')
    anchors=[];source_text=[];tables={}
    for ref in refs:
        if not isinstance(ref,list) or len(ref)!=3 or not all(text(v) for v in ref):
            record(f'Page {i}: need [file, locator, excerpt]');continue
        fn,loc,q=ref
        anchors.append(fn+' · '+loc)
        try:
            p=inpath(fn);sources.setdefault(fn,sha(p))
            if p.suffix.lower()=='.pdf':
                if fn not in cache:
                    cache[fn]=None
                    cache[fn]=run(['pdftotext','-layout','-enc','UTF-8',str(p),'-'],35).decode('utf8','replace').split('\f')
                m=re.search(r'(?:\bpp?\.?\s*|page\s*|第\s*)(\d+)',loc,re.I)
                if not m or not cache[fn]:raise ValueError('Use PDF page p.N or check manually')
                s=cache[fn][int(m[1])-1] if int(m[1])>0 else ''
                if norm(q) not in norm(s) and int(m[1])>0:
                    if (fn,'raw') not in cache:
                        cache[fn,'raw']=run(['pdftotext','-raw','-enc','UTF-8',str(p),'-'],25).decode('utf8','replace').split('\f')
                    s+='\n'+cache[fn,'raw'][int(m[1])-1]
            elif p.suffix.lower() in ('.csv','.tsv'):
                rows=readrows(p)
                lo,hi=rownums(loc) or (1,len(rows))
                if not 1<=lo<=hi<=len(rows):raise ValueError('Invalid record range '+loc)
                head,records=tables.setdefault(fn,(rows[0],{}))
                part=rows[lo-1:hi]
                sep=',' if p.suffix.lower()=='.csv' else '\t'
                hit=[]
                for n,row in enumerate(part,lo):
                    buf=io.StringIO()
                    csv.writer(buf,delimiter=sep).writerow(row)
                    raw=buf.getvalue().strip()
                    if any(norm(q) in norm(x) for x in (raw,sep.join(row),' '.join(row),*row)):
                        hit.append(n)
                if not hit:record(f'Page {i}: excerpt not found in {fn} {loc}')
                for n in range(max(2,lo),hi+1):
                    records[n]=rows[n-1]
                source_text.extend([' '.join(r) for r in [head,*part]])
                continue
            elif p.suffix.lower() in ('.md','.txt','.json'):
                s=p.read_text(encoding='utf8')
            else:raise ValueError('Manual source review needed')
            source_text.append(s)
            if norm(q) not in norm(s):record(f'Page {i}: excerpt not found in {fn} {loc}, check original')
        except Exception as exc:record(f'Page {i}: {fn} {str(exc)[:155]}')
    if tables:checkgrid(g,i,tables)
    visible=' '.join([text(g.get('title')),*map(str,aslist(g.get('body'))),*[str(v) for row in g.get('table',[]) for v in row]])
    for token in g.get('pins',[]):
        if not contains_token(visible,token):record(f'Page {i}: missing visible token {token}')
        if not contains_token(' '.join(source_text),token):record(f'Page {i}: untraced token {token}')
    g['cite']=text(g.get('cite')) or '   /   '.join(dict.fromkeys(anchors))
    return ' | '.join(anchors)
def sha_bytes(data0):return hashlib.sha256(data0).hexdigest()
def lock(g,i):
    f=slides[i-1]
    lines=note_lines(f)
    g['original_notes']=lines
    g['locked_slide']=sha_bytes(data[f])
    if g.get('keep'):
        screen=norm(words(xml(data[f])))
        for part in [g['title'],*g['body'],*[str(c) for r in g.get('table',[]) for c in r]]:
            if norm(part) not in screen:record(f'Page {i}: locked screen differs from plan')
    for line in lines:
        if line.startswith(('[Time]','[Claim]','[Talk]','[Transition]')) and line not in g['notes'].splitlines():
            record(f'Page {i}: locked notes differ from plan ({line.split("]")[0]}])')
    if g.get('keep_notes') and not g.get('local'):record('keep_notes needs local mode')
    g['notes']='\n'.join(lines)

def spine(p,items,report):
    def onscreen(g):
        return ' \n'.join([g['title'],*g['body'],*[str(v) for row in g.get('table',[]) for v in row]])
    active=[g for g in items if not g.get('backup')]
    for entry in p.get('core',[]):
        kind=entry['role']
        matches=[]
        for g in active:
            if not all(contains_token(onscreen(g),t) for t in entry['tokens']):continue
            if entry.get('source') and not any(r[0]==entry['source'] and (not entry.get('excerpt') or norm(entry['excerpt']) in norm(r[2])) for r in g.get('refs',[])):continue
            if entry.get('rows') and not all(r in g.get('table',[]) for r in entry['rows']):continue
            if entry.get('header') and g.get('table',[None])[0]!=entry['header']:continue
            matches.append(g)
            g.setdefault('supports',[]).append(kind)
        if not matches:report('Missing visible core evidence or source: '+kind)
    if p.get('core'):
        roles={v['role'] for v in p['core'] if v.get('tokens') and v.get('source')}
        if not {'result','limit'}<=roles:report('Need result and limit with source and visible tokens')
    for i,g in enumerate(items,1):
        if g.get('backup'):continue
        ref=g.get('calculation','')
        m=re.search(r'(\d+(?:\.\d+)?)\s*%\s*[-−]\s*(\d+(?:\.\d+)?)\s*%\s*=\s*([+−-]?\d+(?:\.\d+)?)\s*(percentage points?|pp\b|个百分点|%)',str(ref),re.I)
        if m:
            from decimal import Decimal
            a,b,c=[Decimal(x.replace('−','-')) for x in m.groups()[:3]]
            if m[4]=='%' or abs(a-b-c)>Decimal('0.5')*(10**Decimal(c.as_tuple().exponent)):
                report(f'Page {i}: check percentage point subtraction and units')
    if p.get('route_check'):
        for n,g in enumerate(active):
            nxt=active[n+1]['page'] if n+1<len(active) else 'qa'
            if g.get('to')!=nxt:report('Transition target changed after p'+str(g['page']))
        for q,expected in zip(p.get('qa',[]),p.get('qa_targets',[])):
            if len(q)!=3 or not isinstance(q[2],int) or not 1<=q[2]<=len(items) or items[q[2]-1].get('original_page')!=expected:
                report('Stale Q&A link: '+str(q[0]))

def cut(original,spec,destination):
    """Explicit decisions only. Never infer a scientific paraphrase or rescale speech."""
    p=read(original)
    v=read(spec)
    if not all(k in p or k in v for k in ('qa_seconds','buffer_seconds','total_seconds')):raise ValueError('Supply total_seconds, qa_seconds and buffer_seconds before cutting')
    if not p.get('core'):raise ValueError('Before editing, freeze core from the original result and limitation')
    seq=v['order']
    keep=v.get('live',False)
    pages0=p['pages']
    if not seq or len(set(seq))!=len(seq) or not set(seq)<=set(range(1,len(pages0)+1)):
        raise ValueError('Use unique original page numbers')
    if keep and seq!=sorted(seq):raise ValueError('Live skips preserve physical order')
    if p.get('starter') and not keep:raise ValueError('Use live for existing files; keep every physical slide')
    if len(v['seconds'])!=len(seq):raise ValueError('Need seconds for each spoken page')
    seq0=list(range(1,len(pages0)+1)) if keep else seq
    p['pages']=[pages0[n-1] for n in seq0]
    for i,n in enumerate(seq0,1):
        g=pages0[n-1]
        if g.get('keep') or g.get('keep_notes'):raise ValueError('Do not retime locked notes')
        delta=v.get('edit',{}).get(str(n),{})
        g.update(delta)
        g.update(page=i,original_page=n,backup=n not in seq,seconds=0)
        if n not in seq:
            g['next']='Skip during the timed talk.'
            g.pop('to',None)
            continue
        j=seq.index(n)
        target=seq[j+1] if j+1<len(seq) else None
        if (target or len(pages0)+1)!=n+1 and not delta.get('next'):
            raise ValueError(f'Write edit.{n}.next to bridge to {target or "Q&A"}')
        g.update(seconds=v['seconds'][j],to=seq0.index(target)+1 if target else 'qa')
        if 'grid' in g:
            global root,issues
            root=original.resolve().parent;issues=[]
            materialize(g,i)
            if issues:raise ValueError(str(issues))
    if 'qa' in v:
        p['qa']=v['qa']
        p.pop('qa_sources',None)
    if 'qa_sources' in v:p['qa_sources']=v['qa_sources']
    p['qa_targets']=[q[2] for q in p['qa']]
    for q in p['qa']:
        if q[2] not in seq:raise ValueError('Rewrite qa with original page numbers, missing: '+str(q[2]))
        q[2]=seq0.index(q[2])+1
    p.pop('rehearsal',None)
    p.pop('summary',None)
    if keep:p['count_basis']='physical'
    for k in ('audience','goal','total_seconds','qa_seconds','buffer_seconds','fields','summary'):
        if k in v:p[k]=v[k]
    p.update(selection=v['selection'],route_check=True,slide_count=len(seq))
    p['changes']=aslist(p.get('changes'))+['Original pages '+str(seq)+' in speaking order. '+v['selection']]
    errors=[]
    spine(p,p['pages'],errors.append)
    if sum(v['seconds'])+p.get('qa_seconds',0)+p.get('buffer_seconds',0)!=p['total_seconds']:errors.append('Time mismatch')
    if errors:raise ValueError(str(errors))
    for g in p['pages']:g.pop('supports',None)
    if destination.resolve() in (original.resolve(),spec.resolve()):raise ValueError('Save a new plan')
    save(destination,p)
    print('Run the new plan against the requested case. Rehearse again. Live slides:',seq)


def prepare():
    if not pages:raise ValueError('Need pages')
    if not plan.get('route_check') and any(g.get('backup') and any(not h.get('backup') for h in pages[idx+1:]) for idx,g in enumerate(pages)):
        record('Skipped middle slide: verify links with cut in live mode')
    if plan.get('core') and not plan.get('uncertainty'):record('State the uncertainty or missing information')
    for i,g in enumerate(pages,1):
        materialize(g,i)
        src=sourcecheck(g,i)
        g['page']=i;g['body']=[text(v) for v in aslist(g.get('body'))]
        for key in ['title','talk','next']:
            g[key]=text(g.get(key))
            if not g[key]:record(f'Page {i}: missing '+key)
        if not g['body']:record(f'Page {i}: empty body')
        if g.get('table') and g.get('image'):record(f'Page {i}: use one visual per page')
        g['seconds']=int(g.get('seconds') or 0)
        if g['seconds']<=0 and not g.get('backup'):record(f'Page {i}: check seconds')
        if g.get('backup') and g['seconds']:record(f'Page {i}: timed backup')
        duration='backup' if g.get('backup') else str(g['seconds'])+' s'
        g['notes']='[Time] '+duration+'\n[Claim] '+g['title']+'\n[Talk] '+g['talk']+'\n[Transition] '+g['next']+'\n[Sources] '+src
        if edit and (g.get('keep') or g.get('keep_notes')):lock(g,i)
        if not g.get('keep') and not g.get('keep_notes'):g['notes']+='\n[Page] '+str(i)+' / '+str(len(pages))+('  [Next] '+str(g['to']) if 'to' in g else '')
        spoken=g['talk']+' '+g['next']
        cn=len(re.findall('[一-鿿]',spoken))
        en=len(re.findall('[a-zA-Z0-9]+',spoken))
        g['speech_estimate_s']=round(cn/3.5+en/2.25,1)
        if not g.get('backup') and (g['speech_estimate_s']>g['seconds'] or g['speech_estimate_s']<g['seconds']*.5):
            pace.append(i)
    main=[g for g in pages if not g.get('backup')]
    times['talk']=sum(g['seconds'] for g in main)
    times.update({k:int(plan.get(k,case.get(k,0))) for k in ('qa_seconds','buffer_seconds','total_seconds')})
    if 'total_seconds' not in case and 'total_seconds' not in plan and 'talk_seconds' in case:
        times['total_seconds']=int(case['talk_seconds'])+times['qa_seconds']
    if 'talk_seconds' in case and times['talk']+times['buffer_seconds']>int(case['talk_seconds']):
        record('Main talk exceeds speaking slot')
    if times['talk']+times['qa_seconds']+times['buffer_seconds']!=times['total_seconds']:record('Time allocation mismatch')
    for k in ('total_seconds','qa_seconds','buffer_seconds'):
        if k in case and int(case[k])!=times[k]:record(k+' conflicts with input')
    if int(case.get('slide_count',plan.get('slide_count',len(main))))!=(len(pages) if plan.get('count_basis')=='physical' else len(main)):record('Main slide count mismatch')
    if any(v<0 for v in times.values()):record('Negative time allocation')
    clock=0
    for g in main:
        g['start_s']=clock
        clock+=g['seconds']
        g['end_s']=clock
    if plan.get('rehearsal'):
        r=plan['rehearsal']
        measured=r.get('seconds',[])
        if not r.get('method') or len(measured)!=len(main) or any(not isinstance(v,(float,int)) or not 0<v<86400 for v in measured):
            record('Need actual method and seconds for each spoken page')
        else:
            times['rehearsal']=r
            times['measured_talk']=round(sum(measured),3)
            for g,duration in zip(main,measured):
                if duration>g['seconds']:record('Rehearsal over budget on page '+str(g['page']))
            if sum(measured)>times['talk']:record('Rehearsal over total talk budget')
    for k in ['audience','goal','selection']:
        if not plan.get(k):record('Missing '+k)
    if not plan.get('qa'):record('Missing Q&A')
    for q in plan.get('qa',[]):
        if not isinstance(q,list) or len(q)!=3 or not all(q) or not isinstance(q[2],int) or not 1<=q[2]<=len(pages): record('Check Q&A and page links')
    spine(plan,pages,record)
    if not case.get('case_id'):record('Missing case_id')
def office(src,dst):
    from win32com.client import DispatchEx
    app=DispatchEx('PowerPoint.Application')
    p=app.Presentations.Open(str(src),-1,0,0)
    if p is None:raise RuntimeError('Office did not open the deck')
    try:
        p.SaveAs(str(dst/'brief.pdf'),32)
        for i in range(1,p.Slides.Count+1):
            p.Slides.Item(i).Export(str(dst/('slide-%02d.png'%i)),'PNG',1280,round(1280*p.PageSetup.SlideHeight/p.PageSetup.SlideWidth))
        print(app.Name,app.Version)
    finally:
        try:p.Close()
        except Exception:
            if not (dst/'brief.pdf').exists():raise
def render():
    exe=shutil.which('soffice') or shutil.which('libreoffice')
    with tempfile.TemporaryDirectory(dir=out) as temp:
        d=Path(temp)
        if exe:
            rr['renderer']=exe
            run([exe,'-env:UserInstallation='+(d/'profile').as_uri(),'--headless','--convert-to','pdf','--outdir',temp,str(deck)],70)
        elif os.name=='nt':
            cmd=[sys.executable,__file__,'office',str(deck),temp]
            try:msg=run(cmd,55)
            except RuntimeError:
                import time
                time.sleep(2)
                rr['office_retry']=True
                msg=run(cmd,40)
            rr['renderer']=msg.decode('utf-8','replace').strip()
        else: raise RuntimeError('No soffice/libreoffice found on PATH')
        pdf=d/'brief.pdf'
        if not pdf.read_bytes().startswith(b'%PDF'): raise ValueError('Invalid PDF')
        pdf.replace(out/'brief.pdf')
        rr['pdf_sha256']=sha(out/'brief.pdf')
        if not list(d.glob('slide-*.png')):
            run(['pdftoppm','-scale-to','1280','-png',str(out/'brief.pdf'),str(d/'slide')],42)
        pics=sorted(d.glob('slide-*.png'),key=lambda p:int(p.stem.split('-')[-1]))
        rr['png']=[]
        for i,p in enumerate(pics,1):
            name='slide-%02d.png'%i
            p.replace(out/name);rr['png'].append(name)
        if len(pics)!=len(pages): raise ValueError('Preview count mismatch')
        rr['rendered']=True
        if shutil.which('pdftotext'):
            txt=run(['pdftotext','-enc','UTF-8',str(out/'brief.pdf'),'-']).decode('utf8','replace').split('\f')
            for i,g in enumerate(pages):
                if not g.get('keep') and norm(g['title']) not in norm(txt[i]):record(f'Page {i+1}: verify rendered title')
def contract_keys(c):
    if isinstance(c,str):return [c]
    if isinstance(c,list):return [s if isinstance(s,str) else next((s[k] for k in ('name','key','field','id') if k in s),'') for s in c if isinstance(s,(str,dict))]
    if not isinstance(c,dict):return []
    keys=[]
    for k in ('required','required_fields','fields','properties','optional','optional_fields'):
        v=c.get(k)
        if isinstance(v,dict):keys.extend(v)
        elif isinstance(v,list):keys.extend(contract_keys(v))
    if not keys:keys=list(c)
    elif not ('properties' in c or 'type' in c):
        keys.extend(k for k in c if k not in ('required','required_fields','fields','optional','optional_fields','description','additionalProperties'))
    return list(dict.fromkeys(k for k in keys if k))
def publish():
    files={k:sha(out/k) for k in ['brief.pptx','brief.pdf','evidence.json','notes.md','qa.md','plan.json',*rr.get('png',[])] if (out/k).exists() and (k!='brief.pdf' or rr.get('pdf_sha256')) and (k!='brief.pptx' or rr.get('pptx_sha256'))}
    rr.update(files=files,source_sha256=sources,time_budget=times,pace_review_pages=pace,issues=issues)
    result={'case_id':case.get('case_id'),'audience':plan.get('audience'),'goal':plan.get('goal'),'selection':plan.get('selection'),
      'presentation':'brief.pptx' if 'brief.pptx' in files else None,
      'main_result':plan.get('summary') or [g.get('title') for g in pages],
      'page_evidence':pages,'speaker_notes':[g.get('notes') for g in pages],'qa':plan.get('qa',[]),
      'uncertainty':aslist(plan.get('uncertainty'))+issues,'change_log':aslist(plan.get('changes'))+changes,
      'preview':'brief.pdf' if 'brief.pdf' in files else None,'render_record':'render_record.json','sources':list(sources),
      'artifacts':list(files)+['render_record.json'],'timing':times,'status':'partial','issues':issues}
    result['route']=[{k:g[k] for k in ('page','title','seconds','start_s','end_s','next','original_page') if k in g} for g in pages if not g.get('backup')]
    result['core']=plan.get('core',[])
    wanted=contract_keys(case.get('output_contract',{}))
    if 'delivery' in wanted:
        result['delivery']={k:result[k] for k in ('presentation','preview','audience','goal','route','timing')}
    if 'discussion' in wanted:
        result['discussion']=[]
        for j,q in enumerate(plan.get('qa',[])):
            if not isinstance(q,list) or len(q)!=3 or not isinstance(q[2],int) or not 1<=q[2]<=len(pages):continue
            locs=plan.get('qa_sources',[])
            result['discussion'].append(dict(question=q[0],answer=q[1],page=q[2],source=locs[j] if len(locs)>j else [r[:2] for r in pages[q[2]-1].get('refs',[])]))
    if 'verification' in wanted:
        result['verification']={'inputs':plan.get('versions',list(sources)),'selection':plan.get('selection'),'edit_history':result['change_log'],
            'font':rr.get('font'),'base':rr.get('base'),'layouts':rr.get('layout_choices'),'master_unchanged':rr.get('master_layout_theme_unchanged'),
            'renderer':rr.get('renderer'),'review':rr.get('review'),'issues':issues,'timing':times,'evidence':'render_record.json'}
    # Only use values the author supplied or explicitly mapped.
    def resolve(v):
        if isinstance(v,dict):return {k:resolve(t) for k,t in v.items()}
        if isinstance(v,list):return [resolve(t) for t in v]
        if isinstance(v,str) and re.fullmatch(r'\$[a-zA-Z_]\w*',v):
            if v[1:] not in result:record('Unknown field reference '+v)
            return result.get(v[1:])
        return v
    extras={k:resolve(v) for k,v in plan.get('fields',{}).items() if k not in ('case_id','status','issues')}
    result.update(extras)
    missing=[]
    for k in contract_keys(case.get('output_contract',{})):
        if result.setdefault(k,None) is None or result[k]=='':missing.append(k)
    if rr.get('rendered'):
        def paths(v,key):
            if isinstance(v,dict):
                for name,item in v.items():yield from paths(item,name)
            elif isinstance(v,list):
                for item in v:yield from paths(item,key)
            elif isinstance(v,str) and re.search(r'(?:^|_)(?:file|files|path|paths|editable|deck|pptx|presentation|pdf|png|previews?|artifacts?|slides?)$',key,re.I) and re.fullmatch(r'[^\n]+\.(?:pptx|png|pdf|md|json)',v,re.I):yield v
        for key in plan.get('fields',{}):
            val=plan['fields'][key]
            if isinstance(val,str) and val.startswith('$'):continue
            for dest in paths(val,key):
                if dest!='result.json' and (not (out/dest).resolve().is_relative_to(out) or not (out/dest).is_file()):
                    record('Check file in '+key+': '+dest)
    if missing and (rr.get('rendered') or not rr.get('pptx_sha256')):
        record('Resolve contract fields: '+', '.join(missing))
    if not issues and rr.get('rendered') and rr.get('review'):result['status']='complete'
    if not rr.get('pptx_sha256'):result['status']='failed'
    result['unresolved_fields']=missing
    save(out/'render_record.json',rr)
    save(out/'result.json',result)
    return result
def deliver():
    global plan,pages,base,edit
    plan=read(Path(args.plan));pages=plan['pages']
    edit=bool(plan.get('starter'))
    base=inpath(plan.get('starter') or plan['template'])
    rr.update(base=base.name,base_sha256=sha(base),font=plan.get('font','theme'),mode='adapt' if edit else 'create')
    save(out/'plan.json',plan)
    load(base)
    gen0=list(slides)
    genhash={k:hashlib.sha256(v).hexdigest() for k,v in data.items() if k.startswith(('ppt/slideLayouts/','ppt/slideMasters/','ppt/theme/'))}
    prepare()
    save(out/'notes.md','\n\n'.join('## '+str(g['page'])+'\n\n'+g['notes'].replace('\n','  \n') for g in pages))
    save(out/'qa.md','\n\n'.join('### '+str(q[0])+'\n\n'+str(q[1])+'  \n→ '+str(q[2]) if isinstance(q,list) and len(q)==3 else str(q) for q in plan.get('qa',[])))
    save(out/'evidence.json',pages)
    gen()
    rr.update(pptx_sha256=sha(deck),initial_slides=len(gen0),layout_choices=[g.get('used_layout') for g in pages])
    changes.append('Edited copy of '+base.name if edit else 'Created slides using layouts of '+base.name)
    save(out/'evidence.json',pages)
    publish()
    validate()
    rr['master_layout_theme_unchanged']=all(hashlib.sha256(data[k]).hexdigest()==h for k,h in genhash.items())
    if not rr['master_layout_theme_unchanged']:record('Master/layout/theme drift')
    publish()
    if args.no_render:record('Preview deferred')
    else:
        try:render()
        except Exception as e:record('Render or inspection error: '+str(e)[:300])
def main():
    global root,out,case,rr,issues,pace,plan,pages,sources,deck,args,times,cache,changes
    if sys.argv[1:2]==['cut']:return cut(*map(Path,sys.argv[2:]))
    if sys.argv[1:2]==['office']:return office(Path(sys.argv[2]),Path(sys.argv[3]))
    if sys.argv[1:2]==['inspect']:
        for f in sys.argv[2:]:inspect(Path(f))
        return
    parser=argparse.ArgumentParser()
    parser.add_argument('plan',nargs='?',default='/app/work/plan.json')
    parser.add_argument('--case',default='/input/case.json')
    parser.add_argument('--out',default='/app/output')
    parser.add_argument('--no-render',action='store_true')
    parser.add_argument('--review',help='After checking actual files, record the scope and outcome of manual review')
    args=parser.parse_args()
    src=Path(args.case).resolve();root=src.parent;case=read(src)
    out=Path(args.out).resolve();out.mkdir(exist_ok=True,parents=True)
    deck=out/'brief.pptx'
    issues=[];pace=[];sources={};times={};cache={};changes=[]
    plan={};pages=[]
    rr=dict(rendered=False,case_sha256=sha(src),created=datetime.datetime.now(datetime.timezone.utc).isoformat(),scientific_content_auto_certified=False)
    if args.review:
        rr=read(out/'render_record.json')
        if rr['case_sha256']!=sha(src) or not rr.get('rendered'):raise ValueError('Rebuild with correct input and preview first')
        for k,h in rr['files'].items():
            if sha(out/k)!=h:raise ValueError('Changed file: '+k)
        for k,h in rr['source_sha256'].items():
            if sha(inpath(k))!=h:raise ValueError('Changed source: '+k)
        plan=read(out/'plan.json');pages=read(out/'evidence.json')
        if Path(args.plan).exists() and read(Path(args.plan))!=plan: raise ValueError('Plan changed, rebuild')
        if sha(inpath(plan.get('starter') or plan['template']))!=rr['base_sha256']:raise ValueError('Changed template or starter')
        times=rr['time_budget'];sources=rr['source_sha256'];pace=rr['pace_review_pages']
        changes=[('Edited copy of ' if rr['mode']=='adapt' else 'Created slides using layouts of ')+rr['base']]
        issues=rr['issues']
        validate()
        rr['review']=args.review
    else:
        try: deliver()
        except Exception as err:
            record(type(err).__name__+': '+str(err)[:400])
    r=publish()
    print(json.dumps({'case_id':r['case_id'],'status':r['status'],'issues':issues,'check_pace':pace,'preview':r['preview'],'required':contract_keys(case.get('output_contract',{}))},ensure_ascii=False))
    if issues:sys.exit(1)
if __name__=='__main__':main()
