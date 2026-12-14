"""Text ledger, clearance-based port selection and crossing audit. No graph packages."""
import math
import revisions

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
    sid,evidence=revisions.ledger(job,path)
    groups,nodes=[],[]
    edges=revisions.links(links,sid,evidence)
    canvas=job.setdefault('canvas',{})
    dense=sum(len(e.get('label',''))>=7 for e in edges)>=4
    w=canvas.setdefault('width',max(800,len(cols)*(435 if dense else 355)))
    h=canvas.setdefault('height',max(490,270+(195 if dense else 132)*max(len(c[2]) for c in cols)+30*len(set(e['relation'] for e in edges))))
    canvas.setdefault('font_family','Arial, sans-serif')
    legend=job.setdefault('legend',{})
    legend.setdefault('columns',max(1,min(3,int((w-60)//320))))
    bottom=h-legend_space(edges,legend)-38
    if not cols or not links and not any(c[0] for c in cols):
        raise ValueError("Need columns and at least a link or a group.")
    gap=min(224 if dense else 136, w/(len(cols)*(1.6 if dense else 2.6)))
    width=(w-60-gap*(len(cols)-1))/len(cols)
    for i,column in enumerate(cols):
        title,line,rows,*keys=column
        if len(keys)>1:
            raise ValueError('Use [group, reference, nodes, optional stable_id]')
        group_id=keys[0] if keys else 'zone_'+revisions.digest(sid, sorted(n[0] for n in rows))
        x=30+i*(gap+width)
        if title:
            groups.append(dict(id=group_id,label=title,x=x,y=66,width=width,height=bottom-66,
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
    for e in sorted(edges,key=lambda e:(not e.get('keep_route',False),not bool(e.get('via')),length(e),e['id'])):
        s,t=nodes[e['source']],nodes[e['target']]
        x,y=center(s)
        u,v=center(t)
        obstacles=[box(n,9) for n in nodes.values() if n is not s and n is not t]+headers
        def choices():
            yield e.get('via',[])
            if e.get('keep_route') or e.get('via') or job.get('routing')=='fixed':
                return
            # Ports splay on crowded sides. Beyond adjacent ranks try a clear aisle.
            if abs(x-u)>s['width']/2+t['width']/2+46:
                sign=1 if u>x else -1
                for off in (26,48):
                    a=x+sign*(s['width']/2+off)
                    b=u-sign*(t['width']/2+off)
                    if (b-a)*sign<12:
                        continue
                    for delta in (0,-24,24,-40,40,-62,62):
                        yield [[a,y+delta],[b,v+delta]]
                    # Adjacent parallel lines need a flat, legible caption lane.
                    if abs(y-v)<1:
                        for delta in (-34,34,-58,58,-82,82):
                            yield [[a,y+delta],[b,v+delta]]
                    ys={y,v,(y+v)/2,top+5,bottom-7}
                    for n in nodes.values():
                        ys.update([n['y']-25,n['y']+n['height']+25])
                    for k in sorted(ys):
                        if top<=k<=bottom:
                            yield [[a,k],[b,k]]
                            if abs(k-y)>24 and abs(k-v)>24:
                                yield [[a,y],[a,k],[b,k],[b,v]]
            # Long diagonals across several ranks. Try a free horizontal aisle
            # with independent turns at the two ends, away from occupied ports.
            gap = abs(x-u)-(s['width']+t['width'])/2
            if gap>250:
                sign = 1 if u>x else -1
                lanes = {top+6,bottom-8}
                for n in nodes.values():
                    lanes.update([n['y']-32,n['y']+n['height']+32])
                for off in (40,66,95):
                    a = x+sign*(s['width']/2+off)
                    b = u-sign*(t['width']/2+off)
                    for k in sorted(lanes):
                        if not top<=k<=bottom or min(abs(y-k),abs(v-k))<18:
                            continue
                        ys = y+math.copysign(min(36,abs(y-k)*.52),k-y)
                        vs = v+math.copysign(min(36,abs(v-k)*.52),k-v)
                        yield [[a,ys],[a,k],[b,k],[b,vs]]
                        yield [[a,ys],[a,k],[b,k]]
                        yield [[a,k],[b,k],[b,vs]]
            if abs(y-v)>s['height']/2+t['height']/2+36:
                sign=1 if v>y else -1
                a=y+sign*(s['height']/2+24)
                b=v-sign*(t['height']/2+24)
                for k in sorted({x,u,(x+u)/2,x-38,x+38,x-70,x+70,*[n['x']-26 for n in nodes.values()],
                                 *[n['x']+n['width']+26 for n in nodes.values()]}):
                    if 12<k<w-12 and (b-a)*sign>13:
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
            return penalty+len(failures)*1000000+10000000*sum('node or group' in f or 'doubles back' in f for f in failures),failures,pts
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
