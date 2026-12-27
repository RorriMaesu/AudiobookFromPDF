"""Optional CUDA replay for one specific, unbatched Qwen 3 TTS worker.

Only the private worker imports this module. Graph buffers belong to one
model and one sequential synthesis job. No global patching or disk cache.
"""
from pathlib import Path
from types import SimpleNamespace

import torch
import transformers

from storage import digest

_IMPLEMENTATION = "bdcb313731c70d3d99d6a58301dcefc55d9ddfef61c6c8103ede55eaa4f0c617"
_SAMPLING = dict(max_new_tokens=15, do_sample=True, top_p=1.0, top_k=50,
                 temperature=0.9, output_hidden_states=True, return_dict_in_generate=True)


def _capture(operation):
    # Already on a warmed side stream. Avoid a full Python GC for each layer.
    graph = torch.cuda.CUDAGraph()
    graph.capture_begin()
    try:
        output = operation()
    finally:
        graph.capture_end()
    return graph, output


def _matches(value, buffer):
    return (value is not None and value.shape == buffer.shape and
            value.dtype == buffer.dtype and value.device == buffer.device)


class _Predictor:
    """Sample all 15 remaining code groups exactly as the installed predictor does."""

    def __init__(self, predictor):
        self.model = predictor
        self.original = predictor.generate
        self.x = torch.zeros((1, 2, 2048), device="cuda", dtype=torch.bfloat16)

    def predict(self):
        tokens, cache = [], None
        for step in range(_SAMPLING["max_new_tokens"]):
            # Unpadded, single sequence. Passing the mask explicitly keeps
            # SDPA's normal kernel selection during CUDA graph capture.
            state = self.model(inputs_embeds=self.x if step == 0 else None,
                               input_ids=tokens[-1] if step else None,
                               generation_steps=step, past_key_values=cache,
                               use_cache=True, attention_mask={"full_attention": None})
            cache = state.past_key_values
            logits = state.logits[:, -1].float() / _SAMPLING["temperature"]
            threshold = torch.topk(logits, _SAMPLING["top_k"])[0][:, -1:]
            scores = logits.masked_fill(logits < threshold, float("-inf"))
            tokens.append(torch.multinomial(scores.softmax(-1), 1))
        return torch.cat(tokens, dim=1)

    def __call__(self, *args, inputs_embeds=None, **options):
        if args or options != _SAMPLING or not _matches(inputs_embeds, self.x):
            return self.original(*args, inputs_embeds=inputs_embeds, **options)
        self.x.copy_(inputs_embeds)
        self.graph.replay()
        # A later replay will overwrite the static output.
        return SimpleNamespace(sequences=self.tokens.clone())

    def check(self):
        for _ in range(2):
            sample = torch.randn_like(self.x)
            before = torch.cuda.get_rng_state()
            expected = self.original(inputs_embeds=sample, **_SAMPLING).sequences
            after = torch.cuda.get_rng_state()
            torch.cuda.set_rng_state(before)
            actual = self(inputs_embeds=sample, **_SAMPLING).sequences
            if not torch.equal(actual, expected) or not torch.equal(after, torch.cuda.get_rng_state()):
                return False
        return True


class _Layer:
    """Replay fixed projections around the original variable-length attention."""

    def __init__(self, layer, implementation):
        self.layer = layer
        self.original = layer.forward
        self.attn = layer.self_attn
        self.rotary = implementation.apply_multimodal_rotary_pos_emb
        self.sdpa = implementation.ALL_ATTENTION_FUNCTIONS["sdpa"]
        self.x = torch.zeros((1, 1, 2048), device="cuda", dtype=torch.bfloat16)
        self.context = torch.zeros_like(self.x)
        self.cos = torch.ones((3, 1, 1, 128), device="cuda", dtype=torch.bfloat16)
        self.sin = torch.zeros_like(self.cos)

    def project(self):
        attn = self.attn
        x = self.layer.input_layernorm(self.x)

        def project_head(projection, norm=None):
            value = projection(x).view(1, 1, -1, 128)
            return (norm(value) if norm is not None else value).transpose(1, 2)

        q = project_head(attn.q_proj, attn.q_norm)
        k = project_head(attn.k_proj, attn.k_norm)
        v = project_head(attn.v_proj)
        cfg = attn.rope_scaling
        q, k = self.rotary(q, k, self.cos, self.sin, cfg["mrope_section"], cfg["interleaved"])
        return q, k, v

    def finish(self):
        residual = self.x + self.attn.o_proj(self.context)
        return residual + self.layer.mlp(self.layer.post_attention_layernorm(residual))

    def __call__(self, hidden_states, *args, **kw):
        cache = kw.get("past_key_values")
        pos = kw.get("position_embeddings")
        if (args or cache is None or kw.get("output_attentions") or not _matches(hidden_states, self.x)
                or pos is None or not _matches(pos[0], self.cos) or not _matches(pos[1], self.sin)):
            return self.original(hidden_states, *args, **kw)
        self.x.copy_(hidden_states)
        self.cos.copy_(pos[0])
        self.sin.copy_(pos[1])
        self.before.replay()
        q, k, v = self.qkv
        k, v = cache.update(k, v, self.attn.layer_idx,
                            dict(cos=pos[0], sin=pos[1], cache_position=kw.get("cache_position")))
        context, _ = self.sdpa(self.attn, q, k, v, kw.get("attention_mask"), dropout=0.,
                               scaling=self.attn.scaling, sliding_window=self.attn.sliding_window)
        self.context.copy_(context.reshape_as(self.context))
        self.after.replay()
        return (self.output.clone(),)

    def check(self):
        # Compare with the real layer on an independent prefix, without
        # inserting probe values into a book's attention cache.
        class Prefix:
            def update(self, k, v, index, metadata):
                return torch.cat((past_k, k), dim=2), torch.cat((past_v, v), dim=2)

        _, k, v = self.qkv
        past_k = torch.randn_like(k.expand(-1, -1, 16, -1))
        past_v = torch.randn_like(v.expand(-1, -1, 16, -1))
        sample = torch.randn_like(self.x)
        angle = torch.randn_like(self.cos)
        options = dict(position_embeddings=(angle.cos(), angle.sin()), past_key_values=Prefix(),
                       cache_position=torch.tensor([16], device="cuda"), use_cache=True)
        return torch.equal(self.original(sample, **options)[0], self(sample, **options)[0])


class _Plan:
    def __init__(self, talker, implementation):
        self.predictor = _Predictor(talker.code_predictor)
        self.layers = [_Layer(layer, implementation) for layer in talker.model.layers]

    def capture(self):
        stream = torch.cuda.Stream()
        stream.wait_stream(torch.cuda.current_stream())
        try:
            with torch.cuda.stream(stream):
                for _ in range(3):
                    self.predictor.predict()
                for _ in range(2):
                    for layer in self.layers:
                        layer.project()
                        layer.finish()
                self.predictor.graph, self.predictor.tokens = _capture(self.predictor.predict)
                for layer in self.layers:
                    layer.before, layer.qkv = _capture(layer.project)
                    layer.after, layer.output = _capture(layer.finish)
        finally:
            torch.cuda.current_stream().wait_stream(stream)

    def install(self):
        self.predictor.model.generate = self.predictor
        for layer in self.layers:
            layer.layer.forward = layer

    def restore(self):
        self.predictor.model.generate = self.predictor.original
        for layer in self.layers:
            layer.layer.forward = layer.original


def enable(talker):
    """Fail closed on untested installations, before modifying the model."""
    plan = None
    try:
        from qwen_tts.core.models import modeling_qwen3_tts as implementation
        if (talker is None or torch.__version__ != "2.13.0+cu130" or transformers.__version__ != "5.15.1"
                or torch.cuda.get_device_name() != "NVIDIA GeForce RTX 5060 Ti"
                or digest(Path(implementation.__file__)) != _IMPLEMENTATION
                or talker.training or talker.config._attn_implementation != "sdpa"
                or talker.config.num_code_groups != 16 or len(talker.model.layers) != 28
                or next(talker.parameters()).dtype != torch.bfloat16):
            return None, "Qwen standard (untested configuration)"
        if torch.cuda.mem_get_info()[0] < 2 * 2**30:
            return None, "Qwen standard (limited GPU memory)"
        with torch.inference_mode(), torch.random.fork_rng(devices=[0]):
            torch.cuda.manual_seed(55)
            plan = _Plan(talker, implementation)
            plan.capture()
            if not plan.predictor.check() or not all(layer.check() for layer in plan.layers):
                return None, "Qwen standard (output check failed)"
            plan.install()
        return plan, "Qwen · CUDA graphs"
    except Exception as error:
        if plan is not None:
            plan.restore()
        return None, f"Qwen standard (GPU setup failed, {type(error).__name__})"
