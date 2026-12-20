"""Run separately from the offline demo. Secrets live only in this process."""
import os
from getpass import getpass
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / ".deps"))

if __name__ == "__main__":
    credentials = {}
    if "--keys" in sys.argv:
        path = Path(sys.argv[sys.argv.index("--keys") + 1])
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            name, _, value = line.partition("=")
            credentials[name.strip()] = value.strip().strip("'\"")
    key = credentials.get("RAZORPAY_KEY_ID") or input("Razorpay Test Key ID (rzp_test_...): ").strip()
    if not key.startswith("rzp_test_") or len(key) <= 9:
        raise SystemExit("Only Razorpay Test Mode keys are accepted.")
    os.environ["RZP_KEY_ID"] = key
    os.environ["RZP_KEY_SECRET"] = credentials.get("RAZORPAY_KEY_SECRET") or getpass("Test API secret: ").strip()
    standalone = "--external-listener" in sys.argv
    if standalone:
        import secrets
        os.environ["RZP_WEBHOOK_SECRET"] = secrets.token_hex(32)
    else:
        os.environ["RZP_WEBHOOK_SECRET"] = getpass("Separate webhook signing secret: ").strip()

    import app

    if standalone:
        app.app.view_functions["webhook"] = lambda: ("", 404)
    print("Razorpay Test Mode | Forward only port 5061, path /webhook")
    app.serve(5080, None if standalone else 5061)

