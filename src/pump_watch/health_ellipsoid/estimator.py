def train_core(x, y):
    from sklearn.covariance import LedoitWolf
    healthy = x[y == 0]
    if len(healthy) < 12:
        raise ValueError('健康基线至少要求十二条稳定运行记录')
    # Exclude categorical zone columns from the covariance support.
    return LedoitWolf().fit(healthy[:, :6])

def model_value(model, x, ref):
    return (model.mahalanobis(x[:, :6])[0] / 6) ** .5
