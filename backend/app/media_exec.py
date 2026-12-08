"""Linux child-process limits, applied before exec without preexec_fn in threads."""
import os
import resource
import sys

from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import settings

config = settings()
resource.setrlimit(resource.RLIMIT_AS, (config.media_memory_mb * 1024 ** 2,) * 2)
resource.setrlimit(resource.RLIMIT_CPU, (config.media_timeout_seconds,) * 2)
resource.setrlimit(resource.RLIMIT_FSIZE, (config.user_storage_mb * 1024 ** 2,) * 2)
resource.setrlimit(resource.RLIMIT_NOFILE, (128, 128))
os.execvp(sys.argv[1], sys.argv[1:])
