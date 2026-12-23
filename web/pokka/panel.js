// No storage or network calls here. The host supplies the local transport.
async function excerpt(file) {
  if (!file || file.size > 12 * 1024 ** 2) throw Error("Choose a short recording under 12 MB.");
  const context = new OfflineAudioContext(1, 120000, 24000);
  const audio = await context.decodeAudioData(await file.arrayBuffer());
  if (audio.duration < 5 || audio.duration > 60) throw Error("Choose 5–60 seconds of speech.");
  const src = context.createBufferSource();
  src.buffer = audio;
  src.connect(context.destination);
  src.start();
  const samples = (await context.startRendering()).getChannelData(0);
  const pcm = new DataView(new ArrayBuffer(240000));
  samples.forEach((v,i) => pcm.setInt16(2*i, Math.round(Math.max(-1,Math.min(1,v))*32767), true));
  let raw = "";
  const bytes = new Uint8Array(pcm.buffer);
  for (let i=0;i<bytes.length;i+=8192) raw += String.fromCharCode(...bytes.subarray(i,i+8192));
  return btoa(raw);
}

export function mountVoice(host, send, replies) {
  const root = host.shadowRoot || host.attachShadow({mode:"open"});
  root.innerHTML = `
    <style>
      :host{display:block;color:#f7f3ea;font:14px/1.5 system-ui}
      section{background:#18191d;padding:18px;border:1px solid #37383e;border-radius:16px;display:grid;gap:12px}
      strong{font-size:18px}small{color:#c3c6ce;font-size:13px}
      select,input[type=file],textarea,audio{display:block;width:100%;margin-top:4px;box-sizing:border-box}
      select,textarea,button,a{font:inherit;border-radius:9px;color:inherit;background:#27292f;padding:9px;border:1px solid #555860}
      button,a{cursor:pointer;display:inline-block}button:disabled{opacity:.5;cursor:wait}
      #go{background:#edba78;color:#201b15;font-weight:650}output{color:#f1c897}
      [hidden]{display:none}label{min-width:0}div{display:flex;gap:8px;flex-wrap:wrap}
    </style>
    <section>
      <strong>Private voice · Pokka</strong>
      <small>Speech stays on this computer. Only model installation needs internet.</small>
      <label>Model<select id="model"><option value="mini">Pokka Mini · 162 MB</option><option value="pokka">Pokka · 497 MB</option></select></label>
      <label>Speech language<select id="lang"><option value="en-US">English (US)</option><option value="ar-EG">Egyptian Arabic · مصري</option><option value="ar-MSA">Modern Standard Arabic · الفصحى</option></select></label>
      <label>Voice<select id="voice"><option value="stock">Studio preset</option><option value="clone">Clone from a recording</option></select></label>
      <label hidden id="clip">Choose 5–60 seconds of clear speech. Only the first 5 seconds are used.
        <input id="file" type="file" accept="audio/*"></label>
      <label hidden id="permission"><input type="checkbox" id="consent"> This is my voice or I have permission to clone it.</label>
      <label>Preview text<textarea dir="auto" id="text" maxlength="500" rows="3"></textarea></label>
      <div><button id="go" type="button" disabled>Checking…</button>
        <button id="clear" type="button">Clear voice</button></div>
      <output role="status"></output>
      <audio controls hidden></audio>
      <div><a hidden download="Voxa-Pokka.wav">Save WAV</a>
      <button id="apply" type="button" hidden>Use for replies this session</button>
      <button id="reset" type="button" hidden>Use system voice</button></div>
      <small>Clearing removes the preview and any applied voice. Saved WAVs remain on disk.</small>
    </section>`;
  const q = s => root.querySelector(s);
  const go=q('#go'), status=q('output'), model=q('#model'), lang=q('#lang'), voice=q('#voice');
  const file=q('#file'), consent=q('#consent'), player=q('audio'), save=q('a'), text=q('#text');
  const apply=q('#apply'), reset=q('#reset');
  reset.hidden=!replies;
  let url, selected, version=0, installed=false;
  function discard(){
    version++;
    player.pause();
    player.removeAttribute("src");
    player.load();
    if(url) URL.revokeObjectURL(url);
    url=selected=null;
    save.removeAttribute("href");
    save.hidden=player.hidden=apply.hidden=true;
  }
  function idle(){
    for(const el of root.querySelectorAll('select,input,textarea,button')) el.disabled=false;
    go.textContent=installed?'Generate speech':'Install model';
  }
  async function run(action){
    discard();
    const ticket=version;
    const setup=action!=='render';
    const request={action,model:model.value};
    for(const el of root.querySelectorAll('select,input,textarea,button')) el.disabled=true;
    status.textContent=setup?(action==='install'?'Downloading and verifying model…':'Checking local files…'):'Generating on this computer…';
    try{
      if(!setup){
        request.text=text.value.trim();
        request.variety=lang.value;
        if(!request.text) throw Error("Enter some text.");
        if(voice.value==='clone'){
          if(!consent.checked) throw Error("Confirm permission to clone this voice.");
          request.consent=true;
          request.pcm=await excerpt(file.files[0]);
        }
      }
      if(ticket!==version) return;
      const result=await send(request);
      if(ticket!==version) return;
      if(result.error) throw Error(result.error);
      if(setup){
        installed=result.ready;
        status.textContent=installed?'Ready on this computer.':'Install once, then use offline.';
      }else{
        const bytes=Uint8Array.from(atob(result.wav), c=>c.charCodeAt(0));
        url=URL.createObjectURL(new Blob([bytes],{type:'audio/wav'}));
        save.href=player.src=url;
        player.hidden=save.hidden=false;
        apply.hidden=!replies;
        selected=request;
        status.textContent='Preview ready · 24 kHz WAV';
      }
    }catch(e){if(ticket===version) status.textContent=e.message||String(e);}
    finally{if(ticket===version) idle();}
  }
  const english="Listen to the bass line. Can you hear how it moves around the kick?";
  const egyptian="اسمع الباص كده مع الدرامز. سامع الفرق؟";
  const msa="استمع إلى الإيقاع. هل تسمع الفرق؟";
  text.value=english;
  model.onchange=()=>{installed=false;void run('status');};
  lang.onchange=()=>{
    discard();
    if([english,egyptian,msa].includes(text.value)) text.value=lang.value==='en-US'?english:lang.value==='ar-EG'?egyptian:msa;
  };
  voice.onchange=()=>{
    discard();
    q('#clip').hidden=q('#permission').hidden=voice.value==='stock';
    file.value=''; consent.checked=false;
  };
  file.onchange=()=>{ discard(); consent.checked=false; };
  consent.onchange=discard;
  text.oninput=discard;
  go.onclick=()=>run(installed?'render':'install');
  apply.onclick=()=>{replies({...selected});status.textContent='Voice applied for this session.';};
  reset.onclick=()=>{replies(null);status.textContent='System voice restored.';};
  q('#clear').onclick=()=>{
    voice.value='stock'; voice.onchange(); text.value='';
    if(replies) replies(null);
    status.textContent='Voice and preview cleared.';
  };
  run('status');
  return ()=>{discard();root.replaceChildren();};
}
