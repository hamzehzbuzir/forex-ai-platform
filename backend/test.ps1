$ErrorActionPreference = "Stop"

& ".\.venv\Scripts\python.exe" -m ruff check app tests scripts
& ".\.venv\Scripts\python.exe" -m pytest -q
