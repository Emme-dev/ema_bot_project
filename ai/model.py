"""A small win-probability model: L2-regularised logistic regression in numpy.

Chosen on purpose over bigger models: a few thousand trades is little data,
and a linear model overfits less, trains in milliseconds, needs no extra
packages under Wine and can be read (each feature has one weight).
Saved as plain JSON.
"""
import json

import numpy as np

from ai.features import CATEGORICAL


class WinModel:
    def __init__(self, l2=1.0):
        self.l2 = l2
        self.columns = []      # final input columns after one-hot encoding
        self.numeric = []
        self.categories = {}   # categorical feature -> known values
        self.mean = None
        self.std = None
        self.coef = None
        self.meta = {}

    # ------------------------------------------------------------ encoding
    def _setup(self, rows):
        keys = [k for k in rows[0] if k not in CATEGORICAL]
        self.numeric = sorted(keys)
        self.categories = {c: sorted({str(r.get(c)) for r in rows}) for c in CATEGORICAL if c in rows[0]}
        self.columns = self.numeric + [f"{c}={v}" for c, vals in self.categories.items() for v in vals]

    def _matrix(self, rows):
        x = np.zeros((len(rows), len(self.columns)))
        index = {name: i for i, name in enumerate(self.columns)}
        for n, r in enumerate(rows):
            for k in self.numeric:
                v = r.get(k)
                x[n, index[k]] = 0.0 if v is None or not np.isfinite(v) else v
            for c in self.categories:
                i = index.get(f"{c}={r.get(c)}")
                if i is not None:   # unseen category: all zeros
                    x[n, i] = 1.0
        return x

    # ------------------------------------------------------------ training
    def fit(self, rows, wins, iterations=50):
        """rows: list of feature dicts; wins: 1 = trade won, 0 = lost."""
        self._setup(rows)
        x = self._matrix(rows)
        y = np.asarray(wins, dtype=float)
        self.mean = x.mean(axis=0)
        self.std = x.std(axis=0)
        self.std[self.std == 0] = 1.0
        z = np.hstack([np.ones((len(x), 1)), (x - self.mean) / self.std])

        w = np.zeros(z.shape[1])
        w[0] = np.log(y.mean() / (1 - y.mean()))
        penalty = np.full(z.shape[1], self.l2)
        penalty[0] = 0.0                       # don't shrink the intercept
        for _ in range(iterations):            # Newton's method
            p = 1 / (1 + np.exp(-z @ w))
            grad = z.T @ (p - y) + penalty * w
            hess = (z * (p * (1 - p))[:, None]).T @ z + np.diag(penalty)
            step = np.linalg.solve(hess, grad)
            w -= step
            if np.abs(step).max() < 1e-8:
                break
        self.coef = w
        return self

    def predict(self, rows):
        """Win probability for each feature dict."""
        z = (self._matrix(rows) - self.mean) / self.std
        return 1 / (1 + np.exp(-(self.coef[0] + z @ self.coef[1:])))

    def weights(self):
        """Feature -> weight (per standard deviation), largest effect first."""
        pairs = zip(self.columns, self.coef[1:])
        return sorted(((k, round(float(v), 4)) for k, v in pairs), key=lambda kv: -abs(kv[1]))

    # ------------------------------------------------------------- storage
    def save(self, path):
        data = {"l2": self.l2, "numeric": self.numeric, "categories": self.categories,
                "columns": self.columns, "mean": self.mean.tolist(), "std": self.std.tolist(),
                "coef": self.coef.tolist(), "meta": self.meta}
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1, default=str)

    @classmethod
    def load(cls, path):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        m = cls(data["l2"])
        m.numeric, m.categories, m.columns = data["numeric"], data["categories"], data["columns"]
        m.mean, m.std, m.coef = (np.asarray(data[k]) for k in ("mean", "std", "coef"))
        m.meta = data.get("meta", {})
        return m


def expected_r(p, reward_risk):
    """Average R of a trade that wins `reward_risk` R with probability p, else loses 1 R."""
    return p * reward_risk - (1 - p)


def auc(scores, labels):
    """Area under the ROC curve: 0.5 = no skill, 1.0 = perfect ranking."""
    scores, labels = np.asarray(scores), np.asarray(labels)
    order = np.argsort(scores)
    ranks = np.empty(len(scores))
    ranks[order] = np.arange(1, len(scores) + 1)
    pos = labels == 1
    n_pos, n_neg = pos.sum(), (~pos).sum()
    if not n_pos or not n_neg:
        return None
    return float((ranks[pos].sum() - n_pos * (n_pos + 1) / 2) / (n_pos * n_neg))
