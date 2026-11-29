// /studio: a Voxa page that asks for the permission notice once, then shows Zyphra's Zonos Voice Studio in a frame.
// The studio is vendored (vendor/zonos-studio) and served from /static; it loads the engine Voxa already ships and the
// pinned model weights from Hugging Face, via ?engine= and ?models=.
const $ = s => document.querySelector(s);
const D = document.body.dataset;
const KEY = 'voxa-studio-notice-v1';
const seen = () => { try { return localStorage.getItem(KEY) === '1'; } catch { return false; } };
const remember = () => { try { localStorage.setItem(KEY, '1'); } catch { /* the notice just shows again next time */ } };

async function modelsBase() {
  const v = await fetch('/api/voices').then(r => r.json());
  const zonos = Object.values((v.lite && v.lite.voices) || {}).flat().find(x => x.engine === 'zonos');
  if (!zonos || !zonos.base) throw new Error('ZONOS3 Mini is not available on this Voxa server.');
  return zonos.base;
}

async function open() {
  const err = $('#err'); err.textContent = '';
  if (!navigator.gpu) { err.textContent = 'This browser has no WebGPU, which the studio needs. Try a recent Chrome, Edge or Safari on a computer.'; return; }
  try {
    const models = await modelsBase();
    const url = `/static/${D.studio}/studio.html?api=web&engine=${encodeURIComponent(`/static/${D.engine}/engine.js`)}&models=${encodeURIComponent(models)}`;
    remember();
    $('#frame').src = url;
    $('#frameBox').hidden = false; $('#intro').hidden = true;
  } catch (e) { err.textContent = e.message || 'Could not open the studio.'; }
}

$('#agree').onchange = e => { $('#open').disabled = !e.target.checked; };
$('#open').onclick = open;
// A visitor who has accepted before still ticks nothing again: the notice stays on the page for the record.
if (seen()) { $('#agree').checked = true; $('#open').disabled = false; }
