# Lovox

Local Russian neural speech synthesis in a native Windows pywebview/WebView2 window. CosyVoice 3 provides reference-based voices and cloning, tiny-voca-ru offers fast Russian F/M voices. All inference runs on CPU in managed workers. Closing the window stops the runtime and owned WebView2 processes.

Install weights explicitly in Settings → Models or import a pinned local bundle. Weights and personal audio are never included in Git or installers. CosyVoice needs an authorized recording and its exact transcript; CPU inference is slow. The chat preserves history and supports chunk playback or waiting for the complete recording.

Windows 10/11 x64, WebView2 Runtime and .NET Framework 4.6.2+ are required. The installer includes the optional unpacked Chrome/Edge extension and local Developer Mode instructions. Technical LocalVoice filenames, Native Host ID and data directory remain compatible with existing installations.

See the [Russian README](README.md) for setup/build commands, [current status](DEVELOPMENT_STATUS.md), [release procedure](docs/RELEASING.md), and [licenses](THIRD_PARTY_NOTICES.md). Repository: [nnfoxeeee/Lovox](https://github.com/nnfoxeeee/Lovox).

CosyVoice 3 replaces Kokoro in the catalog. Download its pinned weights and optional Windows CPU runtime from Models. Two voices use synthetic tiny-voca reference prompts; personal profiles use an authorized 3–30 s recording and its exact transcript. Generation is local, with no paid API or text uploads. CPU inference may be much slower than playback. Existing audio/history is preserved.

F5 has been removed from the catalog and runtime. Existing profiles and audio are preserved.
