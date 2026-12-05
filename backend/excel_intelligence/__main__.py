"""python -m excel_intelligence  -> starts the local server (web app + API)."""
import argparse
import os

import uvicorn


def main() -> None:
    ap = argparse.ArgumentParser(description="Excel Intelligence server")
    ap.add_argument("--host", default=os.environ.get("EI_HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("EI_PORT", "8000")))
    ap.add_argument("--data-dir", default=None, help="where uploads, history and reports are stored")
    a = ap.parse_args()
    if a.data_dir:
        os.environ["EI_DATA_DIR"] = a.data_dir
    from excel_intelligence.api.app import app

    uvicorn.run(app, host=a.host, port=a.port, log_level="info")


if __name__ == "__main__":
    main()
