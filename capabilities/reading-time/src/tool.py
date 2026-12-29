def run(text, words_per_minute):
    if words_per_minute <= 0: raise ValueError('words_per_minute must be positive')
    import math
    words = len(text.split())
    return {'words': words, 'minutes': math.ceil(words / words_per_minute)}
