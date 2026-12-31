'use client';
import {useEffect,useState} from 'react';

async function request(path,method='GET',body){
  let response;try{response=await fetch('/api/v2/'+path,{method,cache:'no-store',headers:{...(body===undefined?{}:{'Content-Type':'application/json'}),Authorization:'Bearer '+(typeof window!=='undefined'?(sessionStorage.getItem('querymind_session_token')||localStorage.getItem('querymind_session_token')):null)},body:body===undefined?undefined:JSON.stringify(body)});}catch{throw new Error('Cannot reach the QueryMind API.');}
  const data=await response.json().catch(()=>({}));if(!response.ok)throw new Error(typeof data.detail==='string'?data.detail:'Directory request failed.');return data;
}
export default function DirectoryPreview({tenant}){
  const [users,setUsers]=useState([]),[roles,setRoles]=useState([]),[form,setForm]=useState(null),[search,setSearch]=useState('');
  const [error,setError]=useState(''),[notice,setNotice]=useState(''),[busy,setBusy]=useState(false);
  const base=`tenants/${encodeURIComponent(tenant.id)}`;
  async function load(){setError('');try{const [u,r]=await Promise.all([request(base+'/users'),request(base+'/roles')]);setUsers(u);setRoles(r);}catch(e){setError(e.message)}}
  useEffect(()=>{load()},[tenant.id]);
  const blank=()=>({name:'',email:'',mobile:'+971',status:'active',role_ids:[]});
  function change(key,value){setForm(f=>({...f,[key]:value}))}
  function toggleRole(id,checked){change('role_ids',checked?[...form.role_ids,id]:form.role_ids.filter(x=>x!==id))}
  async function save(e){e.preventDefault();setBusy(true);setError('');setNotice('');try{
    const body={name:form.name,email:form.email,mobile:form.mobile,status:form.status,role_ids:form.role_ids};
    await request(base+'/users'+(form.id?'/'+form.id:''),form.id?'PUT':'POST',body);
    setForm(null);await load();setNotice('User directory updated.');
  }catch(err){setError(err.message)}finally{setBusy(false)}}
  async function remove(user){if(!window.confirm(`Delete ${user.name} from this tenant directory?`))return;setBusy(true);setError('');try{await request(base+'/users/'+user.id,'DELETE');await load();setNotice('User deleted.')}catch(e){setError(e.message)}finally{setBusy(false)}}
  const visible=users.filter(x=>[x.name,x.email,x.mobile,(x.roles||[]).map(r=>r.name).join(' ')].join(' ').toLowerCase().includes(search.toLowerCase()));
  return <div className="directory-preview">
    <div className="admin-hero"><div className="eyebrow">TENANT WORKSPACE</div><h1>User directory</h1><p>Manage registered users and workspace roles for {tenant.name}.</p></div>
    {error&&<div className="alert">{error}</div>}{notice&&<div className="notice">{notice}</div>}
    <div className="panel directory-panel"><div className="section-title"><div><h2>People</h2><p>{users.length} registered users</p></div><button className="primary" onClick={()=>setForm(blank())}>+ Add user</button></div>
      <input className="directory-search" aria-label="Search users" placeholder="Search users…" value={search} onChange={e=>setSearch(e.target.value)}/>
      {!visible.length?<div className="directory-empty"><div className="directory-symbol">◎</div><strong>{users.length?'No matching users':'Your directory is empty'}</strong><p>{users.length?'Try another search.':'Add a user and assign at least one workspace role to enable OTP login.'}</p></div>:
        <div className="table-wrap"><table><thead><tr><th>Person</th><th>Email</th><th>Mobile</th><th>Assigned roles</th><th>Status</th><th></th></tr></thead><tbody>
          {visible.map(user=><tr key={user.id}><td><b>{user.name}</b></td><td>{user.email}</td><td>{user.mobile}</td><td>{(user.roles||[]).map(r=>r.name).join(', ')||'—'}</td><td><span className="pill">{user.status}</span></td><td><button className="text-btn" onClick={()=>setForm({...user,role_ids:user.role_ids||[]})}>Edit</button> <button className="text-btn" disabled={busy} onClick={()=>remove(user)}>Delete</button></td></tr>)}
        </tbody></table></div>}
    </div>
    {form&&<form className="panel directory-panel connection-form" onSubmit={save}><h2>{form.id?'Edit user':'New user'}</h2><p>Registered email and mobile are used for OTP delivery. Mobile must include country code.</p>
      <div className="form-grid"><label>Full name *<input required maxLength={160} value={form.name} onChange={e=>change('name',e.target.value)}/></label>
        <label>Email *<input type="email" required value={form.email} onChange={e=>change('email',e.target.value)}/></label>
        <label>Mobile with country code *<input type="tel" required placeholder="+971501234567" value={form.mobile} onChange={e=>change('mobile',e.target.value)}/></label>
        <label>Account status<select value={form.status} onChange={e=>change('status',e.target.value)}><option value="active">Active</option><option value="inactive">Inactive</option><option value="blocked">Blocked</option></select></label></div>
      <h3>Assigned workspace roles *</h3><div className="checks">{roles.map(role=><label className="check" key={role.id}><input type="checkbox" checked={form.role_ids.includes(role.id)} onChange={e=>toggleRole(role.id,e.target.checked)}/>{role.name}</label>)}</div>
      {!roles.length&&<div className="alert">Create workspace roles before assigning users.</div>}
      <div className="actions"><button className="primary" disabled={busy||!form.role_ids.length}>{busy?'Saving…':'Save user'}</button><button type="button" className="secondary" onClick={()=>setForm(null)}>Cancel</button></div>
    </form>}
  </div>;
}
