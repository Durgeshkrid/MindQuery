const input=document.getElementById('url');
input.value=localStorage.getItem('querymind_url')||'http://localhost:3000';
document.getElementById('settings-form').addEventListener('submit',event=>{
  event.preventDefault();
  const status=document.getElementById('status');
  try{
    const url=new URL(input.value);
    if(!['http:','https:'].includes(url.protocol))throw new Error('Enter an HTTP or HTTPS URL.');
    localStorage.setItem('querymind_url',url.href.replace(/\/$/,''));
    status.textContent='Settings saved.';
  }catch(error){status.textContent=error.message||'Enter a valid URL.'}
});
