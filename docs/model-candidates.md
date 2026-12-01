# On-device model candidates

A running log of the speech models we have tested for Voxa, what we measured, and what it would take to ship each one.
The point is to test several, decide together, and then do the integration work for the chosen ones in one batch.

Last updated: 2026-12-01. Measured numbers are ours, from a 4-core cloud VM (no GPU) unless a row says "author". Quality was
checked with speech recognition (Whisper large-v3-turbo) and pitch measurements; **nobody has yet judged the sound by ear for
the models marked "ears pending"**.

## At a glance

| Model | Status | Languages | Size to ship | Speed (ours) | Licence | Port effort | Verdict |
|---|---|---|---|---|---|---|---|
| **nano-edge-tts v2.3** | **Candidate: first in line** | English | 57 MB all-in (13 MB model); fewer voices = less | 55–71× real time on ONE CPU thread | Apache-2.0 (check espeak-derived table) | Medium: JS front end + ONNX graphs | Best fit for phones; ears pending |
| VelvetVoice | Watch | English | ~278 MB model + codec; +234 MB optional text cleaner | 5–9× (10–13 s text), 3–5× short | Weights CC-BY-4.0, code Apache-2.0 | High: PyTorch only, new codec | Interesting features (voice from text, cloning); too new and heavy |
| Libra TTS | Shelved | 16 (incl. Arabic, Hindi, Urdu) | 1.74 GB (fp32 ONNX) | 0.45× real time | Apache-2.0 | High and too big | Good plain-text quality; digits in Arabic still garbled |
| ZONOS3 Mini | **Shipped** (desktop, WebGPU) + Zyphra Studio | 44 | ~0.92 GB, downloaded from Hugging Face | Real GPU needed | MIT engine/studio, Apache-2.0 weights | Done | Live at /studio |
| Qwen-Audio-3.1-Realtime | Rejected for on-device | many | none (hosted only) | n/a | Hosted service, no weights | n/a | Cannot run on a device; pricing unverified |

## How we test (so results compare)

- **Text set:** (1) `Hello there. This is a test of the voice.` (2) `Your appointment is on Thursday, March 14th at 3:30 p.m. The total is $1,250.50, and you can call 555-0142.` (3) `Voxa turns your words into speech right in your browser. Nothing is uploaded, so it works offline once the voice has loaded, and it costs nothing to use.` (4) hard words: `The boy heard noise from the voices and the vices.` (5) symbols: `For x in [-3, 5), |2x - 1/2| <= 10.5 when x is not 0.` For Arabic: a year, an amount (`15,000`), a phone number, a time (`3:45`) and a percentage.
- **Words:** transcribe with Whisper large-v3-turbo and compare with the text (Whisper writes "ten" as "10", so normalise numbers before scoring).
- **Voice character:** median pitch (pYIN) per voice; a quality estimate (torchaudio SQUIM) to rank presets.
- **Speed:** audio seconds divided by compute seconds, after one warm-up call, on the stated hardware. Say how many threads.
- **Before shipping:** a listening test against our current voices for that language, and a phone-memory check (the browser reloads the page if a model runs out of memory).
- **Licence:** weights, code, every dependency's model, and the *data* the front end ships. Record attribution requirements (CC-BY needs credit) and anything unclear.

## nano-edge-tts-standalone v2.3 (candidate)

- **Source:** https://huggingface.co/drmhse/nano-edge-tts-standalone (author drmhse; Hacker News "Show HN" 50691042). Created 2026-11-20; v2.3 updated 2026-11-28. Has a paper, training chain, logs and benchmarks in the repo.
- **What it is:** Kokoro-82M distilled to 3.27M learned parameters. Keeps Kokoro's 28 English voices (`af_*`, `am_*`, `bf_*`, `bm_*`) and its text front end, with new text, mapper and renderer networks; no neural network runs at audio rate.
- **Size:** model graphs 18 MB ONNX (decoder 11.2, text encoder 6.2, text frames 0.4); front end 17 MB (lexicons, espeak table, tagger, G2P); voices 14.6 MB (28 voices, one file). Whole ONNX package downloaded in our test: 57 MB. Weights alone: 13 MB.
- **Licence:** Apache-2.0 (model, code; `frontend/g2p.LICENSE` is Apache-2.0). Voices are Kokoro's (Apache-2.0). **To review:** the front end ships a table of espeak-ng pronunciations for about 167k words, produced by running espeak-ng (GPL); the author licenses the package Apache-2.0.
- **Author's numbers:** real-time factor 0.0045 with ONNX Runtime on one Apple-silicon laptop thread (31× faster than Kokoro's PyTorch); peak memory 0.60 GB; leaderboard word error 0.69% (Kokoro 0.66%); UTMOS 4.465 (Kokoro 4.51); hard target words said 78.9% (Kokoro 81.8%).
- **Our results (ONNX Runtime, 1 thread, 4-core VM):** 55–71× real time (3 s of speech in about 0.047 s; 10 s in about 0.16 s). The first British-voice call took about 1 s (lexicon load). Whisper heard all four preset voices say the plain sentence word for word; the hard-word sentence ("boy", "noise", "voices", "vices") came out right; the date, time and price in sentence 2 were right; the phone number lost a digit (`555-0142` heard as 555142); the maths sentence lost most of its symbols (no neural text cleaner). Pitch: af_heart 208 Hz, bf_emma 190, bm_george 147, am_michael 120. **Ears pending.**
- **Integration plan:** run `onnx/text_encoder`, `text_frames`, `decoder` in onnxruntime-web (we already ship it for Hojo) inside a worker, following the `WorkerEngine` pattern in `web/lite.js`. Port `nano_frontend.py` to JavaScript (tokenizer, tagger and G2P graphs as ONNX, lexicons, number reading), and the noise and creak generation (a low-passed random curve, an FFT). Offer a subset of voices first to keep the download small; streaming blocks are supported by the model (first block about 12 ms). Estimated effort: medium, similar to Hojo's text front end.
- **Risks:** English only; one author; two weeks old and already on v2.3; the espeak-derived table above.
- **Next:** listening test against Kale, Phonon, Hojo and Kokoro; then scope the port.

## VelvetVoice (watch)

- **Source:** https://github.com/ysharma3501/VelvetVoice, weights https://huggingface.co/YatharthS/VelvetVoice. Created 2026-11-28 (very new).
- **Announcement:** https://x.com/Yatharth3501/status/2127516063969452245 (the author's post; X does not show its text to our tools, so we did not read it; the repo and model card are the sources for everything below).
- **What it is:** English, one-step flow matching, built on Kyutai's Pocket-TTS with the MioCodec codec (MIT) and Vocos. Two sizes ("small" 278 MB, "mini" 151 MB PyTorch files). 27 preset voices, cloning from at least 3 seconds, a voice made from a text description (emotion, pitch, gender, speed), and an optional 234 MB text cleaner (GGUF, runs on llama.cpp) for maths and symbols. Streaming supported.
- **Licence:** weights CC-BY-4.0 (credit required), code Apache-2.0; dependencies MIT or Apache-2.0 (Pocket-TTS CC-BY-4.0). **Unclear:** where the 27 preset voices come from (several names look like real people); we avoided those in the Voice Check episode.
- **Our results (small, CPU, 4 cores):** 5–9× real time on 10–13 second passages, 3–5× on short ones. Plain sentences word-perfect; a voice described as "calm, deep, older male" came out male (114 Hz) against 216 Hz for a female preset; a clone of a 7-second clip kept the pitch; without the text cleaner a price and a phone number were misread; with it a maths sentence was read correctly. Quality estimate across presets: PESQ-like 2.6 to 3.8.
- **Integration:** no browser runtime. Would need the backbone, codec and decoder exported (ONNX or WebGPU) plus a port of the sampling and prompt code; the text cleaner and voice search add more models. High effort.
- **Verdict:** keep watching; revisit when there is an ONNX/browser build or Voxa wants voice design from text.

## Libra TTS (shelved)

- **Source:** https://huggingface.co/Ekam/Libra-TTS (Apache-2.0), 0.3B, 16 languages, 8 voices, 12 styles; distilled from Qwen3-TTS 1.7B. ONNX graphs total 1.74 GB (fp32).
- **Our results:** about 0.45× real time on 4 CPU cores (the card claims 2.4× on a Mac). Plain Arabic, Hindi and English with a date and price were read correctly; Arabic digits (`1998`, `15,000`, a phone number, `3:45`, `25%`) were garbled, so our Arabic digits-to-words step would still be needed.
- **Verdict:** too big and slow for the browser; desktop WebGPU at best. Shelved.

## ZONOS3 Mini and Zyphra's Voice Studio (shipped)

- Live at `/studio` (Fly release v30 and later). Engine MIT, weights Apache-2.0, Studio MIT; vendored in `vendor/zonos3-web` and `vendor/zonos-studio`, weights loaded from Hugging Face (~921 MB).
- **Browser-engine limits found by running the real engine:** no in-browser transcription, no pronunciation lexicon; speech edit needs `speaker_embedding: false`; speaker files and blends need `speaker_mode: "embedding"`. See the notes in `vendor/zonos-studio/SOURCE.txt` and `web/zonos-panel.js`.
- On a software-only WebGPU stand-in the model took about 9 minutes to start and 1 to 3 minutes per line; real GPUs are far faster.

## Rejected or unverified

- **Qwen-Audio-3.1-Realtime** (QwenCloud): hosted only, no open weights, so it cannot run on a device. The "$2.56 per hour" figure in a social post was not confirmed; third-party listings show about $0.80 per million input tokens and $6.40 per million output tokens (unofficial).
- **talkinghead** (photo plus speech to lip-synced video, reported as ~169 MB of models, Core ML and TensorRT) and **Tia** (a tiny voice-agent model): no sources found; unverified. A talking face could suit Shows videos if the project turns out to be real and runs offline.
- **GigaSpeech 3** (Arabic speech corpus, 8.5k hours Egyptian): research and evaluation use only; not usable for a commercial model. See the earlier assessment: record our own data, or license data with commercial rights.

## Batch build checklist (when we choose the next models)

For each chosen model, in one change:

1. `vendor/<name>/` with the files we serve, `LICENSE`, `NOTICE`/third-party notices and a `SOURCE.txt` (upstream URL, commit or tag, build steps, any changes).
2. A worker engine wrapper in `web/lite.js` (the `WorkerEngine` pattern), and its voices in the voice catalogue (`server.py`, `voices.json`), with a phone-memory guard.
3. Dockerfile `COPY`, an allow-listed static file type if new, and a size check of the final image.
4. Tests: a Node test for any new text or audio helpers, a server test for the files, and a browser run with a real generation.
5. Credits and Terms entries (attribution wording as the licence requires), and the Storage page entry so people can see and delete the download.
6. A listening test against existing voices, and a note here with the result.
