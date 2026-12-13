"""Check actual artifacts and the agent's completed case response. Never approves a render."""
import argparse,json,sys
from pathlib import Path
from migrate import read,seq,D,digest,save,audit,signature
def load(path): return json.loads(path.read_text(encoding='utf-8-sig'))
def requirements(c):
    if isinstance(c,dict):
        for k in ('required','required_fields','fields','properties'):
            if isinstance(c.get(k),(list,dict)): return requirements(c[k])
        return list(c)
    if isinstance(c,list): return [v if isinstance(v,str) else v.get('field',v.get('name')) for v in c if isinstance(v,(str,dict))]
    return []
def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--case',type=Path,default=Path('/input/case.json'))
    ap.add_argument('--out',type=Path,default=Path('/app/output'))
    ap.add_argument('--report',type=Path,default=Path('/app/work/check.json'))
    ap.add_argument('--source',type=Path,help='Original PPTX in strict preservation mode')
    ap.add_argument('--template',type=Path,required=True)
    args=ap.parse_args()
    d=args.out;case=load(args.case);result=load(d/'result.json');errors=[]
    def need(test,msg):
        if not test: errors.append(msg)
    need(result.get('case_id')==case['case_id'],'case_id mismatch')
    for k in requirements(case.get('output_contract')):
        if k: need(k in result and result[k] is not None,'missing or null contract field '+k)
    m=load(d/'render.json')
    def artifact(q,h):
        f=Path(q)
        if not f.is_absolute(): f=d/f
        need(f.resolve().is_relative_to(d.resolve()),'artifact outside output')
        need(f.stat().st_size and digest(f.read_bytes())==h,'missing or stale '+f.name)
        return f
    deck=artifact(m['deck'],m['deck_sha256'])
    pdf=artifact(m['pdf'],m['pdf_sha256'])
    need(pdf.read_bytes().startswith(b'%PDF-'),'invalid PDF')
    z=read(deck);pages=seq(z,D,'sld');n=len(pages)
    need(n>0 and m['page_count']==len(m['pages'])==n,'render coverage')
    need(m['render_status']=='pass','render status')
    if str(case.get('slide_count','')).isdigit(): need(int(case['slide_count'])==n,'case page count')
    for i,v in enumerate(m['pages'],1):
        need(v['slide_number']==i,'render sequence')
        need(artifact(v['png'],v['sha256']).read_bytes()[:8]==b'\x89PNG\r\n\x1a\n','PNG signature')
    if args.source:
        a=audit(args.source,args.template,deck)
        need(not a['issues'],str(a['issues']))
        need(load(d/'integrity.json')==a,'rerun verify on current files')
    else:
        a=load(d/'audit.json')
        need(a['status']=='pass' and a['deck_sha256']==m['deck_sha256'] and
             a['template_sha256']==digest(args.template.read_bytes()),'build audit failed or outdated')
    review=load(d/'review.json')
    need(review.get('deck_sha256')==m['deck_sha256'] and review.get('pdf_sha256')==m['pdf_sha256'],'review hashes')
    rows=review.get('pages',[])
    need([p.get('page') for p in rows]==list(range(1,n+1)),'page review coverage')
    for i,row in enumerate(rows,1):
        for k in ['source','visual','notes','decision']:
            v=row.get(k)
            need(isinstance(v,str) and v.strip() and 'pending' not in v.lower(),f'page {i} incomplete {k}')
        need(row.get('decision')=='pass',f'page {i} unresolved')
    need(bool(result.get('status')),'missing status')
    report=dict(structural_check='failed' if errors else 'pass',errors=errors,pages=n,
                caveat='Review evidence checked for coverage only. Reconcile claims, fonts and actual images separately.')
    save(args.report,report); print(json.dumps(report,ensure_ascii=False));return int(bool(errors))
if __name__=='__main__':
    try: sys.exit(main())
    except (KeyError,ValueError,TypeError,OSError) as exc:
        print('Incomplete or unreadable delivery:',exc,file=sys.stderr);sys.exit(2)
