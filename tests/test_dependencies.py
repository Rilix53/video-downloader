import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = """
import sys, uvicorn, app.main, yt_dlp, yt_dlp_ejs
from uvicorn.protocols.http import auto
for name, module in sorted(sys.modules.items()):
    path = getattr(module, "__file__", None) or ""
    if "site-packages" in path and path.endswith((".pyd", ".dll")):
        print(name)
"""


def test_app_and_ytdlp_load_no_compiled_third_party_code():
    # Die App-Steuerung von Windows blockiert unsignierte DLLs, daran scheiterte pydantic_core.
    result = subprocess.run([sys.executable, "-c", SCRIPT], cwd=ROOT, capture_output=True, text=True, check=True)
    assert result.stdout.split() == []
