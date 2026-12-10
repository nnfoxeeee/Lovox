"""Standalone CPU worker shipped inside the optional, pinned CosyVoice runtime.

stdin/stdout use UTF-8 JSON lines. Library output is redirected to stderr.
No backend imports, network downloads, or persistent user samples are needed.
"""

import contextlib
import json
import os
import sys
from pathlib import Path

os.environ.update(
    CUDA_VISIBLE_DEVICES="",
    HF_HUB_OFFLINE="1",
    TRANSFORMERS_OFFLINE="1",
    HF_HUB_DISABLE_TELEMETRY="1",
    DO_NOT_TRACK="1",
)


def offline_network(event, args):
    if event in {"socket.connect", "socket.getaddrinfo"}:
        raise RuntimeError("CosyVoice работает локально; сетевые запросы внутри движка отключены")


sys.addaudithook(offline_network)


def main():
    protocol = sys.stdout
    sys.stdout = sys.stderr
    import logging

    # Handle cancellation during startup, before the parent sees our PID.
    if os.environ.get("LOVOX_PARENT_PID"):
        import threading
        import time

        import psutil

        try:
            parent = psutil.Process(int(os.environ["LOVOX_PARENT_PID"]))
        except psutil.NoSuchProcess:
            os._exit(0)

        def watch_parent():
            while parent.is_running():
                time.sleep(0.5)
            os._exit(0)

        threading.Thread(target=watch_parent, daemon=True).start()

    import numpy as np
    import soundfile as sf
    import torch
    from cosyvoice.cli.cosyvoice import CosyVoice3

    logging.disable(logging.INFO)
    torch.set_num_threads(int(sys.argv[2]))
    torch.set_num_interop_threads(1)
    model = CosyVoice3(sys.argv[1], load_trt=False, load_vllm=False, fp16=False)
    assert model.model.device.type == "cpu"
    print(json.dumps({"ready": True}), file=protocol, flush=True)
    for line in sys.stdin:
        try:
            request = json.loads(line)
            reference = request.get("reference")
            transcript = request.get("reference_text", "").strip()
            if not reference:
                voice = request["voice"].removeprefix("cosyvoice3-")
                if voice not in {"F", "M"}:
                    raise ValueError("Выберите голос CosyVoice или персональный профиль")
                reference = str(Path(__file__).parent / "prompts" / (voice + ".wav"))
                transcript = (Path(__file__).parent / "prompts/text.txt").read_text(encoding="utf-8")
            wave, rate = sf.read(reference, dtype="float32")
            if not 3 <= len(wave) / rate <= 30 or not transcript.strip():
                raise ValueError("Нужна запись 3–30 секунд и точный текст образца")
            if "<|" in request["text"] or "<|" in transcript:
                raise ValueError("Текст не должен содержать служебные токены модели <|…|>")
            # Russian normalization is performed by Lovox; the upstream frontend is EN/ZH.
            prompt = "You are a helpful assistant.<|endofprompt|>" + transcript.strip()
            with torch.inference_mode(), contextlib.redirect_stdout(sys.stderr):
                chunks = [
                    item["tts_speech"].detach().cpu().numpy().reshape(-1)
                    for item in model.inference_zero_shot(
                        request["text"],
                        prompt,
                        reference,
                        stream=False,
                        speed=request.get("speech_rate", 1),
                        text_frontend=False,
                    )
                ]
            audio = np.concatenate(chunks) if chunks else np.empty(0, dtype=np.float32)
            if not audio.size or not np.isfinite(audio).all():
                raise ValueError("CosyVoice вернула пустое или повреждённое аудио")
            sf.write(request["output"], audio, model.sample_rate, subtype="PCM_16")
            print(json.dumps({"ok": True, "sample_rate": model.sample_rate}), file=protocol, flush=True)
        except Exception as exc:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=protocol, flush=True)


if __name__ == "__main__":
    main()
