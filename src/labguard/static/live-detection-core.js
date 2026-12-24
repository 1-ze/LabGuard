(function(root){
 "use strict";
 const ID=/^[a-f0-9]{32}$/,SHA=/^[a-f0-9]{64}$/;
 function empty(){return {revision:0,media:null,result:null};}
 function invalidate(s){return {revision:s.revision+1,media:null,result:null};}
 function media(value){
  if(!value||!ID.test(value.media_id)||!SHA.test(value.sha256)||!Number.isInteger(value.width)||!Number.isInteger(value.height)||value.width<1||value.height<1||value.width*value.height>16000000||Math.max(value.width,value.height)>8192)throw new Error("图片登记信息不合法。");
  return {media_id:value.media_id,sha256:value.sha256,width:value.width,height:value.height,preview_url:`/media/images/${value.media_id}/content`};
 }
 function record(r){
  if(!r||r.kind!=="labguard_object_result"||r.schema_version!==1||!ID.test(r.detection_id)||!ID.test(r.media_id)||!SHA.test(r.input_sha256)||r.status!=="object_detection_completed"||r.risk_analysis_available!==false||!Array.isArray(r.risk_events)||r.risk_events.length||!Array.isArray(r.detections)||r.detections.length>100)throw new Error("初筛记录格式不正确，未展示结果。");
  const m=media({media_id:r.media_id,sha256:r.input_sha256,width:r.width,height:r.height});
  if(r.preview_url!==m.preview_url||r.model?.model_sha256!=="a77dd863933f184a19e84361c64b788228a7c7dacc2c78939239a96ad3efca3b"||r.model?.score_threshold!==0.25||r.model?.image_data_sent_externally!==false||r.model?.training_performed!==false)throw new Error("初筛模型或图片版本不匹配。");
  if(!Number.isFinite(r.inference_ms)||r.inference_ms<0||!Number.isFinite(r.pipeline_elapsed_ms)||r.pipeline_elapsed_ms<0||!Number.isFinite(Date.parse(r.created_at)))throw new Error("初筛时间记录不正确。");
  const seen=new Set();for(const d of r.detections){if(!d||!["person","phone"].includes(d.label)||d.coco_class_id!==(d.label==="person"?0:67)||typeof d.object_id!=="string"||seen.has(d.object_id)||!Array.isArray(d.bbox)||d.bbox.length!==4||!d.bbox.every(x=>Number.isFinite(x)&&x>=0&&x<=1)||d.bbox[0]>=d.bbox[2]||d.bbox[1]>=d.bbox[3]||!Number.isFinite(d.score)||d.score<0||d.score>1)throw new Error("目标框数据不正确，未展示结果。");seen.add(d.object_id);}
  return r;
 }
 function accept(s,r,revision){
  if(s.revision!==revision)return {accepted:false,state:s};record(r);
  if(!s.media||r.media_id!==s.media.media_id||r.input_sha256!==s.media.sha256||r.width!==s.media.width||r.height!==s.media.height)throw new Error("结果不属于当前图片，未展示旧结论。");
  return {accepted:true,state:{...s,result:r}};
 }
 const api={empty,invalidate,media,record,accept,isId:value=>typeof value==="string"&&ID.test(value)};
 if(typeof module!=="undefined"&&module.exports)module.exports=api;else root.LabGuardLive=api;
})(typeof globalThis!=="undefined"?globalThis:this);
