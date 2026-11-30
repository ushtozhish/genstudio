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

## «Камера» (дополнение)
- `genstudio/camera.py` — единственный источник формулировок. Состояние `params.camera` {enabled, subject: person|two|group|object|vehicle,
  az (0 = спереди, +90 = слева от объекта), el, dist (м), focal (14–135 мм, полный кадр), roll, target, aperture, ots,
  move {type, amount}, start/end}. Крупность считается по доле высоты объекта в кадре (вертикальный угол объектива с учётом
  соотношения сторон), а не по одному расстоянию: 85 мм издалека = тот же «крупный план».
- Сборка промпта на сервере при отправке (`/api/generate`): `assemble(prompt, state, family, aspect, is_video, image_conditioned)`.
  Стили: photo/ideogram — предложение в конце; anima_tags/sdxl_tags — теги Danbooru через «, »; видео — фраза движения перед промптом,
  кадр — после. Для i2v/первого кадра кадр задаёт картинка — добавляется только движение. В истории: `prompt_user`, `prompt` (итог),
  `camera_clause`, `camera`; «Повторить» восстанавливает панель. Учитывается только последняя камера (старая фраза не дублируется).
- UI: `<details id="camWrap">` под промптом; three.js r187 (vendored `ui/vendor/three`, без CDN) в `ui/camera3d.js`:
  вид со стороны (орбита: тащить — вокруг, правая кнопка/Shift или 2 пальца — высота, колесо/щипок — расстояние) и «через камеру»
  с сеткой третей; чипы-пресеты (что в кадре, крупность, ракурс, сторона, объектив), слайдеры, движение для видео
  («Задать начало/конец», «Проиграть»). Подпись под промптом — русская (`caption_ru`), английская фраза — в подсказке.
- «Улучшить промпт» при включённой камере (`camera_on`) не пишет крупность/ракурс/объектив/движение. JSON с референса с полями
  framing/camera_angle/lens при включённой панели — вопрос «Камера из JSON или из панели?» (по умолчанию из панели, поля удаляются).
- API: `GET /api/camera/info`, `POST /api/camera/describe {camera, model_id, mode_id, width, height}` → {camera, caption, clause, parts,
  target, end_pose}, `POST /api/camera/preset {camera, kind, value, ...}`.

## «Голосовой ввод» (дополнение)
- Кнопка «Голос» у полей: промпт, негатив, идея и «Изменить словами» в «Улучшить промпт», «Изменить всё» и «Попросить ИИ» в JSON.
  Запись — getUserMedia в странице → WAV 16 кГц моно PCM16 (без Web Speech API) → `POST /api/voice/transcribe?lang=` (тело — WAV).
  Текст вставляется у курсора через `execCommand("insertText")` (Ctrl+Z работает), с пробелами по краям. Автостоп после тишины
  (настройка), предел 5 мин, Esc — отмена. Состояния: запись (таймер + уровень), «Распознаю…», первая загрузка с процентом.
- `genstudio/voice.py` + `voice_worker.py`: Whisper (transformers) на CPU в отдельном процессе (протокол JSON-строк как у переводчика,
  приоритет ниже обычного, GPU не занимается). Модели: openai/whisper-large-v3-turbo (1,6 ГБ, MIT) или openai/whisper-small
  (0,97 ГБ, Apache 2.0); «авто» = turbo при ОЗУ ≥ 12 ГБ и ≥ 6 ядрах. Скачивается при первой записи в `<models>/voice/<repo>`,
  потом офлайн. Выгрузка из памяти через N минут простоя. `GENSTUDIO_VOICE_WORKER` — подмена воркера в тестах.
- Настройки: модель, язык (авто/ru/en/kk), автостоп, выгрузка. WebView2: разрешение микрофона выдаётся в `__main__`
  (CoreWebView2.PermissionRequested → Allow для http://127.0.0.1:<port>/). Ошибки — по-русски (нет микрофона, запрещён в
  «Параметры Windows → Конфиденциальность → Микрофон», занят другим приложением).
- API: `GET /api/voice/status`, `POST /api/voice/settings`, `POST /api/voice/transcribe`, `POST /api/voice/unload`.
  CI (Windows): речь SAPI → WAV → transcribe (Whisper small) → «fox/snow».

## Seed
- UI шлёт `seed: -1` при «Случайный seed»; `jobs.py` выбирает новое число на каждую задачу и пишет его в params (история,
  «Параметры») и в карточку «Задач». После «Повторить»/«Новый» seed закреплён — над «Создать» видна плашка
  «Seed закреплён: N» с кнопкой «Случайный».

## Перетаскивание результатов (дополнение)
- Карточка «Задач» (и картинка в просмотре) перетаскивается на любую зону файла/примера: HTML5 DnD с MIME
  `application/x-genstudio-output` = {path, name, kind}. Зона вызывает `POST /api/input/from_output {path}` → токен
  `out:<путь в папке результатов>` — без загрузки и копирования. При генерации (`Gen.comfy_input`) такой токен идёт в
  LoadImage/LoadVideo как `«<путь> [output]»` (ComfyUI читает из своей --output-directory = папка результатов GenStudio);
  у внешнего движка — только при `GENSTUDIO_COMFY_SHARED_OUTPUT=1`/`cfg.comfy_shared_output`, иначе файл загружается
  через /upload/image прямо из папки результатов. «Описать»/«Улучшить промпт» копируют такой файл в inputs (по хэшу).
- Примеры с несколькими слотами: бросок на «Добавить пример» — в следующий свободный, на заполненный — замена.
  Во время перетаскивания все зоны подсвечены (`body.gs-dragging`), зона под курсором — ярче.
- Без мыши/на телефоне: «В референс ▸» на карточке — список полей текущего режима (+ «Промпт с референса (JSON)»).
- Наружу: `DownloadURL` в dragstart (Chrome/Edge; в WebView2 pywebview отменяет загрузки — ALLOW_DOWNLOADS=False, поэтому
  в окне приложения есть кнопка «Перетащить»: `POST /api/native/drag` → WinForms `DoDragDrop(DataFormats.FileDrop)`,
  вызывается, пока кнопка мыши зажата). «Копировать файл» / Ctrl+C на карточке или просмотре — `POST /api/clipboard/files`
  → CF_HDROP + «Preferred DropEffect»=копирование (`genstudio/clipboard.py`, ctypes). «Показать в папке» — /api/open select.
- `GET /api/input/{token}` отдаёт и `out:` токены (только внутри папки результатов).

## Перевод в обе стороны (дополнение)
- `genstudio/prompt_tr.py`: RU→EN (opus-mt-ru-en) и EN→RU (opus-mt-en-ru, Apache 2.0, ≈300 МБ; tc-big-en-zle точнее,
  но 479 МБ и медленнее — не выбран). Оба в одном процессе `translate_worker` (op `batch`), разбор — в приложении.
- Сегменты: предложения/строки, у тег-промпта — теги через запятую; разделители не трогаются. Ответ содержит `pairs`
  [[исходный, перевод]]; при переводе обратно с этими `pairs` неизменённый сегмент возвращается ИСХОДНЫМ дословно,
  переводятся только изменённые/новые, удалённые исчезают (прежний перевод узнаётся целиком, даже если в нём «. »).
- Не переводятся (заглушки ZQX<n>, при потере — перевод кусков между ними): кавычки, `(word:1.2)`, `<lora:…>`, `@artist`,
  теги с `_`, 1girl/2boys, числа с единицами (35mm, f/2.8, 5600K, 24fps, ISO 400, 720p, 16:9). JSON — только значения.
- UI: у промпта, негатива и результата «Улучшить промпт» кнопка по языку текста: «На английский» (в основном русский),
  «На русский» (в основном английский), при смеси — обе. «Вернуть английский/русский» — до правки поля. Пока результат
  «Улучшить промпт» по-русски, версия «вручную» не создаётся. В JSON с референса «По-русски» — быстрый перевод значений
  (Opus-MT), «Пересказ моделью» — прежний LLM-пересказ по кнопке.
- API: `POST /api/translate {text, direction: ru-en|en-ru|auto, pairs?}` → {text, pairs, json, changed, direction};
  `POST /api/translate/detect`. `GENSTUDIO_TRANSLATE_WORKER` — подмена воркера в тестах.

## Метки примеров «@image1» (дополнение)
- Пример добавлен в зону «Примеры / референсы» (загрузка, бросок, «В референс ▸», из «Задач») — в промпт у курсора
  (или в конец) вставляется «@imageN», N — номер слота режима (`reftags.slots`: ref_image_1.. или входы-файлы по порядку).
- Поле: подложка с подсветкой за прозрачным textarea (Ctrl+Z, IME, голос, перевод — родные); метка красная, если слота
  нет; наведение — миниатюра; Backspace/Delete удаляют метку целиком; «@» — список примеров (стрелки, Enter, Esc).
  Убрали пример — его метки убираются (если упоминаний больше одного — вопрос), остальные перенумеровываются;
  стрелки ←/→ у примеров переставляют слоты и метки.
- Сервер при отправке (`assemble_prompt`): `reftags.rewrite` по `catalog.models[].ref_tag[mode]` (строка с {n} или список
  по слотам; "" — убрать): FLUX.2 dev/klein — «image N» (docs.bfl.ai multi-reference), Krea 2 style ref — убрать,
  кадр → видео — «the first frame»/«the last frame», карты управления — «the reference image»; нет формата или слот пуст —
  метка убирается; в негативе — убирается. Затем фраза «Камеры». История: `prompt_user` (с метками) и `prompt` (итог).
- «Показать текст» (под промптом и в «Камере») — `POST /api/prompt/final` → что получит модель.
- Перевод: метки защищены (заглушки). «Улучшить промпт»: правило «сохранить метки дословно», пункт проверки 5b и
  локальная проверка «метки на месте».

## «Сцена» — порт «Превиз Omni» (дополнение, фазы a+b)
- Вкладка «Сцена» = iframe `ui/previz/index.html`. Код превиза не переписан: `tools/port_previz.py` берёт исходник
  `tools/previz_src/previz_omni.html` (артефакт как есть) и применяет проверяемые заплатки (three r128 → вендоренный r187
  через `boot.js` с тем же видом света/цвета; без Google Fonts/CDN; автосохранение; суставы рига `P.joints`; `window.__PV`
  — доступ к сцене; вкладка «Снять»; тексты без Claude). Обновили превиз — новый html в tools/previz_src и перезапуск порта.
- `host.js` подменяет `window.claude.use`: db → `/api/scene/db*` (проект на диске: `<scenes>/<id>/project.json`,
  `clips/<id>.json`, `log.jsonl` — та же схема, что ArtifactData: clips/<id>, project/meta, updatedAt — ISO-строка),
  mcp `host:previz-files` → `/api/scene/files/{get_folder,pick_folder,write_files,open_folder}` (экспорт превиза пишет
  папки «Блок N …» прямо в рабочую папку проекта, по умолчанию `<проект>/export`), downloads → туда же, comments → нет
  (кнопки Claude скрыты). Полоса проекта: выбор, «+ Проект», «Импорт» (JSON {meta, clips} или JSON сцены), «Архив проекта» (zip).
  Диктовка — кнопка «Голос» GenStudio (локальный Whisper). Корень проектов — `cfg.scenes_dir` (по умолчанию appdata/scenes).
- Поза → слова (`genstudio/pose.py`): суставы рига в мировых координатах → стоит/сидит на <предмет>/на коленях/на
  четвереньках/лёжа, наклон, поворот головы, руки (поднята/согнута/вперёд/вдоль тела/лежит на <предмет> (край)), ноги
  (скрещены, нога на <предмет>), место в кадре, расстояние, к камере лицом/профиль/спиной, впереди/позади; теги для
  Anima/SDXL. Формат скелета общий для будущих ригов с поворотами суставов.
- Промпт шота (`genstudio/shotprompt.py`, `POST /api/scene/shot_prompt`): действие и финал шота + внешность (ассеты
  проекта/якоря Omni, коротко) + поза и место + обстановка блока + камера через camera.py (камера превиза → az/el/dist
  относительно цели; движения превиза → camera.py, остальные — фраза превиза) под prompt_style модели.
- Вкладка «Снять» в превизе: шоты блока, «Промпт шота», «Снять шот», «Снять все шоты блока» — генерации с моделью/режимом/
  размером с «Создать»; `params.scene_ref {project, clip, cam, label}`; карточка «Задач» — «Сцена · Блок N · шот K»,
  миниатюра результата — у шота.
- Поза для промпта берётся в начале шота (фото — первый кадр; видео — начало + «by the end of the shot: …» по концу
  шота с ключами и действиями рига). Части тела, о которых говорит текст шота (руки/ладонь, колени/сесть/лечь, голова/
  взгляд, ноги, наклон), поза рига не описывает — `pose.deferred_parts` (не спорим со сценарием).
- «Подсказка из 3D: поза / глубина / нет» (вкладка «Снять»): если у модели с «Создать» есть режим управления
  (Z-Image-Turbo Fun Union, Qwen-Image union, Wan 2.2 5B управление, LTX-2.3), «Снять шот» сам выбирает его, рендерит
  карту через камеру шота в размере модели и кладёт её как пример (`control_preprocess: none`, `ref_size: custom`).
  Поза — `genstudio/controlmap.py`: суставы рига → COCO-18 (нос/глаза/уши от головы и лица, невидимые — пропуск) →
  рисунок как controlnet_aux draw_bodypose; проекция совпадает с three.js (проверено попиксельно). Глубина — WebGL в
  «Сцене» (ближе — светлее, нормировка по объектам шота). Видео-режимы: кадр на каждый кадр модели
  (`/api/frames_for`, fps с «Создать») → mp4 (PyAV, H.264). `POST /api/scene/control`. Миниатюра карты — у шота.
- Один движок фигур: `previz/engine.js` генерируется портом из рига превиза (rigPose/rigIK/buildRig/applyRig);
  панель «Камера» на «Создать» рисует им манекены (свой манекен camera3d.js убран), камера/слова — camera.py.
  «Из «Сцены»: текущий шот» — камера выбранного в «Сцене» шота переносится в панель (то же преобразование, что у
  «Снять шот»). Без проекта панель остаётся быстрой однокадровой сценой.

## «Сцена» — только кадры (фото) и позируемый манекен (дополнение)
- «Сцена» снимает стартовые кадры: `window.__GS_STILLS` — камера неподвижна (`camState` берёт начало кадра, движения
  и ключи камеры старых проектов игнорируются), сцена показывается в момент выбранного кадра; скрыты таймлайн, Play,
  тайм-код, к/с, ключи и «отлёт» объектов, действия, реплики, видео превиза и «с видео», движение камеры, перевод фокуса,
  «финал шота», промпт по видео с подписями. Шоты называются «Кадр». Данные не меняются — старые проекты открываются.
- «Снять кадр / Снять все кадры блока» — только фото-модели (`GSBridge.photoTarget`: модель с «Создать», если она фото,
  иначе Z-Image-Turbo, иначе любая фото-модель); «Подсказка из 3D» (поза по умолчанию) — через режим управления модели.
- Манекен (`ui/previz/posekit.js`, ES-модуль, общий для «Сцены» и панели «Камера»): «Мужчина» 1,80 м / «Женщина» 1,68 м,
  телосложение (худой–плотный); сплошное тело из конусов и эллипсоидов с шарами в суставах (не разрывается), нос и глаза.
  Иерархия: всё тело (таз: наклон/завал) → корпус (вперёд/вбок/поворот) → голова (поворот/кивок/наклон); руки от груди
  (pitch вперёд, side наружу, twist вокруг оси, локоть), ноги от таза (то же, колено). Пределы — `LIMITS`.
  Фигура ставится на землю нижней точкой или садится на верх предмета (`pose.sit`). Пресеты (16): стоит, идёт, сидит на
  стуле, по-турецки, на коленях, на одном колене, на четвереньках, лежит на спине/боку/животе, присела, наклонилась,
  руки на поясе, скрещены, рука на столе, рука поднята. «Отразить Л↔П», «Левая → правая», «Сбросить позу»; отмена —
  общая история превиза. IK кисти/стопы — подбор через ту же FK (кисть точно в цели), прилипание к верху предмета.
- Поза хранится в объекте сцены `o.pose = {sex, build, preset, sit, root, spine, head, armL, armR, legL, legR}`
  (градусы); без `o.pose` поза берётся из старых hf/lean. Риг превиза для людей заменён (заплатки порта: buildMesh,
  poseRig, rigPose) — «поза → слова» и карта позы читают суставы манекена.
- Редактор (`ui/previz/posedit.js`): выбран человек → точки суставов на виде камеры; щелчок — кольцо поворота
  (тянуть по кругу) + ползунки в «Объекте»; кисть/стопа — тянуть точку (IK). На телефоне — касание точки + ползунки.
- «Поза → слова»: оси тела (а не мира) для головы и рук; «hands on the hips», «arms crossed», «hand on the ground»,
  «hands resting on the lap», «arms hanging down»; текст кадра снимает только те части, что относятся к названному
  в нём персонажу (фразы без имени — к последнему названному).
- Тесты: `tests/test_posekit.py` (node считает пресеты → классификатор, длины костей постоянны, земля, IK, зеркало, пределы,
  карта позы с манекена).
