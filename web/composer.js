/* Voxa · 3D Composer Studio — Real-Time 6-Lane MIDI/Stem Sequencer, 3D Tunnel, Voice & Hand Conductor */
(() => {
  'use strict';

  // ── Musical Scales & Genre Presets ──────────────────────────────────────────
  const KEYS = {
    Am: { root: 45, chordRoots: [57, 53, 55, 52], scale: [0, 2, 3, 5, 7, 8, 10, 12] },
    Fm: { root: 41, chordRoots: [53, 49, 51, 48], scale: [0, 2, 3, 5, 7, 8, 10, 12] },
    Dm: { root: 38, chordRoots: [50, 46, 48, 45], scale: [0, 2, 3, 5, 7, 8, 10, 12] },
    Cm: { root: 36, chordRoots: [48, 44, 46, 43], scale: [0, 2, 3, 5, 7, 8, 10, 12] },
  };

  const LANE_DEFS = [
    {
      id: 'drums', name: 'Kick & Drums', ch: 1, color: '#d4a36a',
      patterns: [
        { label: 'Four-on-the-Floor', steps: [2,0,0,0, 3,0,0,0, 2,0,0,0, 3,0,0,0] },
        { label: 'Afro Syncopated',   steps: [2,0,0,1, 3,0,1,0, 2,0,1,0, 3,0,0,1] },
        { label: 'Disco Drive',       steps: [2,0,0,0, 3,0,0,1, 2,0,0,0, 3,0,1,0] },
        { label: 'Half-Time Break',   steps: [2,0,0,0, 0,0,0,0, 3,0,0,0, 0,0,2,0] },
      ],
    },
    {
      id: 'bass', name: 'Analog Bass', ch: 2, color: '#5ec2b7',
      patterns: [
        { label: 'Deep Rolling',  steps: [1,0,0,1, 0,0,1,0, 1,0,0,1, 0,1,0,0], notes: [0,0,0,0, 0,0,3,0, 0,0,0,5, 0,3,0,0] },
        { label: 'Disco Octave',  steps: [1,0,1,0, 1,0,1,0, 1,0,1,0, 1,0,1,1], notes: [0,0,12,0, 0,0,12,0, 3,0,15,0, 5,0,17,12] },
        { label: 'Afro Log Bass', steps: [1,0,0,1, 0,0,1,0, 0,1,0,0, 1,0,1,0], notes: [0,0,0,3, 0,0,0,0, 0,5,0,0, 3,0,0,0] },
        { label: 'Sustained Sub', steps: [1,0,0,0, 0,0,0,0, 1,0,0,0, 0,0,0,0], notes: [0,0,0,0, 0,0,0,0, 5,0,0,0, 0,0,0,0] },
      ],
    },
    {
      id: 'chords', name: 'Rhodes & Piano', ch: 3, color: '#e59866',
      patterns: [
        { label: 'Warm Stabs',          timbre: 'rhodes', steps: [1,0,0,0, 0,0,1,0, 0,0,0,1, 0,0,0,0] },
        { label: 'Sustained Pad',       timbre: 'rhodes', steps: [1,0,0,0, 0,0,0,0, 0,0,0,0, 0,0,0,0] },
        { label: 'Offbeat Funk',        timbre: 'rhodes', steps: [0,0,1,0, 0,0,1,0, 0,0,1,0, 0,0,1,0] },
        { label: 'Broken Pluck',        timbre: 'rhodes', steps: [1,0,0,1, 0,1,0,0, 1,0,0,1, 0,0,1,0] },
        { label: 'Salamander Grand C5', timbre: 'piano',  steps: [1,0,0,1, 0,0,1,0, 0,0,1,0, 0,1,0,0] },
      ],
    },
    {
      id: 'arp', name: 'Lead & Inst', ch: 4, color: '#c084fc',
      patterns: [
        { label: 'Disco 16th',      timbre: 'synth',    steps: [1,0,1,1, 0,1,1,0, 1,0,1,1, 0,1,0,1], notes: [0,0,3,7, 0,10,12,0, 7,0,10,12, 0,15,0,12] },
        { label: 'Hypnotic Acid',   timbre: 'synth',    steps: [1,1,0,1, 1,0,1,0, 1,1,0,1, 0,1,1,0], notes: [0,0,0,3, 0,0,7,0, 0,5,0,3, 0,7,10,0] },
        { label: 'Melodic Hook',    timbre: 'synth',    steps: [1,0,0,0, 0,0,1,0, 0,0,1,0, 1,0,0,0], notes: [12,0,0,0, 0,0,10,0, 0,0,7,0, 12,0,0,0] },
        { label: 'Sparse Bell',     timbre: 'synth',    steps: [0,0,0,0, 1,0,0,0, 0,0,0,0, 0,0,1,0], notes: [0,0,0,0, 15,0,0,0, 0,0,0,0, 0,0,12,0] },
        { label: 'Flamenco Guitar', timbre: 'flamenco', steps: [2,0,1,1, 0,1,2,0, 1,1,0,1, 2,0,1,1], notes: [0,0,1,4, 0,5,7,0, 8,7,0,5, 4,0,1,0] },
        { label: 'Cairo Oud',       timbre: 'oud',      steps: [1,0,0,1, 1,0,1,0, 1,0,1,1, 0,1,0,0], notes: [0,0,0,1, 4,0,5,0, 7,0,8,5, 0,4,0,0] },
      ],
    },
    {
      id: 'perc', name: 'Perc & Hats', ch: 5, color: '#60a5fa',
      patterns: [
        { label: 'Shuffled Club', steps: [0,0,1,0, 0,0,1,1, 0,0,1,0, 0,1,1,0] },
        { label: 'Afro Shaker',   steps: [1,1,1,1, 1,1,1,1, 1,1,1,1, 1,1,1,1] },
        { label: 'Disco Open Hat',steps: [0,0,2,0, 0,0,2,0, 0,0,2,0, 0,0,2,1] },
        { label: 'Minimal Tick',  steps: [0,0,1,0, 0,0,0,0, 0,0,1,0, 0,0,0,0] },
      ],
    },
    {
      id: 'fx', name: 'FX & Riser', ch: 6, color: '#f472b6',
      patterns: [
        { label: '4-Bar Riser',   steps: [0,0,0,0, 0,0,0,0, 0,0,0,0, 1,0,0,0] },
        { label: 'Club Impact',   steps: [1,0,0,0, 0,0,0,0, 0,0,0,0, 0,0,0,0] },
        { label: 'Airy Swell',    steps: [0,0,0,0, 0,0,0,0, 1,0,0,0, 0,0,0,0] },
        { label: 'Off',           steps: [0,0,0,0, 0,0,0,0, 0,0,0,0, 0,0,0,0] },
      ],
    },
  ];

  const GENRE_PRESETS = {
    deep_house:    { bpm: 123, key: 'Am', world: 'obsidian', lanes: { drums: [true,0],  bass: [false,0], chords: [false,4], arp: [false,4], perc: [true,0],  fx: [false,0] } },
    disco:         { bpm: 122, key: 'Fm', world: 'disco',    lanes: { drums: [true,2],  bass: [true,1],  chords: [true,2],  arp: [true,0],  perc: [true,2],  fx: [true,1]  } },
    afrohouse:     { bpm: 120, key: 'Dm', world: 'obsidian', lanes: { drums: [true,1],  bass: [true,2],  chords: [true,1],  arp: [true,3],  perc: [true,1],  fx: [false,2] } },
    organic_house: { bpm: 118, key: 'Cm', world: 'obsidian', lanes: { drums: [true,1],  bass: [true,3],  chords: [true,1],  arp: [true,2],  perc: [true,1],  fx: [true,2]  } },
    techno:        { bpm: 128, key: 'Am', world: 'minimal',  lanes: { drums: [true,0],  bass: [true,0],  chords: [false,0], arp: [true,1],  perc: [true,0],  fx: [true,0]  } },
  };

  // ── Studio State ────────────────────────────────────────────────────────────
  const state = {
    playing: false,
    bpm: 123,
    key: 'Am',
    genre: 'deep_house',
    world: 'obsidian',
    bar: 0,
    step: 0,
    filterCutoff: 12000,
    reverbWet: 0.22,
    queuedActions: [],
    breakdownBarsLeft: 0,
    preBreakdownLanes: null,
    lanes: LANE_DEFS.map((d) => ({
      id: d.id,
      name: d.name,
      ch: d.ch,
      color: d.color,
      active: true,
      solo: false,
      volume: d.id === 'drums' ? 0.92 : d.id === 'bass' ? 0.85 : 0.72,
      patternIdx: 0,
      steps: d.patterns[0].steps.slice(),
      notes: (d.patterns[0].notes || []).slice(),
      stemBuffer: null,
      stemName: '',
      stemSource: null,
    })),
  };

  function midiToFreq(m) {
    return 440 * Math.pow(2, (m - 69) / 12);
  }

  function laneById(id) {
    return state.lanes.find((l) => l.id === id);
  }

  function isLaneAudible(lane) {
    const anySolo = state.lanes.some((l) => l.solo);
    if (anySolo) return lane.solo;
    return lane.active;
  }

  // ── Web Audio Engine ────────────────────────────────────────────────────────
  let actx = null;
  let masterFilter = null;
  let dryGain = null;
  let wetGain = null;
  let convolver = null;
  let limiter = null;
  let analyser = null;
  let fftData = null;
  let recordDest = null;
  let mediaRecorder = null;
  let recChunks = [];
  let noiseBuf = null;

  function unlockAudio() {
    try {
      if (navigator.audioSession && navigator.audioSession.type !== 'playback') {
        navigator.audioSession.type = 'playback';
      }
    } catch {}
    if (!actx) return;
    if (actx.state !== 'running') {
      try { actx.resume(); } catch {}
    }
    try {
      const b = actx.createBuffer(1, 1, actx.sampleRate);
      const s = actx.createBufferSource();
      s.buffer = b;
      s.connect(actx.destination);
      s.start(0);
    } catch {}
  }

  function ensureAudio() {
    if (actx) {
      unlockAudio();
      return;
    }
    try {
      if (navigator.audioSession) navigator.audioSession.type = 'playback';
    } catch {}
    const AC = window.AudioContext || window.webkitAudioContext;
    actx = new AC();

    masterFilter = actx.createBiquadFilter();
    masterFilter.type = 'lowpass';
    masterFilter.frequency.value = state.filterCutoff;
    masterFilter.Q.value = 1.4;

    dryGain = actx.createGain();
    dryGain.gain.value = 1.0 - state.reverbWet * 0.45;
    wetGain = actx.createGain();
    wetGain.gain.value = state.reverbWet;

    // Procedural stereo hall reverb impulse
    convolver = actx.createConvolver();
    const len = Math.floor(actx.sampleRate * 2.2);
    const imp = actx.createBuffer(2, len, actx.sampleRate);
    for (let c = 0; c < 2; c++) {
      const ch = imp.getChannelData(c);
      for (let i = 0; i < len; i++) {
        ch[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / len, 2.6);
      }
    }
    convolver.buffer = imp;

    limiter = actx.createDynamicsCompressor();
    limiter.threshold.value = -4;
    limiter.knee.value = 6;
    limiter.ratio.value = 10;
    limiter.attack.value = 0.003;
    limiter.release.value = 0.12;

    analyser = actx.createAnalyser();
    analyser.fftSize = 256;
    analyser.smoothingTimeConstant = 0.8;
    fftData = new Uint8Array(analyser.frequencyBinCount);

    masterFilter.connect(dryGain);
    masterFilter.connect(convolver);
    convolver.connect(wetGain);
    dryGain.connect(limiter);
    wetGain.connect(limiter);
    limiter.connect(analyser);
    analyser.connect(actx.destination);

    try {
      recordDest = actx.createMediaStreamDestination();
      limiter.connect(recordDest);
    } catch {
      recordDest = null;
    }

    // Precompute 1s white noise buffer for hats/claps/risers
    noiseBuf = actx.createBuffer(1, actx.sampleRate, actx.sampleRate);
    const nd = noiseBuf.getChannelData(0);
    for (let i = 0; i < nd.length; i++) nd[i] = Math.random() * 2 - 1;

    unlockAudio();
  }

  function setFilterCutoff(hz, fromMidiOrHand = false) {
    state.filterCutoff = Math.max(220, Math.min(18000, Math.round(hz)));
    if (masterFilter && actx) {
      masterFilter.frequency.setTargetAtTime(state.filterCutoff, actx.currentTime, 0.03);
    }
    updateXYReadout();
    sendMidiCC(74, Math.round((Math.log(state.filterCutoff / 220) / Math.log(18000 / 220)) * 127));
    if (!fromMidiOrHand) syncXYDot();
  }

  function setReverbWet(w, fromMidiOrHand = false) {
    state.reverbWet = Math.max(0, Math.min(0.85, Number(w)));
    if (wetGain && dryGain && actx) {
      wetGain.gain.setTargetAtTime(state.reverbWet, actx.currentTime, 0.04);
      dryGain.gain.setTargetAtTime(1.0 - state.reverbWet * 0.4, actx.currentTime, 0.04);
    }
    updateXYReadout();
    sendMidiCC(91, Math.round((state.reverbWet / 0.85) * 127));
    if (!fromMidiOrHand) syncXYDot();
  }

  // ── Instrument Synthesizers ─────────────────────────────────────────────────
  function trigKick(t, vol) {
    const osc = actx.createOscillator();
    const g = actx.createGain();
    osc.type = 'sine';
    osc.frequency.setValueAtTime(155, t);
    osc.frequency.exponentialRampToValueAtTime(46, t + 0.09);
    g.gain.setValueAtTime(vol * 1.15, t);
    g.gain.exponentialRampToValueAtTime(0.001, t + 0.34);
    osc.connect(g);
    g.connect(masterFilter);
    osc.start(t);
    osc.stop(t + 0.36);
    kickPulse = 1.0;
  }

  function trigClap(t, vol) {
    const src = actx.createBufferSource();
    src.buffer = noiseBuf;
    const bp = actx.createBiquadFilter();
    bp.type = 'bandpass';
    bp.frequency.value = 1400;
    bp.Q.value = 1.6;
    const g = actx.createGain();
    g.gain.setValueAtTime(vol * 0.58, t);
    g.gain.exponentialRampToValueAtTime(0.001, t + 0.16);
    src.connect(bp);
    bp.connect(g);
    g.connect(masterFilter);
    src.start(t);
    src.stop(t + 0.18);
  }

  function trigBass(t, midiNote, vol, dur) {
    const osc = actx.createOscillator();
    const sub = actx.createOscillator();
    const flt = actx.createBiquadFilter();
    const g = actx.createGain();
    osc.type = 'sawtooth';
    sub.type = 'sine';
    const f = midiToFreq(midiNote);
    osc.frequency.setValueAtTime(f, t);
    sub.frequency.setValueAtTime(f * 0.5, t);
    flt.type = 'lowpass';
    flt.frequency.setValueAtTime(980, t);
    flt.frequency.exponentialRampToValueAtTime(220, t + dur);
    flt.Q.value = 3.2;
    g.gain.setValueAtTime(0.001, t);
    g.gain.linearRampToValueAtTime(vol * 0.55, t + 0.01);
    g.gain.exponentialRampToValueAtTime(0.001, t + dur);
    osc.connect(flt);
    sub.connect(flt);
    flt.connect(g);
    g.connect(masterFilter);
    osc.start(t); sub.start(t);
    osc.stop(t + dur + 0.02); sub.stop(t + dur + 0.02);
  }

  // ── Salamander Grand Piano v3 Multi-Sampler (Yamaha C5, CC-BY 3.0 Alexander Holm) ──
  const SALAMANDER_MAP = [
    [33, 'A1.mp3'], [36, 'C2.mp3'], [39, 'Ds2.mp3'], [42, 'Fs2.mp3'],
    [45, 'A2.mp3'], [48, 'C3.mp3'], [51, 'Ds3.mp3'], [54, 'Fs3.mp3'],
    [57, 'A3.mp3'], [60, 'C4.mp3'], [63, 'Ds4.mp3'], [66, 'Fs4.mp3'],
    [69, 'A4.mp3'], [72, 'C5.mp3'], [75, 'Ds5.mp3'], [78, 'Fs5.mp3'],
    [81, 'A5.mp3'], [84, 'C6.mp3'],
  ];
  const salamanderBufs = new Map();
  let salamanderLoading = false;

  function ensureSalamanderLoaded() {
    if (!actx || salamanderLoading || salamanderBufs.size >= SALAMANDER_MAP.length) return;
    salamanderLoading = true;
    Promise.all(
      SALAMANDER_MAP.map(async ([midi, file]) => {
        try {
          const r = await fetch(`/samples/salamander/${file}`);
          if (!r.ok) return;
          const ab = await r.arrayBuffer();
          const buf = await actx.decodeAudioData(ab);
          salamanderBufs.set(midi, buf);
        } catch {}
      })
    ).then(() => {
      salamanderLoading = false;
      if (salamanderBufs.size > 0) {
        setHud('sampler.ready', `Salamander Grand Piano C5 loaded (${salamanderBufs.size}/18 samples · CC-BY 3.0)`, {
          instrument: 'Yamaha C5',
          samples: salamanderBufs.size,
        });
      }
    });
  }

  function trigSalamanderNote(t, midiNote, vol, dur) {
    if (salamanderBufs.size === 0) {
      ensureSalamanderLoaded();
      return false;
    }
    let bestMidi = 60;
    let bestDist = 999;
    salamanderBufs.forEach((_, m) => {
      const d = Math.abs(midiNote - m);
      if (d < bestDist) { bestDist = d; bestMidi = m; }
    });
    const buf = salamanderBufs.get(bestMidi);
    if (!buf) return false;
    const src = actx.createBufferSource();
    src.buffer = buf;
    src.playbackRate.value = Math.pow(2, (midiNote - bestMidi) / 12);
    const g = actx.createGain();
    const hold = Math.min(2.6, Math.max(0.45, dur * 1.4));
    g.gain.setValueAtTime(vol * 0.52, t);
    g.gain.setValueAtTime(vol * 0.46, t + hold);
    g.gain.exponentialRampToValueAtTime(0.001, t + hold + 0.45);
    src.connect(g);
    g.connect(masterFilter);
    src.start(t);
    src.stop(t + hold + 0.48);
    return true;
  }

  function trigChords(t, chordMidiNotes, vol, dur, timbre = 'rhodes') {
    if (timbre === 'piano') {
      ensureSalamanderLoaded();
      if (salamanderBufs.size > 0) {
        chordMidiNotes.forEach((m, idx) => {
          trigSalamanderNote(t + idx * 0.012, m, vol, dur);
        });
        return;
      }
    }
    const flt = actx.createBiquadFilter();
    flt.type = 'lowpass';
    flt.frequency.setValueAtTime(2400, t);
    flt.frequency.exponentialRampToValueAtTime(950, t + dur);
    const g = actx.createGain();
    g.gain.setValueAtTime(0.001, t);
    g.gain.linearRampToValueAtTime(vol * 0.22, t + 0.02);
    g.gain.exponentialRampToValueAtTime(0.001, t + dur);
    flt.connect(g);
    g.connect(masterFilter);
    chordMidiNotes.forEach((m, idx) => {
      const osc = actx.createOscillator();
      osc.type = idx % 2 === 0 ? 'triangle' : 'sine';
      osc.frequency.setValueAtTime(midiToFreq(m), t);
      osc.detune.value = (idx - 1.5) * 5;
      osc.connect(flt);
      osc.start(t);
      osc.stop(t + dur + 0.03);
    });
  }

  function trigPluckedString(t, midiNote, vol, style = 'flamenco') {
    const sr = actx.sampleRate;
    const freq = midiToFreq(midiNote);
    const period = Math.max(2, Math.round(sr / freq));
    const dur = style === 'oud' ? 0.72 : 0.88;
    const len = Math.floor(sr * dur);
    const buf = actx.createBuffer(1, len, sr);
    const out = buf.getChannelData(0);

    // Warm nylon-string excitation (softened noise burst + finger pluck fundamental)
    const decay = style === 'oud' ? 0.991 : 0.9945;
    let prev = 0;
    for (let i = 0; i <= period && i < len; i++) {
      const n = (Math.random() * 2 - 1) * 0.65 + Math.sin((2 * Math.PI * i) / period) * 0.35;
      prev = prev * 0.42 + n * 0.58;
      out[i] = prev;
    }
    for (let i = period + 1; i < len; i++) {
      out[i] = decay * 0.5 * (out[i - period] + out[i - period - 1]);
    }

    const src = actx.createBufferSource();
    src.buffer = buf;

    // Acoustic wooden body resonance
    const body = actx.createBiquadFilter();
    body.type = 'peaking';
    body.frequency.value = style === 'oud' ? 320 : 230;
    body.Q.value = 1.8;
    body.gain.value = 5.5;

    const air = actx.createBiquadFilter();
    air.type = 'lowpass';
    air.frequency.value = style === 'oud' ? 3600 : 4800;

    const g = actx.createGain();
    g.gain.setValueAtTime(vol * 0.92, t);
    g.gain.exponentialRampToValueAtTime(0.001, t + dur);

    src.connect(body);
    body.connect(air);
    air.connect(g);
    g.connect(masterFilter);
    src.start(t);
    src.stop(t + dur + 0.02);
  }

  function trigArp(t, midiNote, vol, dur, timbre = 'synth', strength = 1) {
    if (timbre === 'flamenco' || timbre === 'oud') {
      // Shift down an octave into authentic guitar/oud register (E3–E5)
      const gNote = midiNote - 12;
      trigPluckedString(t, gNote, vol, timbre);
      // Rasgueado 3-string flamenco strum on accented beats
      if (timbre === 'flamenco' && strength >= 2) {
        trigPluckedString(t + 0.016, gNote + 4, vol * 0.72, 'flamenco');
        trigPluckedString(t + 0.032, gNote + 7, vol * 0.65, 'flamenco');
      }
      return;
    }
    if (timbre === 'strings') {
      const flt = actx.createBiquadFilter();
      flt.type = 'lowpass';
      flt.frequency.value = 3200;
      const g = actx.createGain();
      const sDur = Math.max(dur * 2.2, 0.42);
      g.gain.setValueAtTime(0.001, t);
      g.gain.linearRampToValueAtTime(vol * 0.24, t + 0.06);
      g.gain.exponentialRampToValueAtTime(0.001, t + sDur);
      flt.connect(g);
      g.connect(masterFilter);
      [-8, 0, 8].forEach((det) => {
        const osc = actx.createOscillator();
        osc.type = 'sawtooth';
        osc.frequency.setValueAtTime(midiToFreq(midiNote), t);
        osc.detune.value = det;
        osc.connect(flt);
        osc.start(t);
        osc.stop(t + sDur + 0.03);
      });
      return;
    }
    if (timbre === 'brass') {
      const osc = actx.createOscillator();
      const flt = actx.createBiquadFilter();
      const g = actx.createGain();
      osc.type = 'sawtooth';
      osc.frequency.setValueAtTime(midiToFreq(midiNote - 12), t);
      flt.type = 'lowpass';
      flt.frequency.setValueAtTime(500, t);
      flt.frequency.exponentialRampToValueAtTime(2800, t + 0.06);
      flt.frequency.exponentialRampToValueAtTime(900, t + Math.max(dur * 1.4, 0.25));
      g.gain.setValueAtTime(0.001, t);
      g.gain.linearRampToValueAtTime(vol * 0.34, t + 0.03);
      g.gain.exponentialRampToValueAtTime(0.001, t + Math.max(dur * 1.5, 0.28));
      osc.connect(flt);
      flt.connect(g);
      g.connect(masterFilter);
      osc.start(t);
      osc.stop(t + Math.max(dur * 1.5, 0.3));
      return;
    }

    const osc = actx.createOscillator();
    const flt = actx.createBiquadFilter();
    const g = actx.createGain();
    osc.type = 'sawtooth';
    osc.frequency.setValueAtTime(midiToFreq(midiNote), t);
    flt.type = 'lowpass';
    flt.frequency.setValueAtTime(3400, t);
    flt.frequency.exponentialRampToValueAtTime(700, t + dur);
    flt.Q.value = 4.0;
    g.gain.setValueAtTime(0.001, t);
    g.gain.linearRampToValueAtTime(vol * 0.26, t + 0.006);
    g.gain.exponentialRampToValueAtTime(0.001, t + dur);
    osc.connect(flt);
    flt.connect(g);
    g.connect(masterFilter);
    osc.start(t);
    osc.stop(t + dur + 0.02);
  }

  function trigHat(t, vol, open = false) {
    const src = actx.createBufferSource();
    src.buffer = noiseBuf;
    const hp = actx.createBiquadFilter();
    hp.type = 'highpass';
    hp.frequency.value = open ? 6500 : 8800;
    const g = actx.createGain();
    const dur = open ? 0.22 : 0.055;
    g.gain.setValueAtTime(vol * (open ? 0.28 : 0.22), t);
    g.gain.exponentialRampToValueAtTime(0.001, t + dur);
    src.connect(hp);
    hp.connect(g);
    g.connect(masterFilter);
    src.start(t);
    src.stop(t + dur + 0.02);
  }

  function trigFx(t, vol, patIdx) {
    const src = actx.createBufferSource();
    src.buffer = noiseBuf;
    const bp = actx.createBiquadFilter();
    bp.type = 'bandpass';
    const dur = patIdx === 0 ? 1.4 : 0.65;
    if (patIdx === 0) {
      bp.frequency.setValueAtTime(300, t);
      bp.frequency.exponentialRampToValueAtTime(6000, t + dur);
    } else {
      bp.frequency.setValueAtTime(2200, t);
      bp.frequency.exponentialRampToValueAtTime(260, t + dur);
    }
    bp.Q.value = 2.5;
    const g = actx.createGain();
    g.gain.setValueAtTime(0.001, t);
    g.gain.linearRampToValueAtTime(vol * 0.24, t + (patIdx === 0 ? dur * 0.85 : 0.02));
    g.gain.exponentialRampToValueAtTime(0.001, t + dur);
    src.connect(bp);
    bp.connect(g);
    g.connect(masterFilter);
    src.start(t);
    src.stop(t + dur + 0.05);
  }

  // ── WebMIDI Universal DAW Output ────────────────────────────────────────────
  let midiAccess = null;
  let selectedMidiOut = null;

  function initWebMIDI() {
    const statusEl = document.getElementById('midi-status');
    const sel = document.getElementById('midi-output-select');
    if (!navigator.requestMIDIAccess) {
      statusEl.textContent = 'WebMIDI unavailable (use Chrome/Edge)';
      return;
    }
    navigator.requestMIDIAccess({ sysex: false }).then((access) => {
      midiAccess = access;
      const refresh = () => {
        const prev = sel.value;
        sel.innerHTML = '<option value="">Built-in Web Audio Synth (Standalone)</option>';
        let count = 0;
        access.outputs.forEach((out) => {
          const opt = document.createElement('option');
          opt.value = out.id;
          opt.textContent = `DAW MIDI → ${out.name}`;
          sel.appendChild(opt);
          count++;
        });
        if (prev) sel.value = prev;
        selectedMidiOut = sel.value ? access.outputs.get(sel.value) || null : null;
        statusEl.textContent = count ? `${count} MIDI port(s) ready` : 'No virtual MIDI bus detected';
      };
      refresh();
      access.onstatechange = refresh;
      sel.addEventListener('change', () => {
        selectedMidiOut = sel.value ? access.outputs.get(sel.value) || null : null;
        setHud('daw.midi', selectedMidiOut ? `Connected → ${selectedMidiOut.name}` : 'Standalone Web Audio Synth', { port: selectedMidiOut?.name || 'internal' });
      });
    }).catch(() => {
      statusEl.textContent = 'MIDI permission denied';
    });
  }

  function sendMidiNote(ch, note, vel, durMs) {
    if (!selectedMidiOut) return;
    const c = (ch - 1) & 0x0f;
    try {
      selectedMidiOut.send([0x90 | c, note & 0x7f, Math.min(127, Math.max(1, vel))]);
      setTimeout(() => {
        if (selectedMidiOut) selectedMidiOut.send([0x80 | c, note & 0x7f, 0]);
      }, durMs);
    } catch {}
  }

  function sendMidiCC(cc, val) {
    if (!selectedMidiOut) return;
    try {
      selectedMidiOut.send([0xb0, cc & 0x7f, Math.max(0, Math.min(127, val))]);
    } catch {}
  }

  // ── Lookahead Sequencer Clock ───────────────────────────────────────────────
  let nextStepTime = 0;
  let schedTimer = null;
  let kickPulse = 0;

  function stepDuration() {
    return 60 / state.bpm / 4; // 16th note
  }

  function scheduleStep(stepIdx, barIdx, time) {
    const muteLocal = document.getElementById('midi-mute-local-chk')?.checked;
    const keyInfo = KEYS[state.key] || KEYS.Am;
    const chordRoot = keyInfo.chordRoots[barIdx % keyInfo.chordRoots.length];
    const sd = stepDuration();

    // Send MIDI Clock pulse (6 pulses per 16th note)
    if (selectedMidiOut && document.getElementById('midi-clock-chk')?.checked) {
      for (let p = 0; p < 6; p++) {
        setTimeout(() => { try { selectedMidiOut?.send([0xf8]); } catch {} }, Math.round(p * (sd * 1000 / 6)));
      }
    }

    // Apply queued bar-1 actions right on step 0
    if (stepIdx === 0) {
      if (state.breakdownBarsLeft > 0) {
        state.breakdownBarsLeft--;
        if (state.breakdownBarsLeft === 0 && state.preBreakdownLanes) {
          state.lanes.forEach((l) => { l.active = state.preBreakdownLanes[l.id] ?? true; });
          state.preBreakdownLanes = null;
          setHud('conductor.auto_drop', 'Breakdown complete — full beat restored on Beat 1', { bar: barIdx + 1 });
          renderLanes();
        }
      }
      if (state.queuedActions.length > 0) {
        const batch = state.queuedActions.splice(0);
        batch.forEach((a) => applyActionImmediate(a));
        updateQueueBadge();
        renderLanes();
      }
      // Trigger loaded audio stems on Beat 1 (4-bar or 1-bar loop)
      state.lanes.forEach((lane) => {
        if (lane.stemBuffer && isLaneAudible(lane) && barIdx % 4 === 0) {
          try { if (lane.stemSource) lane.stemSource.stop(); } catch {}
          const src = actx.createBufferSource();
          src.buffer = lane.stemBuffer;
          const g = actx.createGain();
          g.gain.value = lane.volume;
          src.connect(g);
          g.connect(masterFilter);
          src.start(time);
          lane.stemSource = src;
        }
      });
    }

    const swingTime = time + (stepIdx % 2 === 1 ? sd * 0.11 : 0);
    const isTurnaround = (barIdx % 4 === 3) && stepIdx >= 12;

    state.lanes.forEach((lane, laneIdx) => {
      if (!isLaneAudible(lane)) return;
      let val = lane.steps[stepIdx];
      // Subtle Bar-4 turnaround ghost pickup on drums
      if (!val && isTurnaround && lane.id === 'drums' && stepIdx === 14) val = 1;
      if (!val) return;

      // Spawn 3D flying block on this lane's highway!
      spawnNoteBlock(laneIdx, lane.color, val);

      if (lane.stemBuffer) return; // Audio stem handles sound on Beat 1

      const human = 0.93 + Math.random() * 0.14;
      const t = stepIdx % 4 === 0 ? time : swingTime;

      if (lane.id === 'drums') {
        if (val === 2 || val === 3) {
          if (!muteLocal) trigKick(t, lane.volume * human);
          sendMidiNote(lane.ch, 36, 115, 110);
        }
        if (val === 3 || val === 1) {
          if (!muteLocal) trigClap(t, lane.volume * human * (val === 3 ? 1.0 : 0.45));
          sendMidiNote(lane.ch, val === 3 ? 39 : 37, 100, 90);
        }
      } else if (lane.id === 'bass') {
        let off = lane.notes[stepIdx] ?? 0;
        if (isTurnaround && stepIdx >= 14) off += 12; // Bar-4 octave turnaround lift
        const note = keyInfo.root + off;
        if (!muteLocal) trigBass(t, note, lane.volume * human, sd * (val >= 2 ? 2.1 : 1.55));
        sendMidiNote(lane.ch, note, 108, Math.round(sd * 1500));
      } else if (lane.id === 'chords') {
        // Alternate warm inversions on bars 2 & 4 so harmony breathes
        const inv = barIdx % 2 === 1;
        const notes = inv
          ? [chordRoot + 3, chordRoot + 7, chordRoot + 10, chordRoot + 12]
          : [chordRoot, chordRoot + 3, chordRoot + 7, chordRoot + 10];
        const dur = lane.patternIdx === 1 ? sd * 14 : sd * 3.5;
        if (!muteLocal) trigChords(t, notes, lane.volume * human, dur, lane.timbre || 'rhodes');
        notes.forEach((n) => sendMidiNote(lane.ch, n, 88, Math.round(dur * 900)));
      } else if (lane.id === 'arp') {
        let off = lane.notes[stepIdx] ?? keyInfo.scale[stepIdx % keyInfo.scale.length];
        if (barIdx % 4 === 2 && stepIdx % 4 === 0) off += 5; // Bar-3 melodic lift
        const note = keyInfo.root + 24 + off;
        if (!muteLocal) trigArp(t, note, lane.volume * human, sd * 0.9, lane.timbre || 'synth', val);
        const midiOutNote = (lane.timbre === 'flamenco' || lane.timbre === 'oud') ? note - 12 : note;
        sendMidiNote(lane.ch, midiOutNote, 95, Math.round(sd * 800));
      } else if (lane.id === 'perc') {
        if (!muteLocal) trigHat(t, lane.volume * human * (stepIdx % 2 === 1 ? 0.8 : 1.0), val === 2);
        sendMidiNote(lane.ch, val === 2 ? 46 : 42, 92, 60);
      } else if (lane.id === 'fx') {
        if (!muteLocal) trigFx(t, lane.volume, lane.patternIdx);
        sendMidiNote(lane.ch, 60 + lane.patternIdx, 90, 400);
      }
    });

    // Visual playhead sync
    const delayMs = Math.max(0, (time - actx.currentTime) * 1000);
    setTimeout(() => {
      if (!state.playing) return;
      highlightStep(stepIdx, barIdx);
    }, delayMs);
  }

  function schedulerTick() {
    if (!actx || actx.state !== 'running') return;
    if (nextStepTime < actx.currentTime - 0.15) {
      nextStepTime = actx.currentTime + 0.03;
    }
    while (nextStepTime < actx.currentTime + 0.11) {
      scheduleStep(state.step, state.bar, nextStepTime);
      nextStepTime += stepDuration();
      state.step = (state.step + 1) % 16;
      if (state.step === 0) state.bar++;
    }
  }

  function togglePlay(forceState = null) {
    const next = forceState === null ? !state.playing : !!forceState;
    if (next === state.playing) return;
    ensureAudio();
    state.playing = next;
    const btn = document.getElementById('btn-play');
    const dot = document.getElementById('clock-dot');
    if (state.playing) {
      state.step = 0;
      state.bar = 0;
      nextStepTime = actx.currentTime + 0.05;
      schedTimer = setInterval(schedulerTick, 25);
      btn.textContent = '■ Stop Studio';
      dot.classList.add('live');
      try { selectedMidiOut?.send([0xfa]); } catch {}
    } else {
      clearInterval(schedTimer);
      schedTimer = null;
      state.lanes.forEach((l) => { try { l.stemSource?.stop(); } catch {} l.stemSource = null; });
      btn.textContent = '▶ Play Studio';
      dot.classList.remove('live');
      try { selectedMidiOut?.send([0xfc]); } catch {}
    }
  }

  // ── Apply Musical Actions (Bar-1 Quantized or Immediate) ────────────────────
  function applyGenrePreset(genreId) {
    const preset = GENRE_PRESETS[genreId];
    if (!preset) return;
    state.genre = genreId;
    state.bpm = preset.bpm;
    state.key = preset.key;
    document.getElementById('bpm-input').value = state.bpm;
    document.getElementById('key-select').value = state.key;
    document.querySelectorAll('#genre-pills [data-genre]').forEach((b) => {
      b.classList.toggle('active', b.dataset.genre === genreId);
    });
    state.lanes.forEach((lane) => {
      const cfg = preset.lanes[lane.id];
      if (!cfg) return;
      lane.active = cfg[0];
      lane.solo = false;
      setLanePattern(lane, cfg[1]);
    });
    setWorld(preset.world);
    updateClockMeta();
    renderLanes();
  }

  function setLanePattern(lane, patIdx) {
    const def = LANE_DEFS.find((d) => d.id === lane.id);
    if (!def) return;
    const i = Math.max(0, Math.min(def.patterns.length - 1, patIdx));
    lane.patternIdx = i;
    lane.steps = def.patterns[i].steps.slice();
    lane.notes = (def.patterns[i].notes || []).slice();
    if (def.patterns[i].timbre) lane.timbre = def.patterns[i].timbre;
  }

  function applyActionImmediate(a) {
    if (!a || !a.action) return;
    switch (a.action) {
      case 'set_genre':
        applyGenrePreset(a.genre);
        break;
      case 'set_bpm':
        state.bpm = Math.max(85, Math.min(155, Number(a.bpm) || 123));
        document.getElementById('bpm-input').value = state.bpm;
        updateClockMeta();
        break;
      case 'set_key':
        if (KEYS[a.key]) {
          state.key = a.key;
          document.getElementById('key-select').value = a.key;
          updateClockMeta();
        }
        break;
      case 'set_lane': {
        const l = laneById(a.lane);
        if (!l) break;
        if (typeof a.active === 'boolean') {
          l.active = a.active;
          if (a.active) state.lanes.forEach((x) => { x.solo = false; });
        }
        if (typeof a.pattern === 'number') setLanePattern(l, a.pattern);
        if (typeof a.timbre === 'string' && a.timbre) l.timbre = a.timbre;
        if (Array.isArray(a.steps) && a.steps.length === 16) {
          l.steps = a.steps.map((v) => Math.max(0, Math.min(3, Number(v) || 0)));
        }
        if (Array.isArray(a.notes) && a.notes.length === 16) {
          l.notes = a.notes.map((v) => Math.max(-12, Math.min(24, Number(v) || 0)));
        }
        if (l.timbre === 'piano') { ensureAudio(); ensureSalamanderLoaded(); }
        break;
      }
      case 'mutate_lane': {
        const l = laneById(a.lane);
        if (!l) break;
        l.active = true;
        state.lanes.forEach((x) => { x.solo = false; });
        const scale = l.timbre === 'flamenco' || l.timbre === 'oud'
          ? [0, 1, 4, 5, 7, 8, 10, 12]
          : [0, 2, 3, 5, 7, 8, 10, 12];
        const nextSteps = new Array(16).fill(0);
        const nextNotes = new Array(16).fill(0);
        const density = l.id === 'bass' ? 0.38 : l.id === 'chords' ? 0.25 : 0.45;
        for (let i = 0; i < 16; i++) {
          const anchor = (i === 0) || (i === 6) || (i === 10);
          if (anchor || Math.random() < density) {
            nextSteps[i] = (i % 4 === 0 && l.timbre === 'flamenco') ? 2 : 1;
            nextNotes[i] = scale[Math.floor(Math.random() * scale.length)];
          }
        }
        l.steps = nextSteps;
        l.notes = nextNotes;
        break;
      }
      case 'solo_lanes': {
        const set = new Set(a.lanes || []);
        state.lanes.forEach((l) => { l.solo = set.has(l.id); });
        break;
      }
      case 'breakdown': {
        if (!state.preBreakdownLanes) {
          state.preBreakdownLanes = {};
          state.lanes.forEach((l) => { state.preBreakdownLanes[l.id] = l.active; });
        }
        state.breakdownBarsLeft = Math.max(1, Math.min(16, Number(a.bars) || 4));
        const drums = laneById('drums'); if (drums) drums.active = false;
        const bass = laneById('bass'); if (bass) bass.active = false;
        const fx = laneById('fx'); if (fx) { fx.active = true; setLanePattern(fx, 0); }
        setReverbWet(0.58);
        break;
      }
      case 'drop': {
        state.breakdownBarsLeft = 0;
        state.preBreakdownLanes = null;
        state.lanes.forEach((l) => {
          l.solo = false;
          if (l.id !== 'fx') l.active = true;
          else { l.active = true; setLanePattern(l, 1); }
        });
        setFilterCutoff(15000);
        setReverbWet(0.22);
        kickPulse = 1.6;
        break;
      }
      case 'set_filter':
        setFilterCutoff(Number(a.cutoff) || 12000);
        break;
      case 'set_reverb':
        setReverbWet(Number(a.wet) ?? 0.22);
        break;
      case 'set_world':
        setWorld(a.world);
        break;
      case 'transport':
        togglePlay(!!a.playing);
        break;
    }
  }

  function queueOrApply(actions, quantize = 'next_bar') {
    if (!actions || !actions.length) return;
    if (!state.playing || quantize === 'immediate') {
      actions.forEach(applyActionImmediate);
      renderLanes();
    } else {
      state.queuedActions.push(...actions);
      updateQueueBadge();
    }
  }

  // ── Voice-to-JSON Conductor (/api/composer/intent) ──────────────────────────
  async function submitCue(transcript) {
    const clean = (transcript || '').trim();
    if (!clean) return;
    setHud('voice.prompt', clean, { status: 'compiling...' });
    try {
      const resp = await fetch('/api/composer/intent', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          transcript: clean,
          state: { bpm: state.bpm, key: state.key, genre: state.genre, playing: state.playing },
        }),
      });
      const data = await resp.json();
      setHud(data.event || 'voice.prompt', data.transcript || clean, {
        quantize: data.quantize,
        summary: data.summary,
        actions: data.actions,
      });
      if (!state.playing && data.actions?.length && data.actions[0].action !== 'transport') {
        togglePlay(true);
      }
      queueOrApply(data.actions, data.quantize);
    } catch (err) {
      setHud('voice.error', clean, { error: String(err) });
    }
  }

  function setHud(ev, transcript, intentObj) {
    const hud = document.getElementById('stage-hud');
    const sec = actx ? actx.currentTime.toFixed(2) + 's' : '0.00s';
    hud.querySelector('.hud-ev').textContent = `${sec} · "event": "${ev}"`;
    document.getElementById('hud-transcript').textContent = `"${transcript}"`;
    document.getElementById('hud-intent').textContent = JSON.stringify(intentObj);
  }

  // Push-to-Talk SpeechRecognition
  const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
  let recog = null;
  let listening = false;

  function startListening() {
    if (listening) return;
    const puck = document.getElementById('ptt-puck');
    const lbl = document.getElementById('ptt-label');
    if (!SpeechRec) {
      document.getElementById('cmd-input').focus();
      setHud('voice.hint', 'Browser speech unavailable — type your cue below', { tip: 'Chrome/Safari supports mic PTT' });
      return;
    }
    listening = true;
    puck.classList.add('listening');
    lbl.textContent = 'LIVE';
    recog = new SpeechRec();
    recog.lang = 'en-US';
    recog.interimResults = true;
    recog.continuous = false;
    let finalText = '';
    recog.onresult = (e) => {
      let txt = '';
      for (let i = e.resultIndex; i < e.results.length; i++) {
        txt += e.results[i][0].transcript;
        if (e.results[i].isFinal) finalText = txt;
      }
      document.getElementById('cmd-input').value = txt;
      setHud('voice.listening', txt, { live: true });
    };
    recog.onend = () => {
      listening = false;
      puck.classList.remove('listening');
      lbl.textContent = 'HOLD';
      const toSend = (finalText || document.getElementById('cmd-input').value).trim();
      if (toSend) submitCue(toSend);
    };
    recog.onerror = () => {
      listening = false;
      puck.classList.remove('listening');
      lbl.textContent = 'HOLD';
    };
    try { recog.start(); } catch {}
  }

  function stopListening() {
    if (!listening || !recog) return;
    try { recog.stop(); } catch {}
  }

  // ── 3D WebGL Stage (Three.js + Canvas2D Fallback) ───────────────────────────
  const WORLD_PALETTES = {
    obsidian: { bg: 0x080706, fog: 0x080706, ring: 0xd4a36a, accent: 0x5ec2b7 },
    disco:    { bg: 0x160722, fog: 0x1a082b, ring: 0xff4fd8, accent: 0x38f2ff },
    minimal:  { bg: 0x0a0a0c, fog: 0x0a0a0c, ring: 0xe4e4e7, accent: 0x71717a },
  };

  let renderer, scene, camera, rings = [], flyingBlocks = [];
  let useThree = false;

  function init3DStage() {
    const wrap = document.getElementById('stage-wrap');
    const canvas = document.getElementById('stage-canvas');
    if (!window.THREE) return;
    try {
      renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: 'high-performance' });
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
      scene = new THREE.Scene();
      const pal = WORLD_PALETTES[state.world];
      scene.background = new THREE.Color(pal.bg);
      scene.fog = new THREE.FogExp2(pal.fog, 0.035);

      camera = new THREE.PerspectiveCamera(62, wrap.clientWidth / wrap.clientHeight, 0.1, 120);
      camera.position.set(0, 1.4, 7.5);
      camera.lookAt(0, 0, -25);

      const amb = new THREE.AmbientLight(0xffffff, 0.85);
      scene.add(amb);
      const pt = new THREE.PointLight(pal.ring, 3.2, 40);
      pt.position.set(0, 3, 2);
      scene.add(pt);

      // Concentric tunnel rings
      const ringGeo = new THREE.TorusGeometry(4.6, 0.032, 10, 64);
      for (let i = 0; i < 18; i++) {
        const mat = new THREE.MeshBasicMaterial({ color: pal.ring, transparent: true, opacity: 0.48 });
        const mesh = new THREE.Mesh(ringGeo, mat);
        mesh.position.z = -i * 3.2;
        scene.add(mesh);
        rings.push(mesh);
      }

      // 6 radial lane guide rails
      for (let l = 0; l < 6; l++) {
        const angle = (l / 6) * Math.PI * 2 - Math.PI / 2;
        const x = Math.cos(angle) * 3.2;
        const y = Math.sin(angle) * 2.2;
        const railGeo = new THREE.BoxGeometry(0.03, 0.03, 60);
        const railMat = new THREE.MeshBasicMaterial({ color: new THREE.Color(LANE_DEFS[l].color), transparent: true, opacity: 0.25 });
        const rail = new THREE.Mesh(railGeo, railMat);
        rail.position.set(x, y, -25);
        scene.add(rail);
      }

      const resize = () => {
        const w = wrap.clientWidth || 800;
        const h = wrap.clientHeight || 380;
        renderer.setSize(w, h, false);
        camera.aspect = w / h;
        camera.updateProjectionMatrix();
      };
      resize();
      window.addEventListener('resize', resize);
      useThree = true;
      requestAnimationFrame(animate3D);
    } catch {
      useThree = false;
    }
  }

  function spawnNoteBlock(laneIdx, hexColor, strength) {
    if (!useThree || !scene) return;
    const angle = (laneIdx / 6) * Math.PI * 2 - Math.PI / 2;
    const x = Math.cos(angle) * 3.2;
    const y = Math.sin(angle) * 2.2;
    const geo = new THREE.BoxGeometry(0.65, 0.24 * Math.min(2, strength), 1.15);
    const mat = new THREE.MeshStandardMaterial({
      color: new THREE.Color(hexColor),
      emissive: new THREE.Color(hexColor),
      emissiveIntensity: 0.65,
      roughness: 0.25,
      metalness: 0.4,
    });
    const mesh = new THREE.Mesh(geo, mat);
    mesh.position.set(x, y, -46);
    mesh.rotation.z = angle + Math.PI / 2;
    scene.add(mesh);
    flyingBlocks.push(mesh);
  }

  function setWorld(w) {
    if (!WORLD_PALETTES[w]) return;
    state.world = w;
    document.querySelectorAll('.world-btn[data-world]').forEach((b) => {
      b.classList.toggle('active', b.dataset.world === w);
    });
    if (!useThree || !scene) return;
    const pal = WORLD_PALETTES[w];
    scene.background = new THREE.Color(pal.bg);
    scene.fog.color = new THREE.Color(pal.fog);
    rings.forEach((r, i) => {
      r.material.color.setHex(i % 2 === 0 ? pal.ring : pal.accent);
    });
  }

  function animate3D() {
    requestAnimationFrame(animate3D);
    if (!useThree) return;

    let bassEnergy = 0;
    if (analyser && fftData && state.playing) {
      analyser.getByteFrequencyData(fftData);
      for (let i = 0; i < 10; i++) bassEnergy += fftData[i];
      bassEnergy /= 2550;
    }
    kickPulse *= 0.9;
    const speed = state.playing ? (state.bpm / 120) * 0.42 : 0.06;
    const brightness = 0.35 + (Math.log(state.filterCutoff / 220) / Math.log(18000 / 220)) * 0.65;

    rings.forEach((r, idx) => {
      r.position.z += speed;
      if (r.position.z > 6) r.position.z -= 18 * 3.2;
      const s = 1 + kickPulse * 0.14 + bassEnergy * 0.22;
      r.scale.set(s, s, 1);
      r.rotation.z += 0.002 * (idx % 2 === 0 ? 1 : -1);
      r.material.opacity = Math.min(0.95, 0.25 + brightness * 0.55);
    });

    for (let i = flyingBlocks.length - 1; i >= 0; i--) {
      const b = flyingBlocks[i];
      b.position.z += speed * 2.1;
      if (b.position.z > 8) {
        scene.remove(b);
        b.geometry.dispose();
        b.material.dispose();
        flyingBlocks.splice(i, 1);
      }
    }

    camera.position.x = Math.sin(performance.now() * 0.0005) * 0.35;
    camera.position.y = 1.2 + Math.cos(performance.now() * 0.0007) * 0.2 + kickPulse * 0.12;
    camera.lookAt(0, 0, -24);
    renderer.render(scene, camera);
  }

  // ── On-Device Webcam Hand Conducting (MediaPipe Hands) ──────────────────────
  let handActive = false;
  let handStream = null;
  let handLandmarker = null;
  let lastHandY = 0.5;

  async function toggleHandCam() {
    const btn = document.getElementById('btn-hand-cam');
    const pip = document.getElementById('hand-pip');
    const status = document.getElementById('hand-status');
    if (handActive) {
      handActive = false;
      pip.classList.remove('on');
      btn.classList.remove('active');
      btn.textContent = 'Enable Hand Cam';
      if (handStream) { handStream.getTracks().forEach((t) => t.stop()); handStream = null; }
      status.textContent = 'Hand Cam stopped. Drag the XY pad anytime.';
      return;
    }
    try {
      status.textContent = 'Loading on-device MediaPipe Hand Landmarker…';
      handStream = await navigator.mediaDevices.getUserMedia({ video: { width: 320, height: 240 } });
      const vid = document.getElementById('hand-video');
      vid.srcObject = handStream;
      await vid.play();
      pip.classList.add('on');
      btn.classList.add('active');
      btn.textContent = 'Stop Hand Cam';
      handActive = true;

      if (!handLandmarker) {
        const vision = await import('https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/vision_bundle.mjs');
        const fileset = await vision.FilesetResolver.forVisionTasks('https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/wasm');
        handLandmarker = await vision.HandLandmarker.createFromOptions(fileset, {
          baseOptions: {
            modelAssetPath: 'https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task',
            delegate: 'GPU',
          },
          runningMode: 'VIDEO',
          numHands: 1,
        });
      }
      status.textContent = 'Hand Cam LIVE — raise/lower hand to sweep Filter, pinch/spread thumb+index for Reverb, fast drop triggers Beat-1 Drop.';
      const ov = document.getElementById('hand-overlay');
      const octx = ov.getContext('2d');
      const loop = () => {
        if (!handActive) return;
        if (vid.readyState >= 2 && handLandmarker) {
          ov.width = vid.videoWidth; ov.height = vid.videoHeight;
          octx.clearRect(0, 0, ov.width, ov.height);
          const res = handLandmarker.detectForVideo(vid, performance.now());
          if (res.landmarks && res.landmarks[0]) {
            const lm = res.landmarks[0];
            octx.fillStyle = '#d4a36a';
            lm.forEach((pt) => { octx.beginPath(); octx.arc(pt.x * ov.width, pt.y * ov.height, 3, 0, Math.PI * 2); octx.fill(); });
            const y = 1 - Math.max(0, Math.min(1, lm[9].y)); // middle MCP height
            const cutoff = 220 * Math.pow(18000 / 220, y);
            setFilterCutoff(cutoff, false);

            // Pinch distance (thumb tip 4 to index tip 8) → reverb wet
            const dx = lm[4].x - lm[8].x;
            const dy = lm[4].y - lm[8].y;
            const dist = Math.min(0.32, Math.hypot(dx, dy));
            setReverbWet((dist / 0.32) * 0.78, false);

            // Fast downward drop gesture
            if (lastHandY - y > 0.28 && state.playing) {
              queueOrApply([{ action: 'drop' }], 'next_bar');
              setHud('hand.gesture', 'Downward Drop Detected → Full Beat on Beat 1', { gesture: 'drop' });
            }
            lastHandY = y;
          }
        }
        requestAnimationFrame(loop);
      };
      requestAnimationFrame(loop);
    } catch (err) {
      status.textContent = `Hand Cam unavailable (${err.message || err}). Use the XY pad above.`;
      handActive = false;
      pip.classList.remove('on');
    }
  }

  // ── Pure-JS Standard MIDI File Type 1 Exporter (.mid) ───────────────────────
  function vlq(n) {
    const out = [n & 0x7f];
    while ((n >>= 7) > 0) out.unshift((n & 0x7f) | 0x80);
    return out;
  }

  function exportMultitrackMidi() {
    const ppq = 480;
    const stepTicks = ppq / 4; // 120 ticks per 16th note
    const bars = 4;
    const keyInfo = KEYS[state.key] || KEYS.Am;
    const tracks = [];

    // Tempo meta track
    const usPerBeat = Math.round(60000000 / state.bpm);
    const tempoTrack = [
      0x00, 0xff, 0x51, 0x03, (usPerBeat >> 16) & 0xff, (usPerBeat >> 8) & 0xff, usPerBeat & 0xff,
      0x00, 0xff, 0x2f, 0x00,
    ];
    tracks.push(tempoTrack);

    state.lanes.forEach((lane) => {
      if (!isLaneAudible(lane)) return;
      const events = [];
      const ch = (lane.ch - 1) & 0x0f;
      for (let b = 0; b < bars; b++) {
        const chordRoot = keyInfo.chordRoots[b % keyInfo.chordRoots.length];
        for (let s = 0; s < 16; s++) {
          const val = lane.steps[s];
          if (!val) continue;
          const tick = (b * 16 + s) * stepTicks;
          let notes = [];
          let dur = stepTicks;
          if (lane.id === 'drums') notes = val === 3 ? [36, 39] : val === 2 ? [36] : [37];
          else if (lane.id === 'bass') { notes = [keyInfo.root + (lane.notes[s] ?? 0)]; dur = stepTicks * 2; }
          else if (lane.id === 'chords') { notes = [chordRoot, chordRoot + 3, chordRoot + 7, chordRoot + 10]; dur = stepTicks * 4; }
          else if (lane.id === 'arp') { notes = [keyInfo.root + 24 + (lane.notes[s] ?? keyInfo.scale[s % keyInfo.scale.length])]; }
          else if (lane.id === 'perc') notes = [val === 2 ? 46 : 42];
          else notes = [60 + lane.patternIdx];
          notes.forEach((n) => {
            events.push({ tick, msg: [0x90 | ch, n & 0x7f, 100] });
            events.push({ tick: tick + dur, msg: [0x80 | ch, n & 0x7f, 0] });
          });
        }
      }
      events.sort((a, b) => a.tick - b.tick);
      const nameBytes = Array.from(lane.name).map((c) => c.charCodeAt(0));
      const tr = [0x00, 0xff, 0x03, nameBytes.length, ...nameBytes];
      let prevTick = 0;
      events.forEach((ev) => {
        const delta = Math.max(0, ev.tick - prevTick);
        prevTick = ev.tick;
        tr.push(...vlq(delta), ...ev.msg);
      });
      tr.push(0x00, 0xff, 0x2f, 0x00);
      tracks.push(tr);
    });

    const bytes = [
      0x4d, 0x54, 0x68, 0x64, 0x00, 0x00, 0x00, 0x06,
      0x00, 0x01,
      (tracks.length >> 8) & 0xff, tracks.length & 0xff,
      (ppq >> 8) & 0xff, ppq & 0xff,
    ];
    tracks.forEach((tr) => {
      const len = tr.length;
      bytes.push(0x4d, 0x54, 0x72, 0x6b, (len >> 24) & 0xff, (len >> 16) & 0xff, (len >> 8) & 0xff, len & 0xff, ...tr);
    });

    const blob = new Blob([new Uint8Array(bytes)], { type: 'audio/midi' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `Voxa_3D_Composer_${state.genre}_${state.bpm}bpm_${state.key}.mid`;
    a.click();
    setHud('export.midi', `Exported ${tracks.length - 1}-track DAW MIDI (.mid)`, { bpm: state.bpm, key: state.key, bars });
  }

  // ── Live Jam Recorder ───────────────────────────────────────────────────────
  function toggleRecordJam() {
    const btn = document.getElementById('btn-record-jam');
    ensureAudio();
    if (mediaRecorder && mediaRecorder.state === 'recording') {
      mediaRecorder.stop();
      btn.classList.remove('rec');
      btn.textContent = 'Record Jam';
      return;
    }
    if (!state.playing) togglePlay(true);
    recChunks = [];
    mediaRecorder = new MediaRecorder(recordDest.stream);
    mediaRecorder.ondataavailable = (e) => { if (e.data.size > 0) recChunks.push(e.data); };
    mediaRecorder.onstop = () => {
      const blob = new Blob(recChunks, { type: mediaRecorder.mimeType || 'audio/webm' });
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = `Voxa_3D_Jam_${state.genre}_${state.bpm}bpm.webm`;
      a.click();
      setHud('export.jam', 'Live jam recording saved!', { bytes: blob.size });
    };
    mediaRecorder.start();
    btn.classList.add('rec');
    btn.textContent = '● Stop & Save Jam';
  }

  // ── UI Rendering & Event Binding ────────────────────────────────────────────
  function renderLanes() {
    const list = document.getElementById('lane-list');
    list.innerHTML = '';
    state.lanes.forEach((lane) => {
      const def = LANE_DEFS.find((d) => d.id === lane.id);
      const row = document.createElement('div');
      row.className = 'lane-row' + (!isLaneAudible(lane) ? ' muted' : '');
      row.dataset.lane = lane.id;

      const patOpts = def.patterns.map((p, i) => `<option value="${i}"${i === lane.patternIdx ? ' selected' : ''}>${p.label}</option>`).join('');
      const padsHtml = lane.steps.map((v, idx) => {
        const beat = idx % 4 === 0 ? ' beat' : '';
        const on = v ? ' on' : '';
        const bg = v ? ` style="background:${lane.color}"` : '';
        return `<button type="button" class="step-pad${beat}${on}" data-step="${idx}"${bg} aria-label="${lane.name} step ${idx + 1}"></button>`;
      }).join('');

      row.innerHTML = `
        <div class="lane-meta">
          <div class="lane-top">
            <span class="lane-swatch" style="background:${lane.color}"></span>
            <span class="lane-name">${lane.name}</span>
            <span class="lane-ch">CH ${lane.ch}</span>
          </div>
          <div class="lane-btns">
            <button type="button" class="mini-btn${lane.active ? ' on' : ''}" data-act="toggle">${lane.active ? 'ON' : 'OFF'}</button>
            <button type="button" class="mini-btn solo${lane.solo ? ' on' : ''}" data-act="solo">S</button>
            <select class="lane-pat" aria-label="${lane.name} pattern">${patOpts}</select>
          </div>
        </div>
        <div class="steps-grid">${padsHtml}</div>
        <div class="lane-right">
          <input type="range" class="lane-vol" min="0" max="1" step="0.02" value="${lane.volume}" aria-label="${lane.name} volume">
          <label class="stem-lbl${lane.stemBuffer ? ' loaded' : ''}" title="Load a WAV/MP3 stem onto this lane">
            ${lane.stemName ? lane.stemName : '+ Stem'}
            <input type="file" accept="audio/*" hidden>
          </label>
        </div>
      `;

      row.querySelector('[data-act="toggle"]').addEventListener('click', () => {
        ensureAudio();
        if (!isLaneAudible(lane)) {
          lane.active = true;
          state.lanes.forEach((x) => { x.solo = false; });
        } else {
          lane.active = !lane.active;
        }
        renderLanes();
      });
      row.querySelector('[data-act="solo"]').addEventListener('click', () => {
        ensureAudio();
        lane.solo = !lane.solo;
        if (lane.solo) lane.active = true;
        renderLanes();
      });
      row.querySelector('.lane-pat').addEventListener('change', (e) => {
        ensureAudio();
        setLanePattern(lane, Number(e.target.value));
        lane.active = true;
        state.lanes.forEach((x) => { x.solo = false; });
        if (lane.timbre === 'piano') ensureSalamanderLoaded();
        renderLanes();
      });
      row.querySelectorAll('.step-pad').forEach((pad) => {
        pad.addEventListener('click', () => {
          ensureAudio();
          const s = Number(pad.dataset.step);
          if (lane.id === 'drums') lane.steps[s] = lane.steps[s] ? 0 : (s % 4 === 0 ? 2 : 3);
          else lane.steps[s] = lane.steps[s] ? 0 : 1;
          if (lane.steps[s]) {
            lane.active = true;
            state.lanes.forEach((x) => { x.solo = false; });
          }
          renderLanes();
        });
      });
      row.querySelector('.lane-vol').addEventListener('input', (e) => {
        lane.volume = Number(e.target.value);
      });
      row.querySelector('input[type="file"]').addEventListener('change', async (e) => {
        const file = e.target.files?.[0];
        if (!file) return;
        ensureAudio();
        const buf = await actx.decodeAudioData(await file.arrayBuffer());
        lane.stemBuffer = buf;
        lane.stemName = file.name.slice(0, 14);
        lane.active = true;
        renderLanes();
        setHud('stem.loaded', `Loaded audio stem "${file.name}" on ${lane.name}`, { duration: buf.duration.toFixed(1) + 's' });
      });

      list.appendChild(row);
    });
  }

  function highlightStep(stepIdx, barIdx) {
    const beat = Math.floor(stepIdx / 4) + 1;
    document.getElementById('clock-pos').textContent = `BAR ${(barIdx % 16) + 1} · BEAT ${beat}`;
    document.querySelectorAll('.step-pad.now').forEach((el) => el.classList.remove('now'));
    document.querySelectorAll(`.step-pad[data-step="${stepIdx}"]`).forEach((el) => el.classList.add('now'));
  }

  function updateClockMeta() {
    document.getElementById('clock-meta').textContent = `${state.bpm} BPM · ${state.key}`;
  }

  function updateQueueBadge() {
    const el = document.getElementById('clock-queue');
    el.classList.toggle('on', state.queuedActions.length > 0);
  }

  function updateXYReadout() {
    const fStr = state.filterCutoff >= 1000 ? (state.filterCutoff / 1000).toFixed(1) + ' kHz' : state.filterCutoff + ' Hz';
    document.getElementById('read-filter').textContent = `FILTER: ${fStr}`;
    document.getElementById('read-reverb').textContent = `SPACE: ${Math.round(state.reverbWet * 100)}%`;
  }

  function syncXYDot() {
    const nx = Math.max(0, Math.min(1, state.reverbWet / 0.85));
    const ny = 1 - Math.max(0, Math.min(1, Math.log(state.filterCutoff / 220) / Math.log(18000 / 220)));
    document.getElementById('xy-dot').style.left = `${nx * 100}%`;
    document.getElementById('xy-dot').style.top = `${ny * 100}%`;
    document.getElementById('xy-y').style.left = `${nx * 100}%`;
    document.getElementById('xy-x').style.top = `${ny * 100}%`;
  }

  function initXYPad() {
    const pad = document.getElementById('xy-pad');
    let dragging = false;
    const apply = (clientX, clientY) => {
      const r = pad.getBoundingClientRect();
      const nx = Math.max(0, Math.min(1, (clientX - r.left) / r.width));
      const ny = Math.max(0, Math.min(1, 1 - (clientY - r.top) / r.height));
      setReverbWet(nx * 0.85);
      setFilterCutoff(220 * Math.pow(18000 / 220, ny));
    };
    pad.addEventListener('pointerdown', (e) => { dragging = true; pad.setPointerCapture(e.pointerId); apply(e.clientX, e.clientY); });
    pad.addEventListener('pointermove', (e) => { if (dragging) apply(e.clientX, e.clientY); });
    pad.addEventListener('pointerup', () => { dragging = false; });
    syncXYDot();
    updateXYReadout();
  }

  // ── Boot ────────────────────────────────────────────────────────────────────
  document.addEventListener('DOMContentLoaded', () => {
    applyGenrePreset('deep_house');
    init3DStage();
    initXYPad();
    initWebMIDI();

    document.getElementById('btn-play').addEventListener('click', () => togglePlay());
    document.getElementById('bpm-input').addEventListener('change', (e) => {
      state.bpm = Math.max(85, Math.min(155, Number(e.target.value) || 123));
      updateClockMeta();
    });
    document.getElementById('key-select').addEventListener('change', (e) => {
      state.key = e.target.value;
      updateClockMeta();
    });
    document.getElementById('btn-breakdown').addEventListener('click', () => queueOrApply([{ action: 'breakdown', bars: 4 }], 'next_bar'));
    document.getElementById('btn-drop').addEventListener('click', () => queueOrApply([{ action: 'drop' }], 'next_bar'));

    document.querySelectorAll('#genre-pills [data-genre]').forEach((b) => {
      b.addEventListener('click', () => queueOrApply([{ action: 'set_genre', genre: b.dataset.genre }], state.playing ? 'next_bar' : 'immediate'));
    });

    document.querySelectorAll('.world-btn[data-world]').forEach((b) => {
      b.addEventListener('click', () => setWorld(b.dataset.world));
    });

    document.getElementById('btn-fullscreen').addEventListener('click', () => {
      const wrap = document.getElementById('stage-wrap');
      if (document.fullscreenElement) document.exitFullscreen();
      else wrap.requestFullscreen?.();
    });

    document.getElementById('cmd-form').addEventListener('submit', (e) => {
      e.preventDefault();
      const inp = document.getElementById('cmd-input');
      if (inp.value.trim()) {
        submitCue(inp.value.trim());
        inp.value = '';
      }
    });

    document.querySelectorAll('.cue-chip').forEach((chip) => {
      chip.addEventListener('click', () => {
        ensureAudio();
        submitCue(chip.dataset.cue);
      });
    });
    ['touchstart', 'pointerdown'].forEach((ev) => {
      window.addEventListener(ev, () => { if (actx && actx.state !== 'running') unlockAudio(); }, { passive: true });
    });

    const puck = document.getElementById('ptt-puck');
    puck.addEventListener('pointerdown', (e) => { e.preventDefault(); startListening(); });
    puck.addEventListener('pointerup', stopListening);
    puck.addEventListener('pointercancel', stopListening);

    window.addEventListener('keydown', (e) => {
      if (e.target.matches('input, textarea, select')) return;
      if (e.code === 'Space' && !e.repeat) { e.preventDefault(); startListening(); }
      if (e.key === 'f' || e.key === 'F') {
        const wrap = document.getElementById('stage-wrap');
        if (document.fullscreenElement) document.exitFullscreen();
        else wrap.requestFullscreen?.();
      }
    });
    window.addEventListener('keyup', (e) => {
      if (e.code === 'Space') stopListening();
    });

    document.getElementById('btn-hand-cam').addEventListener('click', toggleHandCam);
    document.getElementById('btn-export-midi').addEventListener('click', exportMultitrackMidi);
    document.getElementById('btn-record-jam').addEventListener('click', toggleRecordJam);
  });
})();
