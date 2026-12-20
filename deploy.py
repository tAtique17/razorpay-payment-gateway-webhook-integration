"""Single-host Test Mode deployment. Never start the simulator here."""
import os
from pathlib import Path

for name in ("RZP_KEY_ID", "RZP_KEY_SECRET", "RZP_WEBHOOK_SECRET"):
    os.environ[name] = (Path("/run/secrets") / name).read_text().strip()
    if not os.environ[name]:
        raise SystemExit(f"Missing {name}")

import app

app.app.view_functions["webhook"] = lambda: ("", 404)
app.serve(5080, 5061, host="0.0.0.0")
