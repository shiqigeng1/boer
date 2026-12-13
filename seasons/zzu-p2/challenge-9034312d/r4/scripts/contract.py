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
    for audit in list(out.rglob('*.audit.json'))+list(out.rglob('*.provenance.json')):
        x=read(audit)
        if x.get('version')=='plate/1.0':
            entries=[(r['path'],r['sha256']) for r in x['artifacts'].values()]
            if x.get('failure'): issues.append(str(audit)+' export or verification failed')
        elif x.get('schema_version')=='sourcebound-setup-route-provenance/v1':
            entries=[(v,x.get('file_hashes',{}).get(k)) for k,v in x['artifacts'].items() if v]
        else: continue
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
