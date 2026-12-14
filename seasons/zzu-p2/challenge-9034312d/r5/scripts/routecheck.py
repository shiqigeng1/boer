"""Read actual paths and boxes in a compact plate. No routing or ranking code here."""
from collections import defaultdict, deque
import math
import diagram_tool as d


def guard(ok, message):
    if not ok:
        raise ValueError(message)


def route_geometry(root, scene, styles):
    """Recover the graph from painted anchors. Only handle the emitted SVG subset."""
    lookup = {e.get('id'): e for e in root.iter() if e.get('id')}
    svg = d.svg_tag
    def get(identifier):
        guard(identifier in lookup, 'Missing object '+identifier)
        return lookup[identifier]

    def nums(e, keys):
        return tuple(d.fnum(e.get(s)) for s in keys.split())

    width,height = nums(root,'width height')
    eps = .02
    boxes = {}
    for group in ('step','part','frame'):
        for k in scene.get(group+'s',{}):
            card = get(group+'-'+k).find(svg('rect'))
            guard(card is not None, 'No boundary for '+k)
            x,y,w,h = nums(card,'x y width height')
            guard(x>=0 and y>=0 and w>0 and h>0 and x+w<=width+eps and y+h<=height+eps,
                  'Invalid or clipped box '+k)
            boxes[k] = x,y,x+w,y+h

    def faces(point, keys):
        x,y = point
        for key in keys:
            l,t,r,b = boxes[key]
            if l+5 < x < r-5:
                if abs(t-y)<eps: yield key,'top'
                if abs(b-y)<eps: yield key,'bottom'
            if t+5 < y < b-5:
                if abs(l-x)<eps: yield key,'left'
                if abs(r-x)<eps: yield key,'right'

    def anchor(point, procedure):
        if procedure:
            matches = list(faces(point,scene['steps']))
        else:
            matches = []
            for node in root.iter(svg('circle')):
                if math.dist(nums(node,'cx cy'),point)>eps: continue
                name = node.get('id','').removeprefix('pin-')
                owner = name.partition('.')[0]
                if owner in boxes:
                    matches.extend((name,side) for _,side in faces(point,[owner]))
        guard(len(matches)==1, f'Expected one attached endpoint at {point}, got {matches}')
        return matches[0]

    def hit(p,q,box):
        x,y = p
        u,v = q
        l,t,r,b = box
        if x==u:
            return l+eps<x<r-eps and max(min(y,v),t)+eps<min(max(y,v),b)
        return t+eps<y<b-eps and max(min(x,u),l)+eps<min(max(x,u),r)

    def touch(p,q,u,v):
        return all(max(min(a,b),min(c,e)) <= min(max(a,b),max(c,e))+eps
                   for a,b,c,e in zip(p,q,u,v))

    def outward(side,p,q):
        dx,dy = d.side_vector({'top':'N','bottom':'S','right':'E','left':'W'}[side])
        return (q[0]-p[0])*dx + (q[1]-p[1])*dy >= 10

    wires = {e.get('id')[5:]:e for e in root.iter(svg('path')) if e.get('id','').startswith('wire-')}
    guard(set(wires)==set(scene.get('links',{}))|set(scene.get('arrows',{})), 'Missing or extra wire')
    signatures = {(v[0],v[1]):k for k,v in styles.items()}
    readback,paths,segments = {},{},[]
    order,parents = defaultdict(list),defaultdict(list)
    cycles = []
    for key,wire in wires.items():
        proc = key in scene.get('arrows',{})
        kind = signatures.get((wire.get('stroke'),wire.get('stroke-dasharray','')))
        guard(kind and proc==(kind in ('order','return')), 'Unknown encoding '+key)
        marker = None if kind=='joint' else 'url(#tip-'+kind+')'
        guard(wire.get('marker-end')==marker and 'marker-start' not in wire.attrib,
              'Incorrect arrow '+key)
        if marker:
            tip=get('tip-'+kind)
            guard(tip.get('orient')=='auto' and nums(tip,'refX refY')==(10,5)
                  and len(tip)==1 and tip[0].get('d')=='M0 0 L10 5 L0 10 Z'
                  and tip[0].get('fill')==styles[kind][0], 'Reversed or changed arrowhead '+key)
        sample=get('sample-'+kind)
        for field in ('stroke','stroke-dasharray','marker-end','stroke-width'):
            guard(sample.get(field)==wire.get(field),'Legend mismatch '+key)
        try:
            pts=d.parse_path(wire.get('d',''))
        except (ValueError,d.DiagramError) as exc:
            raise ValueError('Broken wire '+key+' '+str(exc)) from exc
        for i,(p,q) in enumerate(zip(pts,pts[1:])):
            guard(all(0<=x<=width and 0<=y<=height for x,y in (p,q)), 'Path leaves page '+key)
            guard((p[0]==q[0]) != (p[1]==q[1]),'Diagonal or zero segment '+key)
            if proc:
                for obj in scene['steps']:
                    guard(not hit(p,q,boxes[obj]),'Line '+key+' runs through '+obj)
                for other,j,u,v in segments:
                    if other==key and j==i-1:
                        guard((p[0]==q[0])!=(u[0]==v[0]),'Redundant or reversing bend '+key)
                        continue
                    guard(not touch(p,q,u,v),'Ambiguous crossing '+key+' / '+other)
                segments.append((key,i,p,q))
        a,first=anchor(pts[0],proc)
        b,last=anchor(pts[-1],proc)
        guard(outward(first,pts[0],pts[1]) and outward(last,pts[-1],pts[-2]),
              'Endpoint touches from wrong side or arrow is clipped '+key)
        if kind=='order':
            guard(first=='bottom' and last=='top' and all(p[1]<=q[1] for p,q in zip(pts,pts[1:])),
                  'Expected descending forward route '+key)
            order[a].append(b)
            parents[b].append(a)
        elif kind=='return':
            guard(first==last and first in ('left','right') and pts[-1][1]<pts[0][1],
                  'Return must point back to an earlier action '+key)
            cycles.append((key,a,b))
        else:
            guard(len(pts)==2 and first!=last and first in ('left','right'), 'Not a direct physical connection '+key)
        observed=[a,b,kind]
        row=scene['arrows' if proc else 'links'][key]
        expected=[row[0],row[1],('return' if len(row)==5 else 'order') if proc else row[2]]
        guard(observed==expected,f'Wrong endpoints for {key}: {observed} vs {expected}')
        group=get(('arrow-' if proc else 'link-')+key)
        guard([group.get('data-'+s) for s in ('start','end','channel')]==observed,
              'Metadata differs from actual geometry '+key)
        readback[key]=observed
        paths[key]=dict(points=pts,from_face=first,to_face=last)

    steps=scene.get('steps',{})
    starts=[k for k in steps if not parents[k]]
    ends=[k for k in steps if not order[k]]
    def reach(src,graph):
        todo=deque([src])
        seen={src:None}
        while todo:
            k=todo.popleft()
            for n in graph[k]:
                if n not in seen:
                    seen[n]=k
                    todo.append(n)
        return seen
    loops={}
    for key,a,b in cycles:
        prev=reach(b,order)
        guard(a in prev,'Return '+key+' has no forward path back to its source')
        path=[a]
        while path[-1]!=b: path.append(prev[path[-1]])
        loops[key]=dict(witness=path[::-1]+[b],condition=scene['arrows'][key][2],
                        downstream_terminals=[e for e in ends if e in reach(a,order)])
    components=[]
    remaining=set(steps)
    for k in steps:
        if k not in remaining: continue
        connected=reach(k,{v:order[v]+parents[v] for v in steps})
        remaining.difference_update(connected)
        components.append(sorted(connected))
    guard(len(components)<=1 or scene.get('independent'), 'Disconnected procedures. Check missing arrows or set independent:true for separate workflows.')
    graph=dict(starts=starts,terminals=ends,components=components,
               forks={k:v for k,v in order.items() if len(v)>1},
               joins={k:v for k,v in parents.items() if len(v)>1},loops=loops)
    return readback,paths,graph


def same_paint(actual,reference):
    """After geometric readback, reject other unaccounted visual edits, e.g. CSS or masks."""
    def visit(a,b):
        name=b.get('id',d.local_name(b))
        guard(a.tag==b.tag and a.attrib==b.attrib and len(a)==len(b),
              'Unexpected structure, position or style at '+name+'. Regenerate from the edited scene.')
        guard((a.text or '').strip()==(b.text or '').strip() and not (a.tail or '').strip(),
              'Unexpected visible content at '+name)
        for x,y in zip(a,b): visit(x,y)
    visit(actual,reference)

