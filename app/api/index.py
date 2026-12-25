import os
import sys

# Add parent app directory to sys.path so server.py & distinctions.py resolve cleanly
APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

from server import app  # noqa: E402,F401
