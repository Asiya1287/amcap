def run(prices, tax_rate):
    from decimal import Decimal
    subtotal = sum((Decimal(str(p)) for p in prices), Decimal('0'))
    tax = subtotal * Decimal(str(tax_rate))
    return {'subtotal':str(subtotal.quantize(Decimal('0.01'))),'tax':str(tax.quantize(Decimal('0.01'))),'total':str((subtotal+tax).quantize(Decimal('0.01')))}
