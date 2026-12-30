'use client';
import {useEffect,useRef,useState} from 'react';

const paths={
  spark:'M12 2l2.5 7.5L22 12l-7.5 2.5L12 22l-2.5-7.5L2 12l7.5-2.5z',
  plus:'M12 5v14M5 12h14',
  chat:'M21 11a8.5 8.5 0 0 1-8.5 8.5H5l1.5-3A8.5 8.5 0 1 1 21 11z',
  box:'M12 3l9 5-9 5-9-5 9-5z M3 8v9l9 5 9-5V8 M12 13v9',
  globe:'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0z M2 12h20 M12 2c-5 5-5 15 0 20 5-5 5-15 0-20z',
  grid:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  send:'M12 19V5 M5 12l7-7 7 7',
  menu:'M3 6h18 M3 12h18 M3 18h18',
  arrow:'M5 12h14 M13 6l6 6-6 6'
};
function Icon({name,size=20}){return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={paths[name]}/></svg>}
async function api(path,body){
  const r=await fetch('/api/v2/'+path,{method:body?'POST':'GET',cache:'no-store',
    headers:body?{'Content-Type':'application/json'}:{},body:body?JSON.stringify(body):undefined});
  let data;try{data=await r.json()}catch{throw new Error('The assistant API is unavailable.')}
  if(!r.ok)throw new Error(typeof data.detail==='string'?data.detail:'Request failed.');
  return data;
}
const modes=[['auto','Ask assistant','spark'],['product','Product knowledge','box'],['web','Web research','globe']];
const initial={id:'initial',title:'New conversation',mode:'auto',product:'',messages:[]};
const prompts=[
  ['box','Explore products','What products does Information Dynamics offer?'],
  ['spark','Discover features','What features does Travlogix offer?'],
  ['globe','Research the web','Search the web for recent travel technology trends']
];
export default function PublicAssistant(){
  const [catalog,setCatalog]=useState(null),[settings,setSettings]=useState({});
  const [threads,setThreads]=useState([initial]),[active,setActive]=useState(initial.id);
  const [question,setQuestion]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState('');
  const [menu,setMenu]=useState(false);
  const end=useRef(null),input=useRef(null);
  const thread=threads.find(t=>t.id===active)||initial;
  function update(id,fn){setThreads(ts=>ts.map(t=>t.id===id?fn(t):t))}
  useEffect(()=>{
    api('products').then(setCatalog).catch(()=>{});
    api('public-settings').then(setSettings).catch(()=>{});
  },[]);
  useEffect(()=>{end.current?.scrollIntoView({behavior:'smooth',block:'end'})},[thread.messages.length,busy,active]);
  function newChat(){
    const id=String(Date.now())+Math.random().toString(36).slice(2);
    setThreads(ts=>[{...initial,id},...ts]);setActive(id);setQuestion('');setError('');setMenu(false);
    setTimeout(()=>input.current?.focus(),0);
  }
  function changeMode(mode){update(active,t=>({...t,mode,product:mode==='product'?t.product:''}));setError('');setMenu(false);input.current?.focus()}
  async function ask(text,override){
    const q=text.trim();if(!q||busy)return;
    const id=active,mode=override||thread.mode,product=thread.product;
    setBusy(true);setError('');setQuestion('');
    update(id,t=>({...t,mode,title:t.messages.length?t.title:q.slice(0,42),messages:[...t.messages,{question:q,pending:true}]}));
    try{
      const result=await api('assistant',{question:q,mode,product_id:mode==='product'?(product||null):null});
      update(id,t=>({...t,messages:t.messages.map((m,i)=>i===t.messages.length-1&&m.pending?{question:q,...result}:m)}));
    }catch(e){
      update(id,t=>({...t,messages:t.messages.map((m,i)=>i===t.messages.length-1&&m.pending?{question:q,error:e.message}:m)}));
    }finally{setBusy(false)}
  }
  function suggestion(item){
    if(item[0]==='globe'){changeMode('web');setQuestion(item[2].replace(/^Search the web for /,''));input.current?.focus()}
    else ask(item[2],item[0]==='box'?'product':'auto');
  }
  return <div className="chat-app">
    {menu&&<button className="chat-scrim" aria-label="Close menu" onClick={()=>setMenu(false)}/>}
    <aside className={'chat-sidebar '+(menu?'is-open':'')}>
      <div className="chat-brand"><div className="chat-brand-mark"><Icon name="spark" size={25}/></div><div><strong>QueryMind</strong><small>AI WORKSPACE</small></div></div>
      <button className="chat-new" onClick={newChat}><Icon name="plus" size={19}/> New conversation</button>
      <div className="chat-side-label">ASSISTANT TOOLS</div>
      <nav className="chat-tools">{modes.map(([id,label,icon])=><button key={id} className={thread.mode===id?'selected':''}
        disabled={id==='web'&&settings.web_research_enabled===false} onClick={()=>changeMode(id)}><Icon name={icon} size={19}/>{label}</button>)}</nav>
      <div className="chat-side-label">CONVERSATIONS</div>
      <div className="chat-history">{threads.map(t=><button key={t.id} className={active===t.id?'current':''} onClick={()=>{setActive(t.id);setQuestion('');setError('');setMenu(false)}}>
        <Icon name="chat" size={16}/><span>{t.title}</span></button>)}</div>
      <a className="chat-workspace" href="/workspace/entry"><div className="workspace-icon"><Icon name="grid" size={20}/></div>
        <div><strong>Tenant workspace</strong><small>Manage ERP workspace</small></div><Icon name="arrow" size={16}/></a>
    </aside>
    <main className="chat-main">
      <div className="chat-header"><button className="chat-menu" aria-label="Open menu" onClick={()=>setMenu(true)}><Icon name="menu"/></button>
        <div className="header-avatar"><Icon name="spark" size={20}/></div><div><strong>Information Dynamics</strong><small>AI assistant</small></div>
        <a className="header-workspace" href="/workspace/entry"><Icon name="grid" size={16}/> Workspace</a></div>
      <div className="chat-scroll">
        <div className="chat-content">
          {!thread.messages.length?<div className="chat-welcome">
            <div className="welcome-orb"><Icon name="spark" size={38}/></div>
            <div className="welcome-kicker">YOUR AI ASSISTANT</div>
            <h1>What can I help you with?</h1>
            <p>Explore product knowledge, ask a question, or research public information.</p>
            <div className="welcome-cards">{prompts.map(item=><button key={item[1]} onClick={()=>suggestion(item)} disabled={busy}>
              <span className={'prompt-icon '+item[0]}><Icon name={item[0]} size={21}/></span>
              <strong>{item[1]}</strong><small>{item[2]}</small><span className="prompt-arrow"><Icon name="arrow" size={16}/></span>
            </button>)}</div>
          </div>:<div className="chat-transcript" aria-live="polite">
            {thread.messages.map((m,i)=><div key={i}>
              <div className="chat-row user-row"><div className="user-bubble">{m.question}</div><div className="user-avatar">U</div></div>
              <div className="chat-row assistant-row"><div className="assistant-avatar"><Icon name="spark" size={18}/></div>
                <div className="assistant-bubble"><div className="bubble-label">QueryMind <span>· {m.source_type==='product'?'Product knowledge':m.source_type==='web'?'Web research':'Assistant'}</span></div>
                  {m.pending?<div className="thinking">Thinking<span>…</span></div>:m.error?<p className="chat-error">{m.error}</p>:<>
                    <p>{m.answer}</p>
                    {m.search_provider&&<small className="search-provider">Search provider · {{groq:'Groq Browser Search',brave:'Brave Search',bing_rss:'Bing RSS',duckduckgo:'DuckDuckGo'}[m.search_provider]||'Public search'}</small>}
                    {m.search_attempts?.length>1&&<details className="chat-sources"><summary>Search attempts</summary>
                      <ul>{m.search_attempts.map(a=><li key={a.provider}>{a.provider} · {a.status}</li>)}</ul></details>}
                    {m.sections?.map((s,j)=><div key={j}>{m.sections.length>1&&<><h4>{s.title}</h4><p>{s.overview}</p></>}
                      {!!s.details?.length&&<ul>{s.details.map((d,k)=><li key={k}>{d}</li>)}</ul>}</div>)}
                    {m.stale&&<small>Showing saved information. The source could not be refreshed.</small>}
                    {m.source_type==='tenant'&&<a href="/workspace/entry">Open tenant workspace →</a>}
                    {m.source_type==='web_suggestion'&&<button className="chat-inline" onClick={()=>{changeMode('web');setQuestion(m.question)}}>Continue with web research →</button>}
                    {!!m.sources?.length&&<details className="chat-sources"><summary>Sources · {m.sources.length}</summary>
                      {m.sources.map((s,j)=><a key={j} href={s.url} target="_blank" rel="noreferrer">{s.title} ↗</a>)}</details>}
                  </>}
                </div></div>
            </div>)}
          </div>}
          <div ref={end}/>
        </div>
      </div>
      <div className="chat-compose-wrap"><div className="chat-compose-inner">
        {error&&<div className="chat-error">{error}</div>}
        {thread.mode==='product'&&<label className="chat-product-select">Product
          <select value={thread.product} onChange={e=>update(active,t=>({...t,product:e.target.value}))}>
            <option value="">All products</option>{catalog?.products.map(p=><option value={p.id} key={p.id}>{p.name}</option>)}</select></label>}
        <form className="chat-composer" onSubmit={e=>{e.preventDefault();ask(question)}}>
          <textarea ref={input} value={question} onChange={e=>setQuestion(e.target.value)}
            onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();ask(question)}}}
            placeholder={thread.mode==='web'?'Search public information…':'Message QueryMind…'} rows={1} aria-label="Message QueryMind"/>
          <button type="submit" aria-label="Send message" disabled={busy||!question.trim()}><Icon name="send" size={20}/></button>
        </form>
        <div className="compose-caption"><span><Icon name={modes.find(m=>m[0]===thread.mode)?.[2]||'spark'} size={13}/> {modes.find(m=>m[0]===thread.mode)?.[1]}</span>
          <span>Enter to send · Shift + Enter for a new line</span></div>
      </div></div>
    </main>
  </div>
}
