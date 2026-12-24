"use strict";
(() => {
  const $ = id => document.getElementById(id), ns = "http://www.w3.org/2000/svg";
  const labels = {inside: "位于操作区（中心含边界）", edge_overlap: "边缘重叠，待核查", outside: "操作区外", unassessed: "未判断区域"};
  let detection = null, polygon = null, points = [], saved = null, busy = false, sourceFrameId = null;
  const status = text => { $("status").textContent = text; };
  function controls() {
    for (const n of document.querySelectorAll("button")) n.disabled = busy;
    for (const id of ["finish", "clear", "undo", "save"]) $(id).disabled = busy || !detection;
    for (const id of ["download", "report-open", "report-download"]) $(id).disabled = busy || !saved;
    for (const id of ["detection-id", "review-id", "decision", "reviewer", "opinion", "source-note"]) $(id).disabled = busy;
  }
  function dirty() {
    saved = null;
    $("review-summary").textContent = "";
    $("saved").textContent = "当前内容尚未保存；请保存后再导出报告。";
    controls();
  }
  async function request(url, options) {
    const response = await fetch(url, {...options, cache: "no-store"});
    const value = await response.json();
    if (!response.ok) {
      const messages = {source_frame_image_mismatch: "视频来源与图片不匹配，请从视频页重新载入当前帧。", source_frame_integrity_mismatch: "源视频帧校验不符，未保存错误来源。", clue_report_snapshot_invalid: "报告快照与图片不一致，暂不能导出。"};
      throw Error(messages[value.detail] || (response.status === 422 ? "请填写复核人和意见，并检查区域是否有效。" : response.status === 404 ? "没有找到记录或来源，请核对编号。" : "本机请求未完成，请保留编号后重试。"));
    }
    return value;
  }
  function element(tag, attrs, text) {
    const n = document.createElementNS(ns, tag);
    for (const [k,v] of Object.entries(attrs)) n.setAttribute(k,v);
    if (text) n.textContent = text;
    return n;
  }
  function draw() {
    if (!detection) return;
    const d = detection, w = d.width, h = d.height, svg = element("svg", {viewBox:`0 0 ${w} ${h}`});
    const image = element("image", {href:d.preview_url, width:w, height:h});
    image.addEventListener("error", () => status("图片未能显示，不能将空白当作无目标。"));
    svg.append(image);
    for (const b of d.detections) {
      const [x,y,x2,y2] = b.bbox;
      svg.append(element("rect", {x:x*w,y:y*h,width:(x2-x)*w,height:(y2-y)*h,fill:"none",stroke:b.label === "phone" ? "#a50" : "#059","stroke-width":3}));
      svg.append(element("text", {x:Math.min(x*w,Math.max(0,w-300)),y:Math.max(22,y*h-5),fill:"#a20","font-size":Math.max(18,w/55),stroke:"white","stroke-width":.5}, `${b.object_id} ${b.label} ${b.score.toFixed(3)}`));
    }
    const pts = polygon || points;
    if (pts.length) svg.append(element(polygon ? "polygon" : "polyline", {points:pts.map(p=>`${p[0]*w},${p[1]*h}`).join(" "),fill:polygon ? "#28a6" : "none",stroke:"#087","stroke-width":4}));
    svg.addEventListener("click", e => {
      if (busy) return;
      const p=svg.createSVGPoint();p.x=e.clientX;p.y=e.clientY;
      const q=p.matrixTransform(svg.getScreenCTM().inverse());
      if(q.x<0 || q.y<0 || q.x>w || q.y>h) return;
      if(polygon){polygon=null;points=[];}
      points.push([q.x/w,q.y/h]);dirty();$("relations").replaceChildren();draw();
    });
    $("stage").replaceChildren(svg);
    $("model").textContent=`${d.detection_id} · ${w}×${h} · ${d.model.model} · 阈值0.25 · ${d.input_sha256}`;
  }
  function refs(data) {
    $("references").replaceChildren();
    for (const c of data.results) {
      const p=document.createElement("p"),a=document.createElement("a");
      a.href=c.source_url;a.rel="noopener noreferrer";a.target="_blank";a.textContent=c.document_title+" · "+c.locator;
      p.textContent=`原文：${c.excerpt} 适用条件：${c.condition}`;p.append(a);$("references").append(p);
    }
  }
  function show(record) {
    saved=record;detection=record.detection;polygon=record.operation_area;points=[];
    sourceFrameId=record.source_frame_id || record.source_context?.frame_id || null;
    $("detection-id").value=record.detection_id;$("review-id").value=record.review_id;
    for(const key of ["decision","reviewer","opinion"]) $(key).value=record[key];
    $("source-note").value=record.source_note || "";
    draw();$("relations").replaceChildren();
    for(const r of record.relations){const li=document.createElement("li");li.textContent=`${r.object_id} ${r.label}：${labels[r.relation]}`;$("relations").append(li);}
    if (!record.relations.length) $("relations").textContent="没有目标框可关联；不代表场景安全。";
    refs(record.references);
    const c=record.source_context;
    $("source-context").textContent=c ? `已核对视频来源：${c.video_id} / ${c.frame_id} · 原视频约${c.source_seconds_approx.toFixed(3)}秒 · ${c.limit}` : "图片核查；未附经过核验的视频来源。";
    $("review-summary").textContent=`人工结论：${$("decision").selectedOptions[0].textContent}\n复核人：${record.reviewer}\n意见：${record.opinion}`;
    $("saved").textContent=`核查编号：${record.review_id} · 保存时间：${record.created_at} · ${record.limits}`;
    history.replaceState(null,"",`clue-review.html?review_id=${encodeURIComponent(record.review_id)}`);
    controls();
  }
  async function action(fn) {
    if(busy) return;
    busy=true;controls();
    try{await fn();}catch(e){status("未完成："+e.message);}finally{busy=false;controls();}
  }
  async function loadDetection(id, frameId=null) {
    detection=null;polygon=null;points=[];sourceFrameId=frameId;dirty();
    for(const id of ["stage","relations","references"]) $(id).replaceChildren();
    $("model").textContent="";$("opinion").value="";$("source-note").value="";$("decision").value="needs_check";
    $("source-context").textContent=frameId ? `视频帧 ${frameId}：每帧重新画区，保存时核对图片身份与来源。` : "用户上传图片。";
    detection=await request("/objects/results/"+encodeURIComponent(id.trim()));$("detection-id").value=detection.detection_id;
    draw();refs(await request("/clues/references"));status("已载入真实目标输出，请画操作区、填写意见并保存。");
  }
  $("load").onclick=()=>action(()=>loadDetection($("detection-id").value));
  $("restore").onclick=()=>action(async()=>{show(await request("/clues/reviews/"+encodeURIComponent($("review-id").value.trim())));status("已恢复保存时的图片、区域、参考与意见。");});
  $("finish").onclick=()=>{if(points.length<3)return status("至少点击3个顶点。");polygon=points.slice();points=[];dirty();draw();status("已闭合操作区，保存时计算关系。");};
  $("clear").onclick=()=>{polygon=null;points=[];dirty();$("relations").replaceChildren();draw();};
  $("undo").onclick=()=>{if(polygon){points=polygon.slice();polygon=null;}points.pop();dirty();$("relations").replaceChildren();draw();};
  for(const id of ["decision","reviewer","opinion","source-note"]) $(id).addEventListener("input",dirty);
  $("save").onclick=()=>action(async()=>{
    if(!detection) throw Error("先载入初筛记录。");if(points.length) throw Error("请完成或清除正在绘制的区域。");
    const body={detection_id:detection.detection_id,operation_area:polygon,decision:$("decision").value,reviewer:$("reviewer").value,opinion:$("opinion").value,source_note:$("source-note").value};
    if(sourceFrameId) body.source_frame_id=sourceFrameId;
    status("正在保存核查，请等待成功提示再刷新。");
    show(await request("/clues/reviews",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)}));status("保存成功，刷新可恢复；完整报告可独立下载。");
  });
  $("download").onclick=()=>{
    if(!saved)return;const url=URL.createObjectURL(new Blob([JSON.stringify(saved,null,2)],{type:"application/json"})),a=document.createElement("a");
    a.href=url;a.download="LabGuard-"+saved.review_id+".json";a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  };
  $("report-open").onclick=()=>{if(saved) location.href=`/clues/reviews/${saved.review_id}/report`;};
  $("report-download").onclick=()=>{if(!saved)return;const a=document.createElement("a");a.href=`/clues/reviews/${saved.review_id}/report?download=true`;document.body.append(a);a.click();a.remove();};
  controls();const params=new URLSearchParams(location.search),r=params.get("review_id"),id=params.get("detection_id");
  if(r){$("review-id").value=r;$("restore").click();}else if(id){action(()=>loadDetection(id,params.get("source_frame_id")));}
})();
