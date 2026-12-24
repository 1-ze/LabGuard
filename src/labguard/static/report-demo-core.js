/* Demo-only state. No model calls, persistence, or business-task writes. */
(function (root) {
  "use strict";
  const CASES = {
    R1: {title: "操作区未穿实验服", observation: "示意人物位于操作区，衣着信息需要进一步辨认。", evidence: "人员位置、实验服穿戴属性与有效的实验操作区。", boundary: "白大褂不等于教学实验室；衣着不清或缺少有效区域时不能作确定判断。", sample: "该人工示意用于说明着装候选如何进入复核，不构成实际违规认定。", box: [350, 220, 90, 185]},
    R2: {title: "可见烟雾候选", observation: "实验台旁绘有灰色云团，代表待复核的烟雾候选。", evidence: "可见线索与场景语义，并与水汽、反光等混淆现象对照。", boundary: "云团是人工绘制，不是烟雾样本，不能据此推断成因、毒性或事故等级。", sample: "该人工示意用于说明烟雾候选与混淆现象需要复核，不给出真实烟雾结论。", box: [174, 195, 112, 140]},
    R3: {title: "安全通道疑似遮挡", observation: "示意物品与默认安全通道区域重叠。", evidence: "有效通道区域、物体位置及重叠关系；持续性需要后续视频证据。", boundary: "单图只能提供疑似遮挡线索，不能确认持续遮挡或实际通行受阻程度。", sample: "默认示意中存在物品与通道重叠的人工设定线索；实际是否构成风险需核查。", box: [756, 297, 98, 85]},
    R4: {title: "操作区内手机使用线索", observation: "示意人物附近绘有手机形状，二者关系仍需要辨认。", evidence: "人员、手机及二者关系，所在操作区与适用的正式手机使用规定。", boundary: "看到手机不等于持续使用或违规；单图仅为疑似线索，缺少适用规定时需明确待确认。", sample: "该人工示意用于讲解人和手机关联；不证明使用行为、持续时间或违反制度。", box: [561, 235, 105, 160]}
  };
  const DEFAULT_REGIONS = {
    operation_area: [[.05,.2],[.81,.2],[.81,.83],[.05,.83]],
    safety_passage: [[.835,.17],[.965,.17],[.965,.935],[.835,.935]]
  };
  const copyRegions = () => JSON.parse(JSON.stringify(DEFAULT_REGIONS));
  function fresh(id = "R1") {
    if (!CASES[id]) throw new Error("未知示例类型。");
    return {caseId: id, source: "none", sourceName: "尚未载入", regions: {}, draft: [], dirty: false, confirmed: false, evidenceVisited: false, step: 0, review: ""};
  }
  function loadBuiltin(state) {
    return {...fresh(state.caseId), source: "builtin", sourceName: "内置人工绘制场景", regions: copyRegions()};
  }
  function loadCustom(state, name) {
    return {...fresh(state.caseId), source: "custom", sourceName: name, dirty: true};
  }
  function edited(state) {
    return {...state, dirty: true, confirmed: false, evidenceVisited: false, review: "", step: Math.min(state.step, 1)};
  }
  const cross = (a,b,c) => (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0]);
  function onSegment(a,b,c) {
    return Math.abs(cross(a,b,c)) < 1e-10 && c[0] >= Math.min(a[0],b[0])-1e-10 && c[0] <= Math.max(a[0],b[0])+1e-10 && c[1] >= Math.min(a[1],b[1])-1e-10 && c[1] <= Math.max(a[1],b[1])+1e-10;
  }
  function intersects(a,b,c,d) {
    const p = cross(a,b,c), q = cross(a,b,d), r = cross(c,d,a), s = cross(c,d,b);
    return (p*q < 0 && r*s < 0) || onSegment(a,b,c) || onSegment(a,b,d) || onSegment(c,d,a) || onSegment(c,d,b);
  }
  function validPolygon(points) {
    if (!Array.isArray(points) || points.length < 3 || points.length > 100) return false;
    if (points.some(p => !Array.isArray(p) || p.length !== 2 || p.some(n => !Number.isFinite(n) || n < 0 || n > 1))) return false;
    if (new Set(points.map(p => p.join(","))).size !== points.length) return false;
    const area = Math.abs(points.reduce((s,p,i) => { const q=points[(i+1)%points.length]; return s+p[0]*q[1]-q[0]*p[1]; },0))/2;
    if (area <= 1e-9) return false;
    for (let i=0;i<points.length;i++) for (let j=i+1;j<points.length;j++) {
      if (j===i+1 || (i===0 && j===points.length-1)) continue;
      if (intersects(points[i],points[(i+1)%points.length],points[j],points[(j+1)%points.length])) return false;
    }
    return true;
  }
  function regionsReady(state) { return !state.draft.length && validPolygon(state.regions.operation_area) && validPolygon(state.regions.safety_passage); }
  function canVisit(state, step) {
    return Number.isInteger(step) && step >= 0 && step <= 3 && (step === 0 || (state.source !== "none" && (step === 1 || (state.confirmed && regionsReady(state) && (step === 2 || state.evidenceVisited)))));
  }
  function visit(state, step) {
    if (!canVisit(state, step)) throw new Error("请先完成前一步并核对两类区域。");
    return {...state, step, evidenceVisited: state.evidenceVisited || step === 2};
  }
  function reportMode(state) {
    return state.source === "builtin" && !state.dirty && state.confirmed && regionsReady(state) && JSON.stringify(state.regions) === JSON.stringify(DEFAULT_REGIONS) ? "sample" : "template";
  }
  function reportContent(state) {
    const sample = reportMode(state) === "sample", item = CASES[state.caseId];
    return {
      mode: sample ? "sample" : "template",
      title: sample ? `${state.caseId} ${item.title} · 示例报告` : "未分析图片 · 报告字段模板",
      label: sample ? "示例报告，非模型输出" : "报告模板，非模型输出",
      observation: sample ? item.observation : "待填写。未调用模型，未生成本图的可见风险线索。",
      evidence: sample ? item.evidence : "待后续真实检测与复核模块提供；人工区域不等于风险证据。",
      boundary: sample ? item.boundary : "更换图片或编辑区域后，不再套用内置案例结论。当前没有风险或安全结论。",
      conclusion: sample ? item.sample : "尚未分析，不判断是否存在风险，也不将空结果视为安全。",
      rule: "待填写。尚无经审核且适用本场景的正式条款引用。",
      model: "未接入；未执行推理；不提供置信度或严重程度。",
      review: state.review ? `演示选择：${state.review}（未提交真实任务）` : "未选择；此处仅为人工复核交互示意。"
    };
  }
  const api = {CASES, DEFAULT_REGIONS, fresh, loadBuiltin, loadCustom, edited, validPolygon, regionsReady, canVisit, visit, reportMode, reportContent};
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.LabGuardDemoCore = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
