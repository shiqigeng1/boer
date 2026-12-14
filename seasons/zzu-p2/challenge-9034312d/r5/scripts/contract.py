"""Check final delivery against common case contract shapes without rewriting answers."""
import json,sys,hashlib
from pathlib import Path
def read(p):
    return json.loads(p.read_text('utf-8-sig'))
def main(casefile,out):
    case=read(casefile)
    spec=case['output_contract']
    fields={}
    def names(obj):
        if isinstance(obj,list):
            return [s if isinstance(s,str) else s.get('name',s.get('key')) for s in obj if isinstance(s,(str,dict))]
        if isinstance(obj,dict):
            return list(obj)
        return []
    if isinstance(spec,dict) and set(spec).intersection(['properties','required','fields','required_fields']):
        fields=spec.get('properties',spec.get('fields',{}))
        required=names(spec.get('required_fields')) or names(spec.get('required')) or names(fields)
    else:
        fields=spec
        required=names(fields)
    print('Check contract manually for nested fields, types, semantics and path rules:',json.dumps(spec,ensure_ascii=False)[:3000])
    data=read(out/'result.json')
    issues=[]
    if data.get('case_id')!=case['case_id']: issues.append('case_id mismatch')
    if not required: print('Unrecognized contract or no named keys. Review manually.')
    for k in required:
        if not k or k not in data:
            issues.append('Check missing field '+str(k))
            continue
        rule=fields.get(k) if isinstance(fields,dict) else None
        typ=rule.get('type') if isinstance(rule,dict) else rule
        expected={'string':str,'integer':int,'number':(int,float),'array':list,'object':dict,'boolean':bool}.get(str(typ))
        if expected and not isinstance(data[k],expected): issues.append('Check type '+str(k))
    # Resolve actual result links separately from any files listed in sidecars.
    import xml.etree.ElementTree as ET
    import re
    def visit(obj,where='result'):
        if isinstance(obj,dict):
            for k,v in obj.items():
                if k.lower() not in ('sources','source','inputs','input','source_ref','references','locator','citation','original','source_path','input_path','material','materials'):
                    visit(v,where+'.'+k)
        elif isinstance(obj,list):
            for i,v in enumerate(obj): visit(v,where+'['+str(i)+']')
        elif isinstance(obj,str) and re.search(r'(?i)[.](svg|pdf|png|json|pptx|csv|md|txt)$',obj):
            if '://' in obj or '\n' in obj: return
            if ' ' in obj and not re.search(r'(?i)file|artif|path|svg|png|pdf|export|deliver|output|preview|editable',where): return
            p=(out/obj).resolve()
            if not p.is_relative_to(out.resolve()) or not p.is_file() or not p.stat().st_size:
                issues.append('Unresolved result path '+where+' = '+obj)
                return
            try:
                ext=p.suffix.lower()
                with p.open('rb') as f: head=f.read(8)
                if ext=='.png' and head!=bytes.fromhex('89504e470d0a1a0a'): raise ValueError('PNG signature')
                if ext=='.pdf' and not head.startswith(b'%PDF-'): raise ValueError('PDF signature')
                if ext=='.svg' and ET.parse(p).getroot().tag.split('}')[-1]!='svg': raise ValueError('SVG root')
                if ext=='.json': read(p)
            except Exception as exc:
                issues.append('Unreadable '+where+' '+str(exc))
    visit(data)
    for audit in list(out.rglob('*.audit.json'))+list(out.rglob('*.provenance.json')):
        x=read(audit)
        if x.get('version') in ('plate/1.0','plate/1.1'):
            entries=[(r['path'],r['sha256']) for r in x['artifacts'].values()]
            if x.get('failure'): issues.append(str(audit)+' export or verification failed')
        elif x.get('schema_version')=='sourcebound-setup-route-provenance/v1':
            entries=[(v,x.get('file_hashes',{}).get(k)) for k,v in x['artifacts'].items() if v]
        else: continue
        if x.get('version')=='plate/1.1' and not x.get('failure'):
            try:
                import plate
                def local(key):
                    p=(audit.parent/x['artifacts'][key]['path']).resolve()
                    if not p.is_relative_to(out.resolve()): raise ValueError('external link')
                    return p
                scene=read(local('scene.json'))
                _,ledger=plate.build(scene)
                plate.verify(ET.parse(local('svg')).getroot(),scene,ledger)
                for k in ('actual_edges','measured_paths','procedure_graph','visible_text'):
                    if json.loads(json.dumps(ledger[k]))!=x[k]: issues.append('Stale audit '+k)
            except Exception as err: issues.append('Plate readback '+str(err))
        if x.get('render_error'): issues.append(str(audit)+' render failure')
        if x['case_id']!=case['case_id']: issues.append('Check case in '+str(audit))
        for path,sha in entries:
            p=(audit.parent/path).resolve()
            if not p.is_relative_to(out.resolve()) or not p.is_file() or not p.stat().st_size:
                issues.append('Missing or external artifact '+str(path))
            elif sha and hashlib.sha256(p.read_bytes()).hexdigest()!=sha:
                issues.append('Changed after export '+str(path))
    print('Recorded files:',[str(p.relative_to(out)) for p in out.rglob('*') if p.is_file()])
    print('Detected issues:',issues)
    return 2 if issues else 0
if __name__=='__main__':
    sys.exit(main(Path(sys.argv[1]),Path(sys.argv[2])))
