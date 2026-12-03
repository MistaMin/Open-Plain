import math

MAX_BLOCK = 512


class Limiter:
    def __init__(self, threshold: float):
        self.threshold = threshold
        self.release = 0.999
        self.envelope = 0.0
        self.history = []

    def process(self, buffer: list[float]) -> None:
        if len(buffer) > MAX_BLOCK:
            raise ValueError("block too large")
        for i, sample in enumerate(buffer):
            level = abs(sample)
            if level > self.envelope:
                self.envelope = level
            else:
                self.envelope *= self.release
            if self.envelope > self.threshold:
                buffer[i] = sample * self.threshold / self.envelope
        self.history.append(self.envelope)

    def set_threshold_db(self, db: float) -> None:
        self.threshold = min(1.0, max(0.0, 10 ** (db / 20)))


def load_preset(path: str) -> Limiter:
    with open(path) as f:
        return Limiter(float(f.read().strip()))
