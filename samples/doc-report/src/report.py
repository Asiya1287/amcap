from pathlib import Path

from docx import Document


def create_report(title: str, paragraphs: list[str], filename: str) -> dict[str, str]:
    document = Document()
    document.add_heading(title, level=0)
    for paragraph in paragraphs:
        document.add_paragraph(paragraph)
    output_dir = Path.cwd() / "outputs"
    output_dir.mkdir(exist_ok=True)
    output = output_dir / f"{filename}.docx"
    document.save(output)
    return {"path": str(output), "format": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
