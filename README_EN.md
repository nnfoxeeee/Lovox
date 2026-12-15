<h1 align="center">Lovox</h1>

<p align="center">
  <strong>Your text. Your voice.</strong><br>
  Russian text to speech in a standalone Windows app. On your computer.
</p>

<p align="center">
  <a href="docs/media/lovox-demo.mp4"><img src="docs/assets/lovox-demo.gif" alt="Lovox demo: enter text, choose a voice, generate speech and use the extension player" width="100%"></a><br>
  <a href="docs/media/lovox-demo.mp4">Full video with audio · MP4</a>
</p>

<p align="center">
  <strong><a href="https://github.com/nnfoxeeee/Lovox/releases/latest/download/LocalVoice-Setup-x64.exe">↓ Download for Windows — EXE installer</a></strong>
</p>

<p align="center">
  <a href="https://github.com/nnfoxeeee/Lovox/releases"><img src="https://img.shields.io/github/v/release/nnfoxeeee/Lovox?style=flat-square&amp;label=release&amp;color=ff781f" alt="Latest release"></a>
  <img src="https://img.shields.io/badge/Windows-10%20%2F%2011-202226?style=flat-square" alt="Windows 10 and 11">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache%202.0-202226?style=flat-square" alt="Apache 2.0 license"></a>
</p>

<p align="center">
  <a href="#get-started">Quick start</a> · <a href="#choose-your-voice">Voices</a> · <a href="#cpu-or-gpu-your-call">CPU / GPU</a> · <a href="README.md">Русский</a>
</p>

---

## Text in. Audio out.

Articles, study notes, book chapters or a script for your next video — listen to them in Russian. Enter text, choose a voice and get an audio recording. Play it as chunks become ready or after generation, adjust the pace and keep your recordings in chats.

![Lovox 0.2.0 chat with generated speech, a waveform and speed controls](docs/screenshots/studio.png)

| What you want to do | What Lovox offers |
| --- | --- |
| Listen to an article or study notes | Preset Russian female and male voices |
| Generate speech from your voice sample | Voice profiles with CosyVoice 3 |
| Set a comfortable pace | Narration speed from ×0.5 to ×2 and separate playback speed |
| Save the result | WAV, MP3, FLAC and OGG export¹ |
| Read text from a webpage | Chrome / Edge extension with a player on the page |

Once the models are downloaded, **speech generation works offline**. No account or paid API required.

## Get started

1. **Install the app.** Download the [EXE installer](https://github.com/nnfoxeeee/Lovox/releases/latest/download/LocalVoice-Setup-x64.exe) and open Lovox.
2. **Download a model.** In Settings → Models, install **tiny-voca-ru** for preset voices or **CosyVoice 3** for reference-based speech.
3. **Send some text.** Choose a voice and press the arrow button. Listen to the recording or download it.

**Requirements:** 64-bit Windows 10 / 11. Models are downloaded separately from the installer.

## Choose your voice

**Start with tiny-voca.** Two preset Russian voices: female and male.

**Add your own with CosyVoice 3.** In My Voices, upload or record **3–30 seconds of speech**, enter the exact transcript and save the profile. Select it in a chat. CosyVoice also includes two voices based on synthetic reference samples so you can try it first.

![Preset Russian voices in the Lovox library](docs/screenshots/voices.png)

## CPU or GPU? Your call.

Choose a device **separately for each model** in Settings → Compute.

| Model | Processor | Graphics card |
| --- | :---: | --- |
| tiny-voca-ru | CPU | DirectML · DirectX 12 GPUs |
| CosyVoice 3 | CPU | Vulkan · AMD / Intel / NVIDIA; CUDA · NVIDIA |

Download the selected component, click **Scan for GPUs**, choose your card and save. CosyVoice on GPU needs separate Q8 weights; the download button is in the same panel. Quantization may slightly change the sound.

![Vulkan and AMD Radeon Vega 8 selected for CosyVoice 3](docs/screenshots/compute.png)

CPU is selected by default. If your selected GPU is unavailable, Lovox shows an error; you can switch to CPU manually. CosyVoice can be slow on CPU, and integrated graphics may not make it faster. Vulkan and DirectML were tested on Vega 8; NVIDIA/CUDA and Intel have not been tested on physical hardware yet.

## Select it. Read it. Listen.

The **Chrome and Edge** extension reads selected text, adds it to the queue and shows a player on the page. It can also open the Lovox Windows app.

The installer includes the extension and setup instructions. Load it using your browser's developer mode — no store listing needed. The desktop app also works without the extension.

<details>
<summary><strong>A few useful details</strong></summary>

- **Updates.** Lovox checks for a new release at launch. You can also check from Settings. Chats, models and voice profiles are preserved.
- **If the window does not open.** Install [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/).
- **¹ Audio formats.** MP3, FLAC, OGG and voice sample preparation require the separate FFmpeg component. Install it from Models. WAV generation works without it.
- **Closing the app.** Closing the window shuts down its related processes.

</details>

---

<p align="center">
  <strong>Lovox</strong> · Your text. Your voice.<br>
  <a href="https://github.com/nnfoxeeee/Lovox/releases">Releases</a> · <a href="https://github.com/nnfoxeeee/Lovox/issues">Report an issue</a> · <a href="LICENSE">Apache 2.0</a>
</p>

<p align="center"><sub>Screenshots from version 0.2.0. Demo chats, no personal data. The app interface and demo video are in Russian.</sub></p>
