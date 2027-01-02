'use client';
import {useEffect,useState} from 'react';

async function request(path,method='GET',body){
  const token=sessionStorage.getItem('querymind_session_token')||localStorage.getItem('querymind_session_token');
  let response;
  try{response=await fetch('/api/v2/'+path,{method,cache:'no-store',
    headers:{...(body===undefined?{}:{'Content-Type':'application/json'}),...(token?{Authorization:'Bearer '+token}:{})},
    body:body===undefined?undefined:JSON.stringify(body)});}
  catch{throw new Error('Cannot reach the QueryMind API.')}
  if(response.status===401){window.location.assign('/workspace/entry')}
  const data=await response.json().catch(()=>({}));
  if(!response.ok)throw new Error(typeof data.detail==='string'?data.detail:
    Array.isArray(data.detail)?data.detail.map(e=>e.msg).join('; '):'Request failed.');
  return data;
}
function useAction(){
  const [error,setError]=useState(''),[notice,setNotice]=useState(''),[busy,setBusy]=useState(false);
  async function action(work,message=''){
    setError('');setNotice('');setBusy(true);
    try{await work();setNotice(message)}catch(e){setError(e.message)}finally{setBusy(false)}
  }
  return {action,busy,feedback:<>{error&&<div className="alert" role="alert">{error}</div>}{notice&&<div className="notice" role="status">{notice}</div>}</>};
}
const base=tenant=>'tenants/'+encodeURIComponent(tenant.id);
const heading=(title,text)=><div className="admin-hero"><div className="eyebrow">QUERYMIND WORKSPACE</div><h1>{title}</h1><p>{text}</p></div>;
const PROGRAMS=[['chat','Query chat'],['queries','Saved query test']];
const OPERATORS=[['eq','equals'],['ne','is not'],['gt','greater than'],['gte','at least'],['lt','less than'],['lte','at most'],['in','is one of (comma separated)'],['is_null','is empty']];
const REASONS={granted:'Allowed',object_or_column_not_permitted:'Table or column not permitted',domain_not_assigned:'Domain not assigned',
  no_database_mapped:'Domain has no database',no_permitted_data:'No permitted tables',no_program_access:'No query access',
  outside_role:'Outside the selected role',low_confidence:'Question was unclear',blocked_by_policy:'Blocked by a rule',
  row_rule_on_fixed_report:'Row rule on a fixed report',role_mismatch:'Role mismatch'};

export function Permissions({tenant}){
  const [roles,setRoles]=useState([]),[domains,setDomains]=useState([]),[objects,setObjects]=useState([]);
  const [rid,setRid]=useState(''),[did,setDid]=useState(''),[items,setItems]=useState([]),[linked,setLinked]=useState([]);
  const empty={resource_type:'object',resource_id:'',effect:'allow',columns:[],rules:[]};
  const [form,setForm]=useState(empty);
  const a=useAction(),p=base(tenant);
  useEffect(()=>{a.action(async()=>{
    const [r,d,o]=await Promise.all([request(p+'/roles'),request(p+'/domains'),request(p+'/objects')]);
    setRoles(r);setDomains(d);setObjects(o);
  })},[]);
  const load=async role=>setItems(await request(p+'/roles/'+role+'/permissions'));
  function chooseRole(id){setRid(id);setItems([]);if(id)a.action(()=>load(id))}
  function chooseDomain(id){setDid(id);setForm(empty);setLinked([]);
    if(id)a.action(async()=>setLinked((await request(p+'/domains/'+id+'/objects')).map(x=>x.object_id)))}
  const nameOf=x=>x.resource_type==='object'?(objects.find(o=>o.id===x.resource_id)?.name||'Removed object'):x.resource_id;
  const object=objects.find(o=>o.id===form.resource_id),columns=(object?.columns||[]).filter(c=>c.included);
  const change=patch=>setForm(f=>({...f,...patch}));
  const rule=(i,patch)=>change({rules:form.rules.map((r,n)=>n===i?{...r,...patch}:r)});
  function add(event){
    event.preventDefault();
    const isObject=form.resource_type==='object';
    a.action(async()=>{
      await request(p+'/roles/'+rid+'/permissions','POST',{domain_id:did,resource_type:form.resource_type,resource_id:form.resource_id,
        action:isObject?'execute_query':'view',effect:form.effect,
        columns:isObject&&form.columns.length?form.columns:null,
        row_filters:isObject&&form.rules.length?form.rules.map(r=>({column:r.column,operator:r.operator,
          value:r.operator==='is_null'?null:r.operator==='in'?r.value.split(',').map(v=>v.trim()).filter(Boolean):r.value})):null});
      setForm(empty);await load(rid);
    },'Permission added.');
  }
  function remove(id){a.action(async()=>{await request(p+'/roles/'+rid+'/permissions/'+id,'DELETE');await load(rid)},'Permission removed.')}
  const shown=items.filter(x=>x.domain_id===did);
  return <>{heading('Role permissions','Allow or deny tables, columns and rows for a role inside a domain. Deny always wins.')}{a.feedback}
    <div className="panel"><div className="form-grid">
      <label>Role<select value={rid} onChange={e=>chooseRole(e.target.value)}><option value="">Choose a role</option>{roles.map(r=><option key={r.id} value={r.id}>{r.name}</option>)}</select></label>
      <label>Domain<select value={did} onChange={e=>chooseDomain(e.target.value)}><option value="">Choose a domain</option>{domains.map(d=><option key={d.id} value={d.id}>{d.name}</option>)}</select></label></div>
      {rid&&did&&<>{shown.map(x=><div className="connection-row" key={x.id}><div><b>{nameOf(x)}</b> <span className="pill">{x.effect}</span> <span className="pill">{x.resource_type}</span>
        <p>{x.columns?'Columns: '+x.columns.join(', '):x.resource_type==='object'?'All columns':''}
          {x.row_filters?' · Rows where '+x.row_filters.map(r=>[r.column,r.operator,Array.isArray(r.value)?r.value.join(', '):r.value??''].join(' ')).join(' and '):''}</p></div>
        {x.source==='legacy'?<span>From Workspace roles</span>:<button type="button" className="text-btn danger" disabled={a.busy} onClick={()=>remove(x.id)}>Remove</button>}</div>)}
        {!shown.length&&<p>No permissions in this domain. The role has no access through it.</p>}</>}</div>
    {rid&&did&&<form className="panel connection-form" onSubmit={add}><h2>Add permission</h2>
      <p>To restrict access that comes from Workspace roles, add a deny. A narrower allow does not reduce a wider one.</p>
      <div className="form-grid">
        <label>Applies to<select value={form.resource_type} onChange={e=>setForm({...empty,effect:form.effect,resource_type:e.target.value})}><option value="object">Table or view</option><option value="program">Program</option></select></label>
        <label>Name<select required value={form.resource_id} onChange={e=>change({resource_id:e.target.value,columns:[],rules:[]})}><option value="">Choose</option>
          {form.resource_type==='program'?PROGRAMS.map(([v,t])=><option key={v} value={v}>{t}</option>):objects.filter(o=>linked.includes(o.id)).map(o=><option key={o.id} value={o.id}>{o.name}</option>)}</select></label>
        <label>Effect<select value={form.effect} onChange={e=>change({effect:e.target.value})}><option value="allow">Allow</option><option value="deny">Deny</option></select></label></div>
      {form.resource_type==='object'&&object&&<>
        <h3>Columns</h3><p>{form.effect==='deny'?'Ticked columns are hidden on every row. With no columns and no row rules, the whole table is denied.':'With nothing ticked, all columns are allowed.'}</p>
        <div className="checks">{columns.map(c=><label className="check" key={c.name}><input type="checkbox" checked={form.columns.includes(c.name)}
          onChange={e=>change({columns:e.target.checked?[...form.columns,c.name]:form.columns.filter(x=>x!==c.name)})}/>{c.alias||c.name}</label>)}</div>
        <h3>Row rules</h3><p>{form.effect==='deny'?'Matching rows are hidden.':'Only matching rows are visible.'} Several rules must all match.</p>
        {form.rules.map((r,i)=><div className="form-grid" key={i}>
          <label>Column<select required value={r.column} onChange={e=>rule(i,{column:e.target.value})}><option value="">Choose</option>{columns.map(c=><option key={c.name} value={c.name}>{c.alias||c.name}</option>)}</select></label>
          <label>Condition<select value={r.operator} onChange={e=>rule(i,{operator:e.target.value})}>{OPERATORS.map(([v,t])=><option key={v} value={v}>{t}</option>)}</select></label>
          {r.operator!=='is_null'&&<label>Value<input required value={r.value} onChange={e=>rule(i,{value:e.target.value})}/></label>}
          <button type="button" className="text-btn danger" onClick={()=>change({rules:form.rules.filter((_,n)=>n!==i)})}>Remove rule</button></div>)}
        <button type="button" className="secondary" onClick={()=>change({rules:[...form.rules,{column:'',operator:'eq',value:''}]})}>Add row rule</button></>}
      <div className="actions"><button className="primary" disabled={a.busy}>Add permission</button></div></form>}</>;
}

export function AuditLog({tenant}){
  const [rows,setRows]=useState([]),[names,setNames]=useState({}),[search,setSearch]=useState(''),[decision,setDecision]=useState('');
  const a=useAction(),p=base(tenant);
  async function load(){
    const [log,users,roles,domains,objects]=await Promise.all(['audit?limit=500','users','roles','domains','objects'].map(k=>request(p+'/'+k)));
    setRows(log);setNames(Object.fromEntries([...users,...roles,...domains,...objects].map(x=>[x.id,x.name])));
  }
  useEffect(()=>{a.action(load)},[]);
  const label=id=>names[id]||id||'—';
  const roleNames=json=>{try{return JSON.parse(json||'[]').map(label).join(', ')}catch{return ''}};
  const resource=value=>(value||'').replace(/[0-9a-f]{8}-[0-9a-f-]{27}|[0-9a-f]{32}/g,id=>names[id]||id);
  const view=rows.map(r=>({id:r.id,time:r.created_at,user:r.user_id?label(r.user_id):'Platform administrator',decision:r.decision,
    reason:r.decision==='ADMIN_CHANGE'?'Configuration change':REASONS[r.reason_code]||r.reason_code||'',
    domain:r.domain_id?label(r.domain_id):'',roles:roleNames(r.role_ids_json),resource:resource(r.resource),status:r.execution_status||''}));
  const visible=view.filter(r=>(!decision||r.decision===decision)&&Object.values(r).join(' ').toLowerCase().includes(search.toLowerCase()));
  return <>{heading('Access audit log','The latest 500 access decisions and configuration changes for this tenant.')}{a.feedback}
    <div className="panel"><div className="section-title"><input className="search" aria-label="Search audit log" placeholder="Search" value={search} onChange={e=>setSearch(e.target.value)}/>
      <select aria-label="Decision" value={decision} onChange={e=>setDecision(e.target.value)}><option value="">All decisions</option>{['ALLOW','DENY','CLARIFICATION_REQUIRED','ADMIN_CHANGE'].map(v=><option key={v}>{v}</option>)}</select>
      <button type="button" className="secondary" disabled={a.busy} onClick={()=>a.action(load)}>Refresh</button></div>
      <div className="table-wrap"><table><thead><tr>{['Time (UTC)','User','Decision','Reason','Domain','Roles','Resource','Result'].map(h=><th key={h}>{h}</th>)}</tr></thead>
        <tbody>{visible.map(r=><tr key={r.id}><td>{r.time.slice(0,19).replace('T',' ')}</td><td>{r.user}</td><td>{r.decision}</td><td>{r.reason}</td><td>{r.domain}</td><td>{r.roles}</td><td>{r.resource}</td><td>{r.status}</td></tr>)}</tbody></table></div>
      {!visible.length&&<p>No matching entries.</p>}</div></>;
}

export function MyAccess({tenant}){
  const [data,setData]=useState(null);const a=useAction();
  useEffect(()=>{a.action(async()=>setData(await request(base(tenant)+'/my-access')))},[]);
  return <>{heading('My access','The domains you can work in and your roles in each.')}{a.feedback}
    {data&&<div className="panel"><h2>{data.tenant}</h2>
      {data.domains.map(d=><div className="connection-row" key={d.code}><div><b>{d.name}</b> <span className="pill">{d.status}</span><p>{d.roles.join(', ')||'No roles'}</p></div></div>)}
      {!data.domains.length&&<p>No domains are assigned to you. Ask your administrator.</p>}</div>}</>;
}

export function areaChoices(message,question){
  const match=/^Which area do you mean: (.+)\? Include/.exec(message);
  return match?{question,names:match[1].split(', ')}:null;
}
