"use strict";
const assert=require("node:assert/strict"),C=require("../src/labguard/static/live-detection-core.js");
const mid="a".repeat(32),sha="b".repeat(64),rid="c".repeat(32),modelSha="a77dd863933f184a19e84361c64b788228a7c7dacc2c78939239a96ad3efca3b";
const media=C.media({media_id:mid,sha256:sha,width:640,height:480});
function result(){return {kind:"labguard_object_result",schema_version:1,detection_id:rid,media_id:mid,preview_url:media.preview_url,input_sha256:sha,width:640,height:480,status:"object_detection_completed",risk_analysis_available:false,risk_events:[],detections:[],model:{model_sha256:modelSha,score_threshold:.25,training_performed:false,image_data_sent_externally:false},inference_ms:12,pipeline_elapsed_ms:100,created_at:"2026-10-27T12:00:00Z"};}
function state(){return {...C.empty(),media};}let checks=0;
function test(name,fn){fn();checks++;console.log("PASS "+name);}
test("empty page has no output",()=>assert.equal(C.empty().result,null));
test("valid response accepted only for current image",()=>assert(C.accept(state(),result(),0).accepted));
test("change image removes media and result",()=>{const s=C.invalidate({...state(),result:result()});assert.equal(s.media,null);assert.equal(s.result,null);assert.equal(s.revision,1);});
test("late result discarded after invalidation",()=>{const s=C.invalidate(state());assert.equal(C.accept(s,result(),0).accepted,false);});
test("wrong id rejected",()=>assert.throws(()=>C.accept(state(),{...result(),media_id:"d".repeat(32),preview_url:"/media/images/"+"d".repeat(32)+"/content"},0)));
test("wrong image hash rejected",()=>assert.throws(()=>C.accept(state(),{...result(),input_sha256:"d".repeat(64)},0)));
test("risk inference success cannot be claimed",()=>assert.throws(()=>C.record({...result(),risk_analysis_available:true})));
test("risk events cannot be smuggled into object record",()=>assert.throws(()=>C.record({...result(),risk_events:[{decision:"normal"}]})));
test("unexpected preview URL rejected",()=>assert.throws(()=>C.record({...result(),preview_url:"https://example.com/"})));
test("media preview always constructed locally",()=>assert.equal(C.media({...media,preview_url:"https://example.com/"}).preview_url,media.preview_url));
test("model hash mismatch rejected",()=>{const r=result();r.model.model_sha256="d".repeat(64);assert.throws(()=>C.record(r));});
test("bad sizes rejected",()=>assert.throws(()=>C.media({...media,width:9000})));
test("invalid bbox score and duplicate ids rejected",()=>{const box={object_id:"obj-001",label:"phone",coco_class_id:67,bbox:[0,0,1,1],score:.8};for(const detections of [[{...box,bbox:[.6,0,.5,1]}],[{...box,score:NaN}],[box,box],[{...box,label:"smoke"}]])assert.throws(()=>C.record({...result(),detections}));});
test("valid zero detection result stays zero without safety label",()=>{const r=C.record(result());assert.equal(r.detections.length,0);assert.equal(r.risk_analysis_available,false);assert.equal(r.decision,undefined);});
test("id cannot be path or URL",()=>{assert(!C.isId("../anything"));assert(!C.isId("https://example.com"));assert(C.isId(rid));});
console.log(`${checks} live detection checks passed`);
