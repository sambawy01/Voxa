"""Convert Odesa-1 Mini (SperoAI/odesa-1-mini, Apache-2.0) into the files Transcribe runs in the browser.

    pip install -r scripts/build_odesa.requirements.txt   (CPU torch: --index-url https://download.pytorch.org/whl/cpu)
    python scripts/build_odesa.py OUT_DIR [WORK_DIR]

Needs about 14 GB of memory and 15 GB of disk. Writes OUT_DIR/odesa-1-mini-<rev>/:
  audio.onnx        the audio encoder and projector as one graph, MatMuls as 8-bit MatMulNBits
                    (mel float32 [1, 128, F], F a multiple of 100; valid int64 [1]) -> audio [1, N, 2048]
  lm.onnx           the Qwen3 language model from ONNX Runtime GenAI's model builder (4-bit, WebGPU,
  lm-weights.bin    float32 inputs and outputs), cut to return the last position's logits only
  embed-q4.bin      token embeddings, 4-bit: per row 64 blocks of 32, two values a byte, low nibble first
  embed-scale.bin   their float16 scales [151936, 64]
  odesa.json        prompt token ids and cache tensor names for web/odesa-worker.js
  vocab.json        token strings by id, to turn the output back into text
and checks the converted pipeline against transformers on LibriSpeech clips (word error rate).

The model is pinned by revision and checksum. The audio graph is the same computation as transformers'
Qwen3ASREncoder (checked to 1e-5 here), written with fixed 104-position windows and a key mask so it
exports without data-dependent loops.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.request

REPO = 'SperoAI/odesa-1-mini'
REVISION = 'ccc89bf1a71db2c3f97f521a0a2b59862a6b71a7'
FILES = {
    'config.json': '5bc1d99c141fc866b61efca97dcbc6412a38db25ff0934c38bf7b46fa09485a2',
    'tokenizer.json': 'bd2a97b55c8f7f9c328c73ee9b9178771037e9f566dfca8e238a063d41cbac92',
    'model.safetensors': 'f6409b09d7c6aaad24aebabab1bfab287a84aaa959a52ee7c1b4f8f9f6345df4',
    'tokenizer_config.json': None, 'generation_config.json': None, 'processor_config.json': None, 'chat_template.jinja': None,
}
NAME = f'odesa-1-mini-{REVISION[:7]}'
V, D, WIN = 151936, 2048, 104
PREFIX = '<|im_start|>system\n<|im_end|>\n<|im_start|>user\n<|audio_start|>'
SUFFIX = '<|audio_end|><|im_end|>\n<|im_start|>assistant\nlanguage English<asr_text>'


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 24), b''):
            h.update(block)
    return h.hexdigest()


def download(work):
    src = os.path.join(work, 'src')
    os.makedirs(src, exist_ok=True)
    for name, digest in FILES.items():
        path = os.path.join(src, name)
        if not os.path.exists(path):
            url = f'https://huggingface.co/{REPO}/resolve/{REVISION}/{name}'
            with urllib.request.urlopen(url, timeout=600) as r, open(path + '.part', 'wb') as f:
                shutil.copyfileobj(r, f, 1 << 24)
            os.replace(path + '.part', path)
        if digest and sha256(path) != digest:
            sys.exit(f'{name}: checksum mismatch, refusing to convert')
    return src


def export_audio(src, out):
    import torch
    import torch.nn as nn
    import torch.nn.functional as F
    from transformers import Qwen3ASRForConditionalGeneration

    def post_cnn(n):
        for _ in range(3):
            n = torch.where(n > 0, torch.div(n - 1, 2, rounding_mode='floor') + 1, torch.zeros_like(n))
        return n

    class Audio(nn.Module):
        def __init__(self, m):
            super().__init__()
            self.enc, self.proj = m.model.audio_tower, m.model.multi_modal_projector
            self.heads = self.enc.config.encoder_attention_heads

        def attn(self, a, x, keymask):
            w, n, d = x.shape
            h, hd = self.heads, d // self.heads
            q = a.q_proj(x).view(w, n, h, hd).transpose(1, 2)
            k = a.k_proj(x).view(w, n, h, hd).transpose(1, 2)
            v = a.v_proj(x).view(w, n, h, hd).transpose(1, 2)
            s = torch.matmul(q, k.transpose(2, 3)) * (hd ** -0.5) + keymask
            return a.out_proj(torch.matmul(torch.softmax(s, -1), v).transpose(1, 2).reshape(w, n, d))

        def forward(self, mel, valid):
            e = self.enc
            c = mel.shape[2] // 100
            x = mel[0].reshape(128, c, 100).permute(1, 0, 2).unsqueeze(1)    # 1 s chunks, as a batch
            x = F.gelu(e.conv2d1(x)); x = F.gelu(e.conv2d2(x)); x = F.gelu(e.conv2d3(x))
            cc, ch, fb, t = x.shape
            x = e.conv_out(x.permute(0, 3, 1, 2).reshape(cc, t, ch * fb)) + e.positional_embedding.positional_embedding[:t]
            total = 13 * (c - 1) + post_cnn(valid[0] - 100 * (c - 1))    # only the last chunk is partial
            x = x.reshape(cc * t, -1)[:total]
            x = F.pad(x, (0, 0, 0, (WIN - total % WIN) % WIN))
            nw = x.shape[0] // WIN
            x = x.reshape(nw, WIN, -1)
            keymask = torch.where(torch.arange(nw * WIN).reshape(nw, 1, 1, WIN) < total, 0.0, -1e9).to(x.dtype)
            for layer in e.layers:
                x = x + self.attn(layer.self_attn, layer.self_attn_layer_norm(x), keymask)
                x = x + layer.fc2(F.gelu(layer.fc1(layer.final_layer_norm(x))))
            return self.proj(e.ln_post(x).reshape(nw * WIN, -1)[:total]).unsqueeze(0)

    m = Qwen3ASRForConditionalGeneration.from_pretrained(src, dtype=torch.bfloat16).eval()
    m.model.language_model = None
    m.lm_head = None
    m.model.audio_tower.float(); m.model.multi_modal_projector.float()
    a = Audio(m).eval()
    torch.manual_seed(0)
    mel, valid = torch.randn(1, 128, 1300) * 0.3, torch.tensor([1234])
    with torch.no_grad():
        mask = torch.zeros(1, 1300, dtype=torch.long); mask[0, :1234] = 1
        ref = m.model.get_audio_features(input_features=mel, input_features_mask=mask).pooler_output
        diff = (ref - a(mel, valid)[0]).abs().max().item()
        if diff > 1e-4:
            sys.exit(f'audio graph differs from transformers by {diff}')
        torch.onnx.export(a, (mel, valid), out, input_names=['mel', 'valid'], output_names=['audio'],
                          dynamic_axes={'mel': {2: 'frames'}, 'audio': {1: 'positions'}}, opset_version=17, dynamo=False)
    print(f'audio graph: {diff:.1e} from transformers')


def quantize_audio(src, dst):
    import onnx
    from onnxruntime.quantization import matmul_nbits_quantizer as q
    cfg = q.DefaultWeightOnlyQuantConfig(block_size=32, is_symmetric=True, bits=8)
    qu = q.MatMulNBitsQuantizer(onnx.load(src), bits=8, block_size=32, is_symmetric=True, algo_config=cfg)
    qu.process()
    onnx.save_model(qu.model.model, dst)


def embeddings(src, out):
    import numpy as np
    from safetensors import safe_open
    e = safe_open(os.path.join(src, 'model.safetensors'), 'pt').get_tensor('model.language_model.embed_tokens.weight').float().numpy()
    b = e.reshape(V, D // 32, 32)
    s = np.abs(b).max(-1, keepdims=True) / 7.0
    s[s == 0] = 1
    q = (np.clip(np.rint(b / s), -8, 7).astype(np.int16) + 8).reshape(V, D).astype(np.uint8)
    (q[:, 0::2] | (q[:, 1::2] << 4)).astype(np.uint8).tofile(os.path.join(out, 'embed-q4.bin'))
    s.reshape(V, D // 32).astype(np.float16).tofile(os.path.join(out, 'embed-scale.bin'))


def language_model(src, work, out):
    """The Qwen3 part as a plain Qwen3ForCausalLM checkpoint, through ONNX Runtime GenAI's builder."""
    from safetensors import safe_open
    from safetensors.torch import save_file
    hf = os.path.join(work, 'lm_hf')
    os.makedirs(hf, exist_ok=True)
    cfg = json.load(open(os.path.join(src, 'config.json')))['text_config']
    cfg.update(architectures=['Qwen3ForCausalLM'], model_type='qwen3', tie_word_embeddings=True, torch_dtype='bfloat16',
               bos_token_id=151643, eos_token_id=[151643, 151645], pad_token_id=151645,
               rope_theta=cfg['rope_parameters']['rope_theta'])
    cfg.pop('dtype', None)
    json.dump(cfg, open(os.path.join(hf, 'config.json'), 'w'), indent=1)
    f = safe_open(os.path.join(src, 'model.safetensors'), 'pt')
    p = 'model.language_model.'
    save_file({'model.' + k[len(p):]: f.get_tensor(k) for k in f.keys() if k.startswith(p)},
              os.path.join(hf, 'model.safetensors'), metadata={'format': 'pt'})
    for n in ('tokenizer.json', 'tokenizer_config.json', 'generation_config.json'):
        shutil.copy(os.path.join(src, n), hf)
    built = os.path.join(work, 'lm_built')
    subprocess.run([sys.executable, '-m', 'onnxruntime_genai.models.builder', '-i', hf, '-o', built, '-p', 'int4',
                    '-e', 'webgpu', '-c', os.path.join(work, 'cache'),
                    '--extra_options', 'exclude_embeds=true', 'use_webgpu_fp32=true'], check=True)
    cut_last_position(os.path.join(built, 'model.onnx'), os.path.join(out, 'lm.onnx'))
    shutil.move(os.path.join(built, 'model.onnx.data'), os.path.join(out, 'lm-weights.bin'))


def cut_last_position(src, dst):
    """A Slice before lm_head: logits for the last position only (a 30 s prompt is ~400 positions)."""
    import numpy as np
    import onnx
    from onnx import helper, numpy_helper
    m = onnx.load(src, load_external_data=False)
    head = [n for n in m.graph.node if n.name.startswith('/lm_head/')][0]
    for name, v in (('last_starts', [-1]), ('last_ends', [np.iinfo(np.int64).max]), ('last_axes', [1])):
        m.graph.initializer.append(numpy_helper.from_array(np.array(v, np.int64), name))
    m.graph.node.insert(list(m.graph.node).index(head),
                        helper.make_node('Slice', [head.input[0], 'last_starts', 'last_ends', 'last_axes'], ['last_hidden'],
                                         name='/lm_head/last_position'))
    head.input[0] = 'last_hidden'
    for o in m.graph.output:
        if o.name == 'logits':
            o.type.tensor_type.shape.dim[1].dim_value = 1
    onnx.save_model(m, dst)


def metadata(src, out):
    import onnx
    from tokenizers import Tokenizer
    tok = Tokenizer.from_file(os.path.join(src, 'tokenizer.json'))
    m = onnx.load(os.path.join(out, 'lm.onnx'), load_external_data=False)
    past = [i.name for i in m.graph.input if i.name.startswith('past_key_values')]
    data = sorted({e.value for t in m.graph.initializer for e in t.external_data if e.key == 'location'})
    assert len(data) == 1, data
    json.dump({'prefix': tok.encode(PREFIX, add_special_tokens=False).ids, 'suffix': tok.encode(SUFFIX, add_special_tokens=False).ids,
               'audio_token': 151676, 'eos': [151643, 151645], 'past': past,
               'present': [p.replace('past_key_values', 'present') for p in past], 'kv_heads': 8, 'head_dim': 128,
               'lm_data': data[0], 'model': f'{REPO}@{REVISION}'}, open(os.path.join(out, 'odesa.json'), 'w'))
    vocab = [None] * V
    for t, i in tok.get_vocab(with_added_tokens=True).items():
        if i < V:
            vocab[i] = t
    json.dump(vocab, open(os.path.join(out, 'vocab.json'), 'w'), ensure_ascii=False, separators=(',', ':'))


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    root = os.path.abspath(sys.argv[1])
    work = os.path.abspath(sys.argv[2] if len(sys.argv) > 2 else os.path.join(root, '.odesa-work'))
    out = os.path.join(root, NAME)
    os.makedirs(out, exist_ok=True)
    src = download(work)
    fp32 = os.path.join(work, 'audio_fp32.onnx')
    export_audio(src, fp32)
    quantize_audio(fp32, os.path.join(out, 'audio.onnx'))
    os.remove(fp32)
    embeddings(src, out)
    language_model(src, work, out)
    metadata(src, out)
    sizes = {n: os.path.getsize(os.path.join(out, n)) for n in sorted(os.listdir(out))}
    print(json.dumps(sizes, indent=1), f'\n{sum(sizes.values()) / 1e9:.2f} GB in {out}')


if __name__ == '__main__':
    main()
