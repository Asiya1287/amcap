"""Build the downloadable SDK from the current AMCAP Python sources."""
from __future__ import annotations

import base64
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for path in sorted((ROOT / "capability_system").glob("*.py")):
            info = ZipInfo("capability_system/" + path.name, date_time=(2020, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            archive.writestr(info, path.read_text(encoding="utf-8").encode("utf-8"))
    payload = base64.b85encode(buffer.getvalue()).decode("ascii")
    template = (ROOT / "scripts/amcap_client_template.py").read_text(encoding="utf-8")
    output = template.replace('"__AMCAP_RUNTIME_BUNDLE__"', repr(payload))
    (ROOT / "web/public/amcap_client.py").write_text(output, encoding="utf-8")


if __name__ == "__main__":
    main()
