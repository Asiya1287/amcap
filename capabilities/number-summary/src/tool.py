def run(values):
    import statistics
    if not values: raise ValueError('values cannot be empty')
    return {'count':len(values),'min':min(values),'max':max(values),'mean':statistics.mean(values)}
