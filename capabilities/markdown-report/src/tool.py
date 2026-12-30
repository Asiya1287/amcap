def run(filename, title, sections):
    import re
    from pathlib import Path
    filename = re.sub(r'\.md$', '', str(filename).strip(), flags=re.IGNORECASE)
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', filename): raise ValueError('invalid filename')
    path = Path('outputs') / (filename + '.md')
    path.parent.mkdir(exist_ok=True)
    path.write_text('# ' + title + '\n\n' + '\n\n'.join(sections) + '\n', encoding='utf-8')
    return {'path':path.as_posix()}
