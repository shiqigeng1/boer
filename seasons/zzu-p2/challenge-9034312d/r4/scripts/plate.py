#!/usr/bin/env python3
"""Compile cited physical and procedural views to a single editable SVG."""
from pathlib import Path
from collections import defaultdict, Counter
import argparse, copy, json, re, sys
import xml.etree.ElementTree as ET
import diagram_tool as d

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
            require(mode==['return'] and tag,'Return needs a condition '+k)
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
    for k,(a,b,tag,ref,*mode) in arrows.items():
        require((rank[a]>rank[b] if mode else rank[b]==rank[a]+1),'Use free layout for non-adjacent forward edges: '+k)
    if len(steps)>1:
        for k in steps: require(incoming[k] or outgoing[k] or scene.get('independent'),'Isolated step '+k)
    if arrows: kinds.append('order')
    if back: kinds.append('return')
    require(len(back)<=1,'Use free layout for multiple returns')
    cols=max([len(r) for r in layers]+[1])
    gutter=200 if back else 0
    width=max(int(scene.get('width',1200)), 88+len(parts)*216+max(len(parts)-1,0)*152,
              cols*440+gutter+100,180*len(kinds)+96)
    ph=scene.get('part_height',154)
    sh=scene.get('step_height',100)
    require(130<=ph<=350 and 88<=sh<=350,'Adjust part_height / step_height')
    gap=62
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
            label(p,'name-'+k,text,x+w/2,py+h/2+(4 if symbol else -18 if detail else 0),w-18,18,INK,True,'middle',2)
            label(p,'detail-'+k,expand('detail-'+k,detail),x+w/2,py+h-27,w-18,15,MUTED,False,'middle',2)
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
        for i,row in enumerate(layers):
            sw=(width-88-gutter-40*(len(row)-1))/len(row)
            for j,k in enumerate(row):
                text,detail,ref=steps[k]
                s=obj(route,k,ref,'step',level=i+1)
                x=44+j*(sw+40)
                y=worktop+60+i*(sh+gap)
                pos[k]=(x,y,sw)
                rect(s,x,y,sw,sh,'#EFF5F8' if i%2==0 else '#F7F9FB','#D0DFE6',6)
                rect(s,x,y,6,sh,TEAL if i==len(layers)-1 else INK)
                no=str(i+1).zfill(2)+(chr(97+j) if len(row)>1 else '')
                label(s,'index-'+k,no,x+48,y+sh/2,69,22,TEAL,True,'middle')
                label(s,'action-'+k,expand('action-'+k,text),x+96,y+sh*(.27 if detail else .5),sw-112,19,INK,True)
                label(s,'condition-'+k,expand('condition-'+k,detail),x+96,y+sh*.68,sw-115,16,MUTED,False,'start',2)
        occupied=[]
        for k,(a,b,tag,ref,*mode) in arrows.items():
            xa,ya,wa=pos[a]
            xb,yb,wb=pos[b]
            kind='return' if mode else 'order'
            objedge=obj(route,k,ref,'arrow',start=a,end=b,channel=kind)
            if mode:
                require(len(layers[rank[a]])==len(layers[rank[b]])==1,'Return needs single-column source and destination')
                xx=width-54
                points=[(xa+wa,ya+sh/2),(xx,ya+sh/2),(xx,yb+sh/2),(xb+wb,yb+sh/2)]
                tx,ty,tw,align=xx-9,(ya+yb+sh)/2,155,'end'
            else:
                # Align fork arms directly over their destination, join arms under their source.
                mx=(xa+wa/2 if wa<=wb else xb+wb/2)
                require(xa<mx<xa+wa and xb<mx<xb+wb,'Staggered or crossed branches require free layout')
                points=[(mx,ya+sh),(mx,yb)]
                tx,ty,tw,align=mx+13,yb-gap/2,min(wa,wb)*.47-12,'start'
            require(points not in occupied,'Duplicate step transition '+k)
            occupied.append(points)
            line(objedge,'wire-'+k,points,kind)
            label(objedge,'tag-'+k,expand('tag-'+k,tag),tx,ty,tw,15,STYLES[kind][0],True,align,2)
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
    readback={}
    get=lambda key:d.find_by_id(root,key)
    for node in root.iter(d.svg_tag('g')):
        if node.get('data-channel') is None: continue
        key=node.get('data-key')
        a,b,kind=[node.get('data-'+s) for s in ('start','end','channel')]
        wire=get('wire-'+key)
        require(wire.get('marker-end')==(None if kind=='joint' else f'url(#tip-{kind})'),'Incorrect arrow '+key)
        sample=get('sample-'+kind)
        for field in ('stroke','stroke-dasharray','marker-end'):
            require(sample.get(field)==wire.get(field),'Legend mismatch '+key)
        if key in scene.get('links',{}):
            for i,name in [(0,a),(-1,b)]:
                point=d.parse_path(wire.get('d'))[i]
                pin=get('pin-'+name)
                require(all(abs(u-float(pin.get(v)))<.01 for u,v in zip(point,('cx','cy'))),'Detached pin '+name)
        readback[key]=[a,b,kind]
    for k,row in scene.get('expect',{}).items():
        require(readback.get(k)==row,'Endpoint or order mismatch '+k+': '+str(readback.get(k))+' vs '+str(row))
    expected=set(scene.get('links',{}))|set(scene.get('arrows',{}))
    require(set(readback)==expected,'Missing or extra edge')
    ledger['actual_edges']=readback
    ledger['without_independent_target']=sorted(expected-set(scene.get('expect',{})))
    ledger['visible_text']=textmap(root,ledger)
    del ledger['labels']

def run(args):
    scene=d.read_json(args.scene)
    document(scene,args.scene.resolve().parent)
    out=args.out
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
    ledger.update(case_id=scene['case_id'],version='plate/1.0',sources=scene['sources'],refs=scene['refs'],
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
    cli.add_argument('--out',type=Path,required=True)
    cli.add_argument('--stem',default='figure')
    cli.add_argument('--renderer',choices=['auto','browser','cairosvg'],default='auto')
    cli.add_argument('--edit',type=Path)
    cli.add_argument('--before',type=Path)
    try: sys.exit(run(cli.parse_args()))
    except (ValueError,KeyError,TypeError,IndexError,AttributeError,d.DiagramError,ET.ParseError,OSError) as exc:
        sys.exit('Check scene or edit: '+str(exc))
