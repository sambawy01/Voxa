// Keep provider tokens on the server. Originals live in this tab until explicitly exported.
export async function unpack(buffer) {
  const n = new DataView(buffer).getUint32(0);
  const meta = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 4, n)));
  const project = new Blob([new Uint8Array(buffer, 4+n)], {type:'application/zip'});
  const wav = project.slice(meta.offset, meta.offset+meta.size, 'audio/wav');
  const digest = await crypto.subtle.digest('SHA-256', await wav.arrayBuffer());
  const hex = Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2,'0')).join('');
  if (hex !== meta.audit.sha256) throw Error('WAV checksum mismatch');
  return {meta, project, wav};
}

export function mountSuno({authHeaders, openAuthModal, activate, download}) {
  const el = id => document.getElementById('su-'+id);
  const panel = document.getElementById('suno');
  const say = text => { el('message').textContent = text; };
  let busy = false;
  let next;
  let current;
  const api = async (action, body={}) => {
    const res = await fetch('/api/suno/'+action, {
      method:'POST', headers:{...authHeaders(), 'Content-Type':'application/json'},
      body:JSON.stringify(body), cache:'no-store'
    });
    if (res.ok && res.headers.get('Content-Type') === 'application/octet-stream') return unpack(await res.arrayBuffer());
    const data = await res.json();
    if (!res.ok) {
      if (res.status===403 && data.error?.includes('Sign in')) openAuthModal(() => run(refresh));
      throw Error(data.error || 'Suno unavailable');
    }
    return data;
  };
  async function run(fn) {
    if (busy) return;
    busy = true;
    panel.inert = true;
    say('Checking Suno…');
    try { await fn(); }
    catch (e) { say(e.message+' Use Refresh to check pending requests.'); }
    finally { busy = false; panel.inert = false; }
  }
  function button(parent, label, action) {
    const b = document.createElement('button');
    b.type='button'; b.className='small'; b.textContent=label;
    b.onclick=() => run(action);
    parent.append(b);
  }
  async function generate(request) {
    if (!confirm('Spend Suno generation credits on two takes? '+(request.pair || request.title || ''))) {
      say('Generation cancelled.'); return;
    }
    await api('create', {...request, key:request.key || crypto.randomUUID(), approve:true});
    await refresh();
    say('Submitted. Check each take before importing.');
  }
  async function importTake(clip) {
    let data = await api('import', {clip});
    if (data.requires_credit) {
      if (!confirm('Unlock this song for one Suno download credit?')) {
        say('Download cancelled.'); return;
      }
      data = await api('import', {clip, confirm:true});
    }
    if (!data.wav) throw Error('WAV was not unlocked.');
    const {wav, project, meta} = data;
    const a = meta.audit;
    current = {wav, a};
    activate({id:'suno-'+clip, title:meta.title, engine:'Suno '+a.request.model,
      duration:a.duration, blob:wav, audio_url:URL.createObjectURL(wav), suno:a,
      dawproject_url:URL.createObjectURL(project), dpr100:meta.preview});
    say('Original WAV on stage. The project tempo uses the prompt or 120 BPM. Export before closing this tab.');
    el('exports').hidden=false;
    const usage=await api('status');
    balance(usage);
  }
  function balance(d) {
    el('balance').textContent=d.connected ? d.credits+' credits · '+(d.downloads ?? '—')+' downloads' : 'Personal account';
  }
  async function refresh() {
    const d=await api('status');
    balance(d);
    el('connect').hidden=!!d.connected;
    el('disconnect').hidden=el('studio').hidden=!d.connected;
    el('jobs').replaceChildren();
    if (!d.connected) { say('Connect your personal Suno account.'); return; }
    const model=el('model');
    const prev=model.value;
    model.replaceChildren(...d.models.map(m=>new Option(m,m)));
    if (d.models.includes(prev)) model.value=prev;
    next=d.next;
    el('research').hidden=!next;
    if(next) el('research').textContent='DPR-100 · '+next.id+' · '+next.args.model+' · Generate pair';
    for (const job of d.jobs) {
      const row=document.createElement('div');
      row.style.cssText='padding:12px 0;border-top:1px solid #ffffff26';
      const title=document.createElement('p');
      title.textContent=(job.args.title || 'Untitled')+' · '+job.args.model+' · '+(job.pair || new Date(job.time*1000).toLocaleString());
      row.append(title);
      if (!job.clip_ids) button(row,'Retry same request',()=>generate(job));
      job.clip_ids?.forEach((id,i)=>{
        const line=document.createElement('div');
        line.className='row';
        line.append(document.createTextNode(job.slots[i]?.id || (job.pair ? 'Extra · excluded' : 'Take '+(i+1))));
        button(line,'Check',async()=>say('Take '+(i+1)+' · '+(await api('poll',{clip:id})).status));
        button(line,'Import WAV',()=>importTake(id));
        row.append(line);
      });
      el('jobs').append(row);
    }
    say('Connected. Each generation uses your personal Suno credits.');
  }
  el('connect').onclick=()=>run(async()=>{location.assign((await api('connect')).url);});
  el('refresh').onclick=()=>run(refresh);
  el('disconnect').onclick=()=>run(async()=>{
    const d=await api('disconnect');
    await refresh();
    if(!d.revoked) say('Disconnected locally. Revoke Forge in Suno to finish.');
  });
  el('ledger').onclick=()=>run(async()=>{
    const {jobs}=await api('status');
    download(new Blob([JSON.stringify(jobs,null,2)],{type:'application/json'}),'suno-jobs.json');
    say('Private request ledger exported.');
  });
  el('create').onclick=()=>run(()=>generate(Object.fromEntries(['title','style','lyrics','model'].map(k=>[k,el(k).value]))));
  el('research').onclick=()=>run(()=>generate({pair:next.id}));
  const filename=()=>current.a.job?.id || 'suno-'+current.a.clip_id;
  button(el('exports'),'Save original WAV',()=>{download(current.wav,filename()+'.wav');say('Original WAV exported.');});
  button(el('exports'),'Save DPR JSON',()=>{
    download(new Blob([JSON.stringify(current.a,null,2)],{type:'application/json'}),filename()+'.json');
    say('Provenance exported.');
  });
  const hash=location.hash;
  if (hash.startsWith('#suno')) {
    panel.open=true;
    history.replaceState(null,'',location.pathname+'#suno');
    run(async()=>{
      if (hash.startsWith('#suno?')) {
        const params=new URLSearchParams(hash.slice(6));
        if (params.has('error') && params.get('error')) throw Error('Sign-in cancelled.');
        await api('callback',Object.fromEntries(params));
      }
      await refresh();
    });
  }
  panel.ontoggle=()=>{ if(panel.open) run(refresh); };
}
