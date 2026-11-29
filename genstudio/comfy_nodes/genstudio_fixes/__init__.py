"""Исправления ComfyUI, которые подключает GenStudio (своих нод не добавляет).

1. Сохранение SDXL/SD2-чекпойнта (CheckpointSave) на видеокарте падало:
   «empty(): argument 'device' must be torch.device, not FakeDevice».
   При динамической загрузке весов ComfyUI отдаёт на сохранение «ленивые»
   тензоры (LazyCastingParam) с фиктивным device, а склейка q/k/v текстового
   энкодера (diffusers_convert.cat_tensors) создаёт буфер на этом device.
   Перед склейкой и транспонированием материализуем такие тензоры на CPU (с применёнными LoRA).
"""
import logging

NODE_CLASS_MAPPINGS = {}
NODE_DISPLAY_NAME_MAPPINGS = {}


def _materialize(t):
    dev = getattr(t, "device", None)
    if dev is not None and not hasattr(dev, "__torch_function__") and getattr(dev, "type", "") == "comfy-lazy-caster":
        return t.to("cpu")
    return t


def _apply():
    try:
        import comfy.diffusers_convert as dc
    except Exception as e:  # движок другой версии — просто ничего не делаем
        logging.warning("genstudio_fixes: diffusers_convert недоступен: %s", e)
        return
    orig = getattr(dc, "cat_tensors", None)
    if orig is None or getattr(orig, "_genstudio", False):
        return

    def cat_tensors(tensors):
        tensors = [_materialize(t) for t in tensors]
        return orig(tensors)

    cat_tensors._genstudio = True
    dc.cat_tensors = cat_tensors

    # там же text_projection транспонируется — тоже материализуем всё заранее
    conv = getattr(dc, "convert_text_enc_state_dict_v20", None)
    if conv is not None and not getattr(conv, "_genstudio", False):
        def convert_text_enc_state_dict_v20(text_enc_dict, *a, **kw):
            text_enc_dict = {k: _materialize(v) for k, v in text_enc_dict.items()}
            return conv(text_enc_dict, *a, **kw)
        convert_text_enc_state_dict_v20._genstudio = True
        dc.convert_text_enc_state_dict_v20 = convert_text_enc_state_dict_v20
    logging.info("genstudio_fixes: исправление сохранения чекпойнтов включено")


_apply()
