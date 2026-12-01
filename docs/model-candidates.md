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
| talkinghead (Ampixa) | Watch: offline / desktop video tool; tested on CPU by us | English, Nepali | 171.7 MB in the browser; 168-173 MB native | Author: 36.5-40 ms/frame native (M4 Pro Core ML, RTX 3050 Ti TensorRT); ~240 ms/frame in a browser; CPU only: 23-30 min for an 8.6 s clip | Apache-2.0 (+ MIT, CC0, CC-BY parts) | Medium: a browser build already exists | Photo + speech to lip-synced video; slow in a browser; needs consent rules |
| Qwen-Audio-Jev (audio judge, not TTS) | Do not ship; evaluation use unclear | Many | Tiny 1.85 GB, full 69.7 GB (bf16) | Not tested by us | Code MIT; **weights CC-BY-NC-SA-4.0 (non-commercial)** | n/a | Scores speech quality, speaker match, synthetic speech; licence blocks commercial use |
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

## talkinghead by Ampixa (watch)

- **Source:** https://github.com/Ampixa/talkinghead (Apache-2.0, last commit 2026-11-30, about 12 MB of code), weights https://huggingface.co/ampixa/talkinghead (created 2026-11-26), demo https://ampixa.com/talkinghead/demo. Team behind sanoTTS (@rifeash, @__ampixa__). **Tested by us on CPU (2026-12-01):** pinned revision 887c7fc, CPU PyTorch, 4-core VM, one of the project's own CC0 example portraits (`face15`) speaking a 3.45 s line made by nano-edge-tts (`bm_george`). Needed `libegl1` installed (the face-detection library requires it). Result: a 852x1280, 25 fps, 87-frame mp4 with AAC audio in **306 s** (about 3.5 s per frame including model loading and the weights download), face found in 87 of 87 frames, jaw opening ranging 0.02 to 0.56, and mouth opening versus speech loudness correlated at 0.42 with the best alignment at **zero lag**. Frames look clean (identity and skin texture kept, mouth visibly opening). Not judged by ear or by a lip-sync benchmark such as SyncNet; no GPU, no browser run.
- **What it is:** one photo plus a speech clip become a lip-synced talking-head video. English and Nepali are the evaluated languages. A distilled, compressed derivative of Ant Group's Ditto, built on Kuaishou's LivePortrait (MIT) with MediaPipe for the face crop; student networks for audio features, motion and rendering. Wants a front-facing, closed-mouth photo of a human face.
- **Size:** 171.7 MB browser download (eight ONNX graphs total 167.9 MB, plus a 3.8 MB face landmarker); 172.9 MB Core ML; 168 MB ONNX for TensorRT; a 248 MB full-quality set.
- **Author's numbers:** render loop 36.5 ms/frame on an M4 Pro (Core ML) and about 40 ms/frame on an RTX 3050 Ti laptop (TensorRT), i.e. 25 fps real time; lip-sync score 4.91 against 5.12 for original Ditto on one Nepali case (a full comparison against Ditto is still pending, and an earlier 7-case gate showed the real-time renderer 0.51 lower). In a browser tab (onnxruntime-web WebGPU, Pyodide for the Python parts, WebCodecs): **about 240 ms/frame on an M4 Pro, not real time**; needs recent desktop Chrome or Edge with WebGPU, WebCodecs and WebAssembly JSPI. CPU only: 23 to 30 minutes for an 8.6 s example on a Ryzen laptop (ours: 306 s for 3.45 s of speech on a 4-core VM).
- **Licence:** Apache-2.0 overall; NOTICE lists LivePortrait, S2G-MDDiffusion and rotary-embedding-torch (MIT), MediaPipe (Apache-2.0), CC0 portraits and CC-BY FLEURS clips; says no CC-BY-NC ConvNeXt weights are shipped. LivePortrait's weights are MIT; HuBERT large is Apache-2.0. **To check:** the Ditto weights it distils from carry no licence tag on Hugging Face; the example videos from CC BY-SA photos are CC BY-SA.
- **Misuse notes (author):** videos carry an "AI-generated" metadata tag, which is easy to strip; no visible or invisible watermark; the author asks that published videos be labelled AI-generated.
- **Fit for Voxa:** a possible desktop feature (a talking host face for Shows videos), not a server feature: a 10-second clip would take about a minute in a browser on an M4-class machine, far longer on weaker hardware, and our servers have no GPU. It animates human faces, so it would not animate a bird mascot such as a wren. Using it needs a consent rule like cloning: only photos of people who agreed, or illustrations we own or that are free to use, with an AI label burned in.
- **Next:** if wanted, run the browser demo on a real GPU machine with a few of our own images and an English line, and time a 10 second clip.

## Qwen-Audio-Jev (audio judge; not a speech generator)

- **Source:** https://github.com/QwenAudio/Qwen-Audio-Jev (MIT code, last commit 2026-12-01), weights https://huggingface.co/FunAudioLLM/Qwen-Audio-3.1-Jev-Tiny and https://huggingface.co/FunAudioLLM/Qwen-Audio-3.1-Jev (both created 2026-11-30). Technical report in the repo (arXiv 2610.21614). **Not run by us.**
- **What it is:** audio plus a question plus an answer space in, a structured decision out, in one forward pass with no text generation. `choice` (pick among options: emotion, language, speaker gender and age, intent), `noul` (probability that a statement is true: same speaker, turn completion, speech activity, overlapping speech, sarcasm, **synthetic speech detection**) and `score` (rate ordered attributes: **overall speech quality**, noise, coloration, discontinuity, loudness, pronunciation, fluency, prosody, intelligibility). The Tiny model can also decide in a stream every 160 ms (speech activity, rolling signal-to-noise).
- **Models:** Jev (about 35B parameters in total, about 3B active; 636M audio encoder; 69.7 GB bf16) and Jev-Tiny (about 0.93B: 160M audio encoder plus Qwen3.5-0.8B; 1.85 GB bf16). The README documents single-GPU inference.
- **Author's numbers (Jev / Tiny):** overall speech quality on NISQA, Pearson 0.816 / 0.806; speaker verification on VoxCeleb1-O 94.2% / 93.2%; audio question answering on MMAU 79.2% / 71.8%; streaming speech activity on AISHELL-4 92.0% (Tiny).
- **Licence: the weights are CC-BY-NC-SA-4.0 (non-commercial, share-alike); only the code is MIT.** We cannot ship it or build a Voxa feature on it, and using it inside a commercial company's testing is at best a grey area. Treat as research-only unless the authors grant a commercial licence.
- **Why it would still be interesting:** an automated judge for our model comparisons (a naturalness or quality score, a check that a clone matches its reference, a synthetic-speech flag). Permissive alternatives exist for the same jobs (for example SQUIM, which we already use, and speaker-embedding models such as SpeechBrain's), so we do not need this one.
- **Next:** none unless the licence changes. If we want an experiment anyway, it would be Tiny on a GPU machine, on our own clips, strictly non-commercial.

## Rejected or unverified

- **Qwen-Audio-3.1-Realtime** (QwenCloud): hosted only, no open weights, so it cannot run on a device. The "$2.56 per hour" figure in a social post was not confirmed; third-party listings show about $0.80 per million input tokens and $6.40 per million output tokens (unofficial).
- **Tia** (a tiny voice-agent model co-designed with hardware, @Prince_Canuma and @Neywalabs): announced as in development; nothing to test yet.
- **GigaSpeech 3** (Arabic speech corpus, 8.5k hours Egyptian): research and evaluation use only; not usable for a commercial model. See the earlier assessment: record our own data, or license data with commercial rights.

## Batch build checklist (when we choose the next models)

For each chosen model, in one change:

1. `vendor/<name>/` with the files we serve, `LICENSE`, `NOTICE`/third-party notices and a `SOURCE.txt` (upstream URL, commit or tag, build steps, any changes).
2. A worker engine wrapper in `web/lite.js` (the `WorkerEngine` pattern), and its voices in the voice catalogue (`server.py`, `voices.json`), with a phone-memory guard.
3. Dockerfile `COPY`, an allow-listed static file type if new, and a size check of the final image.
4. Tests: a Node test for any new text or audio helpers, a server test for the files, and a browser run with a real generation.
5. Credits and Terms entries (attribution wording as the licence requires), and the Storage page entry so people can see and delete the download.
6. A listening test against existing voices, and a note here with the result.
