# GenStudio — ТЗ (общее для всех агентов)

Windows-приложение (x64, NVIDIA) для локальной генерации фото/видео open-weight моделями.
Пользователь: колорист, Windows, RTX 2080 Super 8 ГБ (Turing, sm_75), думает о RTX Spark N1X.
Интерфейс ТОЛЬКО на русском. Обычный интерфейс (написал промпт, подгрузил файлы, нажал «Создать»),
НИКАКИХ нод/графов. ComfyUI используется только как скрытый движок (headless, без его веб-интерфейса).

## Архитектура
- Движок: ComfyUI Windows portable (`https://github.com/Comfy-Org/ComfyUI/releases/latest/download/ComfyUI_windows_portable_nvidia.7z`),
  внутри `python_embeded\python.exe` и папка `ComfyUI\`. Запускается приложением скрыто:
  `python_embeded\python.exe -s ComfyUI\main.py --listen 127.0.0.1 --port 8188 --disable-auto-launch --extra-model-paths-config <APPDATA>\GenStudio\extra_model_paths.yaml --output-directory <папка вывода>`
  (CREATE_NO_WINDOW). Требует драйвер NVIDIA с поддержкой CUDA 13 (cu130) — для 20-й серии это обязательно; приложение проверяет версию драйвера (nvidia-smi) и предупреждает.
- Приложение GenStudio: Python-пакет `genstudio/`, исполняется тем же `python_embeded\python.exe` (в него установщик ставит pip-пакеты: `pywebview`, `aiohttp` уже есть в ComfyUI, `psutil`).
  - `genstudio/server.py` — локальный HTTP API на aiohttp, порт 8199, отдаёт статический UI из `genstudio/ui/` и JSON API.
  - Окно: pywebview (WebView2) с собственной иконкой `genstudio/ui/icon.ico`, заголовок «GenStudio». Запуск через `pythonw.exe -m genstudio`.
  - Конфиг: `%APPDATA%\GenStudio\config.json` (папка моделей, папка вывода, установленные модели, калибровка, версии файлов).
- Модели хранятся в папке, которую пользователь выбирает (любой диск, по умолчанию `<диск с наибольшим свободным местом>:\GenStudio_Models`).
  Структура как у ComfyUI: `diffusion_models/ text_encoders/ vae/ checkpoints/ loras/ clip_vision/ latent_upscale_models/ model_patches/`.
  ComfyUI видит её через сгенерированный `extra_model_paths.yaml`. Можно несколько дополнительных папок (например, старая папка моделей ComfyUI/Forge).

## Обязательные функции
1. Мастер первого запуска (сразу после установщика): определение железа (GPU, VRAM, архитектура, драйвер, ОЗУ, свободное место на дисках),
   выбор папки моделей (любой диск, с показом свободного места), импорт уже скачанных файлов, выбор моделей к скачиванию
   из каталога с сильными/слабыми сторонами и вердиктом под железо («Пойдёт», «Пойдёт медленно, с выгрузкой», «Не пойдёт»),
   Wan 2.2 TI2V-5B отмечен по умолчанию. Показ суммарного объёма и места на выбранном диске.
2. Менеджер моделей (вкладка «Модели»): тот же каталог, докачка любой модели в любой момент, удаление, статус, обновления.
3. Импорт уже скачанных: пользователь указывает папку (или несколько); сканер ищет `*.safetensors/*.gguf/*.ckpt/*.pt`
   рекурсивно, сопоставляет с каталогом по имени файла (+ размер, если известен), предлагает: «подключить на месте»
   (добавить папку в extra_model_paths — по умолчанию), «переместить», «скопировать». Нераспознанные файлы — показать,
   разрешить вручную назначить тип (diffusion_models/vae/...).
4. Загрузчик: HTTP с докачкой (Range), несколько файлов очередью, прогресс/скорость/осталось, пауза/продолжить, проверка размера,
   временный файл `.part`, общие файлы (VAE, энкодеры) не качаются повторно. Источник — huggingface.co (resolve URLs).
5. Обновления: при запуске и раз в 24 ч фоновая проверка: для каждого установленного файла — HEAD на resolve URL,
   сравнение `ETag`/`X-Linked-Etag`/`x-repo-commit` и Content-Length с сохранёнными; если изменился — значок «Доступно обновление» и кнопка.
   Также проверка новых версий движка ComfyUI (git-тег последнего релиза через `https://api.github.com/repos/Comfy-Org/ComfyUI/releases/latest`)
   с кнопкой «Обновить движок» (запускает `update\update_comfyui.bat` портативки скрыто, с логом).
   Каталог моделей тоже можно обновлять: `catalog.json` лежит рядом с приложением; поле `catalog_url` в конфиге (пустое по умолчанию) — если задано, тянуть оттуда.
6. Генерация (вкладка «Создать»): выбор модели (только установленные), режим, промпт, негатив, разрешение (пресеты 480p/720p + своё),
   длительность в секундах (для видео) или «Фото», шаги, CFG, seed (случайный/фиксированный), кнопка «Создать», прогресс по шагам
   (через websocket ComfyUI), превью результата (видео mp4 / png), открыть папку, история последних работ.
   Для Wan 2.2 5B — полный функционал:
   - Текст → видео; Текст → фото (length=1);
   - Кадр → видео (стартовый кадр, Wan22ImageToVideoLatent);
   - Управление глубиной/контуром/позой (модель Wan 2.2 Fun Control 5B, узел Wan22FunControlToVideo: control_video = карта глубины
     (видео или одна картинка, растянутая на всю длину) + необязательный референсный кадр ref_image);
   - Первый + последний кадр (Wan 2.2 Fun Inpaint 5B, WanFunInpaintToVideo).
   Для остальных моделей каталога — их основные режимы (т2и / т2в / и2в, где модель умеет).
   «Пример / референс» (только нативные узлы ComfyUI по официальным шаблонам): режим `ref` «По примеру» —
   FLUX.2 dev (до 6 картинок, ReferenceLatent), FLUX.2 klein 4B/9B (до 4, image edit), Krea 2 Turbo (стиль, Style
   Reference LoRA, до 3); режим `control` «Поза / глубина / контуры из примера» — Qwen-Image (Union Control LoRA),
   LTX-2.3 (IC-LoRA Union Control); Wan 2.2 5B `depth` — то же для видео. Обработка примера `control_preprocess`:
   pose (SDPose), depth (Depth Anything 3), canny, none (уже карта). Инструменты SDPose/DA3 — общие extras каталога.
   `POST /api/preprocess {kind, files, model_id, seconds}` — «Показать карту» (только обработка, результат в inputs).
7. Прогноз времени (под каждым набором параметров, обновляется на лету): «≈ X мин на это видео», плюс табличка
   для 480p: фото, 1 с, 2 с, 3 с, 5 с. Основа: (а) априорная оценка по железу (таблица производительности GPU),
   (б) калибровка — кнопка «Замерить скорость» (короткий прогон 480p, 2 точки длины, 2 шага) и (в) автоуточнение
   по каждой реальной генерации. Модель времени: t = загрузка + шаги × (a·N + b·N²) + декод × кадры, N — латентные токены.
   Пометка «оценка» / «по замеру». Предупреждение, если не хватает видеопамяти+ОЗУ (будет очень медленно/может упасть).
8. Видео сохраняется в mp4 (ComfyUI узлы CreateVideo + SaveVideo), фото — png. Папка вывода выбирается.

## Не делать
- Не показывать веб-интерфейс ComfyUI. Не требовать от пользователя командной строки.
- Не использовать устаревшие версии библиотек.
- Кнопки: текст никогда не обрезается (перенос, кнопка растёт).

## Разделение работы
- Агент WF: `genstudio/catalog.json` + `genstudio/workflows.py` (сборка API-промптов ComfyUI) + `genstudio/estimator.py`, тестирование на CPU-ComfyUI.
- Агент APP: `genstudio/` остальное (server, config, hardware, downloader, importer, updater, comfy-клиент, UI).
- Агент PKG: установщик (NSIS через conda-forge makensis), загрузка портативки, установка зависимостей, ярлыки, деинсталлятор, zip.

## Контракт workflows.py (пишет WF, использует APP)
```python
load_catalog() -> dict           # содержимое catalog.json
list_modes(model_id) -> list[dict]   # [{id, title, inputs:[...], is_video, defaults:{width,height,steps,cfg,fps,...}}]
build_prompt(model_id, mode_id, params: dict, files: dict, installed_files: dict) -> dict
    # params: prompt, negative, width, height, seconds|frames, steps, cfg, seed, fps, ...
    # files: {"start_image": "<имя в ComfyUI/input>", "end_image":..., "control_video":..., "control_image":..., "ref_image":...}
    #   (APP загружает файлы в ComfyUI через POST /upload/image; видео-файлы тоже через /upload/image, затем узел LoadVideo/GetVideoComponents)
    # installed_files: {catalog_file_id: "<имя файла как его видит ComfyUI>"}
    # returns ComfyUI API prompt dict (для POST /prompt), выходной узел SaveVideo/SaveImage с filename_prefix "GenStudio/..."
frames_for(model_id, seconds) -> int   # с учётом fps модели и шага длины (4n+1 и т.п.)
build_preprocess(kind, files, params, installed_files) -> dict   # граф «только карта» (pose|depth|canny)
# mode["reference"] = {kind: images|control, roles, max, preview, ...}; опции с "group": "ref" рисуются в блоке примера
```
`estimator.py`: `estimate(model_id, mode_id, width, height, frames, steps, hw: dict, calib: dict) -> {"seconds": float, "source": "estimate"|"calibrated", "fits": "ok"|"offload"|"no"}`
и `update_calibration(calib, model_id, width, height, frames, steps, measured: dict) -> calib`.

## Формат catalog.json (пишет WF)
```json
{"version": 1, "updated": "2026-11-28",
 "files": {"<file_id>": {"url": "https://huggingface.co/.../resolve/main/...", "dir": "diffusion_models", "filename": "...", "size_gb": 10.0}},
 "models": [{"id": "wan22_ti2v_5b", "name": "Wan 2.2 TI2V 5B", "kind": "video", "params_b": 5,
   "variants": [{"id": "fp16", "title": "FP16 (полное качество)", "files": ["..."], "min_vram_gb": 8, "rec_vram_gb": 12, "arch_ok": ["sm_75","sm_86","sm_89","sm_120","sm_121"]}],
   "pros": ["..."], "cons": ["..."], "license": "Apache 2.0", "default_selected": true,
   "modes": ["t2v", "t2i", "i2v", "depth", "flf"], "perf": {"rtx_spark_480p_1s": ..., "...": ...}}]}
```

## «Вшить LoRA в модель» и «Докачать нужную модель» (дополнение)
- `workflows.bake_info(model_id, variant_id)` → `{supported, reason, parts:[{id,title,files:{main|high|low: file_id},modes,loader,precision,dir}], precision, full_variant, lora_target, lora_clip}`;
  `workflows.build_bake(model_id, variant_id, part_id, loras, installed_files, prefix, base_override=None, only_slots=None)` → `(prompt, saves)`:
  загрузчик как в генерации (UNETLoader, weight_dtype="default"; SDXL и FLUX.1 fp8-чекпойнт — CheckpointLoaderSimple) → LoraLoaderModelOnly
  (SDXL — LoraLoader) → ModelSave / CheckpointSave с `filename_prefix` `GenStudio_bake/<job>_<slot>`. LTX-2.3 — недоступно (чекпойнт с аудио-VAE), GGUF — блокируется.
- `genstudio/bake.py` (Baker): проверки места/ОЗУ/точности, прогноз, выполнение через общую очередь Generator (job.kind = "bake"),
  приведение типов тензоров к исходному файлу (ComfyUI сохраняет в типе, в котором держал веса), перенос в
  `<models>/diffusion_models|checkpoints/genstudio_merged/`, регистрация в `custom_models` (+ `path_low`, `variant`, `part`, `modes`, `baked`, `merged_files`), описание `<файл>.bake.json`.
- API: `GET /api/bake/options`, `POST /api/bake/plan`, `POST /api/bake/start`, `GET /api/models/base_info?model_id=`, `POST /api/models/download_base {model_id}`,
  `POST /api/custom_models/remove {id, delete_files}`; `/api/loras` дополнен `for_model_name/for_model_installed/for_model_download`;
  `/api/generate` принимает `params.custom_id` (сервер подставляет model_file/model_file_low/variant и проверяет режимы своих весов).

## «Промпт с референса (JSON)» (дополнение)
- Модель каталога `qwen35_vl_describe` (kind "describe", modes []): Qwen3.5 VL, варианты 2B/4B/9B «без цензуры» (huihui-ai abliterated,
  4B/9B — шарды, загрузчик склеивает их `downloader.merge_safetensors`; `files[..].parts`) и стандартные Comfy-Org. В «Создать» не показывается.
- `workflows.build_describe(params, files, installed)` → `(prompt, out_node)`: LoadImage → ImageScaleToTotalPixels → CLIPLoader(type stable_diffusion)
  → TextGenerateV2(images.image1, system_prompt) → PreviewAny (текст в /history: outputs[out_node]["text"]).
- `genstudio/describe.py`: разделы (группы, галочки) → схема и системный промпт; разбор/ремонт JSON; Describer (job.kind "describe" в общей очереди).
- API: `GET /api/describe/info`, `POST /api/describe/start {image|path, detail, notes, sections}`, `GET /api/describe/result?id=`, `POST /api/describe/save {text, name, open}`.
- Результат — список пунктов (строки в порядке групп): подпись, «Копировать», «Убрать пункт», «По-русски» (job `describe_gloss`,
  русский пересказ всех пунктов версии, кэш в версии), фрагмент `"key": {...}` с подсветкой изменений — по щелчку правится,
  проверка при выходе из поля; «Попросить ИИ изменить этот пункт» (job `describe_edit` с `section`: зависимые пункты
  отмечаются «изменено из‑за правки …»). «Изменить всё» — правка всего JSON словами; «Весь JSON» — общий вид/ручная правка.
  «Добавить пункт» — job `describe` с `base_id` + `add_sections` по исходной картинке. Версии v1 (с фото) → v2…:
  «Отменить»/«Вернуть»/список; подозрительная правка (>50 % значений или добавлены/удалены разделы) — «Оставить»/«Отменить правку».
  Цепочка хранится в `<appdata>/describe_results.json` (переживает перезапуск; карточка «Задач» открывает её снова).
- API: `POST /api/describe/edit {id, instruction, section?}`, `POST /api/describe/gloss {id}`, `POST /api/describe/add {id, sections}`,
  `POST /api/describe/version {id, op: undo|redo|goto|keep|discard|manual|check|manual_section|check_section|remove, index?, text?, key?}`
  (`check*` всегда 200 с `{error}`). Граф правки/перевода — `build_describe(..., text_only=True)`: CLIPLoader → TextGenerateV2 (без картинки) → PreviewAny.

## «Улучшить промпт» (дополнение)
- `genstudio/enhance.py`: идея из поля промпта → английский промпт под выбранную модель. Стиль — `catalog.models[].prompt_style`
  {family: photo_nl | ideogram | anima_tags | sdxl_tags | video, max_words, no_negative}; негатив — если у режима есть вход negative.
  Системный промпт «промпт-инженера» с правилами порядка (объект → действие → одежда → место → свет → камера → композиция → цвет → фактура),
  без цензуры и смягчений, + 2–3 примера своего семейства. Два прохода той же Qwen3.5 VL (TextGenerateV2, только текст; картинка
  режима — по галочке «Учесть картинку»): WRITE → CHECK (JSON {ok, issues, fixed_prompt, negative}; при сбое разбора — черновик) +
  локальные проверки (длина, лишний текст, английский). Job kind `enhance` в общей очереди. Версии (правка словами, «Ещё вариант»,
  ручная правка) с «Отменить»/«Вернуть», хранятся в `<appdata>/enhance_results.json`.
- API: `GET /api/enhance/info?model_id&mode_id` (установлена ли модель, совет 4B при 2B, стиль, прогноз), `POST /api/enhance/start
  {idea, model_id, mode_id, image?, use_image}`, `POST /api/enhance/again {id, instruction?}`, `GET /api/enhance/result?id=`,
  `POST /api/enhance/version {id, op: undo|redo|goto|manual, index?, text?}`.
