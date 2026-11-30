"""Генератор genstudio/catalog.json (dev-инструмент агента WF).

Источник истины по файлам/URL/папкам — официальные шаблоны ComfyUI (comfyui_workflow_templates, ноябрь 2026,
node.properties.models). Размеры — из исследования make_pdf.py / имён файлов; неизвестные = null
(приложение уточняет HEAD-запросом). Запуск: python tools/build_catalog.py
"""
import json
import os
from datetime import date

HF = "https://huggingface.co/"
WAN22 = HF + "Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/"
WAN21 = HF + "Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/"

# Архитектуры NVIDIA, на которых работает движок ComfyUI cu130 (CUDA 13 больше не поддерживает Pascal/Volta).
NV_ALL = ["sm_75", "sm_80", "sm_86", "sm_87", "sm_89", "sm_90", "sm_100", "sm_103", "sm_120", "sm_121"]
NV_FP8_FAST = ["sm_89", "sm_90", "sm_100", "sm_103", "sm_120", "sm_121"]      # аппаратный FP8 (Ada+)
NV_FP4_FAST = ["sm_100", "sm_103", "sm_120", "sm_121"]                         # аппаратный NVFP4 (Blackwell)
NV_BF16_FAST = ["sm_80", "sm_86", "sm_87", "sm_89", "sm_90", "sm_100", "sm_103", "sm_120", "sm_121"]
NV_INT8_FAST = NV_ALL                                                          # INT8 тензорные ядра есть с Turing
ALL_VENDORS = ["nvidia", "amd", "intel", "cpu"]

# Тэги «быстрого» (аппаратного) исполнения с учётом вендора — для estimator.pick_variant.
FAST = {
    "fp16": ["nvidia:" + a for a in NV_ALL] + ["amd:rdna2", "amd:rdna3", "amd:rdna4", "intel:xe"],
    "bf16": ["nvidia:" + a for a in NV_BF16_FAST] + ["amd:rdna3", "amd:rdna4", "intel:xe"],
    "fp8": ["nvidia:" + a for a in NV_FP8_FAST],
    "int8": ["nvidia:" + a for a in NV_INT8_FAST] + ["amd:rdna3", "amd:rdna4"],
    "nvfp4": ["nvidia:" + a for a in NV_FP4_FAST],
    "mixed": ["nvidia:" + a for a in NV_ALL],
}

files = {}

# Оценочные размеры (ГБ) для файлов с неизвестным точным размером — только для планирования памяти
# в estimator (size_gb остаётся null, точный размер приложение берёт из HEAD).
EST = {"ltx23_distilled_lora": 2.0, "ltx23_upscaler": 1.0, "gemma3_12b_fp4": 8.5, "gemma3_abliterated_lora": 0.6,
       "ltx23_uncensored_fp8": 29.1, "ltx25_video_vae": 1.5, "ltx25_audio_vae": 0.2, "ltx25_te_int8": 13.5,
       "ltx25_upscaler": 1.0, "hy15_vae": 1.3, "byt5_glyph": 0.45, "sigclip_384": 0.86, "mmh3_int8": 22.0,
       "mmh3_video_vae_int8": 2.0, "mmh3_audio_vae": 0.3, "mmh3_te_nvfp4": 18.0, "mmh3_te_int8": 33.0,
       "mmh3_turbo_lora": 1.5, "qwen3vl_4b_fp8": 4.9, "flux2_turbo_lora": 2.0, "qwen3_8b_fp8": 8.7,
       "flux2_small_decoder": 0.3, "qwen_image_lightning8": 1.7, "ideogram4_int8": 13.8,
       "ideogram4_uncond_int8": 13.8, "wan22_t2v_lightx2v_high": 0.6, "wan22_t2v_lightx2v_low": 0.6,
       "wan22_i2v_lightx2v_high": 0.6, "wan22_i2v_lightx2v_low": 0.6}


def F(fid, d, url, size_gb, repo_url=None, gated=False, note=None, verified=True):
    fn = url.split("/")[-1].split("?")[0] if url else None
    e = {"url": url, "dir": d, "filename": fn, "size_gb": size_gb}
    if repo_url:
        e["repo_url"] = repo_url
    if gated:
        e["gated"] = True
    if note:
        e["note"] = note
    if not verified:
        e["verified"] = False
    files[fid] = e
    return fid


def FN(fid, d, filename, size_gb, repo_url, note):
    """Файл без проверенного прямого URL: приложение показывает ссылку на страницу и даёт импортировать файл."""
    files[fid] = {"url": None, "dir": d, "filename": filename, "size_gb": size_gb, "repo_url": repo_url, "note": note}
    return fid


# ---------------- общие файлы ----------------
F("umt5_xxl_fp8", "text_encoders", WAN21 + "text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors", 6.74)
F("umt5_xxl_fp16", "text_encoders", WAN21 + "text_encoders/umt5_xxl_fp16.safetensors", 11.4)
F("wan22_vae", "vae", WAN22 + "vae/wan2.2_vae.safetensors", 1.41)
F("wan21_vae", "vae", WAN22 + "vae/wan_2.1_vae.safetensors", 0.25)
# Wan 2.2 5B
F("wan22_ti2v_5b_fp16", "diffusion_models", WAN22 + "diffusion_models/wan2.2_ti2v_5B_fp16.safetensors", 10.0)
F("wan22_fun_control_5b_bf16", "diffusion_models", WAN22 + "diffusion_models/wan2.2_fun_control_5B_bf16.safetensors", 10.0)
F("wan22_fun_inpaint_5b_bf16", "diffusion_models", WAN22 + "diffusion_models/wan2.2_fun_inpaint_5B_bf16.safetensors", 10.0)
# Wan 2.2 14B
for kind in ("t2v", "i2v"):
    for noise in ("high", "low"):
        F(f"wan22_{kind}_{noise}_14b_fp8", "diffusion_models",
          WAN22 + f"diffusion_models/wan2.2_{kind}_{noise}_noise_14B_fp8_scaled.safetensors", 14.3)
        F(f"wan22_{kind}_{noise}_14b_fp16", "diffusion_models",
          WAN22 + f"diffusion_models/wan2.2_{kind}_{noise}_noise_14B_fp16.safetensors", 28.6,
          note="Имя файла по шаблону репозитория Comfy-Org (fp16-версия); размер уточняется при скачивании.",
          verified=False)
F("wan22_t2v_lightx2v_high", "loras", WAN22 + "loras/wan2.2_t2v_lightx2v_4steps_lora_v1.1_high_noise.safetensors", None)
F("wan22_t2v_lightx2v_low", "loras", WAN22 + "loras/wan2.2_t2v_lightx2v_4steps_lora_v1.1_low_noise.safetensors", None)
F("wan22_i2v_lightx2v_high", "loras", WAN22 + "loras/wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors", None)
F("wan22_i2v_lightx2v_low", "loras", WAN22 + "loras/wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors", None)
# LTX-2.3
F("ltx23_dev_fp8", "checkpoints", HF + "Lightricks/LTX-2.3-fp8/resolve/main/ltx-2.3-22b-dev-fp8.safetensors", 29.1)
F("ltx23_distilled_fp8", "checkpoints", HF + "Lightricks/LTX-2.3-fp8/resolve/main/ltx-2.3-22b-distilled-fp8.safetensors", 29.5)
F("ltx23_distilled_lora", "loras", HF + "Comfy-Org/ltx-2.3/resolve/main/split_files/loras/ltx_2.3_22b_distilled_1.1_lora_dynamic_fro09_avg_rank_111_bf16.safetensors", None)
F("ltx23_upscaler", "latent_upscale_models", HF + "Lightricks/LTX-2.3/resolve/main/ltx-2.3-spatial-upscaler-x2-1.1.safetensors", None)
F("gemma3_12b_fp4", "text_encoders", HF + "Comfy-Org/ltx-2/resolve/main/split_files/text_encoders/gemma_3_12B_it_fp4_mixed.safetensors", None)
F("gemma3_abliterated_lora", "loras", HF + "Comfy-Org/ltx-2/resolve/main/split_files/loras/gemma-3-12b-it-abliterated_lora_rank64_bf16.safetensors", None)
FN("ltx23_uncensored_fp8", "checkpoints", "ltx-2.3-uncensored-fp8.safetensors", None,
   HF + "ChrisColeTech/LTX-2.3-uncensored-fp8",
   "Сборка сообщества. Точное имя файла не проверено (huggingface недоступен при сборке каталога): "
   "скачайте файл со страницы и подключите через «Импорт» — тип checkpoints.")
# LTX-2.5
L25 = HF + "Lightricks/LTX-2.5/resolve/main/"
F("ltx25_int8", "diffusion_models", L25 + "diffusion_models/ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors", 25.1)
F("ltx25_video_vae", "vae", L25 + "vae/ltx-2.5-video-vae-bf16.safetensors", None)
F("ltx25_audio_vae", "vae", L25 + "vae/ltx-2.5-audio-vae-bf16.safetensors", None)
F("ltx25_te_int8", "text_encoders", L25 + "text_encoders/gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors", None)
F("ltx25_upscaler", "latent_upscale_models", L25 + "latent_upscale_models/ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors", None)
FN("ltx25_fp8_unsloth", "diffusion_models", "ltx-2.5-fp8.safetensors", 19.1, HF + "unsloth/LTX-2.5-FP8",
   "FP8-сборка unsloth. Имя файла не проверено — скачайте со страницы и подключите через «Импорт» (тип diffusion_models).")
# HunyuanVideo 1.5
HY = HF + "Comfy-Org/HunyuanVideo_1.5_repackaged/resolve/main/split_files/"
F("hy15_720p_t2v_fp16", "diffusion_models", HY + "diffusion_models/hunyuanvideo1.5_720p_t2v_fp16.safetensors", 16.7)
F("hy15_720p_i2v_fp16", "diffusion_models", HY + "diffusion_models/hunyuanvideo1.5_720p_i2v_fp16.safetensors", 16.7)
F("hy15_vae", "vae", HY + "vae/hunyuanvideo15_vae_fp16.safetensors", None)
F("qwen25vl_7b_fp8", "text_encoders", HY + "text_encoders/qwen_2.5_vl_7b_fp8_scaled.safetensors", 9.38)
F("byt5_glyph", "text_encoders", HY + "text_encoders/byt5_small_glyphxl_fp16.safetensors", None)
F("sigclip_384", "clip_vision", HF + "Comfy-Org/sigclip_vision_384/resolve/main/sigclip_vision_patch14_384.safetensors", None)
# MiniMax H3
MM = HF + "Comfy-Org/MiniMax-H3/resolve/main/"
F("mmh3_int8", "diffusion_models", MM + "diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors", None)
F("mmh3_video_vae_int8", "vae", MM + "vae/minimax_h3_video_vae_int8_convrot.safetensors", None)
F("mmh3_audio_vae", "vae", MM + "vae/minimax_h3_audio_vae_fp32.safetensors", None)
F("mmh3_te_nvfp4", "text_encoders", MM + "text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors", None)
F("mmh3_te_int8", "text_encoders", MM + "text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors", None)
F("mmh3_turbo_lora", "loras", HF + "lightx2v/Minimax-h3-Turbo/resolve/main/minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors", None)
# Krea 2
KR = HF + "Comfy-Org/Krea-2/resolve/main/"
F("krea2_turbo_fp8", "diffusion_models", KR + "diffusion_models/krea2_turbo_fp8_scaled.safetensors", 12.0)
F("krea2_turbo_int8", "diffusion_models", KR + "diffusion_models/krea2_turbo_int8_convrot.safetensors", 12.6)
F("qwen3vl_4b_fp8", "text_encoders", KR + "text_encoders/qwen3vl_4b_fp8_scaled.safetensors", None)
F("qwen_image_vae", "vae", KR + "vae/qwen_image_vae.safetensors", 0.25)
# FLUX.2 dev
FD = HF + "Comfy-Org/flux2-dev/resolve/main/split_files/"
F("flux2_dev_fp8mixed", "diffusion_models", FD + "diffusion_models/flux2_dev_fp8mixed.safetensors", 35.5)
F("mistral3_flux2_fp8", "text_encoders", FD + "text_encoders/mistral_3_small_flux2_fp8.safetensors", 18.0)
F("mistral3_flux2_bf16", "text_encoders", FD + "text_encoders/mistral_3_small_flux2_bf16.safetensors", 36.0)
F("flux2_vae", "vae", FD + "vae/flux2-vae.safetensors", 0.34)
F("flux2_turbo_lora", "loras", FD + "loras/Flux2TurboComfyv2.safetensors", None)
# FLUX.2 klein
FK = HF + "Comfy-Org/flux2-klein/resolve/main/split_files/"
F("klein4b_bf16", "diffusion_models", FK + "diffusion_models/flux-2-klein-4b.safetensors", 7.75)
F("klein4b_fp8", "diffusion_models", HF + "black-forest-labs/FLUX.2-klein-4b-fp8/resolve/main/flux-2-klein-4b-fp8.safetensors", 4.0)
F("qwen3_4b", "text_encoders", HF + "Comfy-Org/z_image_turbo/resolve/main/split_files/text_encoders/qwen_3_4b.safetensors", 8.04)
F("qwen3_4b_fp8", "text_encoders", HF + "Comfy-Org/z_image_turbo/resolve/main/split_files/text_encoders/qwen_3_4b_fp8_mixed.safetensors", 5.63)
F("klein9b_fp8", "diffusion_models", HF + "black-forest-labs/FLUX.2-klein-9b-fp8/resolve/main/flux-2-klein-9b-fp8.safetensors", 9.43,
  gated=True, note="Репозиторий black-forest-labs может требовать принятия лицензии и токен Hugging Face.")
F("qwen3_8b_fp8", "text_encoders", HF + "Comfy-Org/flux2-klein-9B/resolve/main/split_files/text_encoders/qwen_3_8b_fp8mixed.safetensors", None)
F("flux2_small_decoder", "vae", HF + "black-forest-labs/FLUX.2-small-decoder/resolve/main/full_encoder_small_decoder.safetensors", None)
# FLUX.1 dev / Krea dev
F("flux1_dev_fp16", "diffusion_models", HF + "Comfy-Org/flux1-dev/resolve/main/flux1-dev.safetensors", 23.8)
F("flux1_dev_fp8_ckpt", "checkpoints", HF + "Comfy-Org/flux1-dev/resolve/main/flux1-dev-fp8.safetensors", 17.2)
F("flux1_krea_dev_fp8", "diffusion_models", HF + "Comfy-Org/FLUX.1-Krea-dev_ComfyUI/resolve/main/split_files/diffusion_models/flux1-krea-dev_fp8_scaled.safetensors", 11.9)
F("t5xxl_fp16", "text_encoders", HF + "comfyanonymous/flux_text_encoders/resolve/main/t5xxl_fp16.safetensors", 9.79)
F("t5xxl_fp8", "text_encoders", HF + "Comfy-Org/HiDream-I1_ComfyUI/resolve/main/split_files/text_encoders/t5xxl_fp8_e4m3fn_scaled.safetensors", 5.16)
F("clip_l", "text_encoders", HF + "comfyanonymous/flux_text_encoders/resolve/main/clip_l.safetensors", 0.25)
F("flux_ae", "vae", HF + "Comfy-Org/Lumina_Image_2.0_Repackaged/resolve/main/split_files/vae/ae.safetensors", 0.34)
# Qwen-Image
QI = HF + "Comfy-Org/Qwen-Image_ComfyUI/resolve/main/split_files/"
F("qwen_image_fp8", "diffusion_models", QI + "diffusion_models/qwen_image_fp8_e4m3fn.safetensors", 20.4)
F("qwen_image_bf16", "diffusion_models", QI + "diffusion_models/qwen_image_bf16.safetensors", 40.9,
  note="Имя по схеме репозитория Comfy-Org; размер уточняется при скачивании.", verified=False)
F("qwen_image_lightning8", "loras", HF + "lightx2v/Qwen-Image-Lightning/resolve/main/Qwen-Image-Lightning-8steps-V1.0.safetensors", None)
# Ideogram 4
ID = HF + "Comfy-Org/Ideogram-4/resolve/main/diffusion_models/"
F("ideogram4_fp8", "diffusion_models", ID + "ideogram4_fp8_scaled.safetensors", 13.8)
F("ideogram4_uncond_fp8", "diffusion_models", ID + "ideogram4_unconditional_fp8_scaled.safetensors", 13.8)
F("ideogram4_int8", "diffusion_models", ID + "ideogram4_int8_convrot.safetensors", None)
F("ideogram4_uncond_int8", "diffusion_models", ID + "ideogram4_unconditional_int8_convrot.safetensors", None)
F("qwen3vl_8b_fp8", "text_encoders", HF + "Comfy-Org/Qwen3-VL/resolve/main/text_encoders/qwen3vl_8b_fp8_scaled.safetensors", 8.0)
# Референсы / управление (официальные шаблоны ComfyUI; размеры — из описаний шаблонов)
F("krea2_style_ref_lora", "loras", KR + "loras/krea2_style_reference.safetensors", 0.44)
F("qwen_image_union_lora", "loras", HF + "Comfy-Org/Qwen-Image-DiffSynth-ControlNets/resolve/main/split_files/loras/"
  "qwen_image_union_diffsynth_lora.safetensors", 0.9)
F("ltx23_ic_union_lora", "loras", HF + "Lightricks/LTX-2.3-22b-IC-LoRA-Union-Control/resolve/main/"
  "ltx-2.3-22b-ic-lora-union-control-ref0.5.safetensors", 0.62)
# Инструменты: автоматические карты из обычного фото/видео (общие для всех моделей)
F("sdpose_wholebody_fp16", "checkpoints", HF + "Comfy-Org/SDPose/resolve/main/checkpoints/sdpose_wholebody_fp16.safetensors", 1.79)
F("da3_mono_large", "geometry_estimation", HF + "Comfy-Org/Depth-Anything-3/resolve/main/geometry_estimation/"
  "depth_anything_3_mono_large.safetensors", 1.24)
# Описание референса (Qwen3.5 VL — модель с «глазами»: текст + картинки; TextGenerateV2 в ComfyUI)
Q35 = HF + "Comfy-Org/Qwen3.5/resolve/main/text_encoders/"
F("qwen35_2b_bf16", "text_encoders", Q35 + "qwen3.5_2b_bf16.safetensors", 4.55)
F("qwen35_4b_bf16", "text_encoders", Q35 + "qwen3.5_4b_bf16.safetensors", 9.32)
F("qwen35_9b_bf16", "text_encoders", Q35 + "qwen3.5_9b_bf16.safetensors", 19.3)
# Без цензуры: huihui-ai abliterated (Apache 2.0) — языковая часть «отучена» отказывать, визуальный энкодер не тронут.
# Ключи (model.safetensors.index.json, проверено 2026-11-29): model.language_model.* (A_log/linear_attn — так sd.py
# узнаёт Qwen3.5), model.visual.* (24 блока у 2B/4B, 27 у 9B), mtp.* у 2B/9B, lm_head.weight у 9B. 4B и 9B выложены
# шардами — загрузчик качает части и склеивает их в один .safetensors (downloader.merge_safetensors).
HH = HF + "huihui-ai/Huihui-Qwen3.5-{}-abliterated/resolve/main/"


def F_parts(fid, d, filename, urls, size_gb, repo_url):
    files[fid] = {"url": urls[0], "dir": d, "filename": filename, "size_gb": size_gb, "repo_url": repo_url}
    if len(urls) > 1:
        files[fid]["parts"] = list(urls)
    return fid


F_parts("qwen35_2b_abliterated", "text_encoders", "huihui_qwen3.5_2b_abliterated_bf16.safetensors",
        [HH.format("2B") + "model.safetensors-00001-of-00001.safetensors"], 4.55,
        HF + "huihui-ai/Huihui-Qwen3.5-2B-abliterated")
F_parts("qwen35_4b_abliterated", "text_encoders", "huihui_qwen3.5_4b_abliterated_bf16.safetensors",
        [HH.format("4B") + f"model-0000{i}-of-00002.safetensors" for i in (1, 2)], 9.08,
        HF + "huihui-ai/Huihui-Qwen3.5-4B-abliterated")
F_parts("qwen35_9b_abliterated", "text_encoders", "huihui_qwen3.5_9b_abliterated_bf16.safetensors",
        [HH.format("9B") + f"model.safetensors-0000{i}-of-00004.safetensors" for i in (1, 2, 3, 4)], 19.31,
        HF + "huihui-ai/Huihui-Qwen3.5-9B-abliterated")
# Z-Image (Tongyi-MAI): Comfy-Org repack; энкодер qwen_3_4b и VAE ae — те же файлы (одинаковый sha256 LFS), что уже
# есть в каталоге (qwen3_4b / qwen3_4b_fp8 из z_image_turbo, flux_ae из Lumina) — не качаются повторно.
ZT = HF + "Comfy-Org/z_image_turbo/resolve/main/split_files/diffusion_models/"
ZB = HF + "Comfy-Org/z_image/resolve/main/split_files/diffusion_models/"
F("zit_bf16", "diffusion_models", ZT + "z_image_turbo_bf16.safetensors", 12.31)
F("zit_int8", "diffusion_models", ZT + "z_image_turbo_int8_convrot.safetensors", 6.20)
F("zit_nvfp4", "diffusion_models", ZT + "z_image_turbo_nvfp4.safetensors", 4.51)
F("zi_bf16", "diffusion_models", ZB + "z_image_bf16.safetensors", 12.31)
F("zi_int8", "diffusion_models", ZB + "z_image_int8_convrot.safetensors", 6.20)
F("zit_fun_union", "model_patches", HF + "alibaba-pai/Z-Image-Turbo-Fun-Controlnet-Union/resolve/main/"
  "Z-Image-Turbo-Fun-Controlnet-Union.safetensors", 3.10)
# Anima (CircleStone Labs + Comfy Org, 2B, на базе Cosmos-Predict2-2B): VAE — тот же файл, что qwen_image_vae
# (одинаковый sha256 LFS у Comfy-Org/Krea-2 и circlestone-labs/Anima) — не качается повторно.
AN = HF + "circlestone-labs/Anima/resolve/main/split_files/"
F("anima_base", "diffusion_models", AN + "diffusion_models/anima-base-v1.0.safetensors", 4.18)
F("anima_aesthetic", "diffusion_models", AN + "diffusion_models/anima-aesthetic-v1.0.safetensors", 4.18)
F("anima_turbo", "diffusion_models", AN + "diffusion_models/anima-turbo-v1.1.safetensors", 4.18)
F("qwen3_06b_base", "text_encoders", AN + "text_encoders/qwen_3_06b_base.safetensors", 1.19)
# SDXL
F("sdxl_base", "checkpoints", HF + "stabilityai/stable-diffusion-xl-base-1.0/resolve/main/sd_xl_base_1.0.safetensors", 6.94)


def V(vid, title, fl, min_v, rec_v, precision, vendors=None, arch_ok=None, weight_dtype=None, note=None,
      main=None, enables_modes=None):
    v = {"id": vid, "title": title, "files": fl, "min_vram_gb": min_v, "rec_vram_gb": rec_v,
         "precision": precision,
         "arch_ok": arch_ok or NV_ALL,                 # NVIDIA sm-архитектуры, где вариант работает (cu130)
         "vendors": vendors or ALL_VENDORS,
         "arch_fast": FAST.get(precision, []),          # где формат исполняется аппаратно (vendor:arch)
         }
    if weight_dtype:
        v["weight_dtype"] = weight_dtype
    if note:
        v["note"] = note
    if main:
        v["main_files"] = main                          # тяжёлые файлы диффузионной модели (для оценки VRAM)
    return v


# Общие инструменты (карты позы/глубины из обычного фото/видео). Подключаются extras-ами к моделям с режимами
# управления; файлы общие — скачиваются один раз.
TOOLS = [
    {"id": "tool_pose", "title": "Инструмент: поза из фото/видео (SDPose)", "files": ["sdpose_wholebody_fp16"],
     "enables_options": ["control_preprocess:pose"], "default_selected": False, "shared": True,
     "group": "Инструменты"},
    {"id": "tool_depth", "title": "Инструмент: глубина из фото/видео (Depth Anything 3)", "files": ["da3_mono_large"],
     "enables_options": ["control_preprocess:depth"], "default_selected": False, "shared": True,
     "group": "Инструменты"},
]


def tools():
    return [dict(t) for t in TOOLS]


NOFILTER = {"filter": "none", "note": "Фильтра цензуры нет: ComfyUI запускает модель локально без модерации. "
                                      "Базовые веса могут слабо знать отдельные темы; есть LoRA и дообученные версии сообщества."}

models = []

# ===================== ВИДЕО =====================
models.append({
    "id": "wan22_ti2v_5b", "name": "Wan 2.2 TI2V 5B", "family": "wan22_5b", "kind": "video", "params_b": 5,
    "variants": [
        V("fp16", "FP16 (полное качество)", ["wan22_ti2v_5b_fp16", "umt5_xxl_fp8", "wan22_vae"], 8, 12, "fp16",
          main=["wan22_ti2v_5b_fp16"]),
        V("fp16_as_fp8", "FP16 → FP8 при загрузке (меньше видеопамяти)", ["wan22_ti2v_5b_fp16", "umt5_xxl_fp8", "wan22_vae"],
          6, 8, "fp8", weight_dtype="fp8_e4m3fn", main=["wan22_ti2v_5b_fp16"],
          note="Тот же файл FP16, ComfyUI сжимает веса до FP8 при загрузке: вдвое меньше видеопамяти, качество чуть ниже."),
    ],
    "extras": [
        {"id": "fun_control", "title": "Wan 2.2 Fun Control 5B — управление глубиной/контуром/позой",
         "files": ["wan22_fun_control_5b_bf16"], "enables_modes": ["depth"], "default_selected": True},
        {"id": "fun_inpaint", "title": "Wan 2.2 Fun Inpaint 5B — первый и последний кадр",
         "files": ["wan22_fun_inpaint_5b_bf16"], "enables_modes": ["flf"], "default_selected": True},
    ] + tools(),
    "pros": ["Лучшее соотношение качества и требований: работает на 8 ГБ видеопамяти",
             "Один файл умеет и текст→видео, и кадр→видео; 720p, 24 кадра/с",
             "Самые отлаженные воркфлоу в ComfyUI; лицензия Apache 2.0",
             "Режимы управления глубиной/контуром (Fun Control) и первый+последний кадр (Fun Inpaint)"],
    "cons": ["Нет генерации звука", "Заметно уступает Wan 2.2 14B по качеству",
             "Fun Control/Inpaint — отдельные файлы по 10 ГБ"],
    "license": "Apache 2.0", "default_selected": True,
    "modes": ["t2v", "t2i", "i2v", "depth", "flf"],
    "censorship": NOFILTER, "supported": True,
    "compute_dtypes": ["fp16", "bf16", "fp32"],
    "links": [HF + "Comfy-Org/Wan_2.2_ComfyUI_Repackaged", HF + "Wan-AI/Wan2.2-TI2V-5B"],
    "perf": {"rtx_spark_720p_1s": "≈ 20–40 с", "anchor": "Spark, 1280×704, 121 кадр, 20 шагов ≈ 650 с (оценка)"},
})

def wan14_variants():
    return [
        V("fp8", "FP8 scaled (2 × 14,3 ГБ)",
          ["wan22_t2v_high_14b_fp8", "wan22_t2v_low_14b_fp8", "wan22_i2v_high_14b_fp8", "wan22_i2v_low_14b_fp8",
           "umt5_xxl_fp8", "wan21_vae"], 12, 16, "fp8", main=["wan22_t2v_high_14b_fp8"],
          note="Файлы t2v и i2v — отдельные пары (high/low noise)."),
        V("fp16", "FP16 (полное качество, 2 × 28,6 ГБ)",
          ["wan22_t2v_high_14b_fp16", "wan22_t2v_low_14b_fp16", "wan22_i2v_high_14b_fp16", "wan22_i2v_low_14b_fp16",
           "umt5_xxl_fp16", "wan21_vae"], 24, 32, "fp16", main=["wan22_t2v_high_14b_fp16"]),
    ]

models.append({
    "id": "wan22_14b", "name": "Wan 2.2 A14B (T2V + I2V)", "family": "wan22_14b", "kind": "video", "params_b": 14,
    "variants": wan14_variants(),
    "extras": [{"id": "lightx2v", "title": "LightX2V — ускорение до 4 шагов (LoRA)",
                "files": ["wan22_t2v_lightx2v_high", "wan22_t2v_lightx2v_low", "wan22_i2v_lightx2v_high",
                          "wan22_i2v_lightx2v_low"], "enables_options": ["lightx2v"], "default_selected": True}],
    "pros": ["Лучшее общее качество среди открытых видеомоделей, хорошее движение и следование промпту",
             "Много LoRA и ускорителей (LightX2V — 4 шага)", "Лицензия Apache 2.0"],
    "cons": ["Нет генерации звука", "Два файла (high + low noise) на каждый режим — большой объём",
             "Медленная: минуты на 5 секунд видео без ускорителя"],
    "license": "Apache 2.0", "default_selected": False,
    "modes": ["t2v", "t2i", "i2v", "flf"], "censorship": NOFILTER, "supported": True,
    "compute_dtypes": ["fp16", "bf16", "fp32"],
    "links": [HF + "Comfy-Org/Wan_2.2_ComfyUI_Repackaged"],
    "perf": {"rtx_spark_720p_1s": "≈ 2–3 мин; с LightX2V ≈ 15–35 с",
             "anchor": "Spark, FP16, 640×640, 81 кадр, 20 шагов ≈ 370 с"},
})

models.append({
    "id": "ltx23", "name": "LTX-2.3 (видео + звук)", "family": "ltx23", "kind": "video", "params_b": 22,
    "variants": [
        V("dev_fp8", "Dev FP8 + дистилл-LoRA (как в шаблоне)", ["ltx23_dev_fp8", "ltx23_distilled_lora", "gemma3_12b_fp4",
          "ltx23_upscaler"], 16, 24, "fp8", main=["ltx23_dev_fp8"]),
        V("distilled_fp8", "Distilled FP8 (быстрее, без LoRA)", ["ltx23_distilled_fp8", "gemma3_12b_fp4", "ltx23_upscaler"],
          16, 24, "fp8", main=["ltx23_distilled_fp8"]),
        V("uncensored_fp8", "Uncensored FP8 (сборка сообщества, импорт вручную)",
          ["ltx23_uncensored_fp8", "gemma3_12b_fp4", "ltx23_upscaler"], 16, 24, "fp8", main=["ltx23_uncensored_fp8"],
          note="ChrisColeTech/LTX-2.3-uncensored-fp8: скачайте файл со страницы и подключите через импорт."),
    ],
    "pros": ["Видео и синхронный звук за один проход", "Быстрая: 8 + 3 шага в двух проходах с апскейлом латента",
             "До 4K@50 кадров/с, вертикальный формат, кадр→видео",
             "Видео по позе/глубине/контурам примера (IC-LoRA Union Control, 624 МБ)"],
    "cons": ["Большая: FP8 — около 29 ГБ плюс энкодер Gemma 3 12B; рекомендуется 16+ ГБ видеопамяти",
             "На видеокартах без BF16 (RTX 20, GTX 16) считается в FP32 — очень медленно",
             "Лицензия LTX-2 Community: платная для компаний с выручкой от $10 млн в год"],
    "extras": [{"id": "ic_union", "title": "IC-LoRA Union Control — видео по позе/глубине/контурам примера",
                "files": ["ltx23_ic_union_lora"], "enables_modes": ["control"], "default_selected": False}] + tools(),
    "license": "LTX-2 Community", "default_selected": False,
    "modes": ["t2v", "i2v", "control"],
    "censorship": {"filter": "none", "note": "Фильтра нет. Есть сборка сообщества uncensored (ChrisColeTech) и "
                                             "abliterated-LoRA для энкодера Gemma."},
    "supported": True, "compute_dtypes": ["bf16", "fp32"],
    "links": [HF + "Lightricks/LTX-2.3", HF + "Lightricks/LTX-2.3-fp8", HF + "ChrisColeTech/LTX-2.3-uncensored-fp8"],
    "perf": {"rtx_spark_720p_1s": "≈ 15–40 с (со звуком)", "anchor": "Spark, 1280×720, 5 с, 8+3 шага ≈ 120 с (оценка)"},
})

models.append({
    "id": "ltx25", "name": "LTX-2.5 (видео + звук)", "family": "ltx25", "kind": "video", "params_b": 22,
    "variants": [
        V("int8", "INT8 convrot (официальная сборка ComfyUI)", ["ltx25_int8", "ltx25_video_vae", "ltx25_audio_vae",
          "ltx25_te_int8", "ltx25_upscaler"], 16, 24, "int8", main=["ltx25_int8"]),
        V("fp8", "FP8 (unsloth, импорт вручную)", ["ltx25_fp8_unsloth", "ltx25_video_vae", "ltx25_audio_vae",
          "ltx25_te_int8", "ltx25_upscaler"], 14, 20, "fp8", main=["ltx25_fp8_unsloth"],
          note="unsloth/LTX-2.5-FP8: скачайте файл со страницы и подключите через импорт."),
    ],
    "pros": ["Новее и качественнее LTX-2.3, видео со звуком", "Дистиллированная модель: 8 + 3 шага",
             "Официальная INT8-сборка для ComfyUI"],
    "cons": ["INT8-файл 25 ГБ + энкодер Gemma 4 12B", "На RTX 20/GTX 16 — FP32-вычисления, очень медленно",
             "Лицензия LTX-2 Community"],
    "license": "LTX-2 Community", "default_selected": False, "modes": ["t2v", "i2v"],
    "censorship": NOFILTER, "supported": True, "compute_dtypes": ["bf16", "fp32"],
    "links": [HF + "Lightricks/LTX-2.5", HF + "unsloth/LTX-2.5-FP8"],
    "perf": {"rtx_spark_720p_1s": "≈ 15–40 с (со звуком)", "anchor": "Spark, 1280×720, 5 с ≈ 100 с (оценка)"},
})

models.append({
    "id": "hunyuan15", "name": "HunyuanVideo 1.5 (720p)", "family": "hunyuan15", "kind": "video", "params_b": 8.3,
    "variants": [
        V("fp16", "FP16 (720p T2V + I2V)", ["hy15_720p_t2v_fp16", "hy15_720p_i2v_fp16", "hy15_vae", "qwen25vl_7b_fp8",
          "byt5_glyph", "sigclip_384"], 12, 16, "fp16", main=["hy15_720p_t2v_fp16"]),
        V("fp16_as_fp8", "FP16 → FP8 при загрузке", ["hy15_720p_t2v_fp16", "hy15_720p_i2v_fp16", "hy15_vae",
          "qwen25vl_7b_fp8", "byt5_glyph", "sigclip_384"], 8, 12, "fp8", weight_dtype="fp8_e4m3fn",
          main=["hy15_720p_t2v_fp16"]),
    ],
    "pros": ["Лёгкая (8.3B) при высоком качестве, стабильная во времени",
             "Реализм, аниме, 3D; рендер текста в кадре", "Работает в FP16 — подходит для RTX 20"],
    "cons": ["Нет звука", "Для 720p нужно 14+ ГБ видеопамяти с выгрузкой", "T2V и I2V — разные файлы по 16,7 ГБ"],
    "license": "Tencent Hunyuan Community", "default_selected": False, "modes": ["t2v", "i2v"],
    "censorship": NOFILTER, "supported": True, "compute_dtypes": ["fp16", "bf16", "fp32"],
    "links": [HF + "Comfy-Org/HunyuanVideo_1.5_repackaged", HF + "tencent/HunyuanVideo-1.5"],
    "perf": {"rtx_spark_720p_1s": "≈ 45–90 с", "rtx_spark_480p_1s": "≈ 15–30 с (distilled)",
             "anchor": "Spark, 1280×720, 25 кадров, 20 шагов ≈ 70 с (оценка)"},
})

models.append({
    "id": "minimax_h3", "name": "MiniMax H3 (видео + звук)", "family": "minimax_h3", "kind": "video", "params_b": 33,
    "variants": [
        V("int8_nvfp4te", "INT8 + энкодер NVFP4 (как в шаблоне, для RTX 50 / Spark)",
          ["mmh3_int8", "mmh3_video_vae_int8", "mmh3_audio_vae", "mmh3_te_nvfp4"], 24, 48, "int8",
          main=["mmh3_int8"], vendors=["nvidia"], arch_ok=NV_FP4_FAST),
        V("int8", "INT8 (энкодер INT8 — для любых видеокарт)",
          ["mmh3_int8", "mmh3_video_vae_int8", "mmh3_audio_vae", "mmh3_te_int8"], 24, 48, "int8", main=["mmh3_int8"]),
    ],
    "extras": [{"id": "turbo", "title": "Turbo LoRA — 8 шагов вместо 20", "files": ["mmh3_turbo_lora"],
                "enables_options": ["turbo"], "default_selected": True}],
    "pros": ["Самая сильная открытая видеомодель (топ-3 Artificial Analysis в T2V и I2V)",
             "Видео со стерео-звуком за один проход", "Нативная поддержка в ComfyUI"],
    "cons": ["Минимальная загрузка ≈ 42,5 ГБ; на 12 ГБ видеопамяти — только с выгрузкой",
             "Открытые веса — до 768p", "На RTX 20/GTX 16 — FP32-вычисления, крайне медленно",
             "Лицензия MiniMax H3 Community: территориальные ограничения — проверьте, разрешено ли использование в вашей стране"],
    "license": "MiniMax H3 Community (ограничения по регионам)", "default_selected": False,
    "modes": ["t2v", "i2v"], "censorship": NOFILTER, "supported": True, "compute_dtypes": ["bf16", "fp32"],
    "links": [HF + "MiniMaxAI/MiniMax-H3", HF + "Comfy-Org/MiniMax-H3"],
    "perf": {"rtx_spark_480p_5s": "≈ 360 с", "rtx_spark_480p_1s": "≈ 70 с"},
})

# ===================== ФОТО =====================
models.append({
    "id": "z_image_turbo", "name": "Z-Image-Turbo", "family": "z_image", "kind": "image", "params_b": 6,
    "variants": [
        V("bf16", "BF16 (полное качество, 12,3 ГБ)", ["zit_bf16", "qwen3_4b", "flux_ae"], 12, 16, "bf16", main=["zit_bf16"]),
        V("int8", "INT8 convrot (6,2 ГБ) — для 8 ГБ видеопамяти", ["zit_int8", "qwen3_4b_fp8", "flux_ae"], 6, 8, "int8",
          main=["zit_int8"]),
        V("nvfp4", "NVFP4 (4,5 ГБ) — только RTX 50 / Blackwell", ["zit_nvfp4", "qwen3_4b_fp8", "flux_ae"], 5, 8, "nvfp4",
          main=["zit_nvfp4"], arch_ok=["sm_100", "sm_103", "sm_120", "sm_121"], vendors=["nvidia"]),
    ],
    "extras": [{"id": "fun_union", "title": "Fun ControlNet Union — картинка по позе/глубине/контурам примера (3,1 ГБ)",
                "files": ["zit_fun_union"], "enables_modes": ["control"], "default_selected": False}] + tools(),
    "pros": ["Рекомендуется для фото на видеокартах 8 ГБ: 8 шагов без CFG — секунды на картинку (INT8)",
             "Сильный фотореализм и кожа, хорошо рисует текст (английский и китайский)",
             "Лицензия Apache 2.0; поза / глубина / контуры из фото-примера (Fun ControlNet Union)",
             "Энкодер Qwen3-4B понимает длинные и структурированные промпты, в том числе JSON"],
    "cons": ["Дистиллированная: меньше разнообразия между seed, негативный промпт не работает (CFG 1)",
             "LoRA лучше обучать на базовой Z-Image; часть LoRA для Turbo — с Civitai"],
    "license": "Apache 2.0", "default_selected": False, "modes": ["t2i", "control"],
    "censorship": {"filter": "none", "note": "Встроенного фильтра нет (подтверждено сообществом): ComfyUI запускает "
                                            "модель локально без модерации."}, "supported": True, "compute_dtypes": ["bf16", "fp16", "fp32"],
    "links": [HF + "Comfy-Org/z_image_turbo", HF + "Tongyi-MAI/Z-Image-Turbo",
              HF + "alibaba-pai/Z-Image-Turbo-Fun-Controlnet-Union"],
    "perf": {"rtx_spark_1024": "≈ 6–10 с (8 шагов)"},
})
models.append({
    "id": "z_image", "name": "Z-Image (базовая)", "family": "z_image", "kind": "image", "params_b": 6,
    "variants": [
        V("bf16", "BF16 (полное качество, 12,3 ГБ)", ["zi_bf16", "qwen3_4b", "flux_ae"], 12, 16, "bf16", main=["zi_bf16"]),
        V("int8", "INT8 convrot (6,2 ГБ) — для 8 ГБ видеопамяти", ["zi_int8", "qwen3_4b_fp8", "flux_ae"], 6, 8, "int8",
          main=["zi_int8"]),
    ],
    "pros": ["Недистиллированная: настоящий CFG и негативный промпт, больше разнообразия между seed",
             "Лучшая основа для LoRA: обучение и подключение без потерь качества",
             "Лицензия Apache 2.0; общие с Turbo энкодер и VAE — скачиваются один раз"],
    "cons": ["Медленнее Turbo: 25 шагов с CFG (два прохода на шаг)", "Без ускорения качество кожи ниже, чем у Turbo",
             "Реалистичный контент для взрослых рисует слабее Turbo (есть дообученные версии сообщества)"],
    "license": "Apache 2.0", "default_selected": False, "modes": ["t2i"],
    "censorship": NOFILTER, "supported": True, "compute_dtypes": ["bf16", "fp16", "fp32"],
    "links": [HF + "Comfy-Org/z_image", HF + "Tongyi-MAI/Z-Image"],
    "perf": {"rtx_spark_1024": "≈ 45–60 с (25 шагов, CFG 4)"},
})
ANIMA_LIC = "CircleStone Labs Non-Commercial"
ANIMA_CENSOR = {"filter": "none",
                "note": "Фильтра цензуры нет. Но в обучающих данных (Danbooru) много картинок с мозаикой и чёрными "
                        "полосами — модель иногда сама их рисует. Добавьте в промпт тег «uncensored», а в негатив — "
                        "«censored, mosaic censoring, bar censor» (в приложении уже в негативе по умолчанию)."}
ANIMA_CONS = ["Некоммерческая лицензия: саму модель нельзя использовать в коммерческих сервисах и продуктах "
              "без отдельной лицензии (готовые картинки продавать можно)",
              "Аниме и иллюстрация — не для фотореализма", "Энкодер Qwen3-0.6B: русский понимает слабо — пишите по-английски"]
models.append({
    "id": "anima", "name": "Anima (аниме и иллюстрация)", "family": "anima", "kind": "image", "params_b": 2,
    "variants": [
        V("aesthetic", "Aesthetic v1.0 — красивый стиль по умолчанию (4,2 ГБ)", ["anima_aesthetic", "qwen3_06b_base",
          "qwen_image_vae"], 6, 8, "bf16", main=["anima_aesthetic"]),
        V("base", "Base v1.0 — максимум гибкости, лучшая основа для LoRA (4,2 ГБ)", ["anima_base", "qwen3_06b_base",
          "qwen_image_vae"], 6, 8, "bf16", main=["anima_base"]),
    ],
    "pros": ["Лёгкая (2B): работает на 6–8 ГБ видеопамяти",
             "Сильная в аниме, манге и нефотореалистичной иллюстрации; понимает теги Danbooru и обычный английский",
             "Aesthetic — готовый красивый стиль; Base — максимум разнообразия и основа для обучения LoRA; "
             "быстрая версия — отдельная модель «Anima Turbo» (8 шагов)"],
    "cons": ANIMA_CONS,
    "license": ANIMA_LIC, "default_selected": False, "modes": ["t2i"],
    "censorship": ANIMA_CENSOR, "supported": True, "compute_dtypes": ["bf16", "fp16", "fp32"],
    "links": [HF + "circlestone-labs/Anima"],
    "perf": {"rtx_spark_1024": "≈ 15–25 с (30 шагов, CFG 4)"},
})
models.append({
    "id": "anima_turbo", "name": "Anima Turbo (8 шагов)", "family": "anima", "kind": "image", "params_b": 2,
    "variants": [V("turbo", "Turbo v1.1 (4,2 ГБ)", ["anima_turbo", "qwen3_06b_base", "qwen_image_vae"], 6, 8, "bf16",
                   main=["anima_turbo"])],
    "pros": ["Дистиллированная Anima: 8 шагов без CFG — в 6–8 раз быстрее базовой; авторы советуют начинать с неё",
             "Стабильный сильный стиль по умолчанию; общие с Anima энкодер и VAE"],
    "cons": ["Меньше разнообразия, негативный промпт не действует (CFG 1)"] + ANIMA_CONS,
    "license": ANIMA_LIC, "default_selected": False, "modes": ["t2i"],
    "censorship": ANIMA_CENSOR, "supported": True, "compute_dtypes": ["bf16", "fp16", "fp32"],
    "links": [HF + "circlestone-labs/Anima"],
    "perf": {"rtx_spark_1024": "≈ 3–5 с (8 шагов)"},
})
models.append({
    "id": "krea2_turbo", "name": "Krea 2 Turbo", "family": "krea2", "kind": "image", "params_b": 12,
    "variants": [
        V("fp8", "FP8 scaled", ["krea2_turbo_fp8", "qwen3vl_4b_fp8", "qwen_image_vae"], 10, 16, "fp8", main=["krea2_turbo_fp8"]),
        V("int8", "INT8 convrot", ["krea2_turbo_int8", "qwen3vl_4b_fp8", "qwen_image_vae"], 10, 16, "int8", main=["krea2_turbo_int8"]),
    ],
    "pros": ["Сильный фотореализм, близка к GPT Image 2 по стилю", "Turbo: 8 шагов",
             "Одна из наименее цензурированных открытых моделей",
             "Стиль по картинке-примеру (Style Reference LoRA, 436 МБ)"],
    "cons": ["Лицензия Krea 2 Community: ограничения для компаний от 50 сотрудников",
             "Экосистема LoRA пока меньше, чем у Flux и SDXL"],
    "extras": [{"id": "style_ref", "title": "Style Reference LoRA — стиль по картинке-примеру",
                "files": ["krea2_style_ref_lora"], "enables_modes": ["ref"], "default_selected": False}],
    "license": "Krea 2 Community", "default_selected": False, "modes": ["t2i", "ref"],
    "censorship": NOFILTER, "supported": True, "compute_dtypes": ["bf16", "fp16", "fp32"],
    "links": [HF + "Comfy-Org/Krea-2"], "perf": {"rtx_spark_1024": "≈ 12–17 с (8 шагов)"},
})
models.append({
    "id": "flux2_dev", "name": "FLUX.2 [dev]", "family": "flux2", "kind": "image", "params_b": 32,
    "variants": [
        V("fp8", "FP8 mixed + энкодер FP8", ["flux2_dev_fp8mixed", "mistral3_flux2_fp8", "flux2_vae"], 24, 40, "fp8",
          main=["flux2_dev_fp8mixed"]),
        V("fp8_te_bf16", "FP8 mixed + энкодер BF16", ["flux2_dev_fp8mixed", "mistral3_flux2_bf16", "flux2_vae"], 24, 40,
          "fp8", main=["flux2_dev_fp8mixed"]),
    ],
    "extras": [{"id": "turbo", "title": "Turbo LoRA — 8 шагов", "files": ["flux2_turbo_lora"],
                "enables_options": ["turbo"], "default_selected": False}],
    "pros": ["Максимальное качество в семействе FLUX", "Генерация и редактирование, до 10 референсов (в приложении — до 6 примеров)"],
    "cons": ["32B + энкодер Mistral 24B — очень тяжёлая", "Некоммерческая лицензия"],
    "license": "FLUX Non-Commercial", "default_selected": False, "modes": ["t2i", "ref"],
    "censorship": NOFILTER, "supported": True, "compute_dtypes": ["bf16", "fp16", "fp32"],
    "links": [HF + "Comfy-Org/flux2-dev"], "perf": {"rtx_spark_1024": "≈ 45 с (NVFP4) – 2,3 мин (BF16), 28 шагов"},
})
models.append({
    "id": "flux2_klein_4b", "name": "FLUX.2 [klein] 4B", "family": "flux2_klein", "kind": "image", "params_b": 4,
    "variants": [
        V("bf16", "BF16 (дистиллированная, 4 шага)", ["klein4b_bf16", "qwen3_4b", "flux2_vae"], 8, 12, "bf16", main=["klein4b_bf16"]),
        V("fp8", "FP8 (дистиллированная, 4 шага)", ["klein4b_fp8", "qwen3_4b_fp8", "flux2_vae"], 6, 8, "fp8", main=["klein4b_fp8"]),
    ],
    "pros": ["Около секунды на картинку на современных картах", "Генерация и редактирование в одной модели: режим «По примеру» — до 4 картинок",
             "Лицензия Apache 2.0", "Работает на 8 ГБ"],
    "cons": ["Качество ниже, чем у больших моделей"],
    "license": "Apache 2.0", "default_selected": False, "modes": ["t2i", "ref"],
    "censorship": NOFILTER, "supported": True, "compute_dtypes": ["bf16", "fp16", "fp32"],
    "links": [HF + "Comfy-Org/flux2-klein", HF + "black-forest-labs/FLUX.2-klein-4B"],
    "perf": {"rtx_spark_1024": "≈ 2–4 с (4 шага)"},
})
models.append({
    "id": "flux2_klein_9b", "name": "FLUX.2 [klein] 9B", "family": "flux2_klein", "kind": "image", "params_b": 9,
    "variants": [
        V("fp8", "FP8 (дистиллированная, 4 шага)", ["klein9b_fp8", "qwen3_8b_fp8", "flux2_small_decoder"], 10, 12, "fp8",
          main=["klein9b_fp8"]),
    ],
    "pros": ["Лучше 4B по композиции", "4 шага — несколько секунд на картинку",
             "Режим «По примеру»: редактирование и сборка сцены из 4 картинок"],
    "cons": ["Некоммерческая лицензия", "Репозиторий BFL может требовать токен Hugging Face"],
    "license": "FLUX Non-Commercial", "default_selected": False, "modes": ["t2i", "ref"],
    "censorship": NOFILTER, "supported": True, "compute_dtypes": ["bf16", "fp16", "fp32"],
    "links": [HF + "black-forest-labs/FLUX.2-klein-9B"], "perf": {"rtx_spark_1024": "≈ 3–5 с (4 шага)"},
})
models.append({
    "id": "flux1_dev", "name": "FLUX.1 [dev] / Krea-dev", "family": "flux1", "kind": "image", "params_b": 12,
    "variants": [
        V("krea_fp8", "FLUX.1 Krea-dev FP8 (фотореализм)", ["flux1_krea_dev_fp8", "t5xxl_fp8", "clip_l", "flux_ae"], 8, 16,
          "fp8", main=["flux1_krea_dev_fp8"]),
        V("dev_fp16", "FLUX.1 dev FP16", ["flux1_dev_fp16", "t5xxl_fp16", "clip_l", "flux_ae"], 16, 24, "fp16",
          main=["flux1_dev_fp16"]),
        V("dev_fp8_ckpt", "FLUX.1 dev FP8 (всё в одном файле)", ["flux1_dev_fp8_ckpt"], 8, 16, "fp8",
          main=["flux1_dev_fp8_ckpt"]),
    ],
    "pros": ["Хорошая анатомия и руки, сильное следование промпту",
             "Огромная экосистема LoRA и файнтюнов (в том числе без цензуры на Civitai)", "FP16-вычисления — подходит для RTX 20"],
    "cons": ["Старее FLUX.2, Krea 2 и Qwen-Image", "Некоммерческая лицензия"],
    "license": "FLUX.1 Non-Commercial", "default_selected": False, "modes": ["t2i"],
    "censorship": NOFILTER, "supported": True, "compute_dtypes": ["bf16", "fp16", "fp32"],
    "links": [HF + "Comfy-Org/flux1-dev", HF + "Comfy-Org/FLUX.1-Krea-dev_ComfyUI"],
    "perf": {"rtx_spark_1024": "≈ 3 с (NVFP4) – 33 с (FP16), 20 шагов"},
})
models.append({
    "id": "qwen_image", "name": "Qwen-Image", "family": "qwen_image", "kind": "image", "params_b": 20,
    "variants": [
        V("fp8", "FP8 e4m3fn", ["qwen_image_fp8", "qwen25vl_7b_fp8", "qwen_image_vae"], 12, 24, "fp8", main=["qwen_image_fp8"]),
        V("bf16", "BF16 (полное качество)", ["qwen_image_bf16", "qwen25vl_7b_fp8", "qwen_image_vae"], 24, 48, "bf16",
          main=["qwen_image_bf16"]),
    ],
    "extras": [{"id": "lightning", "title": "Lightning LoRA — 8 шагов", "files": ["qwen_image_lightning8"],
                "enables_options": ["lightning"], "default_selected": True},
               {"id": "union_control", "title": "Union Control LoRA — картинка по позе/глубине/контурам примера",
                "files": ["qwen_image_union_lora"], "enables_modes": ["control"], "default_selected": False}]
              + tools(),
    "pros": ["Лучший рендер текста на картинках, в том числе многоязычный", "Лицензия Apache 2.0",
             "Поза / глубина / контуры из фото-примера (Union Control LoRA, 900 МБ)"],
    "cons": ["20B — тяжёлая: FP8 — 20,4 ГБ плюс энкодер 9,4 ГБ",
             "На RTX 20/GTX 16 — FP32-вычисления (нет BF16), медленно"],
    "license": "Apache 2.0", "default_selected": False, "modes": ["t2i", "control"],
    "censorship": {"filter": "none", "note": "Встроенного фильтра нет (подтверждено сообществом): ComfyUI запускает "
                                            "модель локально без модерации."}, "supported": True, "compute_dtypes": ["bf16", "fp32"],
    "links": [HF + "Comfy-Org/Qwen-Image_ComfyUI"], "perf": {"rtx_spark_1024": "≈ 55–60 с (50 шагов)"},
})
models.append({
    "id": "ideogram4", "name": "Ideogram 4.0", "family": "ideogram4", "kind": "image", "params_b": 9.3,
    "variants": [
        V("fp8", "FP8 scaled (основная + unconditional)", ["ideogram4_fp8", "ideogram4_uncond_fp8", "qwen3vl_8b_fp8",
          "flux2_vae"], 16, 24, "fp8", main=["ideogram4_fp8", "ideogram4_uncond_fp8"]),
        V("int8", "INT8 convrot (основная + unconditional)", ["ideogram4_int8", "ideogram4_uncond_int8", "qwen3vl_8b_fp8",
          "flux2_vae"], 16, 24, "int8", main=["ideogram4_int8", "ideogram4_uncond_int8"]),
    ],
    "pros": ["Лучшая типографика и текст на изображениях, нативное 2K",
             "Структурированные JSON-промпты: точный контроль композиции, цвета и текста"],
    "cons": ["Некоммерческая лицензия", "Две модели (основная + unconditional) — двойной объём",
             "На RTX 20/GTX 16 — FP32-вычисления, медленно"],
    "license": "Ideogram 4 Non-Commercial", "default_selected": False, "modes": ["t2i"],
    "censorship": {"filter": "none",
                   "note": "В официальном пайплайне Ideogram есть встроенный фильтр безопасности, но в нативной "
                           "реализации ComfyUI (comfy/ldm/ideogram4, nodes_ideogram4) кода фильтра нет — локально "
                           "через это приложение изображения не блокируются. Сами веса обучены осторожно."},
    "supported": True, "compute_dtypes": ["bf16", "fp32"],
    "links": [HF + "Comfy-Org/Ideogram-4", "https://github.com/ideogram-oss/ideogram4"],
    "perf": {"rtx_spark_1024": "≈ 20–40 с"},
})
models.append({
    "id": "hunyuan_image3", "name": "HunyuanImage 3.0", "family": "hunyuan_image3", "kind": "image", "params_b": 80,
    "variants": [],
    "pros": ["Крупнейшая открытая модель (80B MoE), лучше всех понимает сложные промпты"],
    "cons": ["≈ 160–169 ГБ весов, официально 3 × 80 ГБ видеопамяти",
             "Не поддерживается движком ComfyUI (нет нативной реализации) — генерация в приложении недоступна"],
    "license": "Tencent Hunyuan Community", "default_selected": False, "modes": [],
    "censorship": NOFILTER, "supported": False,
    "unsupported_reason": "В ComfyUI нет нативной поддержки HunyuanImage 3.0 (ноябрь 2026). Модель показана для справки.",
    "links": [HF + "tencent/HunyuanImage-3.0"], "perf": {"rtx_spark_1024": "≈ 2–5 мин (только квантованная)"},
})
models.append({
    "id": "sdxl", "name": "SDXL 1.0 (+ файнтюны)", "family": "sdxl", "kind": "image", "params_b": 3.5,
    "variants": [V("fp16", "SDXL Base 1.0", ["sdxl_base"], 6, 8, "fp16", main=["sdxl_base"])],
    "pros": ["Самая большая экосистема: тысячи файнтюнов, LoRA и ControlNet, в том числе без цензуры",
             "Работает на 8 ГБ, быстрая; можно подставить любой SDXL-чекпойнт с Civitai"],
    "cons": ["Устаревшая архитектура: хуже следует промпту, слабее руки и текст"],
    "license": "CreativeML OpenRAIL++-M", "default_selected": False, "modes": ["t2i"],
    "censorship": NOFILTER, "supported": True, "compute_dtypes": ["fp16", "bf16", "fp32"],
    "links": [HF + "stabilityai/stable-diffusion-xl-base-1.0", "https://civitai.com/models"],
    "perf": {"rtx_spark_1024": "≈ 11 с (30 шагов)"},
})

# ===================== ИНСТРУМЕНТЫ =====================
models.append({
    "id": "qwen35_vl_describe", "name": "Описание референса (Qwen3.5 VL)", "family": "qwen35", "kind": "describe",
    "params_b": 4,
    "variants": [
        dict(V("4b_free", "4B без цензуры — рекомендуется (9,1 ГБ, huihui abliterated)", ["qwen35_4b_abliterated"],
               8, 12, "bf16", main=["qwen35_4b_abliterated"],
               note="Описывает всё в кадре, включая обнажённую натуру и сцены для взрослых, без отказов и "
                    "смягчений. Скачивается двумя частями и склеивается в один файл (нужно вдвое больше места "
                    "на время загрузки)."), uncensored=True),
        dict(V("2b_free", "2B без цензуры — для слабого железа (4,6 ГБ)", ["qwen35_2b_abliterated"], 4, 6, "bf16",
               main=["qwen35_2b_abliterated"], note="Без отказов и смягчений; детали описывает проще, чем 4B."),
             uncensored=True),
        dict(V("9b_free", "9B без цензуры — точнее, для мощных видеокарт (19,3 ГБ)", ["qwen35_9b_abliterated"],
               16, 24, "bf16", main=["qwen35_9b_abliterated"],
               note="Без отказов; скачивается четырьмя частями и склеивается в один файл."), uncensored=True),
        V("4b", "4B стандартная (9,3 ГБ, Comfy-Org)", ["qwen35_4b_bf16"], 8, 12, "bf16", main=["qwen35_4b_bf16"],
          note="Официальная Qwen3.5: может отказываться или смягчать описание откровенных фото."),
        V("2b", "2B стандартная (4,6 ГБ)", ["qwen35_2b_bf16"], 4, 6, "bf16", main=["qwen35_2b_bf16"],
          note="Официальная Qwen3.5: может отказываться или смягчать описание откровенных фото."),
        V("9b", "9B стандартная (19,3 ГБ)", ["qwen35_9b_bf16"], 16, 24, "bf16", main=["qwen35_9b_bf16"],
          note="Официальная Qwen3.5: может отказываться или смягчать описание откровенных фото."),
    ],
    "pros": ["По фото-референсу пишет дизайн-скрипт на английском в JSON: свет, кадр, поза, одежда, волосы, "
             "цвет и грейдинг — готовый промпт для генерации",
             "Варианты «без цензуры» (huihui abliterated) описывают всё в кадре, включая обнажённую натуру, без "
             "отказов; визуальная часть модели та же, что у оригинала",
             "Разделы описания выбираются галочками; работает локально, без интернета; лицензия Apache 2.0"],
    "cons": ["Оценки фокусного расстояния, температуры света и плёнки — приблизительные",
             "«Без цензуры» — сообщество, не Qwen: качество чуть ниже оригинала, 4B/9B скачиваются частями",
             "2B заметно проще описывает детали; 9B требует 24 ГБ видеопамяти; на процессоре — минуты"],
    "license": "Apache 2.0", "default_selected": False, "modes": [],
    "censorship": {"filter": "none",
                   "note": "Фильтра в приложении нет. Варианты «без цензуры» (abliterated) не отказываются описывать "
                           "откровенные кадры; «стандартные» (официальная Qwen3.5) могут уклоняться."},
    "supported": True, "compute_dtypes": ["bf16", "fp16", "fp32"],
    "links": [HF + "huihui-ai/Huihui-Qwen3.5-4B-abliterated", HF + "Comfy-Org/Qwen3.5", HF + "Qwen/Qwen3.5-4B",
              "https://docs.comfy.org/tutorials/llm/qwen/qwen3_5"],
    "perf": {"rtx_spark_describe": "≈ 15–40 с (4B)"},
})

for _fid, _est in EST.items():
    if files[_fid].get("size_gb") is None:
        files[_fid]["est_size_gb"] = _est

# Насколько модель понимает русский промпт (по текстовому энкодеру)
PROMPT_LANG = {
    "sdxl": ("en_only", "SDXL (CLIP) понимает только английский — переведите промпт."),
    "flux1_dev": ("en_only", "FLUX.1 (T5) почти не понимает русский — переведите промпт."),
    "anima": ("en_better", "Anima: теги Danbooru через запятую (строчными, без «_») и/или 2+ предложения по-английски; "
                           "в начало можно «masterpiece, best quality, score_7, safe,», художника — через @."),
    "anima_turbo": ("en_better", "Anima: теги Danbooru через запятую (строчными, без «_») и/или 2+ предложения "
                                 "по-английски; художника — через @."),
    "wan22_ti2v_5b": ("en_better", "Wan (umT5) понимает русский слабо: детали света и камеры теряются — лучше перевести."),
    "wan22_14b": ("en_better", "Wan (umT5) понимает русский слабо: детали света и камеры теряются — лучше перевести."),
}
# Как писать промпт для модели («Улучшить промпт», genstudio/enhance.py): семейство стиля и лимит длины.
PROMPT_STYLE = {
    "wan22_ti2v_5b": {"family": "video", "max_words": 120}, "wan22_14b": {"family": "video", "max_words": 120},
    "ltx23": {"family": "video", "max_words": 160}, "ltx25": {"family": "video", "max_words": 160},
    "hunyuan15": {"family": "video", "max_words": 120}, "minimax_h3": {"family": "video", "max_words": 120},
    "anima": {"family": "anima_tags", "max_words": 90}, "anima_turbo": {"family": "anima_tags", "max_words": 90},
    "sdxl": {"family": "sdxl_tags", "max_words": 60},
    "ideogram4": {"family": "ideogram", "max_words": 200},
    "z_image_turbo": {"family": "photo_nl", "max_words": 200, "no_negative": True},
    "flux2_klein_4b": {"family": "photo_nl", "max_words": 200, "no_negative": True},
    "flux2_klein_9b": {"family": "photo_nl", "max_words": 200, "no_negative": True},
    "flux1_dev": {"family": "photo_nl", "max_words": 200, "no_negative": True},
    "flux2_dev": {"family": "photo_nl", "max_words": 200, "no_negative": True},
    "krea2_turbo": {"family": "photo_nl", "max_words": 200, "no_negative": True},
}
for _m in models:
    if _m.get("kind") in ("image", "video"):
        _m["prompt_style"] = dict(PROMPT_STYLE.get(_m["id"], {"family": "video" if _m["kind"] == "video" else "photo_nl",
                                                              "max_words": 120 if _m["kind"] == "video" else 200}))
# Метки референсов в промпте («@image1», «@image2» — по слотам режима) → как их понимает модель (по режимам).
# Строка с {n} — номер примера; список — фраза для каждого слота по порядку; "" — метка убирается.
# FLUX.2 dev/klein: «image 1», «image 2» (docs.bfl.ai, Multi-reference editing: «the woman in image 2»).
# Krea 2 Style Reference LoRA: стиль берётся из картинки, промпт описывает только содержание — метка убирается.
# Кадр → видео / первый+последний кадр: «the first frame» / «the last frame»; карты управления — «the reference image».
# Модели и режимы без входных картинок — метки убираются.
REF_TAG = {
    "flux2_dev": {"ref": "image {n}"}, "flux2_klein_4b": {"ref": "image {n}"}, "flux2_klein_9b": {"ref": "image {n}"},
    "krea2_turbo": {"ref": ""},
    "wan22_ti2v_5b": {"i2v": ["the first frame"], "flf": ["the first frame", "the last frame"],
                      "depth": ["the reference image", "the reference image"]},
    "wan22_14b": {"i2v": ["the first frame"], "flf": ["the first frame", "the last frame"]},
    "ltx23": {"i2v": ["the first frame"], "control": ["the reference image", "the first frame"]},
    "ltx25": {"i2v": ["the first frame"]}, "hunyuan15": {"i2v": ["the first frame"]},
    "minimax_h3": {"i2v": ["the first frame"]},
    "z_image_turbo": {"control": ["the reference image"]}, "qwen_image": {"control": ["the reference image"]},
}
for _m in models:
    if _m["id"] in REF_TAG:
        _m["ref_tag"] = REF_TAG[_m["id"]]
for _m in models:
    _lang, _note = PROMPT_LANG.get(_m["id"], ("multi", "Понимает русский, но на английском результат обычно точнее."))
    _m["prompt_lang"] = _lang
    _m["prompt_lang_note"] = _note

# Насколько базовые веса умеют откровенные сцены (обнажённое тело). Это не фильтр (фильтров нет),
# а то, что модель видела при обучении: модели, обученные без NSFW, сами дорисовывают одежду.
NSFW = {
    "z_image_turbo": ("good", "Обнажённую натуру и откровенные сцены рисует уверенно (по отзывам сообщества)."),
    "z_image": ("weak", "Реалистичную обнажённую натуру рисует хуже Turbo — для такого лучше Z-Image-Turbo или LoRA."),
    "anima": ("good", "Откровенные иллюстрации рисует; против мозаики/полос — тег «uncensored»."),
    "anima_turbo": ("good", "Откровенные иллюстрации рисует; против мозаики/полос — тег «uncensored»."),
    "sdxl": ("weak", "Базовая SDXL знает обнажённую натуру слабо; дообученные чекпойнты и LoRA с Civitai — хорошо."),
    "qwen_image": ("weak", "Фильтра нет, но анатомия обнажённого тела слабая — нужны LoRA."),
    "wan22_ti2v_5b": ("weak", "Обнажённое тело знает частично, детали анатомии слабые — нужны LoRA."),
    "wan22_14b": ("weak", "Обнажённое тело знает частично, детали анатомии слабые — нужны LoRA."),
    "flux1_dev": ("poor", "Обучена без откровенного контента: на такие промпты обычно дорисовывает одежду."),
    "flux2_dev": ("poor", "Обучена без откровенного контента: на такие промпты обычно дорисовывает одежду."),
    "flux2_klein_4b": ("poor", "Обучена без откровенного контента: на такие промпты обычно дорисовывает одежду."),
    "flux2_klein_9b": ("poor", "Обучена без откровенного контента: на такие промпты обычно дорисовывает одежду."),
    "ideogram4": ("poor", "Обнажённое тело не рисует — так обучена."),
}
for _m in models:
    if _m.get("kind") == "describe":
        continue
    _lvl, _note = NSFW.get(_m["id"], ("unknown", "Насколько модель умеет откровенные сцены — не проверено."))
    _m["censorship"] = dict(_m.get("censorship") or {})  # словарь мог быть общим для нескольких моделей
    _m["censorship"]["nsfw"] = _lvl
    _m["censorship"]["nsfw_note"] = _note
    _m["censorship"]["nsfw_alt"] = "z_image_turbo"

catalog = {"version": 1, "updated": date.today().isoformat(), "files": files, "models": models, "tools": tools()}

if __name__ == "__main__":
    out = os.path.join(os.path.dirname(__file__), "..", "genstudio", "catalog.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(catalog, f, ensure_ascii=False, indent=1)
    print("written", os.path.abspath(out), len(files), "files", len(models), "models")
