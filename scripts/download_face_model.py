"""Download the optional local MediaPipe model. Run inside the worker container."""
from pathlib import Path
from urllib.request import urlretrieve
import sys

destination = Path(sys.argv[1] if len(sys.argv) > 1 else "/models/face_landmarker.task")
destination.parent.mkdir(parents=True, exist_ok=True)
temporary = destination.with_suffix(".download")
urlretrieve("https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task", temporary)
temporary.replace(destination)
print(destination)
