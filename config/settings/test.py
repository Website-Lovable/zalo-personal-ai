import tempfile
from pathlib import Path

from .base import *  # noqa: F403

SECRET_KEY = "test-only-secret-key-not-used-anywhere-else"  # noqa: S105
SIMPLE_JWT["SIGNING_KEY"] = SECRET_KEY
# Fixed Fernet key used only in tests (not a real secret).
ENCRYPTION_KEY = "q2bEqgCFV9ZbRm1Gx2Qh3oN8bxQ0m7ZsQyKxTQkUo5k="  # noqa: S105
DEBUG = False
LLM_PROVIDER = "mock"
AIVA_INTEGRATION_MODE = "off"
ZALO_PERSONAL_UNOFFICIAL_ENABLED = False
CELERY_TASK_ALWAYS_EAGER = True
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
ZALO_CHANNEL_BACKEND = "mock"
PUBLIC_BASE_URL = "https://zalo-ai.test"
ZALO_OA_APP_ID = "test-app-id"
ZALO_OA_APP_SECRET = "test-app-secret"  # noqa: S105
ZALO_OA_WEBHOOK_SECRET = "test-oa-secret-key"  # noqa: S105
ZALO_OA_OAUTH_REDIRECT_URI = "https://zalo-ai.test/oauth/zalo-oa/callback/"
ZALO_OA_OAUTH_RESULT_URL = ""

ZALO_PERSONAL_SIDECAR_URL = "http://zalo-personal.test"
ZALO_PERSONAL_SIDECAR_SECRET = "test-sidecar-secret"  # noqa: S105
ZALO_PERSONAL_EMERGENCY_STOP = False
CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
SELF_SIGNUP_ENABLED = True  # existing auth/e2e tests create tenants through /register/
# Legacy register tests log in right after signup; the verification flow has its own tests.
SIGNUP_EMAIL_VERIFICATION = False
# Signup tests check the plain Base start; apps/billing/tests/test_trial.py turns the trial on.
SIGNUP_TRIAL_DAYS = 0
# Speech to text never calls the network in tests; tests switch to "mock" when needed.
STT_BACKEND = "off"
GROQ_API_KEY = ""
# Quà gửi kèm file: tests nạp sẵn bản sao trong ứng dụng, không bao giờ gọi ra Drive.
GIFT_FILE_FETCH_FROM_DRIVE = False

# Uploads go to a throwaway folder: a test run must not leave files in the working tree.
MEDIA_ROOT = Path(tempfile.gettempdir()) / "zalo-ai-test-media"
