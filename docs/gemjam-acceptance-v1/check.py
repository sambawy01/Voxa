import csv,sys,hashlib,json,os
from pathlib import Path
os.chdir(Path(__file__).resolve().parent)
def read(name):
 with open(name+'.csv',encoding='utf-8-sig') as f:return list(csv.DictReader(f))
def require(ok,msg):
 if not ok:sys.exit(msg)
for name,digest in json.loads(Path('baseline.json').read_text()).items():
 require(hashlib.sha256(Path(name).read_bytes()).hexdigest()==digest,'Baseline changed: '+name)
stages=['0','18','19','20','21','22','RC']
stage=sys.argv[1] if len(sys.argv)>1 else 'RC'
require(stage in stages,'Choose '+str(stages))
scope=stages[:stages.index(stage)+1]
cases=read('requirements')
refs={int(i) for r in cases for i in r['Lines'].split()}
require(refs==set([7,9,13,17,18,19,23,24,25,29,30,31,35,36,37,41,42,43,47,*range(51,59),60,64,*range(66,72),*range(77,83),84,*range(88,93),96,98]),'Plan reference missing')
expected={(r['ID'],h) for r in cases for h in ['Web','Mac']}
results=read('results')
require(len(results)==len(expected) and {(r['ID'],r['Host']) for r in results}==expected,'Missing or duplicate host result')
print(len(refs),'source lines mapped,',len(expected),'host records')

def filled(row,fields):return all((row.get(f) or '').strip() for f in fields.split())
pending=[]
for r in results:
 if r['ID'].split('-')[0][1:] not in scope:continue
 if r['Status'] not in ('PASS','REVIEWED_SCOPE') or not filled(r,'Build Owner Evidence Reviewer') or r['Owner']==r['Reviewer'] or (r['Status']=='REVIEWED_SCOPE' and (not filled(r,'Notes') or (r['ID'],r['Host']) not in {('F18-06','Mac'),('F18-07','Web')})):pending.append(r['ID']+'/'+r['Host'])
inv=read('inventory')
byid={r['ID']:[r['App'],r['Control'],r['Parent']] for r in inv}
require(len(byid)==len(inv) and all(byid.get(k)==v for k,v in json.loads(Path('seed.json').read_text()).items()),'Missing, altered or duplicate inventory row')
if '--structure' in sys.argv:sys.exit(0)
apps={'music-chat','jazz-trio','harmony-coach','choir','audio-reactive-playground'}
if not apps.issubset({r['App'] for r in inv}):pending.append('five-app inventory')
phase=dict(zip(['music-chat','harmony-coach','jazz-trio','choir','audio-reactive-playground'],['18','19','20','20','21']))
for r in inv:
 if not filled(r,'App Revision ID Control Action Expected Owner') or r['App'] not in apps or (phase.get(r['App']) in scope and (not filled(r,'WebProof MacProof Reviewer') or r['WebResult']!='PASS' or r['MacResult']!='PASS')):pending.append('inventory '+r['ID'])
if len(set(r['ID'] for r in inv))!=len(inv):pending.append('duplicate inventory IDs')
reviews=read('reviews')
for s in scope:
 matches=[r for r in reviews if r['Stage']==s]
 if len(matches)!=1 or matches[0]['Decision']!='APPROVED' or not filled(matches[0],'Reviewer Date Evidence'):pending.append('review '+s)
for r in read('changes'):
 if not filled(r,'Date IDs Original Proposed Reason Impact Rollback Approver') or r['Decision'] not in ['APPROVED','REJECTED']:pending.append('unresolved change')
if pending:sys.exit('HOLD: '+', '.join(pending))
print('Records present. Human evidence review still required.')
