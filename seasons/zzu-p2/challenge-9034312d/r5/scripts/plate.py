#!/usr/bin/env python3
"""Compile cited physical and procedural views to a single editable SVG."""
from pathlib import Path
from collections import defaultdict, Counter
import argparse, copy, json, re, sys
import xml.etree.ElementTree as ET
import diagram_tool as d
from routecheck import route_geometry, same_paint

INK, MUTED, TEAL = '#142F45', '#405C71', '#006958'
# colour, dashes, English and Chinese legend
STYLES = {
    'light':('#AE5500','', 'Light','光路'), 'data':('#5143A5','8 5','Data','数据'),
    'material':('#006E62','', 'Material','物料'), 'power':('#BA4127','9 4 2 4','Power','供能'),
    'joint':('#586B74','3 4','Attachment','装配'), 'order':('#244561','','Sequence','步骤'),
    'return':('#A2412C','6 4','Return','返回')}
# Abstract vector symbols. Only selected by explicit declaration.
ICONS = {
    'cell':'M-15 -21 V21 H15 V-21 Z M-15 -3 H15 M-9 5 H9 M-9 12 H9',
    'emitter':'M-19 -9 A11 11 0 1 0 -19 9 A11 11 0 0 0 -19 -9 M-2 -7 L16 -17 M-2 0 H22 M-2 7 L16 17',
    'detector':'M-24 -12 L-7 -4 M-24 0 H-7 M-24 12 L-7 4 M-3 -19 V19 H10 V-19 Z M10 0 H23',
    'display':'M-25 -18 H25 V12 H-25 Z M0 12 V20 M-13 20 H13',
    'vessel':'M-19 -20 V15 Q-19 21 -13 21 H13 Q19 21 19 15 V-20 M-19 1 H19 M-19 -11 H-12',
    'probe':'M-5 17 V-14 A5 5 0 0 1 5 -14 V17 A5 5 0 0 1 -5 17 M0 -19 V-24 H16',
    'filter':'M-22 -19 H22 L5 3 V19 L-5 22 V3 Z M-12 -11 H12',
    'pump':'M-19 0 A19 19 0 1 0 19 0 A19 19 0 1 0 -19 0 M-8 -11 L13 0 L-8 11 Z',
}
def require(ok, why):
    if not ok:
        raise ValueError(why)

def el(parent, tag, **attrs):
    return ET.SubElement(parent,d.svg_tag(tag),{k.replace('_','-'): d.fmt(v) if isinstance(v,float) else str(v) for k,v in attrs.items() if v!=''})

def g(parent,key,**attrs):
    return el(parent,'g',id=key,**attrs)

def rect(parent,x,y,w,h,fill,stroke='',r=0):
    return el(parent,'rect',x=x,y=y,width=w,height=h,fill=fill,stroke=stroke,rx=r)

def label(parent,key,text,x,y,width,sz=17,color=INK,bold=False,align='start',limit=1,**attrs):
    if not text: return
    lines=d.normalize_text_lines(text,width/1.08,sz)
    require(len(lines)<=limit and all(d.text_width(line,sz)<=width for line in lines),
            f'Text overflow at {key}. Shorten or widen: {text}')
    t=el(parent,'text',id=key,x=x,y=y,font_size=sz,font_weight=700 if bold else 400,unwrapped=text,
         text_anchor=align,fill=color,**attrs)
    for i,line in enumerate(lines):
        el(t,'tspan',x=x,y=y+sz*(.34+(i-(len(lines)-1)/2)*1.32)).text=line

def line(parent,key,pts,kind,**attrs):
    c,dash=STYLES[kind][:2]
    path='M '+' L '.join(d.fmt(x)+' '+d.fmt(y) for x,y in pts)
    el(parent,'path',id=key,d=path,stroke=c,stroke_dasharray=dash,stroke_width=2.7,
        stroke_linejoin='round',fill='none',marker_end='' if kind=='joint' else f'url(#tip-{kind})',**attrs)

def document(scene, origin):
    for k in ('case_id','title','sources','refs'):
        require(scene.get(k),'Missing '+k)
    for name,src in scene['sources'].items():
        path=origin/src['path']
        if path.is_file():
            sha=d.sha256_file(path)
            require(src.get('sha256',sha)==sha,'Changed source '+name)
            src['sha256']=sha
            src['path']=str(path.resolve())
        else:
            require(re.fullmatch(r'[a-f0-9]{64}',src.get('sha256','')),'Missing input '+str(path))
    for name,(doc,where) in scene['refs'].items():
        require(doc in scene['sources'] and where.strip(),'Unknown source or empty locator '+name)

def build(scene):
    zh=scene.get('lang','en')=='zh'
    def tr(en,cn): return cn if zh else en
    refs=scene['refs']
    parts=scene.get('parts',{})
    links=scene.get('links',{})
    frames=scene.get('frames',{})
    steps=scene.get('steps',{})
    arrows=scene.get('arrows',{})
    names=[k for table in (parts,links,frames,steps,arrows) for k in table]
    require(len(names)==len(set(names)) and all(re.fullmatch('[A-Za-z][A-Za-z0-9_]*',x) for x in names),'Use distinct short IDs starting with a letter.')
    require(parts or steps,'Need at least one view')
    require(not (links or frames) or parts,'Missing parts')
    require(not arrows or steps,'Missing steps')
    for k,row in {**parts,**frames,**steps}.items():
        require(row[0].strip(),'Empty label '+k)
    terms={k:v[0] for k,v in {**parts,**frames,**scene.get('terms',{})}.items()}
    require(not set(scene.get('terms',{})).intersection(names),'Term and object IDs collide')
    for k,v in scene.get('terms',{}).items():
        require(len(v)==2 and v[1] in refs,'Uncited term '+k)
    require(all('{' not in v and '}' not in v for v in terms.values()),'Names must be literal. Reference names in details or steps.')
    used=defaultdict(list)
    def expand(key,text):
        def replace(m):
            k=m[1]
            require(k in terms,'Unresolved reference '+k+' in '+key)
            used[k].append(key)
            return terms[k]
        result=re.sub(r'\{(\w+)\}',replace,text)
        require('{' not in result and '}' not in result,'Malformed reference '+key)
        return result
    mapping={}
    def obj(parent,k,ref,kind,**data):
        require(ref in refs,'Missing locator for '+k)
        mapping[k]=dict(source=refs[ref],ref=ref,kind=kind,**data)
        return g(parent,kind+'-'+k,data_ref=ref,data_key=k,**{'data_'+n:v for n,v in data.items()})
    kinds=[]
    for a,b,kind,tag,ref in links.values():
        require(kind in STYLES and kind not in ['order','return'],'Unknown link kind '+kind)
        if kind not in kinds: kinds.append(kind)
    # Rank the procedure independently of the physical paths.
    layers=[]
    seen=set()
    incoming=defaultdict(list)
    outgoing=defaultdict(list)
    back=[]
    for k,(a,b,tag,ref,*mode) in arrows.items():
        require(a in steps and b in steps and a!=b,'Bad step edge '+k)
        if mode:
            require(mode==['return'] and tag.strip(),'Return needs a condition '+k)
            back.append(k)
        else:
            incoming[b].append(k)
            outgoing[a].append(k)
    while len(seen)<len(steps):
        row=[k for k in steps if k not in seen and all(arrows[e][0] in seen for e in incoming[k])]
        require(row,'Cycle without explicit return')
        layers.append(row)
        seen.update(row)
    rank={k:i for i,row in enumerate(layers) for k in row}
    # A long connection reserves an empty corridor at each intermediate level.
    # This preserves unequal branches without inventing dummy actions or edges.
    slots=[row.copy() for row in layers]
    for k,(a,b,tag,ref,*mode) in arrows.items():
        if mode:
            require(rank[a]>rank[b],'Return must run to an earlier action: '+k)
        else:
            for i in range(rank[a]+1,rank[b]): slots[i].append(k)
    def prior(k,i):
        if k in arrows:
            a=arrows[k][0]
            return slots[i-1].index(a if rank[a]==i-1 else k)
        return sum(slots[i-1].index(a if rank[a]==i-1 else e)
                   for e in incoming[k] for a in [arrows[e][0]])/len(incoming[k])
    for i in range(1,len(slots)):
        slots[i].sort(key=lambda k:prior(k,i))
        layers[i]=[k for k in slots[i] if k in steps]
    if len(steps)>1:
        for k in steps: require(incoming[k] or outgoing[k] or scene.get('independent'),'Isolated step '+k)
    if arrows: kinds.append('order')
    if back: kinds.append('return')
    require(len(back)<=1,'Use free layout for multiple returns')
    # Give a nested split or merge room for each arm on the adjoining rank.
    weights={k:max(1,len(incoming[k]),len(outgoing[k])) for k in steps}
    def span(row): return sum(weights.get(k,1) for k in row)
    cols=max([max(len(r),span(r) if len(r)>1 else 1) for r in slots]+[1])
    left=False
    if back:
        a,b=arrows[back[0]][:2]
        sides=[slots[rank[k]] for k in (a,b)]
        if not all(row[-1]==k for row,k in zip(sides,(a,b))):
            require(all(row[0]==k for row,k in zip(sides,(a,b))),
                    'Return endpoints must share an outside margin. Reorder parallel steps or use free layout.')
            left=True
    gutter=246 if back else 0
    width=max(int(scene.get('width',1200)),88+len(parts)*230+max(len(parts)-1,0)*152,
              cols*465+gutter+100,186*len(kinds)+96)
    ph=scene.get('part_height',174)
    sh=scene.get('step_height',108)
    require(130<=ph<=350 and 88<=sh<=350,'Adjust part_height / step_height')
    # Reserve type area before drawing. Keep user-defined minima and all live text.
    def extent(text,w,size):
        return len(d.normalize_text_lines(re.sub(r'[{](\w+)[}]',lambda m:terms.get(m[1],m[0]),text),w/1.08,size)) if text else 0
    def slot_width(row,k): return (width-48-gutter)*weights.get(k,1)/span(row)-40
    for i,row in enumerate(layers):
        for k in row:
            avail=slot_width(slots[i],k)-115
            a,b,_=steps[k]
            need=extent(a,avail,19)*26+extent(b,avail,16)*22
            sh=max(sh,need+38)
    if parts:
        avail=(width-88-(len(parts)-1)*152)/len(parts)-18
        for a,b,icon,_ in parts.values():
            ph=max(ph,(60 if icon else 0)+extent(a,avail,18)*24+extent(b,avail,15)*20+40)
    require(sh<=350 and ph<=350,'Widen scene or shorten labels')
    gap=76
    top=75
    worktop=top+(ph+136 if parts else 0)
    bottom=worktop+(len(layers)*(sh+gap)-gap+86 if steps else 0)
    height=bottom+(72 if kinds else 14)+(48 if scene.get('note') else 0)
    root=ET.Element(d.svg_tag('svg'),{'width':str(width),'height':str(height),'viewBox':f'0 0 {width} {height}',
        'data-plate-version':'1','font-family':scene.get('font',d.DEFAULT_STYLE['font_family']),'role':'img'})
    el(root,'title').text=expand('heading',scene['title'])
    defs=el(root,'defs')
    for kind in kinds:
        if kind=='joint': continue
        m=el(defs,'marker',id='tip-'+kind,refX=10,refY=5,markerWidth=11,markerHeight=11,
             viewBox='0 0 10 10',orient='auto',markerUnits='userSpaceOnUse')
        el(m,'path',d='M0 0 L10 5 L0 10 Z',fill=STYLES[kind][0])
    rect(root,0,0,width,height,'white')
    rect(root,36,23,6,31,TEAL)
    label(root,'heading',root[0].text,57,38,width-100,26,INK,True)
    def header(layer,y,title):
        rect(layer,36,y,width-72,2,'#CFDCE1')
        label(layer,'title-'+layer.get('id'),title,38,y+24,width-80,18,TEAL,True)
    ports={}
    def pin(layer,endpoint,x,y):
        require(endpoint not in ports,'Port reused '+endpoint+'; give each distinct interface a unique name')
        ports[endpoint]=[x,y]
        el(layer,'circle',id='pin-'+endpoint,cx=x,cy=y,r=3.8,fill=INK,data_port=endpoint)
    if parts:
        view=g(root,'apparatus')
        header(view,top,expand('title-apparatus',scene.get('apparatus',tr('Apparatus','装置与连接'))))
        y=top+86
        cw=(width-88-(len(parts)-1)*152)/len(parts)
        boxes={}
        for i,k in enumerate(parts):
            boxes[k]=(44+i*(cw+152),y,cw,ph)
        for left,right,ref in scene.get('left_of',[]):
            require(ref in refs and boxes[left][0]<boxes[right][0], 'Check cited left/right order: '+left+' vs '+right)
        occupied=set()
        for k,(text,members,ref) in frames.items():
            indices=[list(parts).index(m) for m in members]
            require(indices and indices==list(range(indices[0],indices[-1]+1)) and not occupied.intersection(members),'Group must span consecutive, distinct parts')
            occupied.update(members)
            x=boxes[members[0]][0]-12
            w=boxes[members[-1]][0]+cw+12-x
            boxes[k]=(x,y-36,w,ph+48)
            frame=obj(view,k,ref,'frame',members=' '.join(members))
            rect(frame,x,y-36,w,ph+48,'#F1F7F8','#A6C1C6',10)
            label(frame,'frame-label-'+k,text,x+14,y-18,w-28,16,TEAL,True)
        for k,(text,detail,symbol,ref) in parts.items():
            x,py,w,h=boxes[k]
            p=obj(view,k,ref,'part')
            rect(p,x,py,w,h,'#FFFFFF','#8AA7B5',8)
            if symbol:
                require(symbol in ICONS,'Unrecognized symbol '+symbol)
                flip=''
                if symbol in ('emitter','detector'):
                    for a,b,kind,_,_ in links.values():
                        if kind!='light': continue
                        src,dst=a.split('.')[0],b.split('.')[0]
                        if k==(src if symbol=='emitter' else dst) and boxes[src][0]>boxes[dst][0]:
                            flip=' scale(-1 1)'
                el(p,'path',id='symbol-'+k,d=ICONS[symbol],stroke=TEAL,stroke_width=2.6,
                   fill='none',stroke_linejoin='round',transform=f'translate({x+w/2} {py+35})'+flip)
            nlines=extent(text,w-18,18)
            dlines=extent(detail,w-18,15)
            ymid=py+(h+(58 if symbol else 0))/2
            label(p,'name-'+k,text,x+w/2,ymid-(10*dlines+5 if detail else 0),w-18,18,INK,True,'middle',4)
            label(p,'detail-'+k,expand('detail-'+k,detail),x+w/2,ymid+12*nlines+5,w-18,15,MUTED,False,'middle',4)
        def end(ep):
            pair=ep.split('.')
            require(len(pair)==2 and pair[0] in boxes and re.fullmatch(r'[\w-]+',pair[1]),'Use ID.port: '+ep)
            return pair[0]
        groups=defaultdict(list)
        for k,(a,b,kind,tag,ref) in links.items():
            aa,bb=end(a),end(b)
            x1,_,w1,_=boxes[aa]
            x2,_,w2,_=boxes[bb]
            gapx=abs(x2+w2/2-x1-w1/2)-(w1+w2)/2
            require(120<=gapx<=155,'Connect adjacent units or frame boundaries only: '+k)
            groups[round(min(x1+w1,x2+w2)/(cw+152))].append(k)
        for keys in groups.values():
            require(len(keys)<=ph//(76 if scene.get('pins') else 50),'Increase part_height for parallel links')
            for j,k in enumerate(keys):
                a,b,kind,tag,ref=links[k]
                x1,_,w1,_=boxes[end(a)]
                x2,_,w2,_=boxes[end(b)]
                start,stop=(x1+w1,x2) if x1<x2 else (x1,x2+w2)
                yy=y+ph*(j+.6)/len(keys)
                l=obj(view,k,ref,'link',start=a,end=b,channel=kind)
                pin(l,a,start,yy)
                pin(l,b,stop,yy)
                for ep,px,anchor in [(a,start,'start' if start<stop else 'end'),(b,stop,'end' if start<stop else 'start')]:
                    if ep in scene.get('pins',{}):
                        label(l,'port-'+ep,scene['pins'][ep],px,yy+16,abs(stop-start)/2-4,12,INK,True,anchor)
                line(l,'wire-'+k,[(start,yy),(stop,yy)],kind)
                label(l,'tag-'+k,expand('tag-'+k,tag),(start+stop)/2,yy-22,abs(stop-start)-5,14,STYLES[kind][0],True,'middle',2)
    require(set(scene.get('pins',{}))<=set(ports),'Unused pin label')
    if steps:
        route=g(root,'procedure')
        header(route,worktop,expand('title-procedure',scene.get('procedure',tr('Method','操作流程'))))
        pos={}
        corridors={}
        for i,row in enumerate(slots):
            cursor=44+(gutter if left else 0)
            for j,k in enumerate(row):
                sw=slot_width(row,k)
                x=cursor
                cursor+=sw+40
                y=worktop+60+i*(sh+gap)
                corridors[i,k]=(x,y,sw)
                if k not in steps: continue
                text,detail,ref=steps[k]
                s=obj(route,k,ref,'step',level=i+1)
                pos[k]=(x,y,sw)
                rect(s,x,y,sw,sh,'#EFF5F8' if i%2==0 else '#F7F9FB','#D0DFE6',6)
                rect(s,x,y,6,sh,TEAL if i==len(layers)-1 else INK)
                no=str(i+1).zfill(2)+(chr(97+layers[i].index(k)) if len(layers[i])>1 else '')
                label(s,'index-'+k,no,x+48,y+sh/2,69,22,TEAL,True,'middle')
                n=extent(text,sw-115,19)
                m=extent(detail,sw-115,16)
                label(s,'action-'+k,expand('action-'+k,text),x+96,y+sh/2-(11*m+5 if detail else 0),sw-115,19,INK,True,'start',5)
                label(s,'condition-'+k,expand('condition-'+k,detail),x+96,y+sh/2+13*n+5,sw-115,16,MUTED,False,'start',6)
        occupied=[]
        for k,(a,b,tag,ref,*mode) in arrows.items():
            xa,ya,wa=pos[a]
            xb,yb,wb=pos[b]
            kind='return' if mode else 'order'
            objedge=obj(route,k,ref,'arrow',start=a,end=b,channel=kind)
            if mode:
                xx=54 if left else width-54
                points=[(xa if left else xa+wa,ya+sh/2),(xx,ya+sh/2),
                        (xx,yb+sh/2),(xb if left else xb+wb,yb+sh/2)]
                tx,ty,tw,align=xx+(11 if left else -11),(ya+yb+sh)/2,206,'start' if left else 'end'
            else:
                points=[]
                for i in range(rank[a],rank[b]):
                    u,v,w=corridors[i,a if i==rank[a] else k]
                    x,y,z=corridors[i+1,b if i+1==rank[b] else k]
                    l,r=max(u,x),min(u+w,x+z)
                    require(r-l>=64,'Crossed branches. Reorder parallel steps or use free layout: '+k)
                    mx=(l+r)/2
                    if not points:
                        points=[(mx,v+sh)]
                        tx,ty,tw,align=mx+13,v+sh+gap/2,(r-l)/2-20,'start'
                    elif abs(points[-1][0]-mx)>.01:
                        points.extend([(points[-1][0],v+sh/2),(mx,v+sh/2)])
                    if i+1==rank[b]: points.append((mx,y))
            require(points not in occupied,'Duplicate step transition '+k)
            occupied.append(points)
            line(objedge,'wire-'+k,points,kind)
            label(objedge,'tag-'+k,expand('tag-'+k,tag),tx,ty,tw,15,STYLES[kind][0],True,align,5 if mode else 3)
    if kinds:
        legend=g(root,'legend')
        rect(legend,36,bottom,width-72,1.5,'#BCCDD4')
        for i,kind in enumerate(kinds):
            x=45+i*(width-90)/len(kinds)
            line(legend,'sample-'+kind,[(x,bottom+34),(x+49,bottom+34)],kind)
            label(legend,'key-'+kind,STYLES[kind][3 if zh else 2],x+62,bottom+34,120,15,INK,True)
    if scene.get('note'):
        note,ref=scene['note']
        require(ref in refs,'Uncited note')
        label(root,'note',expand('note',note),44,height-32,width-90,15,MUTED,False,'start',2,data_ref=ref)
        mapping['note']={'source':refs[ref],'ref':ref,'kind':'note'}
    # Preserve calculated dimensions across linked edits and later replays.
    if steps: scene['step_height']=sh
    if parts: scene['part_height']=ph
    original={e.get('id'):e.attrib.pop('unwrapped') for e in root.iter(d.svg_tag('text'))}
    return root,dict(mappings=mapping,uses=dict(used),layers=layers,ports=ports,legend=kinds,left_of=scene.get('left_of',[]),labels=original)

def textmap(root,ledger):
    # A tspan boundary can consume a space or split a token. Match displayed
    # glyph sequences first, then restore the source's whitespace for audit.
    text={e.get('id'):''.join(e.itertext()) for e in root.iter(d.svg_tag('text'))}
    labels=ledger['labels']
    require(set(text)==set(labels),'Text id mismatch')
    for key,val in text.items():
        require(''.join(val.split())==''.join(labels[key].split()),'Text mismatch '+key)
    return labels

def scrub(root):
    r=copy.deepcopy(root)
    for e in r.iter(d.svg_tag('text')):
        e[:]=[]
        e.text=None
    for title in r.iter(d.svg_tag("title")): title.text=None
    return ET.tostring(r)

def verify(root,scene,ledger):
    ids=[e.get('id') for e in root.iter() if e.get('id')]
    require(len(ids)==len(set(ids)),'Duplicate SVG id')
    readback,paths,graph=route_geometry(root,scene,STYLES)
    same_paint(root,build(scene)[0])
    ledger.update(measured_paths=paths,procedure_graph=graph)
    for k,row in scene.get('expect',{}).items():
        require(readback.get(k)==row,'Endpoint or order mismatch '+k+': '+str(readback.get(k))+' vs '+str(row))
    expected=set(scene.get('links',{}))|set(scene.get('arrows',{}))
    require(set(readback)==expected,'Missing or extra edge')
    ledger['actual_edges']=readback
    ledger['without_independent_target']=sorted(expected-set(scene.get('expect',{})))
    ledger['visible_text']=textmap(root,ledger)
    return readback

def run(args):
    scene=d.read_json(args.scene)
    document(scene,args.scene.resolve().parent)
    if args.check_svg:
        root,ledger=build(scene)
        verify(ET.parse(args.check_svg).getroot(),scene,ledger)
        print(json.dumps({k:ledger[k] for k in ('actual_edges','measured_paths','procedure_graph','without_independent_target')},
                         ensure_ascii=False,indent=2))
        return 0
    out=args.out
    require(out,'Supply --out or --check-svg')
    stem=d.safe_stem(args.stem)
    out.mkdir(parents=True,exist_ok=True)
    files={k:out/(stem+'.'+k) for k in ['svg','pdf','png','scene.json','audit.json']}
    require(not any(p.exists() for p in files.values()),'Use a fresh output directory or --stem')
    changes=[]
    if args.edit:
        before,old=build(scene)
        patch=d.read_json(args.edit)
        require(args.before and args.before.is_file(),'Pass --before original.svg')
        require(ET.tostring(ET.parse(args.before).getroot())==ET.tostring(before),'Before SVG differs from scene. Preserve manual edits separately.')
        require(patch.get('ref') in scene['refs'] and patch.get('reason'),'Supply edit reason and ref from workorder')
        k=patch['rename']
        field=next((f for f in ('parts','terms','frames') if k in scene.get(f,{})),None)
        require(field and scene[field][k][0]==patch['old'] and patch['new'].strip(),'Name or ID mismatch')
        scene[field][k][0]=patch['new']
        changes.append(dict(patch,before_sha256=d.sha256_file(args.before),locator=scene['refs'][patch['ref']]))
    root,ledger=build(scene)
    if args.edit:
        literal=patch['old']
        prev=textmap(before,old)
        curr=textmap(root,ledger)
        for key,value in prev.items():
            if literal in value and literal in curr[key].replace(patch['new'],''):
                raise ValueError('Unlinked repeated name in '+key+'. Use {ID} for shared names or edit unique labels individually.')
        require(scrub(root)==scrub(before),'Unrequested layout or connector change')
        diff=[key for key,value in curr.items() if value!=prev[key]]
        allowed=set(ledger['uses'].get(k,[]))|{'name-'+k,'frame-label-'+k}
        require(diff and set(diff)<=allowed,'Unexpected text changes '+str(diff))
        changes[0].update(changed_text_ids=diff,unchanged_geometry=True)
    ledger.update(case_id=scene['case_id'],version='plate/1.1',sources=scene['sources'],refs=scene['refs'],
                  changes=changes,uncertainty=scene.get('uncertainty',[]),status='partial',
                  review='Compare literal source, units, port roles and both previews manually before finalizing.')
    d.write_json(files['scene.json'],scene)
    ET.ElementTree(root).write(files['svg'],encoding='utf-8',xml_declaration=True)
    try:
        verify(ET.parse(files['svg']).getroot(),scene,ledger)
        w,h=int(root.get('width')),int(root.get('height'))
        dpi=scene.get('dpi',180)
        require(72<=dpi<=1200 and w*h*(dpi/96)**2<90000000,'Choose practical DPI / canvas size')
        ledger['export']=d.export_svg(files['svg'].resolve(),files['png'].resolve(),files['pdf'].resolve(),w,h,dpi,args.renderer)
        png=ledger['png']=d.png_details(files['png'])
        pdf=ledger['pdf']=d.pdf_details(files['pdf'])
        require(pdf['signature_valid'] and pdf.get('pages',1)==1,'Invalid PDF or extra page')
        if 'page_points' in pdf:
            require(all(abs(u-v)<1.5 for u,v in zip(pdf['page_points'],(w*.75,h*.75))),'PDF size mismatch')
        if png['checked']:
            require(png['pixel_std']>1 and png['pixels']==ledger['export']['expected_png_pixels'],'Blank or wrong size preview')
        if pdf.get('all_fonts_embedded') is False: ledger['uncertainty'].append('PDF font embedding unconfirmed')
        ledger['status']='needs_review'
    except Exception as exc:
        ledger['failure']=str(exc)
    ledger['artifacts']={k:dict(path=p.name,sha256=d.sha256_file(p)) for k,p in files.items() if p.is_file()}
    d.write_json(files['audit.json'],ledger)
    print(ledger['status'],files['audit.json'],ledger.get('failure',''))
    return int('failure' in ledger)*2

if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('scene',type=Path)
    cli.add_argument('--out',type=Path)
    cli.add_argument('--check-svg',type=Path,help='Read actual wires in a saved plate without writing or rendering')
    cli.add_argument('--stem',default='figure')
    cli.add_argument('--renderer',choices=['auto','browser','cairosvg'],default='auto')
    cli.add_argument('--edit',type=Path)
    cli.add_argument('--before',type=Path)
    try: sys.exit(run(cli.parse_args()))
    except (ValueError,KeyError,TypeError,IndexError,AttributeError,d.DiagramError,ET.ParseError,OSError) as exc:
        sys.exit('Check scene or edit: '+str(exc))
