"""Text ledger, clearance-based port selection and crossing audit. No graph packages."""
import math
from pathlib import Path

PALETTE = {
    "inhibition":"#B34328", "activation":"#006D60", "binding":"#67459A",
    "association":"#626973", "signal":"#195B91", "flow":"#1B6485",
    "translocation":"#086C85", "sequence":"#415375", "regulation":"#9A5920",
    "conversion":"#884561", "production":"#31632F", "feedback":"#813758",
    "modification":"#545090", "degradation":"#834E38", "catalysis":"#42612D",
}

def expand(job, path):
    """A compact source ledger for columnar figures. No inference from proximity."""
    if 'columns' not in job:
        return
    if any(k in job for k in ('groups','nodes','edges')):
        raise ValueError('Use columns + links OR the full nodes/groups/edges schema.')
    cols=job.pop('columns')
    links=job.pop('links',[])
    source=job.pop('source')
    src=(path.parent / source).resolve()
    lines=src.read_text(encoding='utf-8-sig').splitlines()
    def evidence(where):
        nums=[int(n) for n in str(where).split(',')]
        if any(n<1 or n>len(lines) or not lines[n-1].strip() for n in nums):
            raise ValueError(f'Missing source line(s) {where} in {source}')
        return dict(source_id='doc',locator=', '.join(f'L{n}' for n in nums),
                    evidence='\n'.join(lines[n-1] for n in nums))
    job['sources']=[dict(id='doc',path=str(src),document=Path(source).name,version=job.pop('version','as supplied'))]
    groups,nodes,edges=[],[],[]
    for i,(a,kind,b,ref,*attrs) in enumerate(links,1):
        rel=kind.lstrip('~')
        e=dict(id=f'r{i}',source=a,target=b,relation=rel,source_ref=evidence(ref),
               line_style='dashed' if kind.startswith('~') else 'solid',
               direction='undirected' if rel in ('binding','association') else 'source_to_target')
        if attrs:
            e['label']=attrs[0]
        if len(attrs)>1:
            raise ValueError('Too many link fields. Use full job for manual routing.')
        edges.append(e)
    canvas=job.setdefault('canvas',{})
    w=canvas.setdefault('width',max(800,len(cols)*355))
    h=canvas.setdefault('height',max(490,270+132*max(len(c[2]) for c in cols)+30*len(set(e['relation'] for e in edges))))
    canvas.setdefault('font_family','Arial, sans-serif')
    legend=job.setdefault('legend',{})
    legend.setdefault('columns',max(1,min(3,int((w-60)//320))))
    bottom=h-legend_space(edges,legend)-38
    if not cols or not links and not any(c[0] for c in cols):
        raise ValueError("Need columns and at least a link or a group.")
    gap=min(136,w/(len(cols)*2.6))
    width=(w-60-gap*(len(cols)-1))/len(cols)
    for i,(title,line,rows) in enumerate(cols):
        x=30+i*(gap+width)
        if title:
            groups.append(dict(id=f'zone{i+1}',label=title,x=x,y=66,width=width,height=bottom-66,
                          fill=['#E2F0F3','#E4ECFC','#ECF1E6','#F4EBE1'][i%4],source_ref=evidence(line)))
        space=(bottom-110)/len(rows)
        if space<76 or width<130:
            raise ValueError("Increase the canvas for this many columns or rows.")
        nh=min(82,space*0.68)
        for j,(key,label,locator) in enumerate(rows):
            n=dict(id=key,label=label,x=x+18,y=110+space*(j+.5)-nh/2,width=width-36,
                   height=nh,fill='#FFFFFF',stroke='#375A71',source_ref=evidence(locator))
            if title:
                n['parent']=groups[-1]['id']
            nodes.append(n)
    job.update(nodes=nodes,groups=groups,edges=edges)

def key(e):
    return (e['relation'], e['direction'], e['line_style'], e.get('color'))

def legend_space(edges,leg):
    if not edges or not leg.get('show',True):
        return 0
    return 46+30*math.ceil(len(set(map(key,edges)))/max(1,min(3,int(leg.get('columns',2)))))

def box(n,m=0):
    return n['x']-m,n['y']-m,n['x']+n['width']+m,n['y']+n['height']+m

def hits(p,q,b):
    lo,hi=0.,1.
    for k in (0,1):
        d=q[k]-p[k]
        if abs(d)<1e-9:
            if p[k]<b[k] or p[k]>b[k+2]:
                return False
        else:
            u,v=(b[k]-p[k])/d,(b[k+2]-p[k])/d
            lo,hi=max(lo,min(u,v)),min(hi,max(u,v))
    return hi>=lo

def distance(p,a,b):
    dx,dy=b[0]-a[0],b[1]-a[1]
    t=((p[0]-a[0])*dx+(p[1]-a[1])*dy)/max(dx*dx+dy*dy,1e-9)
    t=max(0,min(1,t))
    return math.dist(p,(a[0]+t*dx,a[1]+t*dy))

def conflict(a,b,c,d):
    """Penalty for an overlap, a near-junction or a crossing (lowest cost)."""
    def orient(p,q,r):
        return (q[0]-p[0])*(r[1]-p[1])-(r[0]-p[0])*(q[1]-p[1])
    dist=min(distance(a,c,d),distance(b,c,d),distance(c,a,b),distance(d,a,b))
    if dist<10:
        return 100000 if dist<4 else 8000
    if orient(a,b,c)*orient(a,b,d)<0 and orient(c,d,a)*orient(c,d,b)<0:
        return 115
    return 0

def segments(points):
    return list(zip(points,points[1:]))

def plan(job,route_points,center):
    nodes={n['id']:n for n in job['nodes']}
    edges=job.get('edges',[])
    canvas=job['canvas']
    w,h=canvas['width'],canvas['height']
    bottom=job.get('legend',{}).get('y',h-legend_space(edges,job.get('legend',{})))-10
    top=52 if job.get('title') else 10
    headers=[(g['x']+5,g['y']+4,g['x']+g['width']-5,g['y']+36) for g in job.get('groups',[])]
    used=[]
    notes=[]
    def length(e):
        return math.dist(center(nodes[e['source']]),center(nodes[e['target']]))
    for e in sorted(edges,key=lambda e:(not bool(e.get('via')),length(e))):
        s,t=nodes[e['source']],nodes[e['target']]
        x,y=center(s)
        u,v=center(t)
        obstacles=[box(n,9) for n in nodes.values() if n is not s and n is not t]+headers
        def choices():
            yield e.get('via',[])
            if e.get('via') or job.get('routing')=='fixed':
                return
            # Ports splay on crowded sides. Beyond adjacent ranks try a clear aisle.
            if abs(x-u)>s['width']/2+t['width']/2+46:
                sign=1 if u>x else -1
                for off in (26,48):
                    a=x+sign*(s['width']/2+off)
                    b=u-sign*(t['width']/2+off)
                    if (b-a)*sign<12:
                        continue
                    for delta in (0,-24,24,-44,44):
                        yield [[a,y+delta],[b,v+delta]]
                    ys={y,v,(y+v)/2,top+5,bottom-7}
                    for n in nodes.values():
                        ys.update([n['y']-25,n['y']+n['height']+25])
                    for k in sorted(ys):
                        if top<=k<=bottom:
                            yield [[a,k],[b,k]]
                            if abs(k-y)>24 and abs(k-v)>24:
                                yield [[a,y],[a,k],[b,k],[b,v]]
            if abs(y-v)>s['height']/2+t['height']/2+36:
                sign=1 if v>y else -1
                a=y+sign*(s['height']/2+24)
                b=v-sign*(t['height']/2+24)
                for k in sorted({x,u,(x+u)/2,*[n['x']-26 for n in nodes.values()],
                                 *[n['x']+n['width']+26 for n in nodes.values()]}):
                    if 12<k<w-12 and (b-a)*sign>8:
                        yield [[k,a],[k,b]]
        def cost(via):
            pts=route_points(dict(e,via=via),nodes)
            segs=segments(pts)
            penalty=sum(math.dist(a,b) for a,b in segs)+len(via)*17
            failures=[]
            if any(hits(a,b,r) for a,b in segs for r in obstacles):
                failures.append('node or group header in route')
            if any(hits(a,b,box(s,-1)) for a,b in segs[1:]) or any(hits(a,b,box(t,-1)) for a,b in segs[:-1]):
                failures.append('route doubles back')
            if any(math.dist(a,b)<13 for a,b in segs):
                failures.append('short segment')
            if any(p[1]>bottom or p[1]<top for p in pts):
                failures.append('title or legend clearance')
            for other,points in used:
                nearest=min(math.dist(p,q) for p in pts[::len(pts)-1] for q in points[::len(points)-1])
                conflicts=[conflict(a,b,c,d) for a,b in segs for c,d in segments(points)]
                if nearest<17 or max(conflicts)>1000:
                    failures.append('crowded near '+other)
                penalty+=sum(conflicts)+max(0,23-nearest)*15
            return penalty+len(failures)*1000000,failures,pts
        best=None
        for via in choices():
            score,fail,pts=cost(via)
            if best is None or score<best[0]:
                best=score,fail,pts,via
            if not via and score<=length(e)-min(s['height'],t['height']) and not fail:
                break
        _,fail,pts,via=best
        if via:
            e['via']=via
        notes.extend(f"{e['id']}: {why}" for why in fail)
        used.append((e['id'],pts))
    for i,n in enumerate(job['nodes']):
        for other in job['nodes'][:i]:
            a,b=box(n),box(other)
            if max(a[0],b[0])<min(a[2],b[2]) and max(a[1],b[1])<min(a[3],b[3]):
                notes.append(f"overlap: {n['id']} and {other['id']}")
        parent=n.get('parent')
        groups={g['id']:g for g in job.get('groups',[])}
        expected=set()
        while parent:
            expected.add(parent)
            parent=groups[parent].get('parent')
        for gid,g in groups.items():
            a,b=box(n),box(g)
            if gid not in expected and max(a[0],b[0])<min(a[2],b[2]) and max(a[1],b[1])<min(a[3],b[3]):
                notes.append(f"undeclared containment: {n['id']} in {gid}")
    return notes
