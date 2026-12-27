from pathlib import Path


def write_note(title: str, body: str, filename: str) -> dict[str, str]:
    output_dir = Path.cwd() / "outputs"
    output_dir.mkdir(exist_ok=True)
    output = output_dir / f"{filename}.txt"
    output.write_text(f"{title}\n{'=' * len(title)}\n\n{body}\n", encoding="utf-8")
    return {"path": str(output), "format": "text/plain"}
