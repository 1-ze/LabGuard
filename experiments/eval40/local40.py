from pathlib import Path
import sys,json,hashlib,time
root=Path(__file__).resolve().parent
d=root/'frozen'
def inputs():
 h=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
 if h(d/'SHA256SUMS.txt')!='12affba198ce066d91a6d0c91c07dcf1229fd7ff8888c3c92348436aa96d23f9':raise ValueError('manifest changed')
 for line in (d/'SHA256SUMS.txt').read_text(encoding='utf8').splitlines():
  sha,name=line.split('  ',1)
  if name.startswith('input/') and h(d/name)!=sha:raise ValueError(name)
 return json.loads((d/'input/inputs.json').read_bytes())
if __name__=='__main__':
 sys.path.insert(0,str(root.parent/'A_0.5.0_接API前/LabGuard/scripts'))
 import evaluate_local_risks as ev
 detector=ev.LocalObjectDetector(ev.MODEL_PATH)
 rows=[]
 for c in inputs():
  start=time.monotonic()
  raw=ev.predict(dict(c,media_type='image',source_group=c['id']),d/'input'/c['file'],detector)
  flag=any(x['observation_state']=='candidate' for x in raw['events'])
  rows.append(dict(id=c['id'],prediction=int(flag),seconds=round(time.monotonic()-start,4),raw=raw))
  print(c['id'],int(flag),flush=True)
 with (root/(sys.argv[1] if len(sys.argv)>1 else 'baseline.json')).open('x',encoding='utf8') as f:json.dump(rows,f,ensure_ascii=False,indent=2)
