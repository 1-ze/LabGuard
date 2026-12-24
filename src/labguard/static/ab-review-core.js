(function(root){
  "use strict";
  const FIELDS=["observation","uncertainty","coat","phone","smoke"];
  const OPTIONS={coat:["","worn","not_worn","unknown","not_applicable"],phone:["","held","resting","unclear","not_applicable"],smoke:["","suspected_smoke","vapour_candidate","unclear","not_applicable"]};
  function empty(batch){return {kind:"labguard_ab_annotation_draft",schema_version:1,batch,records:[]};}
  function validate(input,data){
    if(!input||input.kind!=="labguard_ab_annotation_draft"||input.schema_version!==1||input.batch!==data.batch||!Array.isArray(input.records)||input.records.length>45)throw new Error("草稿格式、批次或记录数量不匹配。");
    const allowed=new Map(data.materials.filter(m=>m.status==="auxiliary_only").map(m=>[m.id,m]));
    const seen=new Set();
    const records=input.records.map(r=>{
      if(!r||!allowed.has(r.id)||!["A","B","C"].includes(r.reviewer))throw new Error("存在未准入图片或未知复核角色。");
      const key=r.id+":"+r.reviewer;if(seen.has(key))throw new Error("同一图片、同一角色出现重复意见。");seen.add(key);
      const material=allowed.get(r.id);if(r.source_group!==material.source_group||r.image_sha256!==material.normalized_sha256)throw new Error("图片版本或同源组不匹配，未导入。");
      const row={id:r.id,reviewer:r.reviewer,source_group:material.source_group,image_sha256:material.normalized_sha256,status:"draft",split:null};
      for(const field of FIELDS){const value=r[field]??"";if(typeof value!=="string"||value.length>2000||(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/).test(value))throw new Error("复核内容过长或含非法控制字符。");if(OPTIONS[field]&&!OPTIONS[field].includes(value))throw new Error("属性选项不合法。");row[field]=value;}
      if(r.updated_at!==undefined&&r.updated_at!==""&&(typeof r.updated_at!=="string"||r.updated_at.length>40||!/^\d{4}-\d{2}-\d{2}T/.test(r.updated_at)||!Number.isFinite(Date.parse(r.updated_at))))throw new Error("草稿时间格式不合法。");
      row.updated_at=r.updated_at??"";return row;
    });
    return {...empty(data.batch),records};
  }
  function merge(current,incoming,data){
    const a=validate(current,data),b=validate(incoming,data),rows=new Map(a.records.map(r=>[r.id+":"+r.reviewer,r]));
    // Never overwrite another version of an existing opinion silently.
    for(const r of b.records){const k=r.id+":"+r.reviewer;if(rows.has(k)&&JSON.stringify(rows.get(k))!==JSON.stringify(r))throw new Error("已有同角色意见冲突，请先导出备份并人工核对。");rows.set(k,r);}
    return validate({...empty(data.batch),records:[...rows.values()]},data);
  }
  const api={FIELDS,empty,validate,merge};if(typeof module!=="undefined"&&module.exports)module.exports=api;else root.LabGuardABCore=api;
})(typeof globalThis!=="undefined"?globalThis:this);
