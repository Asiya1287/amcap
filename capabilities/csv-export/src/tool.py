def run(filename, rows):
    import csv, re
    from pathlib import Path
    filename = re.sub(r'\.csv$', '', str(filename).strip(), flags=re.IGNORECASE)
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', filename): raise ValueError('invalid filename')
    path = Path('outputs') / (filename + '.csv')
    path.parent.mkdir(exist_ok=True)
    with path.open('w', newline='', encoding='utf-8') as f: csv.writer(f).writerows(rows)
    return {'path':path.as_posix(),'rows':len(rows)}
