import os
import tempfile

# Tests must never read or overwrite a real saved day, and never call a real model.
os.environ["FORESIGHT_DATA_DIR"] = tempfile.mkdtemp()
os.environ["FORESIGHT_DEMO_LOGIN"] = "1"
os.environ["FORESIGHT_DEMO_PASSWORD"] = "test-password-123"
os.environ["FORESIGHT_SECRET_KEY"] = "test-secret"
os.environ["FORESIGHT_AI_PROVIDER"] = "none"
