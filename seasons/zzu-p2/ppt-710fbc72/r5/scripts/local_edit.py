"""Patch only explicitly selected native PPTX runs or boxes. Python 3.10+, stdlib."""
from __future__ import annotations
import argparse
from copy import deepcopy
import json
import math
from pathlib import Path
import re
import sys
from xml.etree import ElementTree as X
import zipfile

from migrate import A, P, D, R, canvas, describe, digest, edge, geom, put, read, reachable, role, save, seq, shapes, sid, txt, xml


def require(ok, message):
    if not ok:
        raise ValueError(message)


def objects(root):
    def walk(entries, group):
        for node in entries:
            if node.tag in (P+'sp', P+'pic', P+'graphicFrame', P+'cxnSp', P+'grpSp'):
                yield node, group
                if node.tag == P+'grpSp':
                    yield from walk(node, sid(node))
    return walk(shapes(root), None)


def inspect(z, pages):
    def listing(part, boxes):
        if not part:
            return []
        result = []
        for node, group in objects(X.fromstring(z[part])):
            nv = node.find('./*/'+P+'cNvPr')
            row = dict(id=sid(node), name=nv.get('name') if nv is not None else None,
                       group=group, kind=node.tag.split('}')[-1], role=role(node),
                       box_pt=geom(node) or boxes.get(sid(node)),
                       paragraphs=[txt(p) for p in node.findall(P+'txBody/'+A+'p')],
                       hyperlinks=[h.get(R+'id') for h in node.iter(A+'hlinkClick')])
            table = node.find('.//'+A+'tbl')
            if table is not None:
                row['cells'] = [[txt(cell) for cell in tr.findall(A+'tc')] for tr in table.findall(A+'tr')]
            result.append(row)
        return result
    for page in pages:
        _, items = describe(z, page['part'])
        page['objects'] = listing(page['part'], {i['id']:i['before'] for i in items})
        page['notes'] = listing(page['notes_part'], {})


STYLES = {'color', 'font', 'size', 'bold'}
KEYS = STYLES | {'page', 'id', 'notes', 'cell', 'find', 'replace', 'box'}


def style(run, rule):
    prop = run.find(A+'rPr')
    if prop is None:
        prop = X.Element(A+'rPr')
        run.insert(0, prop)
    if 'size' in rule:
        size = rule['size']
        require(type(size) in (int, float) and 1 <= size <= 400, 'Size in points expected')
        prop.set('sz', str(round(size*100)))
    if 'bold' in rule:
        require(type(rule['bold']) is bool, 'bold must be boolean')
        prop.set('b', '1' if rule['bold'] else '0')
    if 'color' in rule:
        color = rule['color']
        require(isinstance(color, str) and re.fullmatch('[0-9a-fA-F]{6}', color), 'Use six hexadecimal digits')
        require(all(prop.find(A+k) is None for k in ['noFill','gradFill','blipFill','pattFill','grpFill']),
                'Cannot safely replace special fill')
        fill = prop.find(A+'solidFill')
        if fill is None:
            fill = X.Element(A+'solidFill')
            prop.insert(int(prop.find(A+'ln') is not None), fill)
        alpha = [n for n in fill.iter() if n.tag.startswith(A+'alpha')]
        fill.clear()
        X.SubElement(fill, A+'srgbClr', val=color.upper()).extend(alpha)
    if 'font' in rule:
        name = rule['font']
        require(isinstance(name, str) and name.strip(), 'Nonempty font expected')
        for k in ['latin','ea','cs']:
            node = prop.find(A+k)
            if node is None:
                node = X.Element(A+k)
                later = ['latin','ea','cs','sym','hlinkClick','hlinkMouseOver','rtl','extLst']
                after = {A+x for x in later[later.index(k)+1:]}
                prop.insert(next((i for i,v in enumerate(prop) if v.tag in after),len(prop)),node)
            node.set('typeface',name)


def patch_text(node, rule):
    cell = rule.get('cell')
    if 'cell' in rule:
        table = node.find('.//'+A+'tbl')
        require(table is not None and isinstance(cell,list) and len(cell)==2 and
                all(type(i) is int and i>0 for i in cell), 'Use cell [row,column] starting at 1 on a native table')
        row, col = cell
        node = table.findall(A+'tr')[row-1].findall(A+'tc')[col-1]
        require(not any(node.get(k) in ('1','true') for k in ('hMerge','vMerge')), 'Select the merge owner')
        body = node.find(A+'txBody')
    else:
        body = node.find(P+'txBody')
    require(body is not None, 'Select a native text shape or specify a native table cell')
    find = rule['find']
    repl = rule.get('replace', find)
    require(isinstance(find,str) and find and isinstance(repl,str) and not re.search(r'[\x00-\x1f]',find+repl),
            'Use a nonempty literal find and one-line text')
    require(find != repl or STYLES.intersection(rule), 'No text or style change specified')
    matches = []
    for para in body.findall(A+'p'):
        # Breaks, fields, formulas and paragraph boundaries delimit eligible runs.
        chain = []
        for item in [*para, None]:
            if item is not None and item.tag == A+'r' and item.find(A+'t') is not None:
                chain.append(item)
                continue
            text = ''.join(r.findtext(A+'t','') for r in chain)
            at = text.find(find)
            while at >= 0:
                matches.append((para,chain,at,at+len(find)))
                at = text.find(find,at+1)
            chain = []
    require(len(matches)==1, f'Expected exactly one run-text match, found {len(matches)}')
    para, chain, start, end = matches[0]
    pos = 0
    for run in chain:
        s = run.findtext(A+'t','')
        a, b = max(start-pos,0), min(end-pos,len(s))
        pos += len(s)
        if a>=b:
            continue
        # Split only at selection boundaries; copy all original link/format metadata.
        # For multiple original runs, retain their original character budgets.
        left = max(0,pos-len(s)-start)
        mid = repl[left:] if pos>=end else repl[left:left+b-a]
        require(mid or len(chain)==1 or not s[a:b], 'Shortening removes a run; use smaller literal edits')
        if not STYLES.intersection(rule):
            run.find(A+'t').text = s[:a]+mid+s[b:]
        else:
            idx = list(para).index(run)
            para.remove(run)
            for piece, change in ((s[:a],False),(mid,True),(s[b:],False)):
                if not piece:
                    continue
                new = deepcopy(run)
                new.find(A+'t').text = piece
                if change:
                    style(new, rule)
                para.insert(idx,new)
                idx += 1


def serialize(original, root):
    """If only plain text changed, replace those XML text nodes in their original byte stream."""
    from xml.parsers import expat
    from xml.sax.saxutils import escape
    before=X.fromstring(original)
    old=list(before.iter(A+'t')); new=list(root.iter(A+'t'))
    if len(old)==len(new):
        offsets=[]
        parser=expat.ParserCreate(namespace_separator='}')
        def start(tag,attrs):
            if tag==A[1:]+'t': offsets.append([parser.CurrentByteIndex])
        def end(tag):
            if tag==A[1:]+'t': offsets[-1].append(parser.CurrentByteIndex)
        parser.StartElementHandler=start; parser.EndElementHandler=end
        parser.Parse(original,True)
        if len(offsets)==len(old):
            out=original
            for (a,b),left,right in reversed(list(zip(offsets,old,new))):
                if left.text==right.text: continue
                a=original.find(b'>',a,b)+1
                if a<=0 or b'<' in original[a:b]: break
                out=out[:a]+escape(right.text or '').encode('utf-8')+out[b:]
            else:
                try:
                    if X.tostring(X.fromstring(out))==X.tostring(root):
                        return out,'text nodes only'
                except X.ParseError: pass
    return xml(root,original),'structural edit'


def patch(z, pages, rules):
    require(isinstance(rules,list) and rules, 'Rules must be a nonempty list')
    roots, changes = {}, []
    for rule in rules:
        require(isinstance(rule,dict) and not set(rule)-KEYS, 'Unexpected key in rule')
        number = rule['page']
        require(type(number) is int and 1<=number<=len(pages), 'Invalid page number')
        page = pages[number-1]
        notes = rule.get('notes',False)
        require(type(notes) is bool, 'notes must be boolean')
        key = 'notes_part' if notes else 'part'
        part = page[key]
        require(part and sum(p[key]==part for p in pages)==1, 'Missing or shared target part')
        if part not in roots:
            roots[part] = X.fromstring(z[part])
        hits = [(n,g) for n,g in objects(roots[part]) if sid(n)==str(rule['id'])]
        require(len(hits)==1, 'Missing or ambiguous shape ID')
        node, group = hits[0]
        require(not notes or role(node)=='body', 'Only speaker notes body can be changed')
        before = X.tostring(node)
        if 'find' in rule:
            patch_text(node,rule)
        else:
            require('box' in rule and not (STYLES|{'cell','replace'}).intersection(rule), 'Text edits require find')
        if 'box' in rule:
            require(not notes and group is None and node.tag in (P+'sp',P+'pic',P+'graphicFrame'),
                    'Use top-level text, picture or frame geometry only')
            b = rule['box']
            require(isinstance(b,list) and len(b)==4 and all(type(i) in (int,float) and math.isfinite(i) for i in b),
                    'Use [x,y,width,height] in points')
            w,h = canvas(z)
            require(min(b)>=0 and min(b[2:])>=1 and b[0]+b[2]<=w+.01 and b[1]+b[3]<=h+.01, 'Outside canvas')
            old = geom(node)
            if node.tag == P+'pic':
                require(old and abs(old[2]*b[3]/(old[3]*b[2])-1)<.001, 'Picture distortion')
            elif node.tag == P+'graphicFrame':
                require(old and max(abs(a-c) for a,c in zip(old[2:],b[2:]))<.01, 'Move only for graphic frames')
            require(put(node,b), 'Cannot update geometry')
        require(X.tostring(node)!=before, 'Rule made no change')
        page['edited'] = True
        changes.append(dict(part=part,rule=rule))
    data={}
    for part,node in roots.items():
        data[part],mode=serialize(z[part],node)
        for change in changes:
            if change['part']==part: change['serialization']=mode
    return data,changes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=['inspect','run','verify'])
    parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--name',default='edited.pptx')
    parser.add_argument('--rules',type=Path)
    args = parser.parse_args()
    dest = args.out/args.name
    report = args.out/'local-audit.json'
    inventory = args.out/'local-inventory.json'
    require(dest.parent.resolve()==args.out.resolve() and dest.suffix.lower()=='.pptx', 'Use a PPTX basename')
    require(not {p.resolve() for p in (args.source,args.rules) if p}.intersection(
        p.resolve() for p in (dest,report,inventory)), 'Choose separate output paths')
    args.out.mkdir(parents=True,exist_ok=True)
    status = dict(integrity='failed',issues=[],render_review='pending')
    try:
        z = read(args.source)
        reachable(z)
        pages = [dict(page=i,part=f,layout=edge(z,f,'slideLayout'),notes_part=edge(z,f,'notesSlide'),edited=False)
                 for i,f in enumerate(seq(z,D,'sld'),1)]
        require(pages,'Empty presentation')
        status.update(source_sha256=digest(args.source.read_bytes()),pages=pages)
        if args.mode=='inspect':
            inspect(z,pages)
            save(inventory,dict(source_sha256=status['source_sha256'],canvas_pt=canvas(z),pages=pages))
            print(inventory)
            return 0
        require(args.rules,'Supply --rules')
        delta, changes = patch(z,pages,json.loads(args.rules.read_text(encoding='utf-8-sig')))
        status.update(changes=changes,authorized_parts=list(delta))
        if args.mode=='run':
            with zipfile.ZipFile(dest,'w',zipfile.ZIP_DEFLATED) as archive:
                for name,data in z.items():
                    archive.writestr(name,delta.get(name,data))
        actual = read(dest)
        status.update(output_sha256=digest(dest.read_bytes()))
        diff = [k for k in sorted(z.keys()|actual.keys()) if actual.get(k)!=delta.get(k,z.get(k))]
        require(not diff, 'Unexpected content or missing part: '+', '.join(diff[:10]))
        for part in delta:
            X.fromstring(actual[part])
        status.update(integrity='pass',unchanged_parts=len(z)-len(delta))
        save(report,status)
        print('Matched authorized changes in',list(delta),'Render and check visible scope separately.')
        return 0
    except Exception as exc:
        status['issues'].append(f'{type(exc).__name__}: {exc}')
        if args.mode != 'inspect':
            save(report,status)
        print(status['issues'][0],file=sys.stderr)
        return 2


if __name__=='__main__':
    sys.exit(main())

