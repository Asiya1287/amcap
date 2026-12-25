# AMCAP

AMCAP is a public registry and local runtime for versioned AI agent capabilities. Capability code runs on the user's machine. Native Python capabilities are trusted code and can use any resources available to the OS account.

## Local developer tools

Python 3.12 or newer is required.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[test]"
amcap validate path\to\capability.yaml
amcap build path\to\capability --output dist\capability.zip
amcap verify dist\capability.zip --sha256 <expected-sha256>
python -m pytest
```

`capability.yaml` uses JSON Schema 2020-12. Tool and skill file paths are relative to the manifest directory. Archives reject unsafe paths and links, duplicate names, excessive sizes and checksum mismatches.
