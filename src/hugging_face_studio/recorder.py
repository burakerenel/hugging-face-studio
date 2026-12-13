"""Microphone recording."""

import time
from pathlib import Path

from . import media


class Recorder:
    RATE = 24_000

    def __init__(self):
        self.stream = None
        self.parts: list = []
        self.level = 0.0
        self.started = 0.0

    @property
    def recording(self) -> bool:
        return self.stream is not None

    @property
    def seconds(self) -> float:
        return time.monotonic() - self.started if self.recording else 0.0

    def start(self) -> None:
        """Raises sounddevice.PortAudioError when there is no usable microphone."""
        import sounddevice

        self.parts, self.level = [], 0.0

        def receive(data, frames, clock, status) -> None:
            self.parts.append(data[:, 0].copy())
            self.level = float(abs(data).max())

        self.stream = sounddevice.InputStream(samplerate=self.RATE, channels=1, dtype="float32", callback=receive)
        self.stream.start()
        self.started = time.monotonic()

    def stop(self, path: Path) -> bool:
        """Save the recording. False when it is empty or silent, which is how a blocked microphone looks."""
        import numpy as np

        if self.stream:
            self.stream.stop()
            self.stream.close()
            self.stream = None
        audio = np.concatenate(self.parts) if self.parts else np.zeros(0, np.float32)
        self.parts = []
        if len(audio) < self.RATE * 0.4 or float(abs(audio).max()) < 0.002:
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        media.save_wav(path, audio, self.RATE)
        return True
