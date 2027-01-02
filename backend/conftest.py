"""Existing tests act as the platform administrator."""
import os
from cryptography.fernet import Fernet
os.environ["QUERYMIND_SECRET_KEY"] = Fernet.generate_key().decode()
from fastapi.testclient import TestClient

KEY = "test-only-platform-key-" + "x" * 32
os.environ["QUERYMIND_PLATFORM_ADMIN_KEY"] = KEY
_init = TestClient.__init__


def _with_platform_key(self, *args, **kwargs):
    _init(self, *args, **kwargs)
    self.headers["X-Platform-Key"] = KEY


TestClient.__init__ = _with_platform_key
