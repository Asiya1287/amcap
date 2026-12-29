def run(before, after):
    if before == 0: raise ValueError('before must be nonzero')
    return {'percent': (after-before)/abs(before)*100}
