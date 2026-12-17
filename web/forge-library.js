// Only an explicit user action can publish a recording to the private account.
export function mountTransfers({current,headers,save,refresh,confirmPush}){
  const byId=id=>document.getElementById(id);
  const block=3*1024*1024;
  const digest=async b=>Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await b.arrayBuffer())),v=>v.toString(16).padStart(2,'0')).join('');
  async function api(body){
    const r=await fetch('/api/library',{method:'POST',headers:{...headers(),'Content-Type':'application/json'},body:JSON.stringify(body)});
    if(r.status===404)throw Error('Library sync is not deployed yet. Local work is unaffected.');
    const data=await r.json();
    if(!r.ok)throw Error(data.error||'Library sync unavailable');
    return data;
  }
  function bind(id,task){
    byId(id).onclick=async()=>{
      const status=byId('sync-status');
      byId('sync-push').disabled=byId('sync-pull').disabled=true;
      try{status.textContent='Syncing…';status.textContent=await task()}
      catch(e){status.textContent=e.message}
      finally{byId('sync-push').disabled=byId('sync-pull').disabled=false}
    };
  }
  bind('sync-push',async()=>{
    const t=current();
    if(!t?.blob)throw Error('Load a saved track first.');
    if(t.blob.size>100*1024*1024)throw Error('Maximum 100 MiB per track.');
    if(!await confirmPush('Copy this track and title to your private Voxa account?'))return 'Cancelled.';
    const id=await digest(t.blob);
    for(let start=0;start<t.blob.size;start+=block){
      const audio=await new Promise((resolve,reject)=>{
        const r=new FileReader();r.onload=()=>resolve(r.result.split(',')[1]);r.onerror=()=>reject(r.error);
        r.readAsDataURL(t.blob.slice(start,start+block));
      });
      const result=await api({action:'put',id,title:t.title,index:start/block,last:start+block>=t.blob.size,audio});
      if(result.saved)return 'Saved to your Voxa library.';
    }
    throw Error('Upload incomplete.');
  });
  bind('sync-pull',async()=>{
    const {tracks}=await api({action:'list'});
    let count=0;
    for(const t of tracks){
      const parts=[];
      for(let start=0;start<t.size;start+=block){
        const part=await api({action:'get',id:t.id,index:start/block});
        const str=atob(part.audio), bytes=new Uint8Array(str.length);
        for(let i=0;i<str.length;i++)bytes[i]=str.charCodeAt(i);
        parts.push(bytes);
      }
      const blob=new Blob(parts,{type:t.mime});
      if(await digest(blob)!==t.id)throw Error('Download hash mismatch');
      await save({id:'shared-'+t.id,title:t.title,engine:'Voxa library',blob,savedAt:Date.now()});
      count++;
    }
    await refresh();
    return count+' synced tracks available in Collection.';
  });
}
