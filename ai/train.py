"""Train the AI trade filter, and test it honestly.

    python -m ai.train                       # newest backtest dataset (+ live trades)
    python -m ai.train --split 2024-07-01    # learn before the date, test after it

1. Validation: learns only from signals before --split and scores the ones
   after it, which it has never seen. Shows whether the predicted edge
   separates winners from losers, and what filtering would have done.
2. Saves two models in backtest_data/ai/:
   - model-until-<split>.json: trained on the early part only, for an
     honest backtest of the filter on the later part (--ai-model).
   - model.json: trained on everything; the one the live bot uses.

The data is the backtest dataset (python -m backtest.run --dataset) plus the
bot's own closed live trades from logs/ai_journal.csv, so the model keeps
learning as the bot trades.
"""
import argparse
import csv
import glob
import json
import os
from datetime import datetime

import numpy as np
import pandas as pd

from ai.features import CATEGORICAL
from ai.model import WinModel, auc, expected_r
from config.settings import AI_MODEL_PATH, REWARD_RISK

DATA_DIR = os.getenv("BACKTEST_DIR", "backtest_data")
JOURNAL = os.path.join("logs", "ai_journal.csv")
DEALS = os.path.join("logs", "deals.json")


# ------------------------------------------------------------------ data
def _features(record):
    out = {}
    for k, v in record.items():
        if not k.startswith("f_"):
            continue
        name = k[2:]
        if name in CATEGORICAL:
            out[name] = str(v).replace(".0", "") if name == "hour" else str(v)
        else:
            out[name] = float(v) if v not in ("", None) and pd.notna(v) else 0.0
    return out


def latest_dataset():
    paths = sorted(glob.glob(os.path.join(DATA_DIR, "results", "*-dataset", "trades.csv")))
    return paths[-1] if paths else None


def load_backtest(path):
    df = pd.read_csv(path, parse_dates=["signal_time"])
    df = df[df["f_strategy"].notna()]
    if "exit_check" in df:
        # one candle touched both SL and TP and no M15 data says which came
        # first (older history): the backtest books a loss, but the real
        # outcome is unknown, so it is not a fair lesson either way
        unknown = df["exit_check"] == "unresolved"
        if unknown.any():
            print(f"  left out {unknown.sum()} trades whose outcome is unknown "
                  "(SL and TP in one candle, no M15 data)")
        df = df[~unknown]
    rows = [_features(r) for r in df.to_dict("records")]
    return pd.DataFrame({"time": df["signal_time"], "r": df["r_multiple"], "rr": df["rr"],
                         "source": "backtest", "features": rows})


def _closed_positions():
    """position id -> (open price, close price, buy?) from the dashboard journal and MT5."""
    deals = []
    try:
        with open(DEALS, encoding="utf-8") as f:
            deals = list(json.load(f).values())
    except (OSError, ValueError):
        pass
    try:
        import MetaTrader5 as mt5
        if mt5.terminal_info() is not None or mt5.initialize():   # reuse the bot's connection
            for d in mt5.history_deals_get(datetime(2000, 1, 1), datetime.now()) or []:
                deals.append({k: getattr(d, k) for k in ("position_id", "time", "entry", "price", "type")})
    except Exception:
        pass
    positions = {}
    for d in sorted(deals, key=lambda d: d["time"]):
        p = positions.setdefault(int(d["position_id"]), {})
        if d["entry"] == 0:            # DEAL_ENTRY_IN
            p["open"], p["buy"] = d["price"], d["type"] == 0
        else:
            p["close"] = d["price"]
    return {k: v for k, v in positions.items() if "open" in v and "close" in v}


def load_live():
    """Closed live trades that the bot scored when it opened them."""
    if not os.path.exists(JOURNAL):
        return pd.DataFrame()
    with open(JOURNAL, encoding="utf-8") as f:
        journal = [r for r in csv.DictReader(f) if r.get("taken") == "1" and r.get("order")]
    if not journal:
        return pd.DataFrame()
    closed = _closed_positions()
    rows = []
    for r in journal:
        pos = closed.get(int(r["order"]))
        if not pos or not float(r["sl_dist"] or 0):
            continue
        move = (pos["close"] - pos["open"]) * (1 if pos["buy"] else -1)
        rows.append({"time": pd.Timestamp(r["time"]), "r": move / float(r["sl_dist"]),
                     "rr": float(r["rr"]), "source": "live", "features": _features(r)})
    return pd.DataFrame(rows)


# -------------------------------------------------------------- reporting
def _report(name, p, r, rr):
    wins = (r > 0).astype(int)
    edge = expected_r(p, rr)
    print(f"\n{name}: {len(r)} trades, win rate {100 * wins.mean():.1f}%, "
          f"average {r.mean():+.3f}R, AUC {auc(p, wins) or float('nan'):.3f}")
    print("  predicted edge   trades  win%  actual avg R")
    for q, chunk in enumerate(np.array_split(np.argsort(edge), 5), 1):
        print(f"  Q{q} {edge[chunk].mean():+8.3f}R  {len(chunk):>8} {100 * wins[chunk].mean():5.1f}"
              f"  {r[chunk].mean():+10.3f}")
    print("  filter            taken   avg R    skipped  avg R")
    for min_edge in (-0.1, 0.0, 0.1, 0.2):
        take = edge >= min_edge
        skipped = r[~take].mean() if (~take).any() else float("nan")
        print(f"  edge >= {min_edge:+.1f}R   {take.sum():>6} {r[take].mean() if take.any() else float('nan'):+7.3f}"
              f"   {(~take).sum():>7} {skipped:+7.3f}")


L2_CHOICES = (1, 10, 30, 100, 300, 1000, 3000)


def choose_l2(data, blocks=5):
    """Regularisation picked on the training data only: walk forward over time
    blocks (learn on the earlier blocks, score the next one) and keep the
    strength with the best average log-loss. Stronger = simpler model."""
    data = data.sort_values("time")
    parts = np.array_split(np.arange(len(data)), blocks)
    scores = {}
    for l2 in L2_CHOICES:
        losses = []
        for k in range(1, blocks):
            train_idx = np.concatenate(parts[:k])
            test = data.iloc[parts[k]]
            m = WinModel(l2=l2).fit(list(data.iloc[train_idx]["features"]),
                                    (data.iloc[train_idx]["r"] > 0).astype(int).to_numpy())
            p = np.clip(m.predict(list(test["features"])), 1e-6, 1 - 1e-6)
            y = (test["r"] > 0).astype(int).to_numpy()
            losses.append(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))
        scores[l2] = float(np.mean(losses))
    best = min(scores, key=scores.get)
    return best, scores


def fit(data, l2):
    model = WinModel(l2=l2).fit(list(data["features"]), (data["r"] > 0).astype(int).to_numpy())
    model.meta = {"trained_at": datetime.now().isoformat(timespec="seconds"),
                  "trades": int(len(data)), "live_trades": int((data["source"] == "live").sum()),
                  "from": str(data["time"].min()), "until": str(data["time"].max()),
                  "win_rate": round(float((data["r"] > 0).mean()), 4)}
    return model


def train(dataset=None, split=None, l2=None, quiet=False):
    path = dataset or latest_dataset()
    if not path:
        raise SystemExit("No dataset. Run first:  python -m backtest.run --dataset")
    parts = [load_backtest(path), load_live()]
    data = pd.concat([p for p in parts if len(p)], ignore_index=True).sort_values("time")
    os.makedirs(os.path.dirname(AI_MODEL_PATH), exist_ok=True)
    if not quiet:
        print(f"Dataset {path}: {(data['source'] == 'backtest').sum()} backtest + "
              f"{(data['source'] == 'live').sum()} live trades, "
              f"{data['time'].min():%Y-%m-%d} .. {data['time'].max():%Y-%m-%d}")

    if split:
        early, late = data[data["time"] < split], data[data["time"] >= split]
        if l2 is None:
            l2, scores = choose_l2(early)
            wr = early["r"].gt(0).mean()   # always predicting the average win rate
            base = -(wr * np.log(wr) + (1 - wr) * np.log(1 - wr))
            print("Regularisation chosen on the early data only (log-loss, lower is better; "
                  f"no-skill {base:.4f}):  " + ", ".join(f"{k}: {v:.4f}" for k, v in scores.items())
                  + f"  -> {l2}")
        model = fit(early, l2)
        model.meta["split"] = split
        r_e, r_l = early["r"].to_numpy(), late["r"].to_numpy()
        _report(f"LEARNED ON (before {split})", model.predict(list(early["features"])), r_e,
                early["rr"].to_numpy())
        _report(f"TESTED ON, unseen (from {split})", model.predict(list(late["features"])), r_l,
                late["rr"].to_numpy())
        print("\nStrongest weights (per standard deviation; + = more likely to win):")
        for k, v in model.weights()[:12]:
            print(f"  {k:<24}{v:+.3f}")
        model.save(os.path.join(os.path.dirname(AI_MODEL_PATH), f"model-until-{split}.json"))

    if l2 is None:
        l2, _ = choose_l2(data)
    final = fit(data, l2)
    final.meta["l2"] = l2
    final.save(AI_MODEL_PATH)
    if not quiet:
        print(f"\nSaved {AI_MODEL_PATH} (all {len(data)} trades)")
    return final


def main():
    parser = argparse.ArgumentParser(description="Train the AI trade filter")
    parser.add_argument("--dataset", help="trades.csv from backtest.run --dataset (default: newest)")
    parser.add_argument("--split", default="2024-07-01", help="validation split date")
    parser.add_argument("--l2", type=float, help="regularisation strength "
                                                 "(default: chosen by walk-forward validation)")
    args = parser.parse_args()
    train(args.dataset, args.split or None, args.l2)


if __name__ == "__main__":
    main()
