# Lovox

A Windows app for reading Russian text aloud. Choose a preset voice or add a voice from an audio sample. Speech generation works offline once the models are downloaded.

**[Download the installer](https://github.com/nnfoxeeee/Lovox/releases/latest/download/LocalVoice-Setup-x64.exe)** · [All releases](https://github.com/nnfoxeeee/Lovox/releases) · [Русский](README.md)

![Lovox interface](docs/screenshots/studio.png)

## Features

- Read text with preset or reference-based voices.
- Keep recordings and history in chats.
- Adjust narration speed and download audio.
- Read selected text in Chrome and Edge with the browser extension.

## Getting started

1. Install and open Lovox.
2. Download a model in Settings → Models.
3. Choose a voice, enter your text, and start generation.

Requires 64-bit Windows 10 or 11. If the app does not open, install [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/).

## Models

| Model | Use |
| --- | --- |
| tiny-voca-ru | Fast Russian speech with female and male preset voices. |
| CosyVoice 3 | Reference-based speech. Includes two voices to try. |

Models are downloaded separately from the installer. CosyVoice is slow on CPU and uses more memory; choose tiny-voca for quick readings.

## CPU and GPU

Open **Settings → Compute** to choose a device separately for each model. tiny-voca supports CPU or DirectML (DirectX 12 GPUs). CosyVoice 3 supports CPU, Vulkan (AMD/Intel/NVIDIA) or CUDA (NVIDIA).

Download the selected component, scan for GPUs, choose your card and save. CosyVoice also needs the separate Q8 GPU weights. Performance depends on your hardware; integrated graphics may be slower than CPU. GPU failures show an error. You can switch to CPU manually.

## Add a voice

Open My Voices, upload or record 3–30 seconds of speech, and enter the exact transcript. Save the profile and select it in a chat. CosyVoice 3 must be installed.

## Browser extension

The Chrome and Edge extension reads selected text, adds it to the queue, and provides a player on the page.

The installer includes the extension files and setup instructions. Connect it separately; Lovox also works without it.

## Updates

Lovox shows an update prompt when a new release is available. You can also check from Settings. Chats, models, and voice profiles are preserved.

[Apache 2.0 license](LICENSE)
