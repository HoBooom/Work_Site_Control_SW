"""Import shim for running NVIDIA Fixer (Cosmos-Predict2 0.6B image model) on ARM64 without the cosmos container.
Order of search: stand-ins (transformer_engine, megatron, qwen_vl_utils) -> side folder with cosmos-predict2 and its python deps -> env_fixer."""
import os
import sys
import types

EXP = os.path.expanduser("~/src/fixer_exp")
for p in (f"{EXP}/Fixer/src", f"{EXP}/fixer_pkgs", f"{EXP}/te_stub"):
    sys.path.insert(0, p)
if os.environ.get("FIXER_TE") == "real":                    # the real transformer_engine (built from source in te_real/) instead of the stand-in
    sys.path.insert(0, f"{EXP}/te_real")


def _unused(name):
    m = types.ModuleType(name)

    def _ga(attr):
        if attr.startswith("__"):
            raise AttributeError(attr)

        if attr[0].isupper():                                # a class someone may subclass or name in a type hint
            c = type(attr, (), {})
            setattr(m, attr, c)
            return c

        def _f(*a, **k):
            raise RuntimeError(f"stand-in {name}.{attr}: the text encoder / VLM path is not used by Fixer")
        return _f
    m.__getattr__ = _ga
    sys.modules[name] = m


_unused("imaginaire.models.vlm_qwen_omni")
_unused("imaginaire.models.vlm_qwen")          # text encoder (Cosmos-Reason / Qwen): needs flash_attn; Fixer runs with use_text_encoder=False

if os.environ.get("FIXER_TE") == "real":                    # TE 2.21 moved apply_rotary_pos_emb (cosmos-predict2 1.0.9 was written for TE 1.13)
    # transformer_engine must be imported before torch here: its core library needs the newer cuBLAS (te_libs/) to be the one loaded
    import transformer_engine.pytorch.attention as _att  # noqa: E402
    from transformer_engine.pytorch.attention.rope import apply_rotary_pos_emb as _rope  # noqa: E402
    _att.apply_rotary_pos_emb = _rope
