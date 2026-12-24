"use strict";
const assert=require("node:assert/strict"), C=require("../src/labguard/static/report-demo-core.js");
let count=0;
function test(name,fn){ fn(); count++; process.stdout.write("PASS "+name+"\n"); }
function ready(id="R1") { let s=C.loadBuiltin(C.fresh(id)); s=C.visit(s,1); s={...s,confirmed:true}; s=C.visit(s,2); return C.visit(s,3); }
test("initial state cannot skip upload",()=>{ const s=C.fresh(); assert.equal(C.canVisit(s,1),false); assert.throws(()=>C.visit(s,3)); });
test("loaded sample must confirm regions",()=>{ const s=C.loadBuiltin(C.fresh()); assert(C.canVisit(s,1)); assert.equal(C.canVisit(s,2),false); assert.equal(C.reportMode(s),"template"); });
test("report requires visiting evidence",()=>{ const s={...C.loadBuiltin(C.fresh()),confirmed:true}; assert(C.canVisit(s,2)); assert.equal(C.canVisit(s,3),false); });
for (const id of Object.keys(C.CASES)) test(id+" builtin produces marked sample only",()=>{ const s=ready(id),r=C.reportContent(s); assert.equal(r.mode,"sample"); assert(r.title.includes(id)); assert.equal(r.label,"示例报告，非模型输出"); assert(r.model.includes("未接入")); assert(r.rule.includes("待填写")); });
test("custom source cannot inherit sample even with same regions",()=>{ let s=C.loadCustom(ready(),"own.png"); s.regions=JSON.parse(JSON.stringify(C.DEFAULT_REGIONS)); s.confirmed=true; s.evidenceVisited=true; assert.equal(C.reportMode(s),"template"); assert(!C.reportContent(s).observation.includes(C.CASES.R1.observation)); });
test("editing resets confirmation, step, review and evidence",()=>{ const s=C.edited({...ready(),review:"确认风险"}); assert.equal(s.step,1); assert.equal(s.confirmed,false); assert.equal(s.evidenceVisited,false); assert.equal(s.review,""); assert.equal(C.reportMode(s),"template"); });
test("drawing then undoing does not restore eligibility",()=>{ const s={...C.edited(ready()),confirmed:true,evidenceVisited:true}; assert.equal(C.reportMode(s),"template"); });
test("changed polygon fails even if dirty flag absent",()=>{ const s=ready(); s.regions.operation_area[0][0]=.051; assert.equal(C.reportMode(s),"template"); });
test("reset restores builtin and requires confirmation",()=>{ const s=C.loadBuiltin(C.edited(ready("R4"))); assert.equal(s.caseId,"R4"); assert.equal(s.source,"builtin"); assert.equal(s.dirty,false); assert.equal(s.step,0); assert.equal(s.review,""); assert.equal(s.confirmed,false); });
test("regions are independent copies",()=>{ const a=C.loadBuiltin(C.fresh()),b=C.loadBuiltin(C.fresh()); a.regions.operation_area[0][0]=.9; assert.equal(b.regions.operation_area[0][0],.05); assert.equal(C.DEFAULT_REGIONS.operation_area[0][0],.05); });
test("missing region blocks evidence",()=>{ const s=ready(); delete s.regions.safety_passage; assert.equal(C.canVisit(s,2),false); assert.equal(C.reportMode(s),"template"); });
test("draft blocks confirmation eligibility",()=>{ const s={...ready(),draft:[[.1,.1]]}; assert.equal(C.regionsReady(s),false); assert.equal(C.canVisit(s,3),false); });
test("valid triangle",()=>assert(C.validPolygon([[0,0],[1,0],[1,1]])));
test("duplicate vertices rejected",()=>assert.equal(C.validPolygon([[0,0],[1,0],[1,1],[0,0]]),false));
test("zero area rejected",()=>assert.equal(C.validPolygon([[0,0],[.5,.5],[1,1]]),false));
test("self-crossing polygon rejected",()=>assert.equal(C.validPolygon([[0,0],[1,1],[0,1],[1,0]]),false));
test("nonfinite and out-of-bounds rejected",()=>{ assert.equal(C.validPolygon([[NaN,0],[1,0],[1,1]]),false); assert.equal(C.validPolygon([[0,0],[2,0],[1,1]]),false); });
test("unknown case and invalid step rejected",()=>{ assert.throws(()=>C.fresh("R5")); assert.equal(C.canVisit(ready(),4),false); assert.equal(C.canVisit(ready(),-1),false); });
test("manual choice is explicitly demo only",()=>assert(C.reportContent({...ready(),review:"确认风险"}).review.includes("未提交真实任务")));
process.stdout.write(`${count} demo checks passed\n`);
