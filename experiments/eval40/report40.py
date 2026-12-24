from local40 import root,inputs,d
import json,csv,html,hashlib,sys,collections,statistics
read=lambda p:json.loads(p.read_bytes())
def metrics(g,p,ids):
 c=collections.Counter(['TN','FP','FN','TP'][2*g[i]+p[i]] for i in ids)
 t,f,m,n=(c[k] for k in ('TP','FP','FN','TN'))
 pct=lambda a,b:round(100*a/b,2) if b else None
 return dict(n=len(ids),TP=t,FP=f,FN=m,TN=n,accuracy=pct(t+n,len(ids)),precision=pct(t,t+f),recall=pct(t,t+m),F1=pct(2*t,2*t+f+m))
def main():
 x=inputs()
 for line in (d/'SHA256SUMS.txt').read_text(encoding='utf8').splitlines():
  h,n=line.split('  ',1)
  if hashlib.sha256((d/n).read_bytes()).hexdigest()!=h:raise ValueError(n)
 gold={r['id']:r for r in read(d/'private/gold.json')}
 g={k:v['positive'] for k,v in gold.items()}
 b=read(root/'baseline.json');again=read(root/'rerun.json')
 assert len(b)==len(again)==len(x)==40
 assert all(a['raw']==q['raw'] and a['raw']['sha256']==c['sha256'] and a['id']==c['id'] and a['prediction']==q['prediction'] for a,q,c in zip(b,again,x))
 base={v['id']:v['prediction'] for v in b}
 groups={k:[i for i,r in gold.items() if k=='ALL' or r['risk']==k] for k in ['ALL','R1','R2','R3','R4']}
 report={'baseline':{k:metrics(g,base,ids) for k,ids in groups.items()},'mean_seconds':statistics.mean(a['seconds'] for a in b)}
 print(report)
 cand={}
 for name in ['sdu_vision','sdu_hybrid','official_vision','official_hybrid']:
  folder=root/name
  if not folder.exists():continue
  results={}
  for c in x:
   i=c['id'];p=folder/(i+'.json')
   if not p.exists():continue
   v=read(p)
   assert v['id']==i and v['image_sha256']==c['sha256'] and v['provider']+'_'+v['mode']==name
   assert v['prediction'] in (0,1,None)
   results[i]=v['prediction']
  cand[name]=results
  if len(results)!=40:report[name]={'incomplete':40-len(results)};continue
  report[name]={}
  for k,ids in groups.items():
   use=[i for i in ids if results[i] is not None];a=metrics(g,base,use);m=metrics(g,results,use)
   report[name][k]=dict(coverage=len(use)/len(ids),abstain=[i for i in ids if i not in use],paired_baseline=a,new=m,delta_points={t:round(m[t]-a[t],2) if None not in [a[t],m[t]] else None for t in ('accuracy','precision','recall','F1')},fixed=[i for i in use if base[i]!=g[i]==results[i]],regressed=[i for i in use if base[i]==g[i]!=results[i]])
 (root/'scores.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
 with (root/'逐图结果.csv').open('w',encoding='utf-8-sig',newline='') as f:
  w=csv.writer(f);w.writerow(['样本','类别','参考标签','基线','基线结果','秒',*cand])
  for row in b:
   i=row['id'];w.writerow([i,gold[i]['risk'],g[i],base[i],['TN','FP','FN','TP'][2*g[i]+base[i]],row['seconds'],*[r.get(i,'未测') if r.get(i,1)!=None else '弃权' for r in cand.values()]])
 esc=html.escape
 page="""<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>LabGuard 40 图配对评测</title>
 <style>body{max-width:1150px;margin:auto;padding:3vw;font:16px/1.65 'Microsoft YaHei',sans-serif;background:#f2f6f7;color:#12304a}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(310px,1fr));gap:18px}article{background:white;padding:15px;border-radius:10px;overflow-wrap:anywhere}select,button{font:inherit;padding:6px;margin:8px}img{width:100%;display:block}section{background:#182a39;position:relative}svg{position:absolute;inset:0;width:100%;height:100%}table{background:white;width:100%;text-align:center}td,th{padding:6px}b,a{color:#006d64}.err{color:#ad4014}nav{padding:10px 0}small{color:#496378}</style>
 <h1>LabGuard · 40 张单帧线索测试</h1><p>目标为画面中可见的线索。每类 5 正 5 负，结果不代表真实实验室违规率。青色为指定区域，橙色为本地检测框。所有图片均为等比缩放或保留尺寸后转存 JPEG。</p><table><tr><th>0.5.0</th><th>命中</th><th>误报</th><th>漏检</th><th>正确排除</th><th>准确率</th><th>召回率</th><th>F1</th></tr>"""
 names=dict(ALL='总体',R1='R1 实验服外观',R2='R2 烟雾',R3='R3 路径占物',R4='R4 手持手机')
 for k,m in report['baseline'].items():
  page+='<tr><td>'+names[k]+'</td>'+''.join(f'<td>{m[v]}</td>' for v in ('TP','FP','FN','TN'))+''.join(f'<td>{m[v]}%</td>' for v in ('accuracy','recall','F1'))+'</tr>'
 page+='</table><p>R3 含室外车辆和倒木，R2 含室外烟柱与地热蒸汽。R1 只考察浅色实验服外观。R4 持握不等于违规。未经过第二人独立复标。</p>'
 if not cand:page+='<b>DeepSeek 尚未实测，无提升数据。</b>'
 for key in cand:
  if 'ALL' in report[key]:
   q=report[key]['ALL'];page+=f"<p>{key}　覆盖 {q['new']['n']} / 40　配对准确率 {q['new']['accuracy']}%　F1 {q['new']['F1']}%　F1 变化 {q['delta_points']['F1']} 个百分点</p>"
  else:page+=f'<p>{key} 尚未完成</p>'
 page+='<nav><select id="risk">'+''.join(f'<option value="{k}">{v}</option>' for k,v in names.items())+'</select><select id="err"><option value="ALL">全部结果</option><option value="FN">漏检</option><option value="FP">误报</option><option value="TP">命中</option><option value="TN">正确排除</option></select><button onclick="document.querySelectorAll(&quot;svg&quot;).forEach(x=>x.style.display=x.style.display?&quot;&quot;:&quot;none&quot;)">显示或隐藏框</button></nav><main>'
 for c,row in zip(x,b):
  i=c['id'];r=gold[i];result=['TN','FP','FN','TP'][2*g[i]+base[i]]
  page+=f"""<article data-risk="{r['risk']}" data-err="{result}"><b>{i}　{names[r['risk']]}</b><section><img loading="lazy" src="frozen/input/{c['file']}"><svg viewBox="0 0 100 100" preserveAspectRatio="none" fill="none" stroke-width=".65">"""
  for area in c['rois']:page+='<polygon stroke="#00eed0" points="'+' '.join(f'{u*100},{v*100}' for u,v in area['polygon'])+'"/>'
  for obj in row['raw']['frames'][0]['detections']:
   u,v,x2,y2=obj['bbox'];page+=f'<rect x="{100*u}" y="{100*v}" width="{100*(x2-u)}" height="{100*(y2-v)}" stroke="orange"/>'
  cls='err' if result.startswith('F') else ''
  page+=f"""</svg></section><p class="{cls}">参考 {g[i]}　基线 {base[i]}　{result}</p>"""
  for k,v in cand.items():page+=f'<p>{k}　{v.get(i,"未测") if v.get(i,1)!=None else "弃权"}</p>'
  page+=f"""<small>{esc(r['note'])}</small><details><summary>来源与许可</summary><a href="{esc(r['link'])}">{esc(r['title'])}</a><br>{esc(r['author'])} · {esc(r['license'])} {esc(r['license_url'])}</details></article>"""
 page+='''</main><script>const a=document.getElementById("risk"),b=document.getElementById("err");a.onchange=b.onchange=()=>document.querySelectorAll("article").forEach(x=>x.hidden=(a.value!="ALL"&&x.dataset.risk!=a.value)||(b.value!="ALL"&&x.dataset.err!=b.value))</script></html>'''
 (root/'测试集与成绩.html').write_text(page,encoding='utf8')
if __name__=='__main__':main()
