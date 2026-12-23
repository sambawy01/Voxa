import {mountVoice} from './panel.js';
const token=document.querySelector('meta[name=session]').content;
mountVoice(document.querySelector('main'), async request=>{
  const response=await fetch('/api/pokka',{
    method:'POST', credentials:'omit', redirect:'error',
    headers:{'Content-Type':'application/json','X-Voxa-Session':token},
    body:JSON.stringify(request)
  });
  if(response.status===403) throw Error("Reload this page to renew the local session.");
  if(!response.ok && response.status!==400) throw Error("Local helper unavailable. Restart Voxa Speak.");
  return response.json();
});
