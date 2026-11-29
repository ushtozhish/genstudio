"""Проверка исправлений ComfyUI на настоящем ComfyUI (CPU):
воспроизводит ошибку CheckpointSave «device must be torch.device, not FakeDevice»
и проверяет, что genstudio_fixes её устраняет и сохраняет веса с LoRA.
Запуск: python tests/check_comfy_fixes.py <путь к ComfyUI>"""
import os, sys
comfy = sys.argv[1]
fixes = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "genstudio", "comfy_nodes")
sys.path.insert(0, comfy); os.chdir(comfy)
sys.argv = [sys.argv[0], "--cpu"]
import comfy.options; comfy.options.enable_args_parsing()
import torch, comfy.model_patcher as mp, comfy.diffusers_convert as dc

class M:
    load_device = "cpu"
    def patch_weight_to_device(self, key, device_to=None, return_weight=False):
        return torch.full((2, 3), 7.0)

p = mp.LazyCastingParam(M(), "k", torch.zeros(2, 3))
sd = {"clip_g.transformer.text_projection.weight": p}
sd.update({f"clip_g.transformer.text_model.encoder.layers.0.self_attn.{n}_proj.weight": p for n in "qkv"})
try:
    dc.convert_text_enc_state_dict_v20(sd, "clip_g")
    print("NOTE: ошибка в этой версии ComfyUI не воспроизводится")
except TypeError as e:
    assert "FakeDevice" in str(e), e
sys.path.insert(0, fixes)
import genstudio_fixes  # noqa
out = dc.convert_text_enc_state_dict_v20(sd, "clip_g")
w = out["clip_g.transformer.resblocks.0.attn.in_proj_weight"]
assert w.shape == (6, 3) and float(w.min()) == 7.0, w
tp = out["clip_g.text_projection"]
assert tp.shape == (3, 2) and float(tp.min()) == 7.0, tp
print("OK: genstudio_fixes")
