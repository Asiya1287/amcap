def run(filename, title, paragraphs):
    import re
    from pathlib import Path
    from docx import Document
    filename = re.sub(r'\.docx$', '', str(filename).strip(), flags=re.IGNORECASE)
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', filename): raise ValueError('invalid filename')
    path = Path('outputs') / (filename + '.docx')
    path.parent.mkdir(exist_ok=True)
    doc = Document()
    doc.add_heading(title, 0)
    for paragraph in paragraphs: doc.add_paragraph(paragraph)
    doc.save(path)
    return {'path':path.as_posix()}
