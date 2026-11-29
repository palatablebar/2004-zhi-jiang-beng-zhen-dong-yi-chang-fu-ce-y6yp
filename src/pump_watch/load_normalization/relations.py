def derived(values):
    a, b, c, d = values
    return (a * a + b * b) ** .5, a / max(.2, c * d + .15)
