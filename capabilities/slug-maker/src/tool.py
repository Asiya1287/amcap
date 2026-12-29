def run(title):
    import re
    import unicodedata
    s = unicodedata.normalize('NFKD', title).encode('ascii', 'ignore').decode().lower()
    return {'slug': re.sub(r'[^a-z0-9]+', '-', s).strip('-')}
