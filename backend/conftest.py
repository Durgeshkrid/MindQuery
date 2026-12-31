"""Existing tests act as the platform administrator."""
import os
from fastapi.testclient import TestClient

KEY = "test-only-platform-key-" + "x" * 32
os.environ["QUERYMIND_PLATFORM_ADMIN_KEY"] = KEY
_init = TestClient.__init__


def _with_platform_key(self, *args, **kwargs):
    _init(self, *args, **kwargs)
    self.headers["X-Platform-Key"] = KEY


TestClient.__init__ = _with_platform_key
