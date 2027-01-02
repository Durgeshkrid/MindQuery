'use client';
import {useEffect,useState} from 'react';
import DirectoryPreview from './directory-preview';
import {Domains,Assignments} from './domain-admin';
import {Permissions,AuditLog,MyAccess,areaChoices} from './access-screens';

const modules=[
  ['chat','Query chat','chat'],['tenants','Tenant management','grid'],
  ['directory','User directory','grid'],['connections','Database connections','database'],['explorer','Database object explorer','database'],
  ['columns','Column metadata','book'],['roles','Workspace roles','grid'],
  ['domains','Domains','grid'],['assignments','User assignments','grid'],
  ['permissions','Role permissions','sliders'],['audit','Access audit log','log'],
  ['queries','Query library','book'],['logs','Query logs','log'],['limits','Query limits','sliders'],['model','Model settings','cpu'],['myaccess','My access','book']
];
const programOptions=[
  ['chat','Query chat'],['tenants','Tenant management'],['directory','User directory'],
  ['connections','Database connections'],['explorer','Database object explorer'],
  ['columns','Column metadata'],['roles','Workspace roles'],['queries','Query library'],
  ['logs','Query logs'],['limits','Query limits'],['model','Model settings']
];
async function request(path,method='GET',body,legacy=false,token=null){
  token=token||(typeof window!=='undefined'?(sessionStorage.getItem('querymind_session_token')||localStorage.getItem('querymind_session_token')):null);
  let r;
  try{r=await fetch('/api/'+(legacy?'':'v2/')+path,{method,cache:'no-store',
    headers:{...(body===undefined?{}:{'Content-Type':'application/json'}),...(token?{Authorization:'Bearer '+token}:{})},body:body===undefined?undefined:JSON.stringify(body)});}
  catch{throw new Error('Cannot reach the API. Start the FastAPI backend and check API_URL.');}
  if(r.status===401)window.location.assign('/workspace/entry');
  if(!legacy&&path==='tenants'&&r.status===404)
    throw new Error('The connected backend does not support tenants yet. Restart FastAPI from the updated project and check API_URL.');
  let data;
  try{data=await r.json()}catch{throw new Error('API returned HTTP '+r.status+' without JSON. Check the FastAPI server logs and API_URL.');}
  if(!r.ok)throw new Error(typeof data.detail==='string'?data.detail:data.detail?.message||
    (Array.isArray(data.detail)?data.detail.map(e=>e.msg).join('; '):'Request failed'));
  return data;
}
function useAction(){
  const [error,setError]=useState(''),[notice,setNotice]=useState(''),[busy,setBusy]=useState(false);
  async function action(fn,message=''){
    setError('');setNotice('');setBusy(true);
    try{const result=await fn();if(message)setNotice(message);return result}catch(e){setError(e.message)}finally{setBusy(false)}
  }
  return {action,busy,setError,setNotice,feedback:<>{error&&<div className="alert">{error}</div>}{notice&&<div className="notice">{notice}</div>}</>};
}
function Heading({title,children}){return <div className="admin-hero"><div className="eyebrow">QUERYMIND WORKSPACE</div><h1>{title}</h1><p>{children}</p></div>}
function Field({label,children}){return <label>{label}{children}</label>}
function Input({label,value,onChange,...props}){return <Field label={label}><input value={value??''} onChange={e=>onChange(e.target.value)} {...props}/></Field>}
function Select({label,value,onChange,options,placeholder}){return <Field label={label}><select value={value??''} onChange={e=>onChange(e.target.value)}>
  {placeholder&&<option value="">{placeholder}</option>}{options.map(([v,t])=><option key={v} value={v}>{t}</option>)}</select></Field>}
function Buttons({busy,children,onCancel}){return <div className="actions"><button className="primary" disabled={busy}>{children||'Save'}</button>
  {onCancel&&<button type="button" className="secondary" onClick={onCancel}>Cancel</button>}</div>}
const opts=(items,label=x=>x.name)=>items.map(x=>[x.id,label(x)]);
const base=tid=>'tenants/'+encodeURIComponent(tid);
export default function TenantWorkspace({Icon,initialTab='chat'}){
  const [tenants,setTenants]=useState([]),[tid,setTid]=useState(''),[tab,setTab]=useState(initialTab);
  const [assignedPrograms,setAssignedPrograms]=useState(null);
  const a=useAction();
  useEffect(()=>{
    const saved=sessionStorage.getItem('querymind_role_id');
    if(!saved){setAssignedPrograms(null);return;}
    try{const p=JSON.parse(sessionStorage.getItem('querymind_role_programs')||'[]');setAssignedPrograms([...p,'myaccess',...(p.includes('roles')?['domains','assignments','permissions','audit']:[])])}
    catch{setAssignedPrograms([])}
  },[]);
  async function refresh(preferred){
    const data=await request('tenants');setTenants(data);
    const savedTenant=typeof window!=='undefined'?sessionStorage.getItem('querymind_tenant_id'):null;
    setTid(current=>preferred||data.find(t=>t.id===current)?.id||(savedTenant&&data.some(t=>t.id===savedTenant)?savedTenant:null)||data[0]?.id||'');
  }
  useEffect(()=>{a.action(()=>refresh())},[]);
  const tenant=tenants.find(t=>t.id===tid);
  async function signOut(){
    const token=(sessionStorage.getItem('querymind_session_token')||localStorage.getItem('querymind_session_token'));
    if(token){try{await fetch('/api/v2/auth/logout',{method:'POST',headers:{Authorization:'Bearer '+token}})}catch{}}
    sessionStorage.removeItem('querymind_session_token');localStorage.removeItem('querymind_session_token');sessionStorage.removeItem('querymind_tenant_id');
    sessionStorage.removeItem('querymind_role_id');sessionStorage.removeItem('querymind_role_name');
    sessionStorage.removeItem('querymind_role_programs');
    window.location.assign('/workspace/entry');
  }
  const visibleModules=assignedPrograms===null?modules:modules.filter(([id])=>assignedPrograms.includes(id));
  useEffect(()=>{
    if(assignedPrograms&&assignedPrograms.length&&!assignedPrograms.includes(tab)){
      setTab(assignedPrograms.includes('chat')?'chat':assignedPrograms[0]);
    }
  },[assignedPrograms,tab]);
  return <div className="shell"><aside><div className="brand"><div className="brand-mark"><Icon name="spark" size={26}/></div><div><strong>QueryMind</strong><small>ERP ANALYTICS</small></div></div>
    <div className="nav-label">WORKSPACE</div>
    {visibleModules.map(([id,label,icon],i)=><div key={id}>{i===1&&<div className="nav-label admin-label">ADMINISTRATION</div>}
      {id==='directory'?<a className={'nav '+(tab===id?'active':'')} href="/workspace/directory"><Icon name={icon}/>{label}</a>:
      <button className={'nav '+(tab===id?'active':'')} onClick={()=>setTab(id)}><Icon name={icon}/>{label}</button>}</div>)}
    <a className="nav" href="/assistant"><Icon name="chat"/>Product assistant</a>
    <div className="side-bottom"><div className="side-dot"/> {tenant?.name||'No tenant'}<small>Tenant workspace</small></div></aside>
    <main><header><div className="crumb">Workspace <span>/</span> <b>{modules.find(m=>m[0]===tab)?.[1]}</b></div>
      <div className="role-select"><span>Tenant</span><select aria-label="Tenant" value={tid} onChange={e=>setTid(e.target.value)}>
        {tenants.length===0&&<option value="">No tenant</option>}{tenants.map(t=><option key={t.id} value={t.id}>{t.name}</option>)}</select><button type="button" className="secondary" onClick={signOut}>Sign out</button></div></header>
      <div className="content">{a.feedback}
      {tab==='tenants'?<Tenants tenants={tenants} refresh={refresh} select={setTid}/>:
       tab==='directory'&&!tenant?<div className="panel"><h2>Select a tenant</h2><p>Create a tenant to preview its user directory.</p>
         <button className="primary" onClick={()=>setTab('tenants')}>Tenant management</button></div>:
       tab==='model'?<ModelSettings/>:tab==='limits'?<Limits/>:!tenant?<div className="panel">Create a tenant to continue. <button className="text-btn" onClick={()=>setTab('tenants')}>Tenant management</button></div>:
       <div key={tid+':'+tab}>
        {tab==='directory'&&<DirectoryPreview tenant={tenant}/>}
        {tab==='connections'&&<Connections tenant={tenant} refresh={refresh}/>}
        {tab==='explorer'&&<Explorer tenant={tenant} refresh={refresh}/>}
        {tab==='columns'&&<Columns tenant={tenant}/>}
        {tab==='roles'&&<Roles tenant={tenant}/>}
        {tab==='domains'&&<Domains tenant={tenant}/>}
        {tab==='assignments'&&<Assignments tenant={tenant}/>}
        {tab==='permissions'&&<Permissions tenant={tenant}/>}
        {tab==='audit'&&<AuditLog tenant={tenant}/>}
        {tab==='myaccess'&&<MyAccess tenant={tenant}/>}
        {tab==='queries'&&<Queries tenant={tenant} refresh={refresh}/>}
        {tab==='chat'&&<Chat tenant={tenant}/>}
        {tab==='logs'&&<Logs tenant={tenant}/>}
       </div>}</div></main></div>
}
function Tenants({tenants,refresh,select}){
  const [form,setForm]=useState(null);const a=useAction();
  async function save(e){e.preventDefault();await a.action(async()=>{
    const body={name:form.name,description:form.description,status:form.status,session_timeout_minutes:Number(form.session_timeout_minutes),idle_timeout_minutes:Number(form.idle_timeout_minutes),max_concurrent_sessions:Number(form.max_concurrent_sessions),remember_me_enabled:!!form.remember_me_enabled,session_enabled:!!form.session_enabled};
    const t=await request('tenants'+(form.id?'/'+form.id:''),form.id?'PUT':'POST',body);
    await refresh(t.id);select(t.id);setForm(null);
  },'Tenant saved.')}
  return <><Heading title="Tenant management">Create tenants independently of database connections.</Heading>{a.feedback}
    <div className="panel"><div className="section-title"><h2>Tenants</h2><button className="primary" onClick={()=>setForm({name:'',description:'',status:'active',session_timeout_minutes:480,idle_timeout_minutes:30,max_concurrent_sessions:5,remember_me_enabled:false,session_enabled:true})}>New tenant</button></div>
      {tenants.map(t=><div className="connection-row" key={t.id}><div><b>{t.name}</b> <span className="pill">{t.status}</span><p>{t.description}</p></div>
        <button className="text-btn" onClick={()=>setForm({...t,...(t.session_config||{})})}>Edit</button></div>)}</div>
    {form&&<form className="panel connection-form" onSubmit={save}><h2>{form.id?'Edit tenant':'New tenant'}</h2>
      <Input label="Tenant name" required value={form.name} onChange={v=>setForm({...form,name:v})}/>
      <Input label="Description" value={form.description} onChange={v=>setForm({...form,description:v})}/>
      <Select label="Status" value={form.status} onChange={v=>setForm({...form,status:v})} options={[['active','Active'],['inactive','Inactive']]}/>
      <h3>Security &amp; Session Configuration</h3>
      <div className="form-grid">
        <Input label="Absolute session timeout (minutes)" type="number" required value={String(form.session_timeout_minutes??480)} onChange={v=>setForm({...form,session_timeout_minutes:v})}/>
        <Input label="Idle timeout (minutes)" type="number" required value={String(form.idle_timeout_minutes??30)} onChange={v=>setForm({...form,idle_timeout_minutes:v})}/>
        <Input label="Maximum concurrent sessions per user" type="number" required value={String(form.max_concurrent_sessions??5)} onChange={v=>setForm({...form,max_concurrent_sessions:v})}/>
      </div>
      <label className="check"><input type="checkbox" checked={!!form.session_enabled} onChange={e=>setForm({...form,session_enabled:e.target.checked})}/> Enable authenticated sessions</label>
      <label className="check"><input type="checkbox" checked={!!form.remember_me_enabled} onChange={e=>setForm({...form,remember_me_enabled:e.target.checked})}/> Enable Remember Me</label>
      <Buttons busy={a.busy} onCancel={()=>setForm(null)}/></form>}</>
}
const fresh=()=>({name:'',driver:'oracle',host:'localhost',port:1521,database:'',username:'',password:''});
function Connections({tenant,refresh}){
  const [items,setItems]=useState([]),[form,setForm]=useState(fresh),[edit,setEdit]=useState('');const a=useAction();
  const p=base(tenant.id);
  async function load(){setItems(await request(p+'/connections'))}
  useEffect(()=>{a.action(load)},[]);
  function change(k,v){setForm(f=>({...f,[k]:v}))}
  const body=()=>({...form,port:form.port?Number(form.port):null,password:edit&&!form.password?null:form.password});
  async function save(e){e.preventDefault();await a.action(async()=>{
    await request(p+'/connections'+(edit?'/'+edit:''),edit?'PUT':'POST',body());
    setForm(fresh());setEdit('');await load();
  },'Connection saved. Activate it to use it in chat.')}
  return <><Heading title="Database connections">Configure connections for {tenant.name}. Testing checks connectivity only.</Heading>{a.feedback}
    <div className="panel"><h2>Connections</h2>{items.map(c=><div className="connection-row" key={c.id}>
      <div><b>{c.name}</b> <span className="pill">{c.driver}</span> {tenant.active_connection_id===c.id&&<span className="pill">Active</span>}</div>
      <div className="actions"><button className="text-btn" onClick={()=>{setEdit(c.id);setForm({...c,password:''})}}>Edit</button>
      {tenant.active_connection_id!==c.id&&<button className="text-btn" onClick={()=>a.action(async()=>{
        await request(p+'/active-connection','PUT',{connection_id:c.id});await refresh(tenant.id);
      },'Active connection updated.')}>Activate</button>}</div></div>)}
      {!items.length&&<p>No connections configured.</p>}</div>
    <form className="panel connection-form" onSubmit={save}><h2>{edit?'Edit connection':'Add connection'}</h2>
      <div className="form-grid"><Input label="Connection name" required value={form.name} onChange={v=>change('name',v)}/>
      <Select label="Database type" value={form.driver} onChange={v=>setForm(f=>({...f,driver:v,port:({oracle:1521,postgresql:5432,mysql:3306,sqlite:null})[v]}))}
        options={[['oracle','Oracle'],['postgresql','PostgreSQL'],['mysql','MySQL'],['sqlite','SQLite']]}/></div>
      {form.driver!=='sqlite'&&<div className="form-grid"><Input label="Host" required value={form.host} onChange={v=>change('host',v)}/>
      <Input label="Port" type="number" min="1" max="65535" value={form.port} onChange={v=>change('port',v)}/>
      <Input label="Username" required value={form.username} onChange={v=>change('username',v)}/>
      <Input label="Password" type="password" placeholder={edit?'Keep existing password':''} value={form.password} onChange={v=>change('password',v)}/></div>}
      <Input label={form.driver==='sqlite'?'Existing SQLite file path':form.driver==='oracle'?'Service name':'Database name'}
        required value={form.database} onChange={v=>change('database',v)}/>
      <p>Connections saved here store credentials in the local application database. Use a trusted environment.</p>
      <div className="actions"><button type="button" className="secondary" disabled={a.busy} onClick={()=>a.action(async()=>{
        const r=await request(p+'/connections/test'+(edit?'?connection_id='+edit:''),'POST',body());a.setNotice('Connected · '+r.latency_ms+' ms');
      })}>Test connection</button><Buttons busy={a.busy} onCancel={edit?()=>{setEdit('');setForm(fresh())}:null}/></div>
    </form></>
}
function useTenantData(tenant){
  const [data,setData]=useState({connections:[],objects:[],roles:[],queries:[]});
  const a=useAction(),p=base(tenant.id);
  async function load(){
    const [connections,objects,roles,queries]=await Promise.all(['connections','objects','roles','queries'].map(k=>request(p+'/'+k)));
    setData({connections,objects,roles,queries});
  }
  useEffect(()=>{a.action(load)},[tenant.id]);
  return {data,load,...a,p};
}
function NoConnection(){return <div className="panel"><p>Configure and activate a database connection for this tenant first.</p></div>}
function ObjectDetails({path,object}){
  const [details,setDetails]=useState(null),[error,setError]=useState(''),[loading,setLoading]=useState(false);
  async function load(){
    if(details||loading)return;
    setLoading(true);setError('');
    try{
      const params=new URLSearchParams({name:object.name,kind:object.kind});
      if(object.schema_name)params.set('schema_name',object.schema_name);
      setDetails(await request(path+'/object-details?'+params.toString()));
    }catch(e){setError(e.message)}finally{setLoading(false)}
  }
  return <details onToggle={e=>{if(e.currentTarget.open)load()}}><summary>Columns & relationships</summary>
    {loading&&<p>Loading object metadata…</p>}{error&&<div className="alert">{error} <button type="button" className="text-btn" onClick={load}>Retry</button></div>}
    {details?.columns.map(c=><p key={c.name}>{c.name} · {c.type}</p>)}
    {details?.foreign_keys?.map((f,i)=><p key={i}>{f.columns.join(', ')} → {f.table}.{f.target_columns.join(', ')}</p>)}</details>;
}
function Explorer({tenant,refresh}){
  const d=useTenantData(tenant);
  const [cid,setCid]=useState(tenant.active_connection_id||''),[schema,setSchema]=useState(''),
    [discovery,setDiscovery]=useState(null),[filter,setFilter]=useState(''),[kind,setKind]=useState('all');
  async function discover(s=schema){
    if(!cid)return;
    const result=await request(d.p+'/connections/'+cid+'/discover'+(s?'?schema_name='+encodeURIComponent(s):''));
    setDiscovery(result);
  }
  useEffect(()=>{setDiscovery(null);setSchema('');if(cid)d.action(()=>discover(''))},[cid]);
  const selected=new Set(d.data.objects.filter(o=>o.connection_id===cid).map(o=>o.id));
  async function toggle(o){
    await d.action(async()=>{
      if(selected.has(o.id))await request(d.p+'/objects/'+o.id,'DELETE');
      else await request(d.p+'/objects','PUT',{connection_id:cid,schema_name:o.schema_name,name:o.name,kind:o.kind});
      await d.load();
    },'Object selection updated.');
  }
  return <><Heading title="Database object explorer">Discover tables and views from a tenant connection. Select objects to configure their columns.</Heading>{d.feedback}
    {!d.data.connections.length?<NoConnection/>:<div className="panel">
      <Select label="Connection" value={cid} onChange={setCid} placeholder="Select connection" options={opts(d.data.connections)}/>
      {cid&&cid!==tenant.active_connection_id&&<div className="notice">This connection is not active.
        <button className="text-btn" disabled={d.busy} onClick={()=>d.action(async()=>{
          await request(d.p+'/active-connection','PUT',{connection_id:cid});await refresh(tenant.id);
        },'Connection activated.')}>Activate connection</button></div>}
      {cid&&<><div className="form-grid"><Select label="Schema" value={schema} onChange={setSchema} placeholder="Default schema"
        options={(discovery?.schemas||[]).map(s=>[s,s])}/>
        <Select label="Object type" value={kind} onChange={setKind} options={[['all','Tables and views'],['table','Tables'],['view','Views']]}/></div>
      <div className="section-title"><input className="search" placeholder="Search objects" value={filter} onChange={e=>setFilter(e.target.value)}/>
        <button className="secondary" disabled={d.busy} onClick={()=>d.action(()=>discover())}>Refresh discovery</button></div>
      <div className="table-wrap"><table><thead><tr><th>Selected</th><th>Object</th><th>Type</th><th>Columns</th></tr></thead><tbody>
      {(discovery?.objects||[]).filter(o=>(kind==='all'||o.kind===kind)&&o.name.toLowerCase().includes(filter.toLowerCase())).map(o=><tr key={o.id}>
        <td><input type="checkbox" aria-label={'Select '+o.name} checked={selected.has(o.id)} onChange={()=>toggle(o)}/></td>
        <td><b>{o.name}</b><ObjectDetails key={o.id} path={d.p+'/connections/'+cid} object={o}/></td>
        <td>{o.kind}</td><td>{selected.has(o.id)&&<button className="text-btn" onClick={()=>d.action(async()=>{
          await request(d.p+'/objects/'+o.id+'/refresh','POST');await d.load();
        },'Selected object metadata refreshed.')}>Refresh</button>}</td></tr>)}</tbody></table></div></>}
    </div>}</>
}
function TableNotes({d,object}){
  const [description,setDescription]=useState(object?.description||''),
    [instructions,setInstructions]=useState(object?.instructions||'');
  if(!object)return null;
  return <form onSubmit={e=>{e.preventDefault();d.action(async()=>{
    await request(d.p+'/objects/'+object.id+'/notes','PUT',{description,instructions});await d.load();
  },'Table details saved.')}}>
    <Field label="Table description"><textarea maxLength={1000} value={description}
      onChange={e=>setDescription(e.target.value)} placeholder="What one row represents and what the table is for"/></Field>
    <Field label="Instructions for queries"><textarea maxLength={4000} value={instructions}
      onChange={e=>setInstructions(e.target.value)} placeholder="e.g. Exclude cancelled rows. Use invoice_date for periods."/></Field>
    <Buttons busy={d.busy}>Save table details</Buttons></form>;
}
function Columns({tenant}){
  const d=useTenantData(tenant);
  const [cid,setCid]=useState(''),[oid,setOid]=useState(''),[cols,setCols]=useState([]);
  useEffect(()=>{
    if(!cid&&d.data.connections.length){
      setCid(tenant.active_connection_id||d.data.objects[0]?.connection_id||d.data.connections[0].id);
    }
  },[cid,d.data.connections,d.data.objects,tenant.active_connection_id]);
  const objects=d.data.objects.filter(o=>o.connection_id===cid);
  useEffect(()=>{
    if(!objects.some(o=>o.id===oid))setOid(objects[0]?.id||'');
  },[cid,d.data.objects,oid]);
  useEffect(()=>{setCols(objects.find(o=>o.id===oid)?.columns||[])},[oid,d.data.objects]);
  function change(i,key,v){setCols(cs=>cs.map((c,n)=>n===i?{...c,[key]:v}:c))}
  return <><Heading title="Column metadata">Set business aliases, notes and inclusion for each selected column.</Heading>{d.feedback}
    <div className="panel"><Select label="Database connection" value={cid} onChange={v=>{setCid(v);setOid('')}} placeholder="Choose a connection"
      options={opts(d.data.connections)}/>
      <Select label="Selected table or view" value={oid} onChange={setOid} placeholder="Choose an object"
      options={opts(objects,o=>[o.schema_name||o.schema,o.name,o.kind].filter(Boolean).join(' · '))}/>
      {!objects.length&&<p>Select objects in the database object explorer first.</p>}
      {oid&&<TableNotes key={oid} d={d} object={objects.find(o=>o.id===oid)}/>}
      {oid&&<form onSubmit={e=>{e.preventDefault();d.action(async()=>{
        await request(d.p+'/objects/'+oid+'/columns','PUT',cols);await d.load();
      },'Column metadata saved.')}}>
        <div className="table-wrap"><table><thead><tr><th>Include</th><th>Column</th><th>Type</th><th>Business alias</th><th>Notes</th></tr></thead><tbody>
        {cols.map((c,i)=><tr key={c.name}><td><input type="checkbox" checked={c.included} onChange={e=>change(i,'included',e.target.checked)}/></td>
          <td>{c.name}</td><td>{c.data_type||'—'}</td><td><input value={c.alias||''} onChange={e=>change(i,'alias',e.target.value)}/></td>
          <td><input value={c.notes||''} onChange={e=>change(i,'notes',e.target.value)}/></td></tr>)}</tbody></table></div>
        <Buttons busy={d.busy}>Save column metadata</Buttons></form>}</div></>
}
function Roles({tenant}){
  const d=useTenantData(tenant);
  const [form,setForm]=useState(null),[cid,setCid]=useState('');
  useEffect(()=>{
    if(!cid&&d.data.connections.length)setCid(tenant.active_connection_id||d.data.objects[0]?.connection_id||d.data.connections[0].id);
  },[cid,d.data.connections,d.data.objects,tenant.active_connection_id]);
  const objects=d.data.objects.filter(o=>o.connection_id===cid);
  function toggleObject(o,checked){
    const next={...form.objects};
    if(checked)next[o.id]=o.columns.filter(c=>c.included).map(c=>c.name);else delete next[o.id];
    setForm({...form,objects:next});
  }
  function toggleColumn(oid,col,checked){
    const list=form.objects[oid]||[];
    setForm({...form,objects:{...form.objects,[oid]:checked?[...list,col]:list.filter(c=>c!==col)}});
  }
  async function save(e){e.preventDefault();await d.action(async()=>{
    const {name,description,objects,programs}=form;
    await request(d.p+'/roles'+(form.id?'/'+form.id:''),form.id?'PUT':'POST',{name,description,objects,programs:programs||[]});
    setForm(null);await d.load();
  },'Workspace role saved.')}
  function toggleProgram(id,checked){
    setForm({...form,programs:checked?[...(form.programs||[]),id]: (form.programs||[]).filter(p=>p!==id)});
  }
  return <><Heading title="Workspace roles">Define role-specific collections of tables, views, columns and programs for this tenant.</Heading>{d.feedback}
    <div className="panel"><div className="section-title"><h2>Roles</h2><button className="primary" onClick={()=>setForm({name:'',description:'',objects:{},programs:['chat']})}>New role</button></div>
      {d.data.roles.map(r=><div className="connection-row" key={r.id}><div><b>{r.name}</b><p>{r.description}</p></div>
        <button className="text-btn" onClick={()=>setForm(structuredClone(r))}>Edit</button></div>)}</div>
    {form&&<form className="panel connection-form" onSubmit={save}><h2>{form.id?'Edit role':'New role'}</h2>
      <Input label="Role name" required value={form.name} onChange={v=>setForm({...form,name:v})}/>
      <Input label="Description" value={form.description} onChange={v=>setForm({...form,description:v})}/>
      <h3>Program access</h3>
      <div className="checks">{programOptions.map(([id,label])=><label className="check" key={id}>
        <input type="checkbox" checked={(form.programs||[]).includes(id)} onChange={e=>toggleProgram(id,e.target.checked)}/>{label}
      </label>)}</div>
      <h3>Objects and columns</h3>
      <Select label="Database connection" value={cid} onChange={setCid} placeholder="Choose a connection" options={opts(d.data.connections)}/>
      {objects.map(o=><fieldset key={o.id}><legend><label className="check"><input type="checkbox" checked={!!form.objects[o.id]} onChange={e=>toggleObject(o,e.target.checked)}/>{o.name} · {o.kind}</label></legend>
        {form.objects[o.id]&&<div className="checks">{o.columns.filter(c=>c.included).map(c=><label className="check" key={c.name}>
          <input type="checkbox" checked={form.objects[o.id].includes(c.name)} onChange={e=>toggleColumn(o.id,c.name,e.target.checked)}/>{c.alias||c.name}</label>)}</div>}</fieldset>)}
      {!objects.length&&<p>Select objects in the database object explorer first.</p>}
      <Buttons busy={d.busy} onCancel={()=>setForm(null)}/></form>}</>
}
const blankDefinition=()=>({type:'builder',root:'',fields:[],joins:[],filters:[],order_by:'',descending:false,limit:100});
function Queries({tenant,refresh}){
  const d=useTenantData(tenant);
  const [form,setForm]=useState(null),[roleFilter,setRoleFilter]=useState(''),[result,setResult]=useState(null);
  const def=form?.definition;
  const role=d.data.roles.find(r=>r.id===form?.role_id);
  const objects=d.data.objects.filter(o=>o.connection_id===form?.connection_id&&role?.objects[o.id]?.length);
  const colOptions=oid=>{
    const o=objects.find(x=>x.id===oid);
    return (o?.columns||[]).filter(c=>c.included&&role?.objects[oid]?.includes(c.name)).map(c=>[c.name,c.alias||c.name]);
  };
  function change(k,v){setForm(f=>({...f,[k]:v}))}
  function changeDef(k,v){setForm(f=>({...f,definition:{...f.definition,[k]:v}}))}
  function editList(key,i,patch){changeDef(key,def[key].map((v,n)=>n===i?{...v,...patch}:v))}
  function addList(key,value){changeDef(key,[...def[key],value])}
  function removeList(key,i){changeDef(key,def[key].filter((_,n)=>n!==i))}
  function resetDef(patch){setForm(f=>({...f,...patch,definition:blankDefinition()}))}
  const joined=[def?.root,...(def?.joins||[]).map(j=>j.right_object)].filter(Boolean);
  const objectOpts=opts(objects,o=>o.name+' · '+o.kind);
  const joinedOpts=objectOpts.filter(([id])=>joined.includes(id));
  function newQuery(){setResult(null);setForm({name:'',question:'',description:'',role_id:roleFilter||d.data.roles[0]?.id||'',
    connection_id:tenant.active_connection_id||'',definition:blankDefinition()})}
  async function save(e){e.preventDefault();await d.action(async()=>{
    const {name,question,description,role_id,connection_id,definition}=form;
    await request(d.p+'/queries'+(form.id?'/'+form.id:''),form.id?'PUT':'POST',{name,question,description,role_id,connection_id,definition});
    setForm(null);await d.load();
  },'Query saved.')}
  async function test(q,activate=false){await d.action(async()=>{
    setResult(null);
    if(activate){
      await request(d.p+'/active-connection','PUT',{connection_id:q.connection_id});
      await refresh(tenant.id);
    }
    setResult(await request(d.p+'/queries/'+q.id+'/test','POST'));
  })}
  return <><Heading title="Query library">Create reusable report definitions for each workspace role.</Heading>{d.feedback}
    <div className="panel"><div className="section-title"><h2>Saved queries</h2><button className="primary" onClick={newQuery}>New query</button></div>
      <p>Activate & test also changes the tenant's active connection for chat.</p>
      <Select label="Filter by role" value={roleFilter} onChange={setRoleFilter} placeholder="All roles" options={opts(d.data.roles)}/>
      <div className="table-wrap"><table><thead><tr><th>Query</th><th>Role</th><th>Connection</th><th>Actions</th></tr></thead><tbody>
      {d.data.queries.filter(q=>!roleFilter||q.role_id===roleFilter).map(q=><tr key={q.id}><td><b>{q.name}</b><br/>{q.question}</td>
        <td>{d.data.roles.find(r=>r.id===q.role_id)?.name||'Unknown'}</td>
        <td>{d.data.connections.find(c=>c.id===q.connection_id)?.name||'Unknown'}<br/>
          <span className="pill">{tenant.active_connection_id===q.connection_id?'Active':'Inactive'}</span></td><td>
        <button className="text-btn" onClick={()=>{setForm(structuredClone(q));setResult(null)}}>Edit</button> ·
        <button className="text-btn" disabled={d.busy} onClick={()=>test(q,tenant.active_connection_id!==q.connection_id)}>
          {tenant.active_connection_id===q.connection_id?'Test':'Activate & test'}</button> ·
        <button className="text-btn danger" onClick={()=>{if(confirm('Delete this query?'))d.action(async()=>{
          await request(d.p+'/queries/'+q.id,'DELETE');await d.load();
        },'Query deleted.')}}>Delete</button></td></tr>)}</tbody></table></div></div>
    {result&&<ReportResult result={result}/>}
    {form&&<form className="panel connection-form" onSubmit={save}><h2>{form.id?'Edit query':'New query'}</h2>
      <Input label="Query name" required value={form.name} onChange={v=>change('name',v)}/>
      <Input label="Natural-language question" required value={form.question} onChange={v=>change('question',v)}/>
      <Input label="Description" value={form.description} onChange={v=>change('description',v)}/>
      <div className="form-grid">
      <Select label="Workspace role" value={form.role_id} onChange={v=>resetDef({role_id:v})} placeholder="Select role" options={opts(d.data.roles)}/>
      <Select label="Database connection" value={form.connection_id} onChange={v=>resetDef({connection_id:v})} placeholder="Select connection" options={opts(d.data.connections)}/></div>
      {def.type==='legacy_report'?<p>Existing report definition · {def.report}. Edit its details or create a new query to use the report builder.</p>:<>
      <h3>Report definition</h3>
      <Select label="Starting object" value={def.root} onChange={v=>change('definition',{...blankDefinition(),root:v})} placeholder="Select table or view" options={objectOpts}/>
      <div className="section-title"><h3>Joins</h3><button type="button" className="secondary" disabled={!def.root}
        onClick={()=>addList('joins',{left_object:def.root,left_column:'',right_object:'',right_column:''})}>Add join</button></div>
      {def.joins.map((j,i)=>{
        const prior=[def.root,...def.joins.slice(0,i).map(x=>x.right_object)].filter(Boolean);
        return <fieldset key={i}><legend>Join {i+1}</legend><div className="form-grid">
          <Select label="Left object" value={j.left_object} onChange={v=>editList('joins',i,{left_object:v,left_column:''})} options={objectOpts.filter(([id])=>prior.includes(id))}/>
          <Select label="Left column" value={j.left_column} onChange={v=>editList('joins',i,{left_column:v})} placeholder="Column" options={colOptions(j.left_object)}/>
          <Select label="Right object" value={j.right_object} onChange={v=>editList('joins',i,{right_object:v,right_column:''})} placeholder="Object" options={objectOpts.filter(([id])=>!prior.includes(id))}/>
          <Select label="Right column" value={j.right_column} onChange={v=>editList('joins',i,{right_column:v})} placeholder="Column" options={colOptions(j.right_object)}/></div>
          <button type="button" className="text-btn danger" onClick={()=>removeList('joins',i)}>Remove join</button></fieldset>})}
      <div className="section-title"><h3>Output columns</h3><button type="button" className="secondary" disabled={!def.root}
        onClick={()=>addList('fields',{object_id:def.root,column:'',aggregation:'none',alias:''})}>Add column</button></div>
      {def.fields.map((f,i)=><fieldset key={i}><legend>Column {i+1}</legend><div className="form-grid">
        <Select label="Object" value={f.object_id} onChange={v=>editList('fields',i,{object_id:v,column:''})} options={joinedOpts}/>
        <Select label="Column" value={f.column} onChange={v=>editList('fields',i,{column:v})} placeholder="Column" options={colOptions(f.object_id)}/>
        <Select label="Aggregation" value={f.aggregation} onChange={v=>editList('fields',i,{aggregation:v})} options={['none','sum','count','avg','min','max'].map(v=>[v,v])}/>
        <Input label="Output alias" value={f.alias} onChange={v=>editList('fields',i,{alias:v})}/></div>
        <button type="button" className="text-btn danger" onClick={()=>removeList('fields',i)}>Remove column</button></fieldset>)}
      <div className="section-title"><h3>Filters</h3><button type="button" className="secondary" disabled={!def.root}
        onClick={()=>addList('filters',{object_id:def.root,column:'',operator:'eq',value:''})}>Add filter</button></div>
      {def.filters.map((f,i)=><fieldset key={i}><legend>Filter {i+1}</legend><div className="form-grid">
        <Select label="Object" value={f.object_id} onChange={v=>editList('filters',i,{object_id:v,column:''})} options={joinedOpts}/>
        <Select label="Column" value={f.column} onChange={v=>editList('filters',i,{column:v})} placeholder="Column" options={colOptions(f.object_id)}/>
        <Select label="Operator" value={f.operator} onChange={v=>editList('filters',i,{operator:v})}
          options={['eq','ne','gt','gte','lt','lte','is_null','period'].map(v=>[v,v])}/>
        <Input label="Value or period (e.g. last quarter)" value={f.value} onChange={v=>editList('filters',i,{value:v})}/></div>
        <button type="button" className="text-btn danger" onClick={()=>removeList('filters',i)}>Remove filter</button></fieldset>)}
      <div className="form-grid"><Select label="Sort by output alias" value={def.order_by} onChange={v=>changeDef('order_by',v)}
        placeholder="Unsorted" options={def.fields.map(f=>f.alias||f.column).filter(Boolean).map(v=>[v,v])}/>
        <Select label="Sort direction" value={def.descending?'desc':'asc'} onChange={v=>changeDef('descending',v==='desc')} options={[['asc','Ascending'],['desc','Descending']]}/>
        <Input label="Row limit" type="number" min="1" max="1000" value={def.limit} onChange={v=>changeDef('limit',Number(v))}/></div>
      </>}
      <Buttons busy={d.busy} onCancel={()=>setForm(null)}/></form>}
  </>
}
function ReportResult({result}){
  const [sort,setSort]=useState(''),[desc,setDesc]=useState(false);
  const rows=[...result.rows];
  if(sort)rows.sort((a,b)=>{
    const x=a[sort],y=b[sort];
    return (typeof x==='number'&&typeof y==='number'?x-y:String(x??'').localeCompare(String(y??'')))*(desc?-1:1);
  });
  const numeric=result.columns.length===2&&rows.length>0&&rows.length<=20&&
    rows.every(r=>typeof r[result.columns[1]]==='number');
  const max=numeric?Math.max(...rows.map(r=>Math.abs(r[result.columns[1]])),1):1;
  return <div className="panel report-panel"><div className="section-title"><h2>Report result</h2>
    <span className="pill">{result.connection} · {result.row_count} rows {result.latency_ms!==undefined&&'· '+result.latency_ms+' ms'}</span></div>
    {result.summary&&<p>{result.summary}</p>}
    <div className="table-wrap"><table><thead><tr>{result.columns.map(c=><th key={c}><button onClick={()=>{
      setDesc(sort===c?!desc:false);setSort(c);
    }}>{c} {sort===c?(desc?'↓':'↑'):'↕'}</button></th>)}</tr></thead>
      <tbody>{rows.map((r,i)=><tr key={i}>{result.columns.map(c=><td key={c}>{String(r[c]??'—')}</td>)}</tr>)}</tbody></table></div>
    {numeric&&<details><summary>Bar chart</summary><div className="bar-chart">{rows.map((r,i)=><div className="bar-row" key={i}>
      <span>{String(r[result.columns[0]]??'—')}</span><div className="bar-track"><div style={{width:(Math.abs(r[result.columns[1]])/max*100)+'%'}}/></div>
      <b>{r[result.columns[1]]}</b></div>)}</div></details>}
    <details><summary>View SQL</summary><pre>{result.sql}</pre></details></div>
}
function Chat({tenant}){
  const d=useTenantData(tenant);
  const [rid,setRid]=useState(''),[question,setQuestion]=useState(''),[messages,setMessages]=useState([]);
  const [authRoleId,setAuthRoleId]=useState('');
  const [choices,setChoices]=useState(null);
  useEffect(()=>{if(typeof window!=='undefined'){const saved=sessionStorage.getItem('querymind_role_id');setAuthRoleId(saved||'');if(saved)setRid(saved);else if(d.data.roles.length)setRid(d.data.roles[0].id)}},[d.data.roles]);
  const visibleRoles=authRoleId?d.data.roles.filter(r=>r.id===authRoleId):d.data.roles;
  const suggestions=d.data.queries.filter(q=>q.role_id===rid&&q.connection_id===tenant.active_connection_id);
  async function ask(q,id){
    if(!q.trim()||!rid)return;
    setChoices(null);
    await d.action(async()=>{
      const token=typeof window!=='undefined'?(sessionStorage.getItem('querymind_session_token')||localStorage.getItem('querymind_session_token')):null;
      const result=await request(d.p+'/chat','POST',{role_id:rid,question:q,query_id:id||null,
        previous_question:messages.at(-1)?.result.resolved_question||null,
        previous_plan:messages.at(-1)?.result.plan||null},false,token)
        .catch(e=>{setChoices(areaChoices(e.message,q));throw e});
      setMessages(m=>[...m,{question:q,result}]);setQuestion('');
    });
  }
  return <><Heading title="Ask your ERP data">Run saved analytics queries for the selected tenant and workspace role.</Heading>{d.feedback}
    {!tenant.active_connection_id?<NoConnection/>:!authRoleId?<div className="panel"><p>Sign in through the Workspace link to access role-authorized ERP queries.</p><a className="primary" href="/workspace/entry">Workspace sign in</a></div>:<div className="composer"><form onSubmit={e=>{e.preventDefault();ask(question)}}>
      <Select label="Workspace role" value={rid} onChange={v=>{setRid(v);setMessages([])}} options={[...opts(visibleRoles),['*','All my roles']]} placeholder="Select role"/>
      <Field label="Your question"><textarea value={question} onChange={e=>setQuestion(e.target.value)} placeholder="Ask a business question…"/></Field>
      <Buttons busy={d.busy}>Run query</Buttons></form></div>}
    {choices&&<div className="panel"><p>Which area do you mean?</p><div className="actions">{choices.names.map(n=>
      <button type="button" className="secondary" key={n} disabled={d.busy} onClick={()=>ask(choices.question+' ('+n+')')}>{n}</button>)}</div></div>}
    {tenant.active_connection_id&&!messages.length&&<section><div className="section-title"><h2>Suggested questions</h2></div>
      <div className="suggestions">{suggestions.slice(0,12).map(q=><button key={q.id} disabled={d.busy} onClick={()=>ask(q.question,q.id)}>{q.question}</button>)}</div>
      {!suggestions.length&&<p>Ask a question about the selected role's tables and columns.</p>}</section>}
    {[...messages].reverse().map((m,i)=><div key={i} className="message"><div className="question-line">{m.question}</div>{(m.result.sections||[m.result]).map((s,j)=><ReportResult key={j} result={s}/>)}</div>)}
  </>
}
function Logs({tenant}){
  const d=useTenantData(tenant);
  const [logs,setLogs]=useState([]),[filter,setFilter]=useState('');
  useEffect(()=>{d.action(async()=>setLogs(await request(d.p+'/logs')))},[]);
  function exportCsv(){
    const keys=['timestamp','role_id','question','status','row_count','latency_ms','sql'];
    const quote=x=>'"'+String(x??'').replaceAll('"','""')+'"';
    const csv=[keys.join(','),...logs.map(l=>keys.map(k=>quote(l[k])).join(','))].join('\n');
    const url=URL.createObjectURL(new Blob([csv],{type:'text/csv'}));const a=document.createElement('a');a.href=url;a.download='query-logs.csv';a.click();URL.revokeObjectURL(url);
  }
  return <><Heading title="Query logs">Review query executions for this tenant.</Heading>{d.feedback}
    <div className="panel"><div className="section-title"><input placeholder="Filter logs" value={filter} onChange={e=>setFilter(e.target.value)}/>
      <button className="secondary" onClick={exportCsv}>Export CSV</button></div>
      <div className="table-wrap"><table><thead><tr><th>Time</th><th>Question</th><th>Status</th><th>Latency</th></tr></thead><tbody>
      {logs.filter(l=>(l.question+' '+l.status).toLowerCase().includes(filter.toLowerCase())).map(l=><tr key={l.id}><td>{l.timestamp}</td>
        <td>{l.question}{l.sql&&<details><summary>SQL</summary><pre>{l.sql}</pre></details>}</td><td>{l.status}</td><td>{l.latency_ms} ms</td></tr>)}</tbody></table></div></div></>
}
function ModelSettings(){
  const [form,setForm]=useState(null);const a=useAction();
  useEffect(()=>{a.action(async()=>setForm(await request('admin/model','GET',undefined,true)))},[]);
  return <><Heading title="Model settings">Configure the shared Text-to-SQL provider.</Heading>{a.feedback}
    {form&&<form className="panel" onSubmit={e=>{e.preventDefault();a.action(()=>request('admin/model','PUT',form,true),'Model settings saved.')}}>
      <Select label="Provider" value={form.provider} onChange={v=>setForm({...form,provider:v})} options={['local','openai','anthropic','ollama'].map(v=>[v,v])}/>
      {['model','temperature','max_tokens','ollama_url'].map(k=><Input key={k} label={k.replaceAll('_',' ')}
        type={['temperature','max_tokens'].includes(k)?'number':'text'} step={k==='temperature'?'0.1':undefined}
        value={form[k]} onChange={v=>setForm({...form,[k]:['temperature','max_tokens'].includes(k)?Number(v):v})}/>)}
      <Buttons busy={a.busy}/></form>}<DynamicSettings/></>
}
function DynamicSettings(){
  const [form,setForm]=useState(null);const a=useAction();
  useEffect(()=>{a.action(async()=>setForm(await request('dynamic-settings')))},[]);
  return <div className="panel connection-form"><h2>Dynamic Text-to-SQL</h2>{a.feedback}
    {form&&<form onSubmit={e=>{e.preventDefault();a.action(()=>request('dynamic-settings','PUT',form),'Settings saved.')}}>
      <label className="check"><input type="checkbox" checked={form.enabled} onChange={e=>setForm({...form,enabled:e.target.checked})}/> Enable dynamic queries</label>
      <label className="check"><input type="checkbox" checked={form.explain} onChange={e=>setForm({...form,explain:e.target.checked})}/> Show result summary</label>
      {[['max_retries','Generation retries',0,2],['timeout_seconds','Query timeout in seconds',1,300],
        ['example_count','Maximum saved examples',0,10]].map(([key,label,min,max])=><Input key={key} label={label}
        type="number" min={min} max={max} required value={form[key]} onChange={v=>setForm({...form,[key]:Number(v)})}/>)}
      <Buttons busy={a.busy}/></form>}</div>
}
function Limits(){
  const [form,setForm]=useState(null);const a=useAction();
  useEffect(()=>{a.action(async()=>setForm(await request('admin/guardrails','GET',undefined,true)))},[]);
  return <><Heading title="Query limits">Set the maximum number of rows returned by a report.</Heading>{a.feedback}
    {form&&<form className="panel" onSubmit={e=>{e.preventDefault();a.action(()=>request('admin/guardrails','PUT',form,true),'Limits saved.')}}>
      <Input label="Maximum rows" type="number" min="1" max="1000" required value={form.max_rows}
        onChange={v=>setForm({max_rows:Number(v)})}/><Buttons busy={a.busy}/></form>}</>
}
