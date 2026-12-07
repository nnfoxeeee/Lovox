# Lovox

Local Russian neural speech synthesis in a native Windows pywebview/WebView2 window. Kokoro RU provides Masha/Sveta fixed voices, F5 Russian supports reference-based cloning, and tiny-voca-ru offers fast Russian F/M voices. All inference runs on CPU in a managed worker. Closing the window stops the runtime and owned WebView2 processes.

Install weights explicitly in Settings → Models or import a pinned local bundle. Weights and personal audio are never included in Git or installers. F5 needs a recording and its exact transcript; its weights are CC BY-NC 4.0 (non-commercial) and CPU inference is slow. The chat preserves history and supports chunk playback or waiting for the complete recording.

Windows 10/11 x64, WebView2 Runtime and .NET Framework 4.6.2+ are required. The installer includes the optional unpacked Chrome/Edge extension and local Developer Mode instructions. Technical LocalVoice filenames, Native Host ID and data directory remain compatible with existing installations.

See the [Russian README](README.md) for setup/build commands, [current status](DEVELOPMENT_STATUS.md), [release procedure](docs/RELEASING.md), and [licenses](THIRD_PARTY_NOTICES.md). Repository: [nnfoxeeee/Lovox](https://github.com/nnfoxeeee/Lovox).
