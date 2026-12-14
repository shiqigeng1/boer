"""OPC drawing checks. Relationships alone do not prove a picture is painted."""
from __future__ import annotations
import copy, re
from migrate import A,P,R,X,PT,xml,rels,relpath,edge,kind,internal,target,digest,shapes,sid,geom,txt,overlap

def images(z,f,s):
    by_id={r.get('Id'):r for r in rels(z,f)}
    records=[]
    for blip in s.iter():
        if blip.tag.split('}')[-1] not in ('blip','svgBlip'): continue
        for k in ('embed','link'):
            rid=blip.get(R+k)
            if not rid: continue
            r=by_id.get(rid)
            if r is None: raise ValueError(f'Missing image relationship {f} {rid}')
            part=target(f,r) if internal(r) else None
            raw=z[part] if part else b''
            alpha=(raw.startswith(b'\x89PNG') and len(raw)>25 and
                   (raw[25] in (4,6) or b'tRNS' in raw[:4096]))
            records.append(dict(ref=rid,part=part,sha256=digest(raw) if part else None,
                external=not part,possible_alpha=alpha or any('alpha' in el.tag for el in blip.iter())))
    return records

def inventory(z,f):
    root=X.fromstring(z[f])
    bg=root.find(P+'cSld/'+P+'bg')
    layers=[]
    if bg is not None and images(z,f,bg):
        layers.append(dict(layer='local background',assets=images(z,f,bg)))
    for s in shapes(root):
        if images(z,f,s):
            layers.append(dict(layer='slide',id=sid(s),assets=images(z,f,s)))
    for tag in ('slideLayout','slideMaster'):
        f=edge(z,f,tag)
        x=X.fromstring(z[f])
        if images(z,f,x): layers.append(dict(layer=tag,part=f,assets=images(z,f,x)))
    return layers

def promote(bg,key):
    fill=bg.find('.//'+A+'blipFill')
    if fill is None: raise ValueError('Unsupported image background: inspect original')
    s=X.Element(P+'pic')
    nv=X.SubElement(s,P+'nvPicPr')
    X.SubElement(nv,P+'cNvPr',id=key,name='Source background '+key,descr='Original slide picture background')
    X.SubElement(X.SubElement(nv,P+'cNvPicPr'),A+'picLocks',noChangeAspect='1')
    X.SubElement(nv,P+'nvPr')
    bf=copy.deepcopy(fill); bf.tag=P+'blipFill';s.append(bf)
    pr=X.SubElement(s,P+'spPr')
    X.SubElement(X.SubElement(pr,A+'prstGeom',prst='rect'),A+'avLst')
    return s

def prepare(z,f,rule,old_size):
    # Work on a private copy. Never infer permission to discard from repetition or opacity.
    root=X.fromstring(z[f]); c=root.find(P+'cSld'); tree=c.find(P+'spTree')
    bg=c.find(P+'bg'); src=images(z,f,bg) if bg is not None else []
    log=[]; warnings=[]; dropped=set(); added=None
    disposition=rule.get('background','review')
    if disposition not in ('review','content','decoration'): raise ValueError('Unknown background policy')
    if 'background' in rule and not src: raise ValueError('No local picture background in '+f)
    deco=rule.get('decorations',[])
    if not isinstance(deco,list): raise ValueError('decorations must list shape IDs')
    if (disposition=='decoration' or deco) and not str(rule.get('reason') or '').strip():
        raise ValueError('Supply an explicit source for permission to replace decorations')
    def drop(parent,obj):
        dropped.update(i['ref'] for i in images(z,f,obj));parent.remove(obj)
    for key in deco:
        obj=next((s for s in shapes(root) if sid(s)==str(key)),None)
        if obj is None or obj.tag!=P+'pic' or txt(obj) or obj.find('.//'+A+'hlinkClick') is not None or obj.find('.//'+A+'hlinkHover') is not None:
            raise ValueError('Only a verified, unlinked decorative picture may be removed: '+str(key))
        drop(tree,obj);log.append('Removed decorative picture '+str(key)+': '+rule['reason'])
    if src:
        if disposition=='decoration':
            drop(c,bg); log.append('Removed decorative background: '+rule['reason'])
        else:
            from migrate import put
            added=str(1+max(int(q.get('id')) for q in root.iter(P+'cNvPr')))
            obj=promote(bg,added)
            put(obj,[0,0,*old_size])
            tree.insert(2,obj); c.remove(bg)
            log.append('Promoted local background to bottom editable picture '+added)
            if disposition=='review': warnings.append('Unclassified picture background retained; verify content and registration')
            if obj.find('.//'+A+'tile') is not None: warnings.append('Compare tiled background coverage')
    if dropped:
        rr=rels(z,f)
        used={v for n in root.iter() for k,v in n.attrib.items() if k.startswith(R)}
        for r in list(rr):
            if kind(r)=='image' and r.get('Id') in dropped-used: rr.remove(r)
        z[relpath(f)]=xml(rr)
    if log: z[f]=xml(root,z[f])
    return added,log,warnings

def register(items,rule,added):
    """Pin overlays to an image, keeping one coordinate frame across size changes."""
    pairs={str(k):str(v) for k,v in rule.get('overlays',{}).items()}
    by_id={i['id']:i for i in items}
    for k,base in list(pairs.items()):
        if base=='background': base=added
        if (k not in by_id or base not in by_id or by_id[base]['role']!='pic' or
            base in pairs or k in rule.get('boxes',{}) or k in rule.get('slots',{})):
            raise ValueError('Need independent picture anchor and no conflicting slots/boxes: '+k)
        pairs[k]=base
    for j,i in enumerate(items):
        if i['role']!='pic' or i['id'] in pairs or i['id'] in rule.get('boxes',{}) or i['id'] in rule.get('slots',{}): continue
        b=i['before']
        for other in reversed(items[:j]):
            a=other['before']
            if other['role']=='pic' and other['id'] not in pairs and min(a[2:]+b[2:])>0 and overlap(a,b)>.94*b[2]*b[3]:
                # With a promoted background use automatic registration only for equal extents.
                if other['id']!=added or b[2]*b[3]>.90*a[2]*a[3]:
                    pairs[i['id']]=other['id'];break
    return pairs

def pin(items,pairs,res):
    by_id={i['id']:i for i in items}
    from migrate import contain
    for k,base in pairs.items():
        a=by_id[base]['before']; b=by_id[k]['before']
        if base not in res or min(a[2:])<=0: raise ValueError('Cannot register against missing frame '+base)
        x,y,w,h=contain(a,res[base]['box']); scale=w/a[2]
        box=[x+(b[0]-a[0])*scale,y+(b[1]-a[1])*scale,b[2]*scale,b[3]*scale]
        res[k]=dict(type='overlay',idx=None,box=box,subdivision=True)
        by_id[k]['registered_to']=base

def frozen(e):
    return (e.tag,sorted(e.attrib.items()),e.text or '',[frozen(c) for c in e])

def visual_signature(s):
    return [frozen(n) for n in s.iter() if n.tag in (P+'blipFill',A+'blipFill',A+'hlinkClick',A+'hlinkHover')]

def visible(z,f,objs,w,h):
    risks=[];errors=[]
    x=X.fromstring(z[f]); by_id={sid(node):node for node in shapes(x)}
    if x.get('show','1') in ('0','false'): risks.append('Hidden slide: compare audience export')
    for j,item in enumerate(objs):
        key=item['id']; node=by_id[key]; b=item['before']
        if item['role'] not in ('pic','chart','tbl') and not images(z,f,node): continue
        nv=node.find('.//'+P+'cNvPr')
        if nv is not None and nv.get('hidden') in ('true','1'): errors.append('Hidden object '+key)
        if min(b[2:])<=0 or overlap([0,0,w,h],b)<.995*b[2]*b[3]: errors.append('Clipped or empty object '+key)
        for asset in images(z,f,node):
            if asset['external']: errors.append('Unembedded linked image '+key)
            if asset['possible_alpha']: risks.append('Inspect alpha and registration '+key)
        if any(n.get('amt')=='0' for n in node.iter(A+'alphaModFix')): errors.append('Transparent to zero '+key)
        for upper in objs[j+1:]:
            other=by_id[upper['id']]
            if overlap(upper['before'],b)<.995*b[2]*b[3]: continue
            fill=other.find(P+'spPr/'+A+'solidFill')
            rect=other.find(P+'spPr/'+A+'prstGeom')
            if (fill is not None and rect is not None and rect.get('prst')=='rect'
                    and not any('alpha' in q.tag for q in fill.iter())):
                errors.append('Covered by solid rectangle '+key)
            else: risks.append('Check covering layer '+upper['id']+' over '+key)
    return errors,risks

def design_assets(t,z,template,actual):
    for tr in rels(t,template):
        if kind(tr) not in ('image','audio','video'): continue
        ar=next((r for r in rels(z,actual) if r.get('Id')==tr.get('Id')),None)
        if ar is None or not internal(ar) or not internal(tr) or z[target(actual,ar)]!=t[target(template,tr)]:
            return False
    return True
