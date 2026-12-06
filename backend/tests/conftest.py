import os
import sys
from pathlib import Path

os.environ.setdefault("DATABASE_URL", "postgresql://wangxu:wangxu-local-only@127.0.0.1:18108/wangxu")
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:6379/0")
os.environ.setdefault("PROJECT_ID", "wangxu-0029")
os.environ.setdefault("JWT_SECRET", "test-secret-test-secret-test-secret")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
