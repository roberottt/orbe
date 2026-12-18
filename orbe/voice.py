"""Voz 100 % local: Whisper (open source, MLX en Apple Silicon) para escuchar y `say` para
hablar. El audio no sale del Mac.

Pensado para "mantén pulsado para hablar": start() al pulsar, stop() al soltar.
"""

from __future__ import annotations

import queue
import subprocess
import threading
import time
from typing import Callable

SAMPLE_RATE = 16_000
DEFAULT_MODEL = "mlx-community/whisper-large-v3-turbo"


def _repo_dir(model: str) -> str:
    import os
    from huggingface_hub.constants import HF_HUB_CACHE
    return os.path.join(HF_HUB_CACHE, "models--" + model.replace("/", "--"))


def is_downloaded(model: str = DEFAULT_MODEL) -> bool:
    """¿Está el modelo entero en la caché local? (no usa la red)"""
    from huggingface_hub import snapshot_download
    try:
        snapshot_download(model, local_files_only=True)
        return True
    except Exception:
        return False


def download(model: str = DEFAULT_MODEL,
             on_progress: Callable[[int, int], None] | None = None) -> None:
    """Descarga el modelo de Whisper e informa del progreso: on_progress(bajado, total) en bytes."""
    import os
    import time

    from huggingface_hub import HfApi, snapshot_download

    if is_downloaded(model):
        return
    try:
        info = HfApi().model_info(model, files_metadata=True)
        total = sum(f.size or 0 for f in info.siblings)
    except Exception:
        total = 0
    blobs = os.path.join(_repo_dir(model), "blobs")
    done = threading.Event()
    error: list[BaseException] = []

    def work():
        try:
            snapshot_download(model)
        except BaseException as exc:  # se relanza abajo, en el hilo que llama
            error.append(exc)
        finally:
            done.set()

    threading.Thread(target=work, daemon=True).start()
    while not done.wait(0.5):
        if on_progress and total:
            got = 0
            if os.path.isdir(blobs):
                for name in os.listdir(blobs):
                    try:
                        got += os.path.getsize(os.path.join(blobs, name))
                    except OSError:
                        pass
            on_progress(min(got, total), total)
    if error:
        raise error[0]
    if on_progress and total:
        on_progress(total, total)


class Voice:
    def __init__(self, model: str = DEFAULT_MODEL, language: str | None = "es") -> None:
        try:
            import mlx_whisper  # noqa: F401
            import numpy  # noqa: F401
            import sounddevice  # noqa: F401
        except ImportError as exc:
            raise RuntimeError("Falta la voz. Instálala con: uv pip install -e '.[voice]'") from exc
        self.model = model
        self.language = language
        self._chunks: list = []
        self._stream = None
        self.ready = threading.Event()
        self.on_level: Callable[[float], None] | None = None

    def warm_up(self, on_progress: Callable[[int, int], None] | None = None,
                on_loading: Callable[[], None] | None = None) -> None:
        """Descarga (la primera vez) y carga el modelo, para que la primera orden sea rápida."""
        import mlx_whisper
        import numpy as np

        download(self.model, on_progress)
        if on_loading:
            on_loading()
        mlx_whisper.transcribe(np.zeros(SAMPLE_RATE // 2, dtype=np.float32),
                               path_or_hf_repo=self.model, language=self.language)
        self.ready.set()

    def start(self) -> None:
        import numpy as np
        import sounddevice as sd

        self._chunks = []

        def callback(indata, frames, time_info, status):
            self._chunks.append(indata.copy())
            if self.on_level:
                self.on_level(float(np.sqrt(np.mean(indata ** 2))))

        self._stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=callback)
        self._stream.start()

    def stop(self) -> str:
        import mlx_whisper
        import numpy as np

        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None
        if not self._chunks:
            return ""
        audio = np.concatenate(self._chunks)[:, 0]
        if len(audio) < SAMPLE_RATE * 0.3 or float(np.sqrt(np.mean(audio ** 2))) < 0.003:
            return ""  # demasiado corto o silencio
        result = mlx_whisper.transcribe(audio, path_or_hf_repo=self.model, language=self.language,
                                        condition_on_previous_text=False)
        return str(result.get("text", "")).strip()

    def listen(self) -> str:
        """Para la terminal: Intro para empezar a grabar, Intro para terminar."""
        input("Pulsa Intro para hablar…")
        self.start()
        input("   …grabando. Intro para terminar.")
        return self.stop()

    @staticmethod
    def speak(text: str) -> None:
        if text:
            subprocess.Popen(["say", "--", text[:600]])


# Frases que Whisper se inventa con ruido o silencio.
HALLUCINATIONS = ("gracias", "subtítulos", "subtitulos", "amara.org", "suscríbete", "thank you",
                  "thanks for watching", "música", "musica", "¡gracias", "...")


def is_hallucination(text: str) -> bool:
    t = text.strip().lower().strip(" .,!¡¿?")
    if not t or any(marker in t for marker in ("amara.org", "subtítulos", "subtitulos", "suscríbete")):
        return True
    return any(t == h or t.startswith(h) and len(t) < len(h) + 25 for h in HALLUCINATIONS)


def strip_wake_word(text: str) -> str | None:
    """Si la frase empieza (o casi) por «Orbe», devuelve el resto; si no, None."""
    import re
    words = re.findall(r"[\wáéíóúüñ]+", text.lower())
    for i, w in enumerate(words[:3]):
        if w.startswith(("orb", "orv", "horb", "horv")):
            rest = re.split(r"(?i)\b[h]?or[bv]\w*[\s,.:;!¡?¿]*", text, maxsplit=1)
            return rest[1].strip() if len(rest) > 1 else ""
    return None


class HandsFree:
    """Micrófono siempre abierto: detecta cuándo hablas, corta al callarte y transcribe.

    on_text(texto) recibe cada frase; on_state("speech" | "transcribing" | "idle") permite
    mostrar qué ocurre. paused() devuelve True cuando no hay que escuchar (p. ej. Orbe hablando).
    """

    BLOCK = 0.03          # s por bloque de audio
    START_BLOCKS = 4      # ~120 ms de voz seguida para empezar
    END_SILENCE = 0.9     # s de silencio para dar la frase por terminada
    PREROLL = 0.35        # s de audio que se guardan antes de detectar la voz
    MAX_SECONDS = 25

    def __init__(self, voice: "Voice", on_text: Callable[[str], None],
                 on_state: Callable[[str], None] | None = None,
                 paused: Callable[[], bool] | None = None) -> None:
        self.voice = voice
        self.on_text = on_text
        self.on_state = on_state or (lambda state: None)
        self.paused = paused or (lambda: False)
        self._stream = None
        self._queue: "queue.Queue" = queue.Queue()
        self._running = False

    def _reset(self) -> None:
        import collections
        self._preroll = collections.deque(maxlen=int(self.PREROLL / self.BLOCK))
        self._floor = 0.004       # ruido de fondo, se adapta solo
        self._loud = 0
        self._silence = 0.0
        self._speech: list = []
        self._active = False

    def feed(self, chunk) -> None:
        """Procesa un bloque de audio (float32, 16 kHz, mono)."""
        import numpy as np

        if self.paused():
            self._preroll.clear()
            if self._active:
                self._active = False
                self._speech.clear()
                self.on_state("idle")
            return
        rms = float(np.sqrt(np.mean(chunk ** 2)))
        threshold = max(0.012, self._floor * 3.0)
        if not self._active:
            self._preroll.append(chunk)
            if rms > threshold:
                self._loud += 1
                if self._loud >= self.START_BLOCKS:
                    self._active = True
                    self._speech = list(self._preroll)
                    self._silence = 0.0
                    self.on_state("speech")
            else:
                self._loud = 0
                self._floor = 0.95 * self._floor + 0.05 * rms
            return
        self._speech.append(chunk)
        self._silence = self._silence + self.BLOCK if rms < threshold * 0.7 else 0.0
        if self._silence >= self.END_SILENCE or len(self._speech) * self.BLOCK >= self.MAX_SECONDS:
            self._queue.put(np.concatenate(self._speech))
            self._speech = []
            self._active = False
            self._loud = 0

    def start(self, use_microphone: bool = True) -> None:
        import sounddevice as sd

        self._reset()
        self._running = True
        threading.Thread(target=self._transcriber, daemon=True).start()
        if not use_microphone:
            return
        self._stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32",
                                      blocksize=int(SAMPLE_RATE * self.BLOCK),
                                      callback=lambda indata, *_: self.feed(indata[:, 0].copy()))
        self._stream.start()

    def _transcriber(self) -> None:
        import mlx_whisper

        while self._running:
            try:
                audio = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if audio is None:
                break
            if len(audio) < SAMPLE_RATE * 0.5:
                self.on_state("idle")
                continue
            self.on_state("transcribing")
            try:
                result = mlx_whisper.transcribe(audio, path_or_hf_repo=self.voice.model,
                                                language=self.voice.language,
                                                condition_on_previous_text=False)
                text = str(result.get("text", "")).strip()
            except Exception:
                text = ""
            self.on_state("idle")
            if text and not is_hallucination(text):
                self.on_text(text)

    def stop(self) -> None:
        self._running = False
        self._queue.put(None)
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None


class Speaker:
    """Lee en voz alta con la voz del sistema (`say`), en orden y sin solaparse.
    shut_up() lo calla al instante y vacía la cola: p. ej., al pulsar la tecla de hablar."""

    def __init__(self) -> None:
        import queue

        self._queue: "queue.Queue[tuple[int, str]]" = queue.Queue()
        self._current: subprocess.Popen | None = None
        self._generation = 0
        self._lock = threading.Lock()
        self.voice = ""   # vacío: la voz del sistema
        self.rate = 0     # 0: velocidad del sistema
        threading.Thread(target=self._loop, daemon=True).start()

    @staticmethod
    def _clean(text: str) -> str:
        import re

        text = re.sub(r"```.*?```", " ", text, flags=re.S)          # bloques de código
        text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)        # [enlace](url) -> enlace
        text = re.sub(r"https?://\S+", "", text)                    # URLs sueltas
        text = re.sub(r"[*_`#>|]+", "", text)                       # marcas de Markdown
        return " ".join(text.split())

    def say(self, text: str) -> None:
        text = self._clean(text)
        if text:
            with self._lock:
                generation = self._generation
            self._queue.put((generation, text[:1500]))

    def shut_up(self) -> None:
        with self._lock:
            self._generation += 1  # lo que estuviera en cola ya no se dice
            proc = self._current
        if proc is not None and proc.poll() is None:
            proc.terminate()

    @staticmethod
    def available_voices(languages=("es", "en")) -> list[tuple[str, str]]:
        """[(nombre, idioma)] de las voces de `say` instaladas, filtradas por idioma."""
        import re

        out = subprocess.run(["say", "-v", "?"], capture_output=True, text=True).stdout
        voices = []
        for line in out.splitlines():
            m = re.match(r"^(.+?)\s+([a-z]{2}_[A-Z0-9]+)\s+#", line)
            if m and m.group(2)[:2] in languages:
                voices.append((m.group(1).strip(), m.group(2)))
        return voices

    @property
    def speaking(self) -> bool:
        return self._current is not None and self._current.poll() is None

    def _loop(self) -> None:
        while True:
            generation, text = self._queue.get()
            with self._lock:
                if generation != self._generation:
                    continue
                cmd = ["say"]
                if self.voice:
                    cmd += ["-v", self.voice]
                if self.rate:
                    cmd += ["-r", str(int(self.rate))]
                self._current = subprocess.Popen(cmd + ["--", text])  # el texto nunca es una opción
            self._current.wait()
            self.quiet_since = time.monotonic()

    @property
    def audible(self) -> bool:
        """¿Está sonando (o a punto de sonar, o acaba de callarse)? Para no escucharse a sí mismo."""
        return (self.speaking or not self._queue.empty()
                or time.monotonic() - getattr(self, "quiet_since", 0.0) < 0.6)


def main() -> None:
    """python -m orbe.voice [modelo]: descarga el modelo de Whisper con una barra de progreso."""
    import sys

    model = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_MODEL
    if is_downloaded(model):
        print(f"El modelo de voz ya está descargado ({model}).")
        return
    print(f"Descargando el modelo de voz ({model})…")

    def show(got: int, total: int) -> None:
        width = 30
        filled = int(width * got / total)
        sys.stdout.write(f"\r  [{'#' * filled}{'.' * (width - filled)}] {100 * got // total:3d} %  "
                         f"{got / 1e9:.2f} de {total / 1e9:.2f} GB".replace(".", ","))
        sys.stdout.flush()

    download(model, show)
    print("\nListo.")


if __name__ == "__main__":
    main()
