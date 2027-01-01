'use client';
import {useEffect,useMemo,useState} from 'react';

const countries=[['+971','UAE +971'],['+91','India +91'],['+1','US / Canada +1'],['+44','UK +44'],['+61','Australia +61'],['+65','Singapore +65'],['+49','Germany +49'],['+27','South Africa +27'],['+55','Brazil +55'],['+81','Japan +81']];
async function api(path,body,token){
  let response;
  try{response=await fetch('/api/v2/auth/'+path,{method:'POST',cache:'no-store',headers:{'Content-Type':'application/json',...(token?{Authorization:'Bearer '+token}:{})},body:JSON.stringify(body)});}
  catch{throw new Error('Cannot reach the QueryMind API. Please try again.');}
  let data;try{data=await response.json()}catch{throw new Error('The API returned an invalid response.');}
  if(!response.ok)throw new Error(typeof data.detail==='string'?data.detail:'Authentication request failed.');
  return data;
}
export default function WorkspaceEntry(){
  const [step,setStep]=useState(0),[method,setMethod]=useState('email'),[tenant,setTenant]=useState('');
  const [tenants,setTenants]=useState([]);
  const [email,setEmail]=useState(''),[mobile,setMobile]=useState(''),[country,setCountry]=useState('+971'),[rememberMe,setRememberMe]=useState(false),[rememberAccepted,setRememberAccepted]=useState(false);
  const [challenge,setChallenge]=useState(null),[otp,setOtp]=useState(''),[roles,setRoles]=useState([]),[sessionToken,setSessionToken]=useState('');
  const [seconds,setSeconds]=useState(300),[busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');
  useEffect(()=>{
    let cancelled=false;
    fetch('/api/v2/tenants',{cache:'no-store'})
      .then(async response=>{if(!response.ok)throw new Error('Could not load tenants');return response.json()})
      .then(items=>{
        if(cancelled)return;
        setTenants(items);
        if(items.length===1)setTenant(items[0].id);
      })
      .catch(()=>{});
    return ()=>{cancelled=true};
  },[]);
  useEffect(()=>{if(step!==1||seconds<=0)return;const timer=setInterval(()=>setSeconds(s=>Math.max(0,s-1)),1000);return()=>clearInterval(timer)},[step,seconds>0]);
  const phone=`${country}${mobile.replace(/[^0-9]/g,'').replace(/^0+/, '')}`;
  const countdown=`${Math.floor(seconds/60)}:${String(seconds%60).padStart(2,'0')}`;
  async function requestCode(e){e?.preventDefault();setError('');setNotice('');setBusy(true);
    try{const result=await api('request-otp',{tenant_id:tenant.trim(),method,email:method==='email'?email.trim():undefined,mobile:method==='mobile'?phone:undefined});
      if(result.validated){
        setSessionToken(result.session_token);setRememberAccepted(!!result.remember_me);setRoles(result.roles||[]);
        setStep(2);setNotice(`Welcome, ${result.user.name}. Select an assigned workspace role.`);
      }else{
        setChallenge(result);setOtp('');setSeconds(result.expires_in||300);setStep(1);setNotice(`Verification code sent to ${result.destination}.`);
      }
    }catch(err){setError(err.message)}finally{setBusy(false)}
  }
  async function verify(e){e.preventDefault();setBusy(true);setError('');setNotice('');
    try{const result=await api('verify-otp',{challenge_id:challenge.challenge_id,otp,remember_me:rememberMe});setSessionToken(result.session_token);setRememberAccepted(!!result.remember_me);setRoles(result.roles||[]);setStep(2);setNotice(`Welcome, ${result.user.name}. Select an assigned workspace role.`);}
    catch(err){setError(err.message)}finally{setBusy(false)}
  }
  async function chooseRole(role){setBusy(true);setError('');
    try{await api('select-role',{role_id:role.id},sessionToken);
      if(rememberAccepted)localStorage.setItem('querymind_session_token',sessionToken);else sessionStorage.setItem('querymind_session_token',sessionToken);sessionStorage.setItem('querymind_tenant_id',tenant.trim());
      sessionStorage.setItem('querymind_role_id',role.id);sessionStorage.setItem('querymind_role_name',role.name);
      sessionStorage.setItem('querymind_role_programs',JSON.stringify(role.programs||[]));
      window.location.assign('/workspace');
    }catch(err){setError(err.message)}finally{setBusy(false)}
  }
  return <main className="entry-page">
    <header className="entry-header"><a className="entry-brand" href="/"><span>✦</span><strong>QueryMind</strong></a><a className="entry-back" href="/">← Back to chat</a></header>
    <div className="entry-layout">
      <section className="entry-story"><div className="entry-kicker">QUERYMIND WORKSPACE</div><h1>Your workspace,<br/>in one place.</h1>
        <p>Securely access your tenant workspace using your registered email address or mobile number.</p>
        <div className="entry-art" aria-hidden="true"><div className="art-ring ring-one"/><div className="art-ring ring-two"/><div className="art-center">✦</div><div className="art-chip chip-one">Analytics</div><div className="art-chip chip-two">Workspace</div></div>
      </section>
      <section className="entry-card">
        <div className="entry-preview-label">SECURE WORKSPACE SIGN-IN</div>
        <div className="entry-steps">{['Identify','Verify code','Select role'].map((s,i)=><div className={step===i?'active':''} key={s}><span>{i+1}</span>{s}</div>)}</div>
        {error&&<div className="alert" role="alert">{error}</div>}{notice&&<div className="notice" role="status">{notice}</div>}
        {step===0&&<><h2>Workspace entry</h2><p>Enter your tenant and registered contact details.</p>
          <form onSubmit={requestCode} className="entry-form">
            <label>Tenant <em>*</em>
              {tenants.length?<select required value={tenant} onChange={e=>setTenant(e.target.value)}>
                <option value="" disabled>Select your tenant</option>
                {tenants.map(t=><option value={t.id} key={t.id}>{t.name} - {t.id}</option>)}
              </select>:<input required value={tenant} onChange={e=>setTenant(e.target.value)} placeholder="Enter your Tenant ID" autoComplete="organization"/>}
            </label>
            <div className="entry-switch" aria-label="Contact method"><button type="button" className={method==='email'?'active':''} onClick={()=>setMethod('email')}>Email</button><button type="button" className={method==='mobile'?'active':''} onClick={()=>setMethod('mobile')}>Mobile</button></div>
            {method==='email'?<label>Registered email address <em>*</em><input type="email" required value={email} onChange={e=>setEmail(e.target.value)} placeholder="name@example.com" autoComplete="email"/></label>:
              <label>Registered mobile number <em>*</em><div className="entry-phone"><select aria-label="Country code" value={country} onChange={e=>setCountry(e.target.value)}>{countries.map(([v,t])=><option value={v} key={v}>{t}</option>)}</select><input type="tel" required value={mobile} onChange={e=>setMobile(e.target.value)} placeholder="Mobile number" autoComplete="tel-national"/></div><small>Include the country code. The selected code is added automatically.</small></label>}
            {tenants.find(t=>t.id===tenant)?.session_config?.remember_me_enabled&&<label className="entry-remember"><input type="checkbox" checked={rememberMe} onChange={e=>setRememberMe(e.target.checked)}/> Remember me on this device</label>}
            <button className="entry-next" type="submit" disabled={busy}>{busy?'Validating…':'Continue securely →'}</button>
          </form></>}
        {step===1&&<><h2>Verify your identity</h2><p>Enter the six-digit code sent to your registered {challenge?.delivery_method==='email'?'email address':'mobile number'}.</p>
          <form className="entry-form" onSubmit={verify}><label>Verification code <em>*</em><input inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" maxLength={6} required value={otp} onChange={e=>setOtp(e.target.value.replace(/\D/g,'').slice(0,6))} placeholder="Enter 6-digit code"/></label>
            <small>{seconds>0?`Code expires in ${countdown}.`:'This code has expired.'}</small>
            <button className="entry-next" type="submit" disabled={busy||otp.length!==6}>{busy?'Verifying…':'Verify & continue →'}</button>
          </form>
          <button className="entry-return" disabled={busy||seconds>240} onClick={()=>requestCode()}>{seconds>240?'Resend available in '+Math.max(0,seconds-240)+'s':'Resend code'}</button>
          <button className="entry-return" disabled={busy} onClick={()=>{setStep(0);setError('');setNotice('');setChallenge(null)}}>← Change login details</button></>}
        {step===2&&<><h2>Select your workspace role</h2><p>Only roles assigned to your user account are shown.</p>
          <div className="entry-roles">{roles.map(role=><button type="button" key={role.id} disabled={busy} onClick={()=>chooseRole(role)}><span>{role.name.slice(0,2).toUpperCase()}</span><div><strong>{role.name}</strong><small>{role.description||'Open authorized workspace'}</small></div><b>→</b></button>)}</div>
          {!roles.length&&<div className="alert">No active workspace roles are assigned to this account. Contact your administrator.</div>}
          <button className="entry-return" disabled={busy} onClick={()=>{setStep(0);setChallenge(null);setSessionToken('');setRoles([])}}>← Sign in with another account</button></>}
        <div className="entry-disclaimer">Your access is verified against the tenant user directory. Workspace permissions are applied after role selection.</div>
        <a className="entry-admin" href="/workspace/directory">Open directory administration →</a>
      </section>
    </div>
  </main>;
}
