def run(start, end):
    from datetime import date
    return {'days': (date.fromisoformat(end)-date.fromisoformat(start)).days}
