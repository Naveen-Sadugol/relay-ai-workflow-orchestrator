import os
from dotenv import load_dotenv
load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./relay.db")
MOCK_WORLD_URL = os.getenv("MOCK_WORLD_URL", "http://localhost:9210").rstrip("/")
PLATFORM_TOKEN = os.getenv("PLATFORM_TOKEN", "relay-demo-token")
WORKER_POLL_SECONDS = float(os.getenv("WORKER_POLL_SECONDS", "1"))
HTTP_TIMEOUT_SECONDS = float(os.getenv("HTTP_TIMEOUT_SECONDS", "10"))
