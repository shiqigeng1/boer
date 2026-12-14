"""Bind existing slides to actual template parts, retaining the source OPC graph.
Python 3.10+, standard library. All coordinates below are in points.
"""
from __future__ import annotations
import argparse, copy, hashlib, io, json, math, posixpath as pp, re, sys, zipfile
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree as X
if __name__=='__main__': sys.modules['migrate']=sys.modules[__name__]

P='{http://schemas.openxmlformats.org/presentationml/2006/main}'
A='{http://schemas.openxmlformats.org/drawingml/2006/main}'
R='{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
K='{http://schemas.openxmlformats.org/package/2006/relationships}'
C='{http://schemas.openxmlformats.org/package/2006/content-types}'
M='{http://schemas.openxmlformats.org/officeDocument/2006/math}'
D='ppt/presentation.xml'
T='[Content_Types].xml'
PT=12700
for k,n in zip('parm',(P,A,R,M)):
    X.register_namespace(k,n[1:-1])

def digest(b): return hashlib.sha256(b).hexdigest()
def save(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf8')

def xml(e,old=b''):
    # Keep prefix declarations even when their only reference is mc:Requires / Ignorable.
    keep={}
    if old:
        for _,(p,u) in X.iterparse(io.BytesIO(old),events=['start-ns']):
            if p and not re.fullmatch('ns[0-9]+',p) and p not in keep:
                keep[p]=u
                X.register_namespace(p,u)
    raw=X.tostring(e,encoding='utf-8',xml_declaration=True)
    missing={p:u for p,u in keep.items() if b'xmlns:'+p.encode()+b'=' not in raw}
    if missing:
        ob=copy.deepcopy(e)
        for p,u in missing.items(): ob.set('xmlns:'+p,u)
        raw=X.tostring(ob,encoding='utf-8',xml_declaration=True)
    return raw

def read(path):
    with zipfile.ZipFile(path) as z:
        names=[i for i in z.namelist() if not i.endswith('/')]
        if len(set(names))!=len(names) or any('vbaProject' in p for p in names):
            raise ValueError('Duplicate parts or macros: convert a clean copy to PPTX first')
        return {i:z.read(i) for i in names}
def relpath(f): return pp.join(pp.dirname(f),'_rels',pp.basename(f)+'.rels')
def rels(z,f): return X.fromstring(z.get(relpath(f),b'<Relationships/>'))
def target(f,r):
    return pp.normpath(pp.join(pp.dirname(f),unquote(r.get('Target')).split('#')[0])).lstrip('/')
def internal(r): return r.get('TargetMode')!='External'
def kind(r): return r.get('Type').rsplit('/',1)[-1]
def edge(z,f,k):
    return next((target(f,r) for r in rels(z,f) if internal(r) and kind(r)==k),None)
def seq(z,f,tag):
    root=X.fromstring(z[f])
    lookup={r.get('Id'):target(f,r) for r in rels(z,f) if internal(r)}
    return [lookup[n.get(R+'id')] for n in root.findall('./'+P+tag+'IdLst/'+P+tag+'Id')]
def canvas(z):
    s=X.fromstring(z[D]).find(P+'sldSz')
    return tuple(int(s.get(k))/PT for k in ('cx','cy'))
def transplant(z,t):
    """Copy the entire template design closure, never sample slides.
    Keep source media, notes, charts and their part names stable."""
    pr=X.fromstring(z[D]); tr=X.fromstring(t[D])
    rs=rels(z,D); rt=rels(t,D)
    ct=X.fromstring(z[T]); tt=X.fromstring(t[T])
    overrides={v.get('PartName','')[1:]:v.get('ContentType') for v in tt if v.tag==C+'Override'}
    defaults={v.get('Extension'):v.get('ContentType') for v in tt if v.tag==C+'Default'}
    mapping={}
    def add(f):
        if f in mapping: return mapping[f]
        if f.startswith('ppt/slides/'): raise ValueError('Layout points to an example slide: resolve its action link first')
        g=f if f.startswith(('ppt/slideLayouts/','ppt/slideMasters/')) else pp.join(pp.dirname(f),'adapt_'+pp.basename(f))
        while g in z and g!=f: g=pp.join(pp.dirname(g),'a_'+pp.basename(g))
        mapping[f]=g
        z[g]=t[f]
        typ=overrides.get(f,defaults.get(f.split('.')[-1]))
        if not typ: raise ValueError('Unknown content type '+f)
        for item in list(ct):
            if item.get('PartName')=='/'+g: ct.remove(item)
        X.SubElement(ct,C+'Override',PartName='/'+g,ContentType=typ)
        if relpath(f) in t:
            rr=rels(t,f)
            for r in rr:
                if internal(r): r.set('Target',pp.relpath(add(target(f,r)),pp.dirname(g)))
            z[relpath(g)]=xml(rr)
        return g
    original_themes={target(D,r) for r in rs if kind(r)=='theme' and internal(r)}
    for el in list(rs):
        if kind(el) in ('slideMaster','theme'): rs.remove(el)
    ids={}
    for r in rt:
        if kind(r) in ('slideMaster','theme'):
            h=add(target(D,r)); key='rIdAdapt'+str(len(ids)+1)
            while any(q.get('Id')==key for q in rs): key+='x'
            ids[r.get('Id')]=key
            X.SubElement(rs,K+'Relationship',Id=key,Type=r.get('Type'),Target=pp.relpath(h,'ppt'))
    # A notes master may share the outgoing slide theme. Rebind that shared edge only.
    theme=next((target(D,r) for r in rs if kind(r)=='theme' and internal(r)),None)
    if theme:
        for r in rs:
            if kind(r)!='notesMaster' or not internal(r): continue
            part=target(D,r);nr=rels(z,part);changed=False
            for rel in nr:
                if kind(rel)=='theme' and internal(rel) and target(part,rel) in original_themes:
                    rel.set('Target',pp.relpath(theme,pp.dirname(part))); changed=True
            if changed: z[relpath(part)]=xml(nr)
    for tag in ('sldMasterIdLst','sldSz','defaultTextStyle'):
        old=pr.find(P+tag); new=tr.find(P+tag)
        pos=list(pr).index(old) if old is not None else len(pr)
        if old is not None: pr.remove(old)
        if new is not None:
            for n in new.findall(P+'sldMasterId'): n.set(R+'id',ids[n.get(R+'id')])
            pr.insert(pos,new)
    z[D]=xml(pr,z[D]);z[relpath(D)]=xml(rs);z[T]=xml(ct)
    return mapping

def reachable(z):
    todo=['']; seen={T}
    while todo:
        f=todo.pop()
        if f in seen: continue
        if f and f not in z: raise ValueError('Dangling relationship '+f)
        seen.add(f)
        if relpath(f) in z:
            seen.add(relpath(f))
            todo.extend(target(f,r) for r in rels(z,f) if internal(r))
    return seen-{''}
def write(z,dest):
    parts=reachable(z); ct=X.fromstring(z[T])
    for v in list(ct):
        if v.tag==C+'Override' and unquote(v.get('PartName')[1:]) not in parts: ct.remove(v)
    z[T]=xml(ct)
    with zipfile.ZipFile(dest,'w',8) as h:
        for f in sorted(parts): h.writestr(f,z[f])
def ph(s): return s.find('./*/'+P+'nvPr/'+P+'ph')
def role(s):
    v=ph(s)
    return v.get('type','obj') if v is not None else ''
def idx(s):
    v=ph(s)
    return v.get('idx','0') if v is not None else None
def txt(s): return ''.join(v.text or '' for v in s.iter() if v.tag in (A+'t',M+'t'))
def shapes(x):
    return [s for s in x.find(P+'cSld/'+P+'spTree') if s.tag not in {P+'nvGrpSpPr',P+'grpSpPr',P+'extLst'}]
def sid(s):
    v=s.find('.//'+P+'cNvPr')
    return v.get('id') if v is not None else '?'
def xf(s):
    if s.tag==P+'graphicFrame': return s.find(P+'xfrm')
    return s.find('./*/'+A+'xfrm')
def geom(s):
    v=xf(s)
    if v is None: return
    a=v.find(A+'off');b=v.find(A+'ext')
    if a is not None and b is not None:
        return [int(o.get(k))/PT for o,k in [(a,'x'),(a,'y'),(b,'cx'),(b,'cy')]]
def put(s,b):
    v=xf(s)
    if v is None:
        if s.tag==P+'graphicFrame':
            v=X.Element(P+'xfrm');s.insert(1,v)
        else:
            u=s.find(P+'spPr')
            if u is None: return False
            v=X.Element(A+'xfrm');u.insert(0,v)
    for j,(t,ks) in enumerate([('off',('x','y')),('ext',('cx','cy'))]):
        n=v.find(A+t)
        if n is None: n=X.SubElement(v,A+t)
        for k,c in zip(ks,b[2*j:]): n.set(k,str(round(c*PT)))
    return True

TITLE=('title','ctrTitle')
EXTRA=('ftr','dt','sldNum','hdr')
MEDIA=('chart','tbl','pic','media','dgm','clipArt')
def classify(s):
    if s.tag==P+'pic': return 'pic'
    if s.find('.//'+A+'tbl') is not None: return 'tbl'
    if s.find('.//{*}chart') is not None: return 'chart'
    if s.tag==P+'graphicFrame': return 'media'
    if s.tag!=P+'sp': return 'compound'
    if not txt(s).strip():
        # A placeholder may draw a real image, a math field, a linked hotspot
        # or a colored key even when it contains no nonempty text runs.
        if s.find('./'+P+'spPr/'+A+'blipFill') is not None: return 'pic'
        if (any(k.startswith(R) for n in s.iter() for k in n.attrib)
            or any(n.tag in (A+'fld',A+'hlinkClick',A+'hlinkHover',M+'oMath') for n in s.iter())
            or any(s.find('./'+P+'spPr/'+A+k) is not None for k in ('solidFill','pattFill','gradFill','ln'))):
            return 'art'
    if role(s) in TITLE: return 'title'
    if role(s) in EXTRA+('subTitle',): return role(s)
    if not txt(s).strip(): return 'empty' if ph(s) is not None else 'art'
    return 'body'

def slots(l,m):
    out=[]
    for s in shapes(l):
        if ph(s) is None: continue
        typ=role(s); box=geom(s)
        if not box:
            family= 'title' if typ in TITLE else typ if typ in EXTRA else 'body'
            box=next((geom(u) for u in shapes(m) if role(u)==family),None)
        if box and min(box[2:])>0:
            out.append(dict(type=typ,idx=idx(s),box=box,vertical=ph(s).get('orient')=='vert'))
    return out

def layouts(z):
    for master in seq(z,D,'sldMaster'):
        m=X.fromstring(z[master])
        for f in seq(z,master,'sldLayout'):
            l=X.fromstring(z[f])
            yield dict(layout=f,master=master,name=l.find(P+'cSld').get('name'),type=l.get('type'),slots=slots(l,m))

def matches(typ,slot):
    k=slot['type']
    if typ=='title': return k in TITLE
    if typ=='body': return k in ('obj','body')
    if typ in MEDIA: return k==typ or k=='obj' or (typ=='pic' and k=='clipArt')
    return typ==k

def assign(items,lay,w,h,sw):
    avail=sorted(lay['slots'],key=lambda b:b['box'][0])
    score=0; result={}
    # Reserve specialized placeholders before consuming generic object slots.
    for obj in sorted(items,key=lambda v:(v['role']=='body',v['before'][0])):
        typ=obj['role']; c=[v for v in avail if matches(typ,v)]
        if not c: continue
        def quality(v):
            x,y,a,b=v['box']
            q=(4 if v['type']==typ else 0)+min(8,a*b/(w*h)*20)
            if typ=='title': q+=a/w*15
            if a<w*.6 and typ in MEDIA+('body',):
                q-=min(4,abs((x+a/2)/w-(obj['before'][0]+obj['before'][2]/2)/sw)*6)
            if typ=='body' and b<h*.19: q-=15
            if v['vertical']: q-=45
            if x<-.5 or y<-.5 or x+a>w+1 or y+b>h+1: q-=80
            return q
        best=max(c,key=quality); avail.remove(best)
        result[obj['id']]=best
        score+=60+quality(best)
    score-=7*sum(s['type'] not in EXTRA for s in avail)
    if lay['type']=='title' and not any(o['role']=='subTitle' for o in items): score-=35
    if lay['type'] in ('obj','twoObj','twoTxTwoObj','tx') and len(items)>1: score+=6
    return score,result

def overlap(a,b):
    return max(0,min(a[0]+a[2],b[0]+b[2])-max(a[0],b[0]))*max(0,min(a[1]+a[3],b[1]+b[3])-max(a[1],b[1]))
def inside(b): return [round(i,2) for i in b]
def contain(src,dst):
    x,y,w,h=dst
    scale=min(w/max(1,src[2]),h/max(1,src[3]))
    a,b=src[2]*scale,src[3]*scale
    return [x+(w-a)/2,y+(h-b)/2,a,b]
def fallback(items,res,w,h):
    # First try to subdivide a generic content region. No fake placeholder IDs.
    need=[i for i in items if i['id'] not in res and i['role'] in ('body','subTitle')+MEDIA]
    if not need: return
    body=[i for i in items if i['id'] in res and i['role'] in ('body',)+MEDIA]
    title=next((res[i['id']]['box'] for i in items if i['role']=='title' and i['id'] in res),None)
    if len(body)==1:
        region=res[body[0]['id']]['box']
    else:
        top=max(.22*h,title[1]+title[3]+8 if title else 0)
        region=[.07*w,top,.86*w,.89*h-top]
    if region[3]<50: return
    x,y,a,b=region
    order=sorted(body+need,key=lambda i:(i['before'][1]//45,i['before'][0]))
    n=len(order);cols=2 if n>=2 and a>360 else 1;rows=math.ceil(n/cols)
    for j,i in enumerate(order):
        slot=res.setdefault(i['id'],{'idx':None,'type':'fallback'})
        slot['box']=[x+(j%cols)*a/cols,y+(j//cols)*b/rows,a/cols-8,b/rows-6]
        slot['subdivision']=True

def rect_ink(t,lay,w,h):
    """Detect full-canvas solid shapes that can invalidate theme text contrast."""
    l=X.fromstring(t[lay['layout']]); m=X.fromstring(t[lay['master']])
    for x in ([l] if l.get('showMasterSp')=='0' else [l,m]):
        for s in reversed(shapes(x)):
            b=geom(s)
            if b and b[2]>=w-.5 and b[3]>=h-.5:
                rgb=s.find('./'+P+'spPr/'+A+'solidFill/'+A+'srgbClr')
                if rgb is not None:
                    def lum(code):
                        a=[c/255 for c in bytes.fromhex(code)]
                        return sum(w*(c/12.92 if c<=.04045 else ((c+.055)/1.055)**2.4)
                                   for c,w in zip(a,(.2126,.7152,.0722)))
                    y=lum(rgb.get('val'))
                    def ratio(v): return (max(y,v)+.05)/(min(y,v)+.05)
                    theme=X.fromstring(t[edge(t,lay['master'],'theme')])
                    colors={}
                    for key in ('dk1','lt1','dk2','lt2'):
                        node=theme.find('.//'+A+'clrScheme/'+A+key)
                        if node is not None and len(node):
                            code=node[0].get('lastClr',node[0].get('val',''))
                            if re.fullmatch('[0-9a-fA-F]{6}',code): colors[key]=ratio(lum(code))
                    if colors:
                        return max(colors,key=colors.get)
        if x.find('./'+P+'cSld/'+P+'bg') is not None: break

def tune_contrast(t,lay,x,ink,changes):
    master=X.fromstring(t[lay['master']])
    scheme=X.fromstring(t[edge(t,lay['master'],'theme')]).find('.//'+A+'clrScheme')
    lums={}
    for n in scheme:
        if not len(n): continue
        val=n[0].get('lastClr',n[0].get('val',''))
        if not re.fullmatch('[0-9a-fA-F]{6}',val): continue
        lums[n.tag[len(A):]]=sum(w*(c/12.92 if c<=.04045 else ((c+.055)/1.055)**2.4)
            for c,w in zip([q/255 for q in bytes.fromhex(val)],(.2126,.7152,.0722)))
    if not all(k in lums for k in ('dk1','lt1')): return
    dark,light=sorted(('dk1','lt1'),key=lums.get)
    mapping=master.find(P+'clrMap')
    if mapping is None: return
    background=mapping.get('bg1','lt1')
    if ink in lums: background=dark if lums[ink]>.45 else light
    if background not in lums: return
    base=lums[background]
    def contrast(k):
        b=lums.get(k,base)
        return (max(b,base)+.05)/(min(b,base)+.05)
    if x.find('.//'+A+'hlinkClick') is not None:
        colors=dict(mapping.attrib); changed=False
        for k in ('hlink','folHlink'):
            if contrast(colors.get(k,k))<4.5:
                colors[k]=max((light,dark),key=contrast);changed=True
        if changed:
            cm=X.Element(P+'clrMapOvr')
            X.SubElement(cm,A+'overrideClrMapping',colors)
            x.insert(1,cm)
            changes.append('Mapped low-contrast hyperlinks to readable theme colors on this slide')
    if dark!='lt1' and base>.35: return
    for tb in x.iter(A+'tbl'):
        # Resolve inverted Office table styles without overriding explicit data encodings.
        if any(c.find(A+'solidFill') is not None for c in tb.iter(A+'tcPr')): continue
        props=tb.find(A+'tblPr')
        for j,row in enumerate(tb.findall(A+'tr')):
            header=j==0 and props is not None and props.get('firstRow') in ('1','true')
            for cell in row.findall(A+'tc'):
                p=cell.find(A+'tcPr')
                if p is None: p=X.SubElement(cell,A+'tcPr')
                if any(e.tag.endswith('Fill') for e in p): continue
                X.SubElement(X.SubElement(p,A+'solidFill'),A+'schemeClr',val=dark if header else light)
                for r in cell.iter(A+'r'):
                    rp=r.find(A+'rPr')
                    if rp is None: rp=X.Element(A+'rPr');r.insert(0,rp)
                    if any(e.tag.endswith('Fill') for e in rp): continue
                    fill=X.Element(A+'solidFill');rp.insert(int(rp.find(A+'ln') is not None),fill)
                    X.SubElement(fill,A+'schemeClr',val=light if header else dark)
        changes.append('Set unstyled table cells to contrasting theme pairs, check explicit overrides')

def font_size(s,b,typ):
    w,h=b[2:]; is_title=typ=='title'
    top,low=(32,22) if is_title else (22,16)
    if typ in EXTRA: top,low=12,10
    pars=[txt(p) for p in s.findall('./'+P+'txBody/'+A+'p')]
    for size in range(top,low-1,-1):
        width=max(1,(w-(16 if is_title else 34))/size)
        lines=sum(max(1,math.ceil(sum(1.02 if ord(c)>255 else .55 for c in p)/width)) for p in pars)
        if lines*size*1.28+max(0,len(pars)-1)*6<=h-5: return size,True
    return low,False

def textstyle(s,size,ink):
    body=s.find(P+'txBody')
    if body is None: return
    bp=body.find(A+'bodyPr')
    if bp is not None:
        for key in ('anchor','anchorCtr','lIns','rIns','tIns','bIns'): bp.attrib.pop(key,None)
        for key in ('spAutoFit','normAutofit','noAutofit'):
            for v in bp.findall(A+key): bp.remove(v)
        bp.set('wrap','square')
    # A custom cover can be remapped to a bulleted body by ApplyTheme.
    # Preserve the unbulleted subtitle without altering explicit source lists.
    if role(s)=='subTitle':
        for para in body.findall(A+'p'):
            ppnode=para.find(A+'pPr')
            if ppnode is None:
                ppnode=X.Element(A+'pPr');para.insert(0,ppnode)
            if not any(v.tag in (A+'buAutoNum',A+'buChar',A+'buBlip',A+'buNone') for v in ppnode):
                pos=next((i for i,v in enumerate(ppnode) if v.tag in (A+'tabLst',A+'defRPr',A+'extLst')),len(ppnode))
                ppnode.insert(pos,X.Element(A+'buNone'))
    for r in body.iter(A+'r'):
        rp=r.find(A+'rPr')
        if rp is None:
            rp=X.Element(A+'rPr');r.insert(0,rp)
        rp.set('sz',str(100*size))
        for n in list(rp):
            if n.tag in (A+'latin',A+'ea',A+'cs',A+'solidFill'): rp.remove(n)
        if ink:
            fill=X.Element(A+'solidFill');rp.insert(int(rp.find(A+'ln') is not None),fill)
            X.SubElement(fill,A+'schemeClr',val=ink)

def resize_table(s,b,warnings):
    table=s.find('.//'+A+'tbl')
    cols=table.findall('./'+A+'tblGrid/'+A+'gridCol')
    rows=table.findall(A+'tr')
    for dim,group,key in [(b[2],cols,'w'),(b[3],rows,'h')]:
        total=sum(int(el.get(key)) for el in group)
        for el in group: el.set(key,str(round(dim*PT*int(el.get(key))/max(total,1))))
    spans=[max([sum(1 if ord(c)>255 else .55 for c in txt(cell)) for r in rows
          for cell in r.findall(A+'tc')[j:j+1]]+[1]) for j in range(len(cols))]
    size=min([17,b[3]/max(1,len(rows))/1.45]+[(int(c.get('w'))/PT-7)/n for c,n in zip(cols,spans)])
    if size<12: warnings.append('Inspect table wrapping and row height')
    for c in table.iter(A+'tc'):
        prop=c.find(A+'tcPr')
        if prop is not None: prop.set('marL','38100');prop.set('marR','38100')
        for r in c.iter(A+'r'):
            rp=r.find(A+'rPr')
            if rp is None:
                rp=X.Element(A+'rPr');r.insert(0,rp)
            rp.set('sz',str(int(max(size,12))*100))

def bind(s,v,inherit):
    par=s.find('./*/'+P+'nvPr')
    if par is None: return
    old=ph(s)
    if old is not None: par.remove(old)
    if v and v['idx'] is not None:
        mark=X.Element(P+'ph',idx=str(v['idx']))
        if v['type']!='obj': mark.set('type',v['type'])
        par.insert(0,mark)
    if inherit and xf(s) is not None: s.find(P+'spPr').remove(xf(s))

def signature(z,f):
    from layers import visual_signature
    x=X.fromstring(z[f])
    def data(s):
        return dict(id=sid(s),kind=s.tag.split('}')[-1],
                    text=[v.text or '' for v in s.iter() if v.tag in (A+'t',M+'t')],
                    resources=[v for n in s.iter() for k,v in n.attrib.items() if k.startswith(R)],
                    math=[digest(xml(n)) for n in s.iter(M+'oMath')],
                    drawing=visual_signature(s),
                    grid=[len(r.findall(A+'tc')) for r in s.iter(A+'tr')])
    records=[data(s) for s in shapes(x)]
    seen={}
    def visit(g):
        for r in rels(z,g):
            if kind(r) in ('slideLayout','notesMaster','slideMaster','theme'): continue
            if not internal(r) or kind(r)=='slide':
                seen[g+'#'+r.get('Id')]=r.get('Target')
                continue
            v=target(g,r)
            seen[g+'#'+r.get('Id')]=v
            if v not in seen:
                seen[v]=digest(z[v]);visit(v)
    visit(f)
    return dict(objects=records,related=seen)

def describe(z,f):
    x=X.fromstring(z[f]);layout=edge(z,f,'slideLayout')
    master=edge(z,layout,'slideMaster')
    inherited={v['idx']:v['box'] for v in slots(X.fromstring(z[layout]),X.fromstring(z[master]))}
    items=[]
    for s in shapes(x):
        b=geom(s) or inherited.get(idx(s))
        items.append(dict(id=sid(s),role=classify(s),source_idx=idx(s),before=inside(b or [0,0,0,0]),text=txt(s),node=s))
    return x,items

def adapt(z,t,f,all_layouts,old_size,rule):
    from layers import prepare, register, pin
    unexpected=set(rule)-set('layout roles slots sizes boxes ink background reason decorations overlays'.split())
    if unexpected: raise ValueError('Unknown page rule '+str(unexpected))
    added,changes,warnings=prepare(z,f,rule,old_size)
    x,items=describe(z,f)
    sw,sh=old_size; w,h=canvas(t)
    for name in ('roles','slots','sizes','boxes'):
        if set(rule.get(name,{}))-{i['id'] for i in items}: raise ValueError('Unknown shape in '+name+' '+f)
    if len({i['id'] for i in items})!=len(items): raise ValueError('Ambiguous shape IDs in '+f)
    # An unmarked heading requires geometric or explicit evidence.
    for i in items:
        if i['id'] in rule.get('roles',{}): i['role']=rule['roles'][i['id']]
    if not any(i['role']=='title' for i in items):
        choices=[i for i in items if i['role']=='body' and i['before'][1]<.18*sh and i['before'][2]>.35*sw]
        if choices:
            min(choices,key=lambda i:i['before'][1])['role']='title'
            warnings.append('Check inferred title')
    pairs=register(items,rule,added)
    if pairs: warnings.append('Confirm registered layers '+str(pairs))
    real=[i for i in items if i['role'] not in ('art','empty','compound','keep') and i['id'] not in pairs]
    candidates=[l for l in all_layouts if not rule.get('layout') or rule['layout'] in (l['layout'],l['name'])]
    if not candidates: raise ValueError('Unknown layout '+str(rule))
    if rule.get('layout') and len(candidates)>1: raise ValueError('Duplicate layout name: specify exact part')
    score,lay,res=max(((a,l,b) for l in candidates for a,b in [assign(real,l,w,h,sw)]),key=lambda v:v[0])
    for k,j in rule.get('slots',{}).items():
        if not any(i['id']==k for i in items): raise ValueError('Unknown source object '+k)
        v=next((u for u in lay['slots'] if u['idx']==str(j)),None)
        if not v: raise ValueError('Unresolved target slot '+str(j))
        res[k]=v
    res=copy.deepcopy(res)
    if len({a['idx'] for a in res.values()})!=len(res): raise ValueError('Duplicate target slot')
    fallback(real,res,w,h)
    for k,box in rule.get('boxes',{}).items():
        if k in res: res[k]['box']=list(map(float,box))
    pin(items,pairs,res)
    ink=rule.get('ink',rect_ink(t,lay,w,h))
    if ink: changes.append('Theme foreground '+ink+' for solid backdrop or user override')
    c=x.find(P+'cSld');bg=c.find(P+'bg')
    if bg is not None:
        c.remove(bg);changes.append('Replaced local background by inherited design')
        if bg.find('.//'+A+'blip') is not None: raise ValueError('Unresolved picture background')
    x.attrib.pop('showMasterSp',None)
    o=x.find(P+'clrMapOvr')
    if o is not None: x.remove(o)
    tune_contrast(t,lay,x,ink,changes)
    if x.find(P+'timing') is not None: warnings.append('Check transitions and animation timing in playback')
    for i in items:
        s=i.pop('node'); k=i['id']; typ=i['role']; source=i['before']; slot=res.get(k)
        if typ=='empty':
            i.update(mode='unused placeholder removed')
            c.find(P+'spTree').remove(s);continue
        inherited=bool(slot and not slot.get('subdivision') and s.tag==P+'sp')
        if slot:
            b=slot['box'][:]
            if typ in ('pic','media'): b=contain(source,b)
        elif typ=='title':
            b=[w*.06,h*.04,w*.88,h*.15];warnings.append('No title slot, check fallback')
        else:
            b=contain(source,[source[0]*w/sw,source[1]*h/sh,source[2]*w/sw,source[3]*h/sh])
            warnings.append('Check preserved free object '+k)
        if typ=='pic' and slot: inherited=False
        if k in rule.get('boxes',{}):
            b=list(map(float,rule['boxes'][k])); inherited=False
        if slot and slot.get('subdivision'): warnings.append('Shared content area; check object '+k)
        if typ=='compound' and s.tag!=P+'grpSp':
            warnings.append('Unresolved compound object '+k+'; inspect in editor')
            continue
        bind(s,slot,inherited)
        if not inherited and min(b[2:])>0 and not put(s,b): warnings.append('Unresolved transform '+k)
        if k in pairs:
            i.update(after=inside(b),target_idx=None,target_type='overlay',mode='registered')
            continue
        if typ in ('title','body','subTitle')+EXTRA:
            size,ok=font_size(s,b,typ);size=int(rule.get('sizes',{}).get(k,size))
            if not ok: warnings.append('Text fit risk '+k)
            textstyle(s,size,ink); i['point_size']=size
        if typ=='tbl': resize_table(s,b,warnings)
        i.update(after=inside(b),target_idx=slot['idx'] if slot else None,
                 target_type=slot['type'] if slot else None,mode='inherited' if inherited else 'explicit')
    rr=rels(z,f)
    for r in rr:
        if kind(r)=='slideLayout': r.set('Target',pp.relpath(lay['layout'],pp.dirname(f)))
    return xml(x,z[f]),xml(rr),dict(layout=lay['layout'],name=lay['name'],master=lay['master'],
        assignments=items,warnings=warnings,changes=changes)

def audit(src,tgt,out,rules=None):
    from layers import prepare, visible, design_assets
    rules=rules or {}
    s,t,z=map(read,(src,tgt,out)); reachable(z)
    expected=seq(s,D,'sld');actual=seq(z,D,'sld')
    issues=[];checks=[]
    if len(actual)!=len(expected) or not expected: issues.append('Slide count mismatch or empty')
    if canvas(t)!=canvas(z): issues.append('Canvas mismatch')
    old_theme=edge(s,D,'theme')
    for r in rels(s,D):
        if kind(r)=='notesMaster' and internal(r):
            m=target(D,r)
            if m not in z or s[m]!=z[m]: issues.append('Missing or changed notes master')
            elif old_theme and edge(s,m,'theme')==old_theme and edge(t,D,'theme'):
                if edge(z,m,'theme')!=edge(z,D,'theme'): issues.append('Stale shared notes theme')
    w,h=canvas(z)
    for n,(a,b) in enumerate(zip(expected,actual),1):
        rule=rules.get(str(n),{})
        added,edits,_=prepare(s,a,rule,canvas(s))
        u=signature(s,a);v=signature(z,b)
        empty={sid(el) for el in shapes(X.fromstring(s[a])) if classify(el)=='empty'
               and el.find('.//'+A+'blip') is None and not any(
                  k.startswith(R) for node in el.iter() for k in node.attrib)}
        # Compare the on-slide drawing references again, independent of empty-slot classification.
        def paints(z,f):
            return sorted((sid(el),q.get(R+'embed',''),q.get(R+'link',''))
                          for el in shapes(X.fromstring(z[f])) for q in el.iter(A+'blip'))
        if paints(s,a)!=paints(z,b): issues.append(f'{n}: Visible picture references changed')
        u['objects']=[o for o in u['objects'] if o['id'] not in empty]
        err=[]
        if a!=b: err.append('Slide order or part changed')
        if X.fromstring(z[b]).get('show')!=X.fromstring(s[a]).get('show'): err.append('Slide visibility changed')
        if X.fromstring(z[b]).find(P+'cSld/'+P+'bg') is not None: err.append('Unexpected local background')
        if u['objects']!=v['objects']: err.append('Text, math, grid, object IDs or order changed')
        if u['related']!=v['related']: err.append('Linked data, media, notes, chart, workbook or URL changed')
        chain=[];x=b;y=b
        for k in ('slideLayout','slideMaster','theme'):
            x=edge(z,x,k);y=x if k=='slideLayout' else edge(t,y,k)
            if not x or y not in t or z[x]!=t[y]: err.append('Wrong design part '+k);break
            if not design_assets(t,z,y,x): err.append('Changed template media '+k)
            chain.append(dict(part=x,template_part=y,sha256=digest(z[x])))
        _,objs=describe(z,b)
        from layers import register
        _,original=describe(s,a)
        frames={ob['id']:ob['before'] for ob in objs}
        old={ob['id']:ob['before'] for ob in original}
        for key,anchor in register(original,rule,added).items():
            if key not in frames or anchor not in frames: err.append('Missing registered layer '+key);continue
            def normalized(frames):
                x,y,w0,h0=frames[anchor]; u,v,a0,b0=frames[key]
                return [(u-x)/max(w0,.01),(v-y)/max(h0,.01),a0/max(w0,.01),b0/max(h0,.01)]
            if max(abs(i-j) for i,j in zip(normalized(old),normalized(frames)))>.002:
                err.append('Layer moved relative to anchor '+key)
        for ob in objs:
            key=ob['id']; g=ob['before']
            if ob['role']=='pic' and key in old and min(g[2:]+old[key][2:])>0:
                ratio=g[2]*old[key][3]/(g[3]*old[key][2])
                if abs(ratio-1)>.01: err.append('Source picture distorted '+key)
        known={p['idx'] for p in slots(X.fromstring(z[chain[0]['part']]),X.fromstring(z[chain[1]['part']]))} if len(chain)>1 else set()
        vis,risks=visible(z,b,objs,w,h); err+=vis
        boxes=[];bound=set()
        for ob in objs:
            k=ob['source_idx'];box=ob['before'];oid=ob['id']
            if k is not None:
                if k in bound or k not in known: err.append('Invalid or duplicate placeholder '+k)
                bound.add(k)
            if not min(box[2:]): risks.append('Unknown geometry '+oid)
            if min(box)<-1 or box[0]+box[2]>w+1 or box[1]+box[3]>h+1: risks.append('Outside canvas '+oid)
            for key,other in boxes:
                if overlap(box,other)>25: risks.append('Inspect intersection '+key+' / '+oid)
            boxes.append((oid,box))
        checks.append(dict(page=n,design=chain,issues=err,geometry_review=risks,source=u,layer_actions=edits,matched=not err))
        issues.extend(f'{n}: {q}' for q in err)
    return dict(integrity='failed' if issues else 'pass',issues=issues,pages=checks,render_review='pending',
                output_sha256=digest(out.read_bytes()),source_sha256=digest(src.read_bytes()),template_sha256=digest(tgt.read_bytes()))

def tabulate(z,f):
    # Explicit caches and workbook identities let agents reconcile numbers without recopying objects.
    tables=[];charts=[]
    for s in shapes(X.fromstring(z[f])):
        for table in s.iter(A+'tbl'):
            tables.append(dict(id=sid(s),rows=[[txt(c) for c in r.findall(A+'tc')] for r in table.findall(A+'tr')]))
        for chart in s.findall('.//{*}chart'):
            r=next((r for r in rels(z,f) if r.get('Id')==chart.get(R+'id') and internal(r)),None)
            if r is None: continue
            part=target(f,r);root=X.fromstring(z[part])
            data=[]
            for ser in root.findall('.//{*}ser'):
                values={}
                for child in ser:
                    key=child.tag.split('}')[-1]
                    if key in ('tx','cat','val','xVal','yVal','bubbleSize'):
                        values[key]=dict(formula=[e.text for e in child.findall('.//{*}f')],
                            cache=[e.text for e in child.findall('.//{*}v')])
                data.append(values)
            charts.append(dict(id=sid(s),part=part,series=data,workbook=edge(z,part,'package')))
    return dict(tables=tables,charts=charts)

def migrate(src,tgt,out,rules):
    z=read(src);t=read(tgt)
    layouts_list=list(layouts(t));pages=[];new={}
    files=seq(z,D,'sld')
    if not files or not layouts_list: raise ValueError('Need real source slides and target layouts')
    if set(rules)-set(map(str,range(1,len(files)+1))): raise ValueError('Page override out of range')
    for n,f in enumerate(files,1):
        new[f],new[relpath(f)],row=adapt(z,t,f,layouts_list,canvas(z),rules.get(str(n),{}))
        notes=edge(z,f,'notesSlide')
        note=''
        if notes:
            for s in shapes(X.fromstring(z[notes])):
                if role(s)=='body': note+='\n'.join(txt(p) for p in s.iter(A+'p'))
        row.update(page=n,locator=f'{src.name} slide {n}',notes=note)
        pages.append(row)
    z.update(new);transplant(z,t);write(z,out)
    return pages

def main():
    from layers import inventory
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('mode',choices=['inspect','run','verify'])
    a.add_argument('--source',type=Path,required=True)
    a.add_argument('--template',type=Path,required=True)
    a.add_argument('--case',type=Path,default=Path('/input/case.json'))
    a.add_argument('--out',type=Path,default=Path('/app/output'))
    a.add_argument('--rules',type=Path)
    a.add_argument('--name',default='adapted.pptx')
    a.add_argument('--render',action='store_true')
    args=a.parse_args()
    s,t,d=args.source,args.template,args.out
    deck=d/args.name
    if deck.parent.resolve()!=d.resolve() or deck.suffix.lower()!='.pptx' or deck.resolve() in [s.resolve(),t.resolve()]:
        raise ValueError('Choose a separate PPTX basename')
    if d.resolve() in (s.resolve().parent,t.resolve().parent): raise ValueError('Use a separate output folder')
    d.mkdir(exist_ok=True,parents=True)
    rules=json.loads(args.rules.read_text(encoding='utf-8-sig')) if args.rules else {}
    if args.mode=='verify':
        check=audit(s,t,deck,rules);save(d/'integrity.json',check)
        print(check['integrity'],check['issues']);return int(bool(check['issues']))
    src,tgt=read(s),read(t)
    overview=dict(source=str(s),template=str(t),source_pt=canvas(src),target_pt=canvas(tgt),
                  layouts=list(layouts(tgt)),source_pages=[],source_sha256=digest(s.read_bytes()),template_sha256=digest(t.read_bytes()),python=sys.version.split()[0])
    for n,f in enumerate(seq(src,D,'sld'),1):
        x,items=describe(src,f)
        for i in items: i.pop('node')
        overview['source_pages'].append(dict(page=n,part=f,objects=items,layers=inventory(src,f),notes=edge(src,f,'notesSlide'),**tabulate(src,f)))
    save(d/'inventory.json',overview)
    if args.mode=='inspect':
        print('pages',len(overview['source_pages']),'layouts',len(overview['layouts']));return 0
    case=json.loads(args.case.read_text(encoding='utf-8-sig'))
    contract=case.get('output_contract',{})
    fields=contract.get('properties',contract.get('fields',contract)) if isinstance(contract,dict) else contract
    if isinstance(fields,dict): fields=list(fields)
    if not isinstance(fields,list): fields=[]
    keys=[i.get('name',i.get('field')) if isinstance(i,dict) else i for i in fields]
    if isinstance(contract,dict):
        for k in ('required','required_fields'):
            if isinstance(contract.get(k),list): keys+=contract[k]
    result={k:None for k in keys if isinstance(k,str) and k not in ('required','required_fields','properties','type','additionalProperties')}
    result.update(case_id=case['case_id'],sources=[dict(path=str(p),sha256=digest(p.read_bytes())) for p in (s,t,args.case)],status='partial',uncertainties=['Pending source cross-check, visual review and original output_contract completion'])
    if 'uncertainty' in result: result['uncertainty']=result['uncertainties']
    save(d/'result.json',result)
    pages=migrate(s,t,deck,rules)
    save(d/'changes.json',dict(version='5.0',rules=rules,pages=pages))
    evidence=[dict(page=p['page'],source=p['locator'],objects=[dict(id=i['id'],role=i['role'],text=i['text']) for i in p['assignments']],notes=p['notes']) for p in pages]
    save(d/'evidence.json',evidence)
    (d/'notes.md').write_text('\n\n'.join('## '+p['locator']+'\n\n'+(p['notes'] or '[No source body notes]') for p in pages),encoding='utf8')
    check=audit(s,t,deck,rules);save(d/'integrity.json',check)
    result.update(artifacts={'presentation':deck.name,'mapping':'changes.json','integrity':'integrity.json','notes':'notes.md'},
                  evidence=evidence,slides=[dict(page=p['page'],layout=p['name'],warnings=p['warnings']+c['geometry_review']) for p,c in zip(pages,check['pages'])],
                  changes=['Retained source slide graph; replaced template design and remapped placeholders. See changes.json.'])
    if case.get('slide_count') and str(case['slide_count'])!=str(len(pages)):
        result['uncertainties'].append('Requested slide count differs; resolve authorized scope explicitly')
    if check['issues']: result['uncertainties']+=check['issues']
    save(d/'result.json',result)
    print('pages',len(pages),'integrity',check['integrity'],'review',result['status'])
    for p in result['slides']: print(p['page'],p['layout'],p['warnings'])
    if check['issues']: print(check['issues']); return 2
    if args.render:
        import subprocess
        pdf=deck.with_suffix('.pdf')
        rc=subprocess.run([sys.executable,str(Path(__file__).with_name('render_slides.py')),'--deck',str(deck),
             '--output-dir',str(d/'pages'),'--pdf',str(pdf),'--manifest',str(d/'render.json'),'--dpi','120']).returncode
        if rc or json.loads((d/'render.json').read_text(encoding='utf8'))['page_count']!=len(pages):
            result['uncertainties'].append('Export failed or page count mismatch. Check renderer, hidden slides and fonts.')
            save(d/'result.json',result);return 3
        result['artifacts'].update(pdf=pdf.name,render='render.json')
        save(d/'result.json',result)
    return 0
if __name__=='__main__':
    try: sys.exit(main())
    except (KeyError,ValueError,OSError,X.ParseError,zipfile.BadZipFile) as exc:
        sys.exit('Migration incomplete: '+str(exc))
