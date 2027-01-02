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
const blank={code:'',name:'',description:'',status:'inactive',connection_id:'',ai_instructions:'',
  keywords:'',min_confidence:0.6,partial_access:'allow',config:{},object_ids:[]};

export function Domains({tenant}){
  const [domains,setDomains]=useState([]),[connections,setConnections]=useState([]),[objects,setObjects]=useState([]),[form,setForm]=useState(null);
  const a=useAction(),p=base(tenant);
  async function load(){
    const [d,c,o]=await Promise.all([request(p+'/domains'),request(p+'/connections'),request(p+'/objects')]);
    setDomains(d);setConnections(c);setObjects(o);
  }
  useEffect(()=>{a.action(load)},[]);
  const change=(key,value)=>setForm(f=>({...f,[key]:value}));
  const general=form?.code==='GENERAL';
  const available=objects.filter(o=>o.connection_id===form?.connection_id);
  function edit(domain){
    a.action(async()=>{
      const linked=await request(p+'/domains/'+domain.id+'/objects');
      setForm({...blank,...domain,connection_id:domain.connection_id||'',object_ids:linked.map(x=>x.object_id),
        keywords:(domain.config.keywords||[]).join(', '),min_confidence:domain.config.min_confidence??0.6,
        partial_access:domain.config.partial_access||'allow'});
    });
  }
  function save(event){
    event.preventDefault();
    a.action(async()=>{
      const {code,name,description,status,ai_instructions}=form;
      const body={code,name,description,status,ai_instructions,connection_id:form.connection_id||null,
        config:{...form.config,keywords:form.keywords.split(',').map(k=>k.trim()).filter(Boolean),
          min_confidence:Number(form.min_confidence),partial_access:form.partial_access}};
      const saved=await request(p+'/domains'+(form.id?'/'+form.id:''),form.id?'PUT':'POST',body);
      setForm(f=>({...f,id:saved.id}));
      if(!general)await request(p+'/domains/'+saved.id+'/objects','PUT',
        {object_ids:form.object_ids.filter(id=>available.some(o=>o.id===id))});
      setForm(null);await load();
    },'Domain saved.');
  }
  return <>{heading('Domains','Business areas such as Finance or HR, with their own database, tables and instructions.')}{a.feedback}
    <div className="panel"><div className="section-title"><h2>Domains</h2>
      <button type="button" className="primary" onClick={()=>setForm({...blank})}>New domain</button></div>
      {domains.map(d=><div className="connection-row" key={d.id}><div><b>{d.name}</b> <span className="pill">{d.code}</span> <span className="pill">{d.status}</span><p>{d.description}</p></div>
        <button type="button" className="text-btn" onClick={()=>edit(d)}>Edit</button></div>)}
      {!domains.length&&<p>No domains yet.</p>}</div>
    {form&&<form className="panel connection-form" onSubmit={save}><h2>{form.id?'Edit domain':'New domain'}</h2>
      <p>An active domain takes questions that match its words. Keep it inactive until its roles have permissions in it.</p>
      <div className="form-grid">
        <label>Domain name<input required maxLength={120} value={form.name} onChange={e=>change('name',e.target.value)} placeholder="Finance"/></label>
        <label>Domain code<input required maxLength={40} pattern="[A-Z][A-Z0-9_]{1,39}" disabled={general} value={form.code}
          onChange={e=>change('code',e.target.value.toUpperCase())} placeholder="FINANCE"/></label>
        <label>Status<select value={form.status} onChange={e=>change('status',e.target.value)}>
          <option value="active">Active</option><option value="inactive">Inactive</option></select></label>
        <label>Database connection<select disabled={general} value={form.connection_id} onChange={e=>setForm(f=>({...f,connection_id:e.target.value,object_ids:[]}))}>
          <option value="">Not mapped</option>{connections.map(c=><option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
      </div>
      <label>Description<textarea maxLength={2000} value={form.description} onChange={e=>change('description',e.target.value)}/></label>
      <label>AI instructions<textarea maxLength={4000} value={form.ai_instructions} onChange={e=>change('ai_instructions',e.target.value)}/></label>
      <div className="form-grid">
        <label>Classification keywords (comma separated)<input value={form.keywords} onChange={e=>change('keywords',e.target.value)} placeholder="invoice, ledger, payment"/></label>
        <label>Minimum confidence (0 to 1)<input type="number" min="0" max="1" step="0.05" required value={form.min_confidence} onChange={e=>change('min_confidence',e.target.value)}/></label>
        <label>If part of a question is refused<select value={form.partial_access} onChange={e=>change('partial_access',e.target.value)}>
          <option value="allow">Answer the permitted parts</option><option value="refuse">Refuse the whole question</option></select></label>
      </div>
      <h3>Tables and views</h3>
      {general?<p>General follows the active connection and includes its selected tables automatically.</p>:<>
        <div className="checks">{available.map(o=><label className="check" key={o.id}>
          <input type="checkbox" checked={form.object_ids.includes(o.id)} onChange={e=>change('object_ids',e.target.checked?[...form.object_ids,o.id]:form.object_ids.filter(x=>x!==o.id))}/>{o.name}</label>)}</div>
        {!available.length&&<p>{form.connection_id?'Select objects for this connection in the Database object explorer first.':'Choose a database connection to list its tables.'}</p>}</>}
      <div className="actions"><button className="primary" disabled={a.busy}>Save domain</button>
        <button type="button" className="secondary" onClick={()=>setForm(null)}>Cancel</button></div>
    </form>}</>;
}

export function Assignments({tenant}){
  const [users,setUsers]=useState([]),[roles,setRoles]=useState([]),[domains,setDomains]=useState([]);
  const [uid,setUid]=useState(''),[access,setAccess]=useState([]),[picked,setPicked]=useState({});
  const a=useAction(),p=base(tenant);
  useEffect(()=>{a.action(async()=>{
    const [u,r,d]=await Promise.all([request(p+'/users'),request(p+'/roles'),request(p+'/domains')]);
    setUsers(u);setRoles(r);setDomains(d);
  })},[]);
  async function loadUser(id){
    const result=await request(p+'/users/'+id+'/access');
    setAccess(result);
    setPicked(Object.fromEntries(result.map(d=>[d.id,d.roles.filter(r=>r.source==='manual').map(r=>r.role_id)])));
  }
  function choose(id){setUid(id);setAccess([]);setPicked({});if(id)a.action(()=>loadUser(id))}
  const held=(domain,role,source)=>access.find(d=>d.id===domain)?.roles.some(r=>r.role_id===role&&r.source===source);
  function toggle(domain,role,on){setPicked(s=>({...s,[domain]:on?[...(s[domain]||[]),role]:(s[domain]||[]).filter(x=>x!==role)}))}
  function save(domain){
    a.action(async()=>{
      const chosen=picked[domain]||[],assigned=access.find(d=>d.id===domain),path=p+'/users/'+uid+'/domains/'+domain;
      const fromDirectory=assigned?.roles.some(r=>r.source==='legacy');
      if(chosen.length||fromDirectory)await request(path,'PUT',{role_ids:chosen});
      else if(assigned)await request(path,'DELETE');
      await loadUser(uid);
    },'Assignment saved.');
  }
  return <>{heading('User assignments','Choose the domains a user works in and the roles held in each.')}{a.feedback}
    <div className="panel"><label>User<select value={uid} onChange={e=>choose(e.target.value)}>
      <option value="">Choose a user</option>{users.map(u=><option key={u.id} value={u.id}>{u.name} · {u.email}</option>)}</select></label>
      <p>A role gives access in a domain only where it has permissions in that domain. Ticks you cannot change come from the User directory.</p></div>
    {uid&&domains.map(d=><div className="panel connection-form" key={d.id}>
      <div className="section-title"><h2>{d.name}</h2><span className="pill">{access.some(x=>x.id===d.id)?'Assigned':'Not assigned'} · {d.status}</span></div>
      <div className="checks">{roles.map(r=>{
        const locked=held(d.id,r.id,'legacy');
        return <label className="check" key={r.id}><input type="checkbox" disabled={locked||a.busy} checked={locked||(picked[d.id]||[]).includes(r.id)}
          onChange={e=>toggle(d.id,r.id,e.target.checked)}/>{r.name}</label>})}</div>
      <div className="actions"><button type="button" className="secondary" disabled={a.busy} onClick={()=>save(d.id)}>Save {d.name}</button></div>
    </div>)}</>;
}
