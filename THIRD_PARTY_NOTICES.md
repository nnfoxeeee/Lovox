# Сторонние компоненты

Исходный код Lovox распространяется под Apache-2.0. Это не меняет лицензии включённых библиотек, моделей или отдельных исполняемых файлов.

| Компонент | Источник | Лицензия |
| --- | --- | --- |
| ONNX Runtime | https://github.com/microsoft/onnxruntime | MIT |
| NumPy | https://numpy.org | BSD-3-Clause |
| FastAPI / Uvicorn / Pydantic | Официальные проекты encode / fastapi / pydantic | MIT / BSD-3-Clause / MIT |
| SoundFile / libsndfile | https://github.com/bastibe/python-soundfile | BSD-3-Clause / LGPL-2.1-or-later |
| psutil | https://github.com/giampaolo/psutil | BSD-3-Clause |
| cryptography | https://github.com/pyca/cryptography | Apache-2.0 OR BSD-3-Clause |
| num2words | https://github.com/savoirfairelinux/num2words | LGPL-2.1-or-later |
| Vue / Pinia / Vite / TypeScript / esbuild | Соответствующие официальные npm-проекты | MIT |
| Lucide | https://lucide.dev | ISC |
| imageio-ffmpeg wrapper | https://github.com/imageio/imageio-ffmpeg | BSD-2-Clause |
| Отдельно скачиваемый FFmpeg 9.0.2 (Gyan build) | https://github.com/GyanD/codexffmpeg/releases/tag/9.0.2 | GPL-3.0-or-later |
| PyInstaller bootloader | https://pyinstaller.org | GPL с исключением для сгенерированных приложений |
| pywebview 6.2.1 | https://github.com/r0x0r/pywebview | BSD-3-Clause |
| WebView2 SDK loader / managed assemblies | https://github.com/r0x0r/pywebview/tree/6.2.1/webview/lib | Microsoft BSD-style; полный текст в assets/licenses/pywebview |
| Python.NET / clr-loader | https://github.com/pythonnet | MIT |
| tiny-voca-ru 0.2.3 / русские веса | https://github.com/yilbegan/tiny-voca-ru / https://huggingface.co/egnch/tiny-voca-ru | Apache-2.0; словарь/акцентуатор ruaccent — MIT |

Русские модели закреплены в `models.lock.json`; TTS-веса не входят в EXE/git. tiny-voca использует отдельный CPU-адаптер; небольшие данные акцентуации и лицензии ruaccent сохраняются. WebView2 Runtime используется системный. Метаданные/лицензия прежнего MOSS runtime сохранены как provenance в vendor/moss; этот движок и Qwen в Lovox не поставляются.

FFmpeg запускается как отдельный процесс. Его бинарник из wheel imageio-ffmpeg сообщает `--enable-gpl --enable-version3`. В публичных артефактах Lovox этот бинарник удаляется при упаковке. Пользователь явно скачивает его напрямую у исходного поставщика Gyan. Закреплённые SHA-256 архива и EXE опубликованы в backend/app/audio_component.py; исходники основного FFmpeg соответствуют https://github.com/FFmpeg/FFmpeg/commit/946fcce07b. Самостоятельная передача этого стороннего бинарника в составе Lovox не производится. Для будущего включения FFmpeg в установщик потребуется полный комплект соответствующих исходников и notices.

Динамическая libsndfile 1.2.2 сохраняется отдельной заменяемой DLL; её лицензия LGPL-2.1-or-later и notices находятся в assets/licenses/soundfile. Исходники: https://github.com/libsndfile/libsndfile/tree/1.2.2. Подробные источники кодеков указаны в assets/licenses/soundfile/licensing_license_notes.md. Исходники SoundFile: https://github.com/bastibe/python-soundfile; исходники num2words 0.5.14: https://github.com/savoirfairelinux/num2words/tree/v0.5.14. Пользователь может заменять отдельные библиотеки в app/_internal; обфускация или запрет обратной разработки для отладки заменённых LGPL-компонентов не вводятся.

Полный перечень установленных Python-дистрибутивов и их metadata генерируется `scripts/licenses.py`. Записи без однозначной лицензии требуют ручной проверки сопровождающего. Этот файл не заменяет юридическую проверку релиза.
# Historical models and independent phonemizer (retired in 0.1.9)

The following notices describe older releases. Kokoro, F5 and eSpeak are not active components of 0.1.9; saved audio is preserved.

- Kokoro RU by zaakirio: model weights are OpenRAIL according to the [model card](https://huggingface.co/zaakirio/kokoro-ru). The adapted pure Python phonology code is Apache-2.0; source, attribution, changes and pin are in `vendor/kokoro`. Weights and Russian phonetic data are downloaded separately, with SHA-256 verification; they are not shipped in EXE/portable.
- F5 Russian by Misha24-10, ONNX export by rgeraskin: weights retain **CC BY-NC 4.0**, non-commercial use with attribution. See [Russian model](https://huggingface.co/Misha24-10/F5-TTS_RUSSIAN) and [ONNX export](https://huggingface.co/rgeraskin/barrens-voice-f5-onnx). No weights are redistributed in the installer. F5-TTS code is MIT, Vocos is MIT, the export tools are Apache-2.0. Lovox uses its own ONNX integration and the author's documented two-frame Vocos tail correction.
- eSpeak NG 1.52.0 is a **separate GPL-3.0-or-later command-line program**, used only with `-q --ipa` to supply phonemes, never speech audio. Its DLL is loaded by the upstream executable, not by Lovox. `app/_internal/components/espeak` includes the unmodified executable/library, `COPYING`, attribution, SHA-256/source URLs and the complete corresponding upstream source archive with build scripts and instructions. The reproducible acquisition script is `scripts/prepare_phonemizer.py`. Microsoft's VC runtime beside this program is the same redistributable already supplied by CPython/PyInstaller; its notices remain in the bundled Python license.

## Optional CosyVoice 3 CPU component

CosyVoice 3 code and weights: Apache-2.0, https://github.com/QwenAudio/CosyVoice and https://huggingface.co/FunAudioLLM/Fun-CosyVoice3-0.5B-2512. Pinned upstream commits and inference-only changes are documented in vendor/cosyvoice/UPSTREAM.json. Matcha-TTS is Apache-2.0; its license is preserved. The optional component carries CPython and third-party wheel license files, including PyTorch/TorchAudio (BSD-style), Transformers (Apache-2.0), OpenAI Whisper (MIT, used only for mel features; no recognition weights), ONNX Runtime (MIT), SoundFile/libsndfile, and their dependencies. Exact isolated package versions are in requirements-cosyvoice.lock. The main app environment is unchanged.

Reference prompts F/M are generated by Apache-2.0 tiny-voca-ru and carry its LICENSE/NOTICE; they are synthetic, not user recordings. Output is generated by CosyVoice 3 and is not substituted with these prompts. Neural weights, recordings and databases are excluded from source and the app installer. The optional component is checksum-pinned in models.lock.json and fetched only on explicit download.

## Optional GPU components (0.2.0)

CosyVoice GPU uses the unmodified audio.cpp 0.9.8 C ABI (Apache-2.0, Copyright 2026 ShugoAI LLC), source commit `423d43fc58b0ba993bbf23348b1bf2176c6f9c26`: https://github.com/0xShug0/audio.cpp/tree/423d43fc58b0ba993bbf23348b1bf2176c6f9c26. GPU DLLs are downloaded separately from that project's release, not included in the Lovox installer. GGML and other upstream dependency licenses are preserved in `assets/licenses/audio-cpp`. The native quantized CosyVoice conversion comes from https://huggingface.co/audio-cpp/audio.cpp-gguf; revision, size and SHA-256 are pinned in models.lock.json. GPU and CPU reference prompts have the same synthetic source; the small separate prompt archive includes tiny-voca LICENSE/NOTICE and can be recreated with scripts/build_cosy_prompts.py from the verified 0.1.9 CPU component.

tiny-voca GPU uses the unmodified Windows x64 CPython 3.12 `onnxruntime-directml` 1.24.4 wheel (MIT), downloaded directly from PyPI, with SHA-256 verification. Its bundled notices are retained after extraction. CPU preprocessing and unsupported auxiliary operations may still use CPU; the selected GPU must pass a real profiled DirectML kernel test. Source: https://github.com/microsoft/onnxruntime/tree/v1.24.4. Microsoft DirectML terms: https://www.nuget.org/packages/Microsoft.AI.DirectML/ and the terms distributed with the ONNX wheel.

Optional NVIDIA CUDA runtime DLLs are downloaded from the pinned upstream CUDA dependency archives, directly to the user's component storage. NVIDIA CUDA terms apply: https://docs.nvidia.com/cuda/eula/index.html. Lovox does not redistribute these DLLs in its installer. Vulkan and DirectX driver components are supplied by the user's graphics driver. Microsoft Visual C++ runtime DLLs retain Microsoft's redistribution terms, also referenced by the CPython runtime license supplied with Lovox.
