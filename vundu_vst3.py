#!/usr/bin/env python3
"""Start Vundu_VST3:  python3 vundu_vst3.py   then open http://localhost:8765"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "server"))

if __name__ == "__main__":
    import uvicorn
    port = os.environ.get("VUNDU_PORT", "8765")
    # browsers only allow the microphone on localhost (or https), not on http://0.0.0.0
    print(f"\n  Vundu_VST3 is starting. Open  http://localhost:{port}  in your browser.\n"
          "  Made for a private HOME network: anyone who can reach this computer on that\n"
          "  network can use it. Never expose it to the internet or a shared/public Wi-Fi.\n"
          "  Set VUNDU_HOST=127.0.0.1 if you only use this computer, no boards.\n", flush=True)
    uvicorn.run("vundu.app:app", host=os.environ.get("VUNDU_HOST", "0.0.0.0"),
                port=int(os.environ.get("VUNDU_PORT", "8765")))
