"""Local lip motion + speech gating; not speaker identity or diarization."""
import math

from .config import settings


class SpeakerTracker:
    def __init__(self):
        self.tracks = []
        self.selected = None
        self.last_switch = -10.0
        self.next_id = 0

    def update(self, faces, speaking, timestamp):
        # faces: normalized bounding box and lip aperture from landmarks.
        remaining = list(self.tracks)
        tracks = []
        for box, aperture in faces:
            x, y, w, h = box
            nearest = min(remaining, key=lambda t: math.hypot(t["box"][0] - x, t["box"][1] - y), default=None)
            if nearest and math.hypot(nearest["box"][0] - x, nearest["box"][1] - y) < max(w, h) * 0.7:
                remaining.remove(nearest)
                track = nearest
            else:
                self.next_id += 1
                track = {"id": self.next_id, "aperture": aperture, "score": 0.0}
            motion = abs(aperture - track["aperture"])
            track.update(box=box, aperture=aperture, score=track["score"] * 0.65 + (motion if speaking else 0) * 0.35)
            tracks.append(track)
        self.tracks = tracks
        if not tracks:
            return None
        prominent = max(tracks, key=lambda t: t["box"][2] * t["box"][3])
        best = max(tracks, key=lambda t: t["score"])
        current = next((t for t in tracks if t["id"] == self.selected), None)
        if not speaking or best["score"] < 0.008:
            best = current or prominent
        if current and best["id"] != current["id"] and timestamp - self.last_switch < 1.2:
            best = current
        if best["id"] != self.selected:
            self.selected, self.last_switch = best["id"], timestamp
        return best["box"]


class Landmarks:
    def __init__(self):
        import mediapipe as mp
        from mediapipe.tasks.python import BaseOptions
        from mediapipe.tasks.python.vision import FaceLandmarker, FaceLandmarkerOptions, RunningMode
        self.mp = mp
        self.model = FaceLandmarker.create_from_options(FaceLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=settings().face_landmark_model),
            running_mode=RunningMode.VIDEO, num_faces=4))

    def detect(self, rgb, timestamp):
        result = self.model.detect_for_video(self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=rgb), round(timestamp * 1000))
        faces = []
        for points in result.face_landmarks:
            xs, ys = [p.x for p in points], [p.y for p in points]
            width = max(xs) - min(xs)
            aperture = math.hypot(points[13].x - points[14].x, points[13].y - points[14].y) / max(width, 0.001)
            faces.append(((min(xs), min(ys), width, max(ys) - min(ys)), aperture))
        return faces

    def close(self):
        self.model.close()


def crop(frame, center, width, height):
    import cv2
    h, w = frame.shape[:2]
    crop_w, crop_h = (min(w, int(h * width / height)), h) if w / h >= width / height else (w, min(h, int(w * height / width)))
    x = max(0, min(w - crop_w, int(center[0] - crop_w / 2)))
    y = max(0, min(h - crop_h, int(center[1] - crop_h / 2)))
    return cv2.resize(frame[y:y + crop_h, x:x + crop_w], (width, height))
