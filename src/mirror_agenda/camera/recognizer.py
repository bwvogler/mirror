"""Hand-pose recognition with MediaPipe. Imported only when the camera feature is on."""
from __future__ import annotations

import io
import logging
from pathlib import Path

import httpx

from .gestures import Observation

log = logging.getLogger(__name__)

MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/gesture_recognizer/"
    "gesture_recognizer/float16/latest/gesture_recognizer.task"
)


def ensure_model(path: Path, client: httpx.Client | None = None) -> Path:
    """Download the recognizer model once (about 8 MB)."""
    if path.exists() and path.stat().st_size > 0:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    log.info("downloading gesture model to %s", path)
    response = (client or httpx).get(MODEL_URL, follow_redirects=True, timeout=120)
    response.raise_for_status()
    partial = path.with_suffix(".part")
    partial.write_bytes(response.content)
    partial.replace(path)
    return path


class MediaPipeRecognizer:
    def __init__(self, model_path: Path, min_score: float = 0.5):
        import mediapipe as mp
        from mediapipe.tasks import python as tasks
        from mediapipe.tasks.python import vision

        self._mp = mp
        self._min_score = min_score
        self._recognizer = vision.GestureRecognizer.create_from_options(
            vision.GestureRecognizerOptions(
                base_options=tasks.BaseOptions(model_asset_path=str(model_path)),
                num_hands=1,
                # The Mirror's frames are small and dim; be willing to look harder for a hand.
                min_hand_detection_confidence=0.4,
                min_hand_presence_confidence=0.4,
            )
        )

    def observe(self, jpeg: bytes) -> Observation:
        import numpy as np
        from PIL import Image

        pixels = np.asarray(Image.open(io.BytesIO(jpeg)).convert("RGB"))
        image = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=np.ascontiguousarray(pixels))
        result = self._recognizer.recognize(image)
        if not result.hand_landmarks:
            return Observation()
        landmarks = result.hand_landmarks[0]
        x = sum(point.x for point in landmarks) / len(landmarks)
        label = None
        if result.gestures and result.gestures[0]:
            top = result.gestures[0][0]
            if top.score >= self._min_score and top.category_name not in ("None", ""):
                label = top.category_name
        return Observation(label=label, x=min(1.0, max(0.0, x)))
