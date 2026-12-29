def run(date, days):
    from datetime import date as Date, timedelta
    return {'date': (Date.fromisoformat(date) + timedelta(days=days)).isoformat()}
