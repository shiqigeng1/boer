"""Stable evidence and checked changes for generated relationship drawings."""
from collections import defaultdict
import csv
import hashlib
import json
from pathlib import Path


def digest(*fields):
    return hashlib.sha256(json.dumps(fields, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()[:16]


def ledger(job, path):
    """Resolve line references or exact CSV/TSV keys. Keep physical locators separately."""
    src = (path.parent / job.pop('source')).resolve()
    sid = job.pop('source_id', 'doc')
    job['sources'] = [dict(id=sid, path=str(src), document=src.name,
                           version=job.pop('version', 'as supplied'))]
    lines = src.read_text(encoding='utf-8-sig').splitlines()
    column = job.pop('key_column', None)
    return sid, resolver(src, sid, column, lines)


def resolver(src, sid, column, lines):
    records = {}
    if column:
        with src.open('r', encoding='utf-8-sig', newline='') as stream:
            rows = csv.DictReader(stream, delimiter='\t' if src.suffix.lower()=='.tsv' else ',', strict=True)
            names = rows.fieldnames or []
            if column not in names or len(set(names)) != len(names):
                raise ValueError('Unknown key column or duplicate headers')
            for row in rows:
                key = row[column]
                if not key or not key.strip() or key in records or None in row or None in row.values():
                    raise ValueError(f'Missing/duplicate key or malformed record at {rows.line_num}: {key!r}')
                records[key] = dict(source_id=sid, record_key=key,
                    locator=f'{column}={key}, ending L{rows.line_num}', evidence=json.dumps(row, ensure_ascii=False))
    def evidence(where):
        if column:
            if str(where) not in records:
                raise ValueError(f'Unknown {column}={where}')
            return records[str(where)].copy()
        nums = [int(n) for n in str(where).split(',')]
        if any(n<1 or n>len(lines) or not lines[n-1].strip() for n in nums):
            raise ValueError(f'Missing source line(s) {where} in {src.name}')
        return dict(source_id=sid, locator=', '.join(f'L{n}' for n in nums),
                    evidence='\n'.join(lines[n-1] for n in nums))
    return evidence


def links(rows, sid, evidence):
    edges = []
    seen = defaultdict(list)
    for actor, kind, recipient, ref, *attrs in rows:
        if len(attrs)>2:
            raise ValueError('Use [from, kind, to, reference, caption, stable_id]')
        rel = kind.lstrip('~')
        undirected = rel in ('association','binding')
        ends = sorted([actor,recipient]) if undirected else [actor,recipient]
        citation = evidence(ref)
        supplied = attrs[1] if len(attrs)>1 else None
        row_key = citation.get('record_key')
        unique = supplied or row_key
        key = unique or 'rel_'+digest(sid,rel,ends)
        e = dict(id=key, source=ends[0], target=ends[1], relation=rel, source_ref=citation,
                 line_style='dashed' if kind.startswith('~') else 'solid',
                 direction='undirected' if undirected else 'source_to_target')
        if attrs and attrs[0]:
            e['label'] = attrs[0]
        seen[(rel,*ends)].append((key if unique else None, citation['locator'], e.get('label')))
        edges.append(e)
    for triple, candidates in seen.items():
        if len(candidates)>1 and (not all(c[0] for c in candidates) or len({c[0] for c in candidates})!=len(candidates)):
            raise ValueError(f'Ambiguous parallel links {triple}. Name each explicitly. Candidates (id, evidence, label): {candidates}')
    return sorted(edges, key=lambda e:e['id'])


def signature(category, item):
    ref = item['source_ref']
    attrs = ('source','relation','target','direction') if category=='edges' else ('parent',)
    return [category, ref['source_id'], ref.get('record_key'), *(item.get(k) for k in attrs)]


def index(job):
    return {item['id']:(signature(category,item),item)
            for category in ('groups','nodes','edges') for item in job.get(category,[])}


def parallel_identity(earlier, current):
    """Require a stable row or unique unchanged distinguishing evidence for parallels."""
    def peer_sets(job):
        sets = defaultdict(list)
        for edge in job.get("edges",[]):
            sets[tuple(signature("edges", edge)[3:])].append(edge)
        return sets
    before, after = peer_sets(earlier), peer_sets(current)
    for ends, old in before.items():
        new = after[ends]
        if max(len(old),len(new))<2:
            continue
        for prev in old:
            match = next((e for e in new if e['id']==prev['id']),None)
            if not match or prev['source_ref'].get('record_key'):
                continue
            def distinct(extract):
                value = extract(prev)
                return bool(value and extract(match)==value and
                            all(sum(extract(e)==value for e in group)==1 for group in (old,new)))
            if distinct(lambda e:e.get('label')) or distinct(lambda e:e['source_ref']['evidence'].strip()):
                continue
            candidates = [(e['id'],e.get('label'),e['source_ref']['locator']) for e in new]
            raise ValueError(f"Ambiguous parallel identity {prev['id']}. Check record keys: {candidates}")


def restore_layout(job, prior, compact=False):
    """Carry positions and routes forward with unchanged membership."""
    if prior['case_id'] != job['case_id']:
        raise ValueError('Different case_id')
    parallel_identity(prior,job)
    a,b = index(prior),index(job)
    for key in a.keys() & b.keys():
        if a[key][0]!=b[key][0]:
            raise ValueError(f'Identity changed for {key}: {a[key][0]} vs {b[key][0]}')
    if job['canvas'] != prior['canvas']:
        raise ValueError('For fixed layout retain canvas including font and background')
    for category in ('groups','nodes'):
        old = {i['id']:i for i in prior.get(category,[])}
        if set(old)!={i['id'] for i in job.get(category,[])}:
            raise ValueError('New or removed nodes/groups require an explicit new layout')
        for item in job.get(category,[]):
            before = old[item['id']]
            for k in ('x','y','width','height','fill','stroke','font_size','shape'):
                if k in before:
                    if not compact and item.get(k)!=before[k]:
                        raise ValueError(f"Cannot lock a changed {k} at {item['id']}. Check the current geometry separately.")
                    item[k] = before[k]
        order = {key:i for i,key in enumerate(old)}
        job.get(category,[]).sort(key=lambda item:order[item['id']])
    base = {item['id']:item for item in prior.get('edges',[])}
    for item in job.get('edges',[]):
        if item['id'] in base:
            prior_via = base[item['id']].get('via',[])
            if 'via' in item and prior_via!=item['via']:
                raise ValueError(f"Review changed route for {item['id']} before replay")
            item['via'] = prior_via
            item['keep_route'] = True
    order = {key:i for i,key in enumerate(base)}
    job['edges'].sort(key=lambda item:(order.get(item['id'],len(order)),item['id']))


def replay(job, prior, spec):
    if job['case_id'] != prior['case_id'] or spec.get('case_id')!=job['case_id']:
        raise ValueError('Replay requires matching case_id')
    parallel_identity(prior,job)
    a,b = index(prior),index(job)
    for key in a.keys() & b.keys():
        if a[key][0]!=b[key][0]:
            raise ValueError(f'ID {key} changed origin, endpoints, parent or scientific meaning')
    for key in a.keys() & b.keys():
        if a[key][0][0]=='edges':
            continue
        if a[key][1].get('shape')!=b[key][1].get('shape'):
            raise ValueError(f'Geometry class changed for {key}')
    ops = spec.get('operations')
    if not isinstance(ops,list) or not ops:
        raise ValueError('Missing replay operations')
    edits, touched = [], set()
    for op in ops:
        key = op['id']
        if key not in a or key not in b or key in touched:
            raise ValueError(f'Absent or repeated target {key!r}. Shared IDs: {sorted(a.keys() & b.keys())}')
        touched.add(key)
        sig, item = b[key]
        old = a[key][1]
        if sig[0]=='edges' and any(x not in a or x not in b for x in (item['source'],item['target'])):
            raise ValueError('Missing endpoint')
        ref = op['source_ref']
        if not all(str(ref.get(k,'')).strip() for k in ('document','locator')) or not op.get('reason'):
            raise ValueError('Every change needs source_ref.document, locator and reason')
        field = {'set_style':'line_style','set_label':'label'}.get(op['op'])
        if not field or (field=='line_style' and (sig[0]!='edges' or op['value'] not in ('solid','dashed'))):
            raise ValueError('Use set_style on edges or set_label on nodes/groups')
        if field=='label' and sig[0]=='edges':
            raise ValueError('Use local SVG edit for edge caption changes')
        if not isinstance(op['value'],str) or not op['value'].strip() or op['value']==op['old']:
            raise ValueError('Expected a new, nonempty value')
        if old[field]!=op['old'] or item[field]!=op['old']:
            raise ValueError(f'Stale {field} at {key}, review both versions')
        item[field] = op['value']
        edits.append(dict(op, binding=sig, earlier=old['source_ref'], current=item['source_ref']))
    job.setdefault('revisions',[]).append(dict(operations=edits,
        added=sorted(b.keys()-a.keys()), removed=sorted(a.keys()-b.keys()),
        renamed={k:[a[k][1].get('label'),b[k][1].get('label')] for k in sorted(a.keys() & b.keys())
                 if a[k][1].get('label')!=b[k][1].get('label')},
        prior_sources=[{k:s[k] for k in ('id','version','document','sha256') if k in s} for s in prior['sources']]))



def attach_records(job):
    """Full job. Resolve evidence afresh and check a declared column mapping against actual rows."""
    lookup = {}
    for source in job.get("sources",[]):
        if source.get("key_column") and source.get("resolved_path") and source.get("path"):
            lookup[source["id"]] = resolver(Path(source["resolved_path"]),source["id"],source["key_column"],[])
    for family in ("groups","nodes","edges"):
        for item in job.get(family,[]):
            ref = item.get("source_ref") or {}
            sid = ref.get("source_id")
            if sid not in lookup:
                continue
            fresh = lookup[sid](ref["record_key"])
            row = json.loads(fresh["evidence"])
            for field, column in ref.get("check",{}).items():
                if field not in item or column not in row or str(item[field])!=row[column]:
                    raise ValueError(f"Source field mismatch at {fresh['locator']}: {field} vs {column}")
            ref.update(fresh)
