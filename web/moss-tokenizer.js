// SentencePiece tokenizer for the MOSS-TTS-Nano text model, with no dependencies. It is a classic
// script: a worker loads it with importScripts() (it sets self.MossTokenizer) and Node can
// require() it. Usage: MossTokenizer.fromBytes(modelBytes).encode(text) -> array of token ids.
//
// This is an original implementation written from the public SentencePiece model format and
// algorithms (an Apache-2.0 project), licensed Apache-2.0 like the rest of this repository. No
// code was copied from any other tokenizer library or from any unlicensed repository.
//
// What it implements, which is what the MOSS tokenizer.model needs (a BPE model):
//  - the protobuf ModelProto, read by hand: pieces (text, score, type), trainer_spec (model
//    type, byte_fallback) and normalizer_spec (precompiled charsmap, dummy prefix, whitespace);
//  - the normalizer: the precompiled charsmap (a Darts double-array trie over UTF-8 bytes, with
//    the NFKC-like rules of "nmt_nfkc"), longest-match, then whitespace removal and the
//    dummy prefix, with spaces written as U+2581;
//  - user-defined symbols such as <|im_start|>, which pass through normalization untouched and
//    are never split or merged;
//  - BPE segmentation: repeatedly merge the adjacent pair whose merged piece has the best score
//    (ties go to the left-most pair);
//  - byte fallback: a character outside the vocabulary becomes one <0xNN> piece per UTF-8 byte
//    (or the unknown piece when the model has no byte fallback).
// Other model types (unigram, word, char) are not supported and are refused at load time.
(function (root) {
  'use strict';

  // ---- UTF-8 ------------------------------------------------------------------------------

  /** UTF-8 bytes of a string; a lone surrogate becomes U+FFFD, as it would after decoding. */
  function utf8Encode(str) {
    const n = str.length;
    const out = new Uint8Array(n * 3);
    let o = 0;
    for (let i = 0; i < n; i++) {
      let c = str.charCodeAt(i);
      if (c < 0x80) { out[o++] = c; continue; }
      if (c < 0x800) { out[o++] = 0xC0 | (c >> 6); out[o++] = 0x80 | (c & 63); continue; }
      if (c >= 0xD800 && c < 0xE000) {
        const d = i + 1 < n ? str.charCodeAt(i + 1) : 0;
        if (c < 0xDC00 && d >= 0xDC00 && d < 0xE000) {
          const cp = 0x10000 + ((c - 0xD800) << 10) + (d - 0xDC00);
          i++;
          out[o++] = 0xF0 | (cp >> 18); out[o++] = 0x80 | ((cp >> 12) & 63);
          out[o++] = 0x80 | ((cp >> 6) & 63); out[o++] = 0x80 | (cp & 63);
          continue;
        }
        c = 0xFFFD;
      }
      out[o++] = 0xE0 | (c >> 12); out[o++] = 0x80 | ((c >> 6) & 63); out[o++] = 0x80 | (c & 63);
    }
    return out.subarray(0, o);
  }

  /** String from UTF-8 bytes (valid input only; anything malformed becomes U+FFFD). */
  function utf8Decode(bytes, start, end) {
    const units = [];
    let parts = '';
    let i = start;
    while (i < end) {
      const b = bytes[i];
      let cp = 0xFFFD, len = 1;
      if (b < 0x80) cp = b;
      else if (b >= 0xC2 && b < 0xE0 && i + 1 < end && (bytes[i + 1] & 0xC0) === 0x80) {
        cp = ((b & 31) << 6) | (bytes[i + 1] & 63); len = 2;
      } else if (b >= 0xE0 && b < 0xF0 && i + 2 < end && (bytes[i + 1] & 0xC0) === 0x80 && (bytes[i + 2] & 0xC0) === 0x80) {
        cp = ((b & 15) << 12) | ((bytes[i + 1] & 63) << 6) | (bytes[i + 2] & 63); len = 3;
        if (cp < 0x800 || (cp >= 0xD800 && cp < 0xE000)) { cp = 0xFFFD; len = 1; }
      } else if (b >= 0xF0 && b < 0xF5 && i + 3 < end && (bytes[i + 1] & 0xC0) === 0x80 &&
                 (bytes[i + 2] & 0xC0) === 0x80 && (bytes[i + 3] & 0xC0) === 0x80) {
        cp = ((b & 7) << 18) | ((bytes[i + 1] & 63) << 12) | ((bytes[i + 2] & 63) << 6) | (bytes[i + 3] & 63); len = 4;
        if (cp < 0x10000 || cp > 0x10FFFF) { cp = 0xFFFD; len = 1; }
      }
      i += len;
      if (cp >= 0x10000) { cp -= 0x10000; units.push(0xD800 + (cp >> 10), 0xDC00 + (cp & 1023)); }
      else units.push(cp);
      if (units.length >= 8192) { parts += String.fromCharCode.apply(null, units); units.length = 0; }
    }
    return parts + String.fromCharCode.apply(null, units);
  }

  // ---- protobuf reading ---------------------------------------------------------------------

  /** Calls onField(fieldNumber, wireType, value, start, end) for each field of a message. For
   *  wire type 2 (bytes) start and end delimit the payload in `buf`; for 0 and 5 the value is
   *  the varint or the 32-bit word. */
  function readMessage(buf, start, end, onField) {
    const view = new DataView(buf.buffer, buf.byteOffset, buf.byteLength);
    let p = start;
    function varint() {
      let result = 0, mul = 1;
      for (;;) {
        if (p >= end) throw new Error('MossTokenizer: truncated model file');
        const b = buf[p++];
        result += (b & 127) * mul;
        if (b < 128) return result;
        mul *= 128;
      }
    }
    while (p < end) {
      const tag = varint();
      const field = Math.floor(tag / 8), wire = tag % 8;
      if (wire === 0) onField(field, 0, varint(), 0, 0);
      else if (wire === 2) {
        const len = varint();
        if (p + len > end) throw new Error('MossTokenizer: truncated model file');
        onField(field, 2, 0, p, p + len);
        p += len;
      } else if (wire === 5) { onField(field, 5, view.getUint32(p, true), 0, 0); p += 4; }
      else if (wire === 1) p += 8;
      else throw new Error('MossTokenizer: unsupported protobuf wire type ' + wire);
    }
  }

  const f32 = new DataView(new ArrayBuffer(4));
  function float32(word) { f32.setUint32(0, word, true); return f32.getFloat32(0, true); }

  // SentencePiece piece types
  const NORMAL = 1, UNKNOWN = 2, USER_DEFINED = 4, UNUSED = 5, BYTE = 6;
  const MODEL_BPE = 2;

  function parseModel(bytes) {
    const pieces = [];           // {text, score, type}
    const model = {
      modelType: 1, byteFallback: false, unkId: 0,
      addDummyPrefix: true, removeExtraWhitespaces: true, escapeWhitespaces: true,
      charsmap: null,
    };
    readMessage(bytes, 0, bytes.length, (field, wire, value, s, e) => {
      if (field === 1 && wire === 2) {
        const piece = { text: '', score: 0, type: NORMAL };
        readMessage(bytes, s, e, (f, w, v, ps, pe) => {
          if (f === 1 && w === 2) piece.text = utf8Decode(bytes, ps, pe);
          else if (f === 2 && w === 5) piece.score = float32(v);
          else if (f === 3 && w === 0) piece.type = v;
        });
        pieces.push(piece);
      } else if (field === 2 && wire === 2) {            // trainer_spec
        readMessage(bytes, s, e, (f, w, v) => {
          if (f === 3 && w === 0) model.modelType = v;
          else if (f === 35 && w === 0) model.byteFallback = v !== 0;
          else if (f === 40 && w === 0) model.unkId = v;
        });
      } else if (field === 3 && wire === 2) {            // normalizer_spec
        readMessage(bytes, s, e, (f, w, v, ps, pe) => {
          if (f === 2 && w === 2) model.charsmap = bytes.slice(ps, pe);
          else if (f === 3 && w === 0) model.addDummyPrefix = v !== 0;
          else if (f === 4 && w === 0) model.removeExtraWhitespaces = v !== 0;
          else if (f === 5 && w === 0) model.escapeWhitespaces = v !== 0;
        });
      }
    });
    model.pieces = pieces;
    return model;
  }

  // ---- normalizer -----------------------------------------------------------------------------

  /** The precompiled charsmap: [uint32 trie size][Darts double array][NUL-separated strings]. */
  function parseCharsmap(blob) {
    if (!blob || blob.length < 4) return null;
    const view = new DataView(blob.buffer, blob.byteOffset, blob.byteLength);
    const trieBytes = view.getUint32(0, true);
    if (4 + trieBytes > blob.length || trieBytes % 4) throw new Error('MossTokenizer: bad charsmap');
    const units = new Uint32Array(trieBytes / 4);
    for (let i = 0; i < units.length; i++) units[i] = view.getUint32(4 + i * 4, true);
    return { units, strings: blob.subarray(4 + trieBytes) };
  }

  const SPACE_SYMBOL = [0xE2, 0x96, 0x81];   // U+2581 LOWER ONE EIGHTH BLOCK

  function makeNormalizer(model, userSymbols) {
    const charsmap = parseCharsmap(model.charsmap);
    const units = charsmap ? charsmap.units : null;
    const strings = charsmap ? charsmap.strings : null;
    const escape = model.escapeWhitespaces, removeExtra = model.removeExtraWhitespaces;

    // Result of prefix(): the replacement is src[start, start + len) and covers `consumed` bytes.
    let rSrc = null, rStart = 0, rLen = 0, rConsumed = 0;

    // Longest user-defined symbol (as UTF-8) at the position, by first byte then length.
    const byFirst = new Array(256).fill(null);
    for (const sym of userSymbols) {
      const b = utf8Encode(sym);
      if (!b.length) continue;
      (byFirst[b[0]] = byFirst[b[0]] || []).push(b);
    }
    for (const list of byFirst) if (list) list.sort((a, b) => b.length - a.length);

    function prefix(input, pos) {
      const n = input.length;
      const first = input[pos];
      const symbols = byFirst[first];
      if (symbols) {
        for (let k = 0; k < symbols.length; k++) {
          const sym = symbols[k];
          if (pos + sym.length > n) continue;
          let j = 1;
          while (j < sym.length && input[pos + j] === sym[j]) j++;
          if (j === sym.length) { rSrc = input; rStart = pos; rLen = rConsumed = sym.length; return; }
        }
      }
      let longest = 0, value = 0;
      if (units) {
        let node = 0;
        node ^= (units[node] >>> 10) << ((units[node] & 0x200) >>> 6);
        for (let i = pos; i < n; i++) {
          const k = input[i];
          node ^= k;
          const unit = units[node];
          if (unit === undefined || (unit & 0x800000FF) >>> 0 !== k) break;
          node ^= (unit >>> 10) << ((unit & 0x200) >>> 6);
          if ((unit >>> 8) & 1) {
            longest = i - pos + 1;
            value = units[node] & 0x7FFFFFFF;
          }
        }
      }
      if (longest === 0) {
        // No rule: keep the character as it is (the input is valid UTF-8 by construction).
        const len = first < 0x80 ? 1 : first < 0xE0 ? 2 : first < 0xF0 ? 3 : 4;
        rSrc = input; rStart = pos; rLen = rConsumed = Math.min(len, n - pos);
      } else {
        let end = value;
        while (end < strings.length && strings[end] !== 0) end++;
        rSrc = strings; rStart = value; rLen = end - value; rConsumed = longest;
      }
    }

    /** Normalized UTF-8 bytes of the input bytes. */
    return function normalize(input) {
      const n = input.length;
      let pos = 0;
      if (removeExtra) {
        while (pos < n) {
          prefix(input, pos);
          if (!(rLen === 1 && rSrc[rStart] === 0x20)) break;
          pos += rConsumed;
        }
      }
      if (pos >= n) return new Uint8Array(0);
      let out = new Uint8Array(Math.max(64, (n - pos) * 2 + 8));
      let o = 0;
      function ensure(extra) {
        if (o + extra > out.length) {
          const bigger = new Uint8Array(Math.max(out.length * 2, o + extra));
          bigger.set(out.subarray(0, o));
          out = bigger;
        }
      }
      if (model.addDummyPrefix) {
        if (escape) { out[o++] = SPACE_SYMBOL[0]; out[o++] = SPACE_SYMBOL[1]; out[o++] = SPACE_SYMBOL[2]; }
        else out[o++] = 0x20;
      }
      let prevSpace = removeExtra;
      while (pos < n) {
        prefix(input, pos);
        const src = rSrc;
        let s = rStart;
        const e = rStart + rLen;
        pos += rConsumed;
        if (prevSpace) while (s < e && src[s] === 0x20) s++;
        if (s < e) {
          ensure((e - s) * 3);
          for (let i = s; i < e; i++) {
            const b = src[i];
            if (escape && b === 0x20) { out[o++] = SPACE_SYMBOL[0]; out[o++] = SPACE_SYMBOL[1]; out[o++] = SPACE_SYMBOL[2]; }
            else out[o++] = b;
          }
          prevSpace = src[e - 1] === 0x20;
        }
        if (!removeExtra) prevSpace = false;
      }
      if (removeExtra) {
        if (escape) {
          while (o >= 3 && out[o - 3] === SPACE_SYMBOL[0] && out[o - 2] === SPACE_SYMBOL[1] && out[o - 1] === SPACE_SYMBOL[2]) o -= 3;
        } else {
          while (o > 0 && out[o - 1] === 0x20) o--;
        }
      }
      return out.subarray(0, o);
    };
  }

  // ---- BPE ------------------------------------------------------------------------------------

  /** Binary max-heap of merge candidates: best score first, then the left-most pair. */
  function Heap() { this.items = []; }
  function before(a, b) { return a.score > b.score || (a.score === b.score && a.left < b.left); }
  Heap.prototype.push = function (item) {
    const items = this.items;
    let i = items.length;
    items.push(item);
    while (i > 0) {
      const parent = (i - 1) >> 1;
      if (!before(item, items[parent])) break;
      items[i] = items[parent];
      i = parent;
    }
    items[i] = item;
  };
  Heap.prototype.pop = function () {
    const items = this.items;
    const top = items[0];
    const last = items.pop();
    const n = items.length;
    if (n > 0) {
      let i = 0;
      for (;;) {
        let child = 2 * i + 1;
        if (child >= n) break;
        if (child + 1 < n && before(items[child + 1], items[child])) child++;
        if (!before(items[child], last)) break;
        items[i] = items[child];
        i = child;
      }
      items[i] = last;
    }
    return top;
  };

  function Tokenizer(model) {
    if (model.modelType !== MODEL_BPE) {
      throw new Error('MossTokenizer: only BPE SentencePiece models are supported (model_type ' + model.modelType + ')');
    }
    const pieces = model.pieces;
    this.vocabSize = pieces.length;
    this._ids = new Map();        // piece text -> id, for pieces that can be produced by merging
    this._scores = new Float64Array(pieces.length);
    this._byteIds = new Int32Array(256).fill(-1);
    this._unkId = model.unkId;
    this._byteFallback = model.byteFallback;
    const userSymbols = [];
    for (let id = 0; id < pieces.length; id++) {
      const p = pieces[id];
      this._scores[id] = p.score;
      if (p.type === NORMAL || p.type === USER_DEFINED || p.type === UNUSED) {
        if (!this._ids.has(p.text)) this._ids.set(p.text, id);
        if (p.type === USER_DEFINED) userSymbols.push(p.text);
      } else if (p.type === BYTE) {
        const m = /^<0x([0-9A-Fa-f]{2})>$/.exec(p.text);
        if (m) this._byteIds[parseInt(m[1], 16)] = id;
      }
    }
    this._userSymbols = userSymbols.sort((a, b) => b.length - a.length);
    this._firstChars = new Set(userSymbols.map(s => s.charCodeAt(0)));
    this._normalize = makeNormalizer(model, userSymbols);
  }

  /** Token ids of the text, the same as SentencePieceProcessor.encode(text, out_type=int). */
  Tokenizer.prototype.encode = function (text) {
    text = String(text);
    if (!text) return [];
    const normalized = this._normalize(utf8Encode(text));
    if (!normalized.length) return [];
    const s = utf8Decode(normalized, 0, normalized.length);
    const ids = this._ids, scores = this._scores;

    // Starting symbols: one per character, except that a user-defined symbol is one symbol.
    const start = [], end = [], frozen = [];
    const userSymbols = this._userSymbols, firstChars = this._firstChars;
    const n = s.length;
    for (let i = 0; i < n;) {
      let len = 0;
      if (firstChars.has(s.charCodeAt(i))) {
        for (let k = 0; k < userSymbols.length; k++) {
          if (s.startsWith(userSymbols[k], i)) { len = userSymbols[k].length; break; }
        }
      }
      const isUser = len > 0;
      if (!isUser) {
        const c = s.charCodeAt(i);
        len = c >= 0xD800 && c < 0xDC00 && i + 1 < n ? 2 : 1;
      }
      start.push(i); end.push(i + len); frozen.push(isUser);
      i += len;
    }
    const count = start.length;
    const prev = new Int32Array(count), next = new Int32Array(count);
    for (let i = 0; i < count; i++) { prev[i] = i - 1; next[i] = i + 1 < count ? i + 1 : -1; }

    const heap = new Heap();
    const addPair = (left, right) => {
      if (left < 0 || right < 0 || frozen[left] || frozen[right]) return;
      const id = ids.get(s.substring(start[left], end[right]));
      if (id === undefined) return;
      heap.push({ left, right, score: scores[id], size: end[right] - start[left] });
    };
    for (let i = 1; i < count; i++) addPair(i - 1, i);

    while (heap.items.length) {
      const top = heap.pop();
      const l = top.left, r = top.right;
      // Skip a candidate whose symbols were merged into something else in the meantime.
      if (end[l] === start[l] || end[r] === start[r] || end[l] - start[l] + end[r] - start[r] !== top.size) continue;
      end[l] = end[r];
      next[l] = next[r];
      if (next[r] >= 0) prev[next[r]] = l;
      end[r] = start[r];
      addPair(prev[l], l);
      addPair(l, next[l]);
    }

    const out = [];
    for (let i = 0; i >= 0; i = next[i]) {
      const piece = s.substring(start[i], end[i]);
      const id = ids.get(piece);
      if (id !== undefined) { out.push(id); continue; }
      if (!this._byteFallback) { out.push(this._unkId); continue; }
      const bytes = utf8Encode(piece);
      for (let k = 0; k < bytes.length; k++) {
        const b = this._byteIds[bytes[k]];
        out.push(b >= 0 ? b : this._unkId);
      }
    }
    return out;
  };

  const api = {
    /** A tokenizer from the bytes of a SentencePiece .model file (Uint8Array or ArrayBuffer). */
    fromBytes(data) {
      let bytes;
      if (data instanceof Uint8Array) bytes = data;
      else if (ArrayBuffer.isView(data)) bytes = new Uint8Array(data.buffer, data.byteOffset, data.byteLength);
      else if (data && typeof data.byteLength === 'number') bytes = new Uint8Array(data);
      else throw new TypeError('MossTokenizer.fromBytes needs a Uint8Array or an ArrayBuffer');
      return new Tokenizer(parseModel(bytes));
    },
  };
  if (typeof module === 'object' && module.exports) module.exports = api; else root.MossTokenizer = api;
})(typeof self !== 'undefined' ? self : globalThis);
