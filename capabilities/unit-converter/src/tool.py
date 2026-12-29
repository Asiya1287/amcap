def run(value, source, target):
    units = {'m':1,'km':1000,'cm':0.01}
    return {'value': value * units[source] / units[target], 'unit':target}
