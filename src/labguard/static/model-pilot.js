"use strict";
(()=>{
 const D=window.LabGuardModelPilot,$=id=>document.getElementById(id),ns="http://www.w3.org/2000/svg";
 const node=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;};
 if(!D){$("sample-state").textContent="真实试验记录未载入，请保留完整文件夹。";return;}
 let kind="accepted_auxiliary_image",selected="A003";
 const link=(text,url)=>{const a=node("a",text);let u;try{u=new URL(url);}catch{return node("span",text);}if(!["https:","http:"].includes(u.protocol)||u.username||u.password)return node("span",text);a.href=u.href;a.target="_blank";a.rel="noopener noreferrer";return a;};
 [[D.image_object_detection_runs,"实际图片推理"],[D.video.sampled_frames.length,"同源视频抽帧"],["人员 / 手机","本轮显示类别"],["0 元 API","图像未外传"]].forEach(([v,label])=>{const e=node("div");e.append(node("strong",v),node("span",label));$("model-counts").append(e);});
 function render(){
  const r=D.records.find(x=>x.id===selected),box=$("model-stage");box.replaceChildren();$("sample-title").textContent=r.id+(r.source_kind==="licensed_video_frame"?" · 约 "+r.time_seconds_approx.toFixed(2)+" 秒":" · 辅助图片");
  const svg=document.createElementNS(ns,"svg");svg.setAttribute("viewBox",`0 0 ${r.width} ${r.height}`);svg.setAttribute("role","img");svg.setAttribute("aria-label",r.id+" 真实目标检测结果");
  const image=document.createElementNS(ns,"image");image.setAttribute("href",r.image_url);image.setAttribute("width",r.width);image.setAttribute("height",r.height);svg.append(image);
  const overlay=document.createElementNS(ns,"g");overlay.setAttribute("class","model-overlay");overlay.style.display=$("show-model-boxes").checked?"":"none";
  const stroke=Math.max(2,r.width/350),font=Math.max(16,r.width/45);
  for(const d of r.detections){const [a,b,c,e]=d.bbox,x=a*r.width,y=b*r.height,w=(c-a)*r.width,h=(e-b)*r.height,color=d.label==="phone"?"#b66516":"#174f9a";const rect=document.createElementNS(ns,"rect");for(const [k,v] of Object.entries({x,y,width:w,height:h,fill:"none",stroke:color,"stroke-width":stroke}))rect.setAttribute(k,v);overlay.append(rect);const text=document.createElementNS(ns,"text");text.setAttribute("x",Math.min(x+3,Math.max(0,r.width-220)));text.setAttribute("y",Math.max(font,y-5));text.setAttribute("font-size",font);text.setAttribute("fill",color);text.setAttribute("stroke","white");text.setAttribute("stroke-width",Math.max(1,font/12));text.setAttribute("paint-order","stroke");text.textContent=(d.label==="phone"?"手机":"人员")+" "+(d.score*100).toFixed(1)+"%";overlay.append(text);}
  svg.append(overlay);box.append(svg);
  $("sample-state").textContent=`CPU 推理 ${r.inference_ms.toFixed(2)} ms；人员/手机框 ${r.detections.length} 个。分数不是违规概率，未检出不表示安全。`;
  $("object-list").replaceChildren();for(const d of r.detections)$("object-list").append(node("span",`${d.object_id} · ${d.label} · 检测分数 ${d.score.toFixed(3)}`,"object-item"));
  $("failure-note").textContent=D.initial_review[r.id]??"尚无独立人工真值；本页只展示目标检测记录，不给出风险或合规结论。";
  const p=$("sample-source");p.replaceChildren();p.append(node("span",`作者：${r.author}；许可：${r.license}；同源组：${r.source_group}；未划分训练/验证/测试。 `),link("来源页面",r.source_page));if(r.license_url)p.append(document.createTextNode(" · "),link("许可文本",r.license_url));p.append(node("p",r.changes+" 检测框为独立叠加层，可关闭，不写入底图。"));
 }
 function list(){const rows=D.records.filter(r=>r.source_kind===kind);if(!rows.some(r=>r.id===selected))selected=rows[0].id;$("sample-list").replaceChildren();for(const r of rows){const b=node("button",r.id+(r.source_kind==="licensed_video_frame"?" · "+r.time_seconds_approx.toFixed(2)+"s":""));b.setAttribute("aria-pressed",String(r.id===selected));b.addEventListener("click",()=>{selected=r.id;list();});$("sample-list").append(b);}render();}
 function change(next){kind=next;const video=kind==="licensed_video_frame";$("images-tab").setAttribute("aria-pressed",String(!video));$("video-tab").setAttribute("aria-pressed",String(video));$("video-details").hidden=!video;$("sample-heading").textContent=video?"同一段视频的时间采样":"辅助图片推理记录";if(!video)$("source-video").pause();list();}
 $("images-tab").addEventListener("click",()=>change("accepted_auxiliary_image"));$("video-tab").addEventListener("click",()=>change("licensed_video_frame"));$("show-model-boxes").addEventListener("change",render);
 $("source-video").src="model-v001.webm";$("source-video").poster=D.records.find(r=>r.source_kind==="licensed_video_frame").image_url;
 $("video-summary").textContent=`头部估计 ${D.video.header_estimated_frames} 帧，实际解码 ${D.video.decoded_frames} 帧（约 ${D.video.duration_seconds_approx.toFixed(2)} 秒）。约每秒取1帧，共 ${D.video.sampled_frames.length} 帧；尾部相差 ${D.video.header_frame_shortfall} 帧已单独记录，不伪造补帧。`;
 $("model-meta").textContent=`${D.model.model}；来源修订 ${D.model_source.revision}；ONNX Runtime ${D.model.onnxruntime_version}；${D.model.provider}；阈值 ${D.model.score_threshold}。运行记录时间（UTC）：${D.created_at}。模型SHA-256：${D.model.model_sha256}。`;
 list();
})();
