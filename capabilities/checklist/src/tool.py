def run(tasks):
    return {'items':[{'task':t,'done':False} for t in tasks], 'count':len(tasks)}
