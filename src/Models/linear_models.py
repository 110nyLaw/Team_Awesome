"""Cross-validation for Linear Regression and Ridge, excluding player identity."""
from pathlib import Path
import runpy

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LinearRegression, Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import TimeSeriesSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

ROOT = Path(__file__).resolve().parents[2]
ALPHAS = np.logspace(-3, 6, 37)


def add_rest_features(x):
    """Remove identity from the model matrix after lags have been constructed."""
    x = x.drop(columns="PLAYER_ID", errors="ignore").copy()
    x["LONG_BREAK"] = (x["DAYS_REST"] > 14).astype(int)
    x["DAYS_REST"] = x["DAYS_REST"].clip(upper=7)
    return x


def make_model(estimator, lag_cols):
    preprocessor = ColumnTransformer([
        ("onehot", OneHotEncoder(handle_unknown="ignore"), ["SEASON_PART", "LONG_BREAK"]),
        ("std", StandardScaler(), list(lag_cols) + ["DAYS_REST"]),
    ], remainder="drop")
    return Pipeline([("preprocessor", preprocessor), ("model", estimator)])


def get_scores(y, pred):
    return mean_squared_error(y, pred) ** 0.5, mean_absolute_error(y, pred), r2_score(y, pred)


def cross_validate(x, y, folds):
    """Fit preprocessing on each fold's training dates. Search only no-ID models."""
    assert "PLAYER_ID" not in x
    lag_cols = x.filter(like="_lag").columns
    lr_rows, ridge_rows = [], []
    for fold, (fit_rows, val_rows) in enumerate(folds, start=1):
        prep = make_model(LinearRegression(), lag_cols).named_steps["preprocessor"]
        a = prep.fit_transform(x.iloc[fit_rows])
        b = prep.transform(x.iloc[val_rows])
        y_fit, y_val = y.iloc[fit_rows], y.iloc[val_rows]
        lr = LinearRegression().fit(a, y_fit)
        lr_rows.append({"player_encoding": "excluded", "fold": fold,
                        "rmse": mean_squared_error(y_val, lr.predict(b)) ** 0.5})
        for alpha in ALPHAS:
            reg = Ridge(alpha=alpha).fit(a, y_fit)
            ridge_rows.append({"player_encoding": "excluded", "fold": fold, "alpha": alpha,
                               "rmse": mean_squared_error(y_val, reg.predict(b)) ** 0.5})
    return pd.DataFrame(lr_rows), pd.DataFrame(ridge_rows)


def summarize_ridge(ridge_folds):
    return (ridge_folds.groupby("alpha", as_index=False)
            .agg(mean_cv_rmse=("rmse", "mean"), n_folds=("fold", "nunique"))
            .sort_values("mean_cv_rmse").reset_index(drop=True))


def save_cv(root, lr_folds, ridge_folds):
    results = root / "results"
    results.mkdir(exist_ok=True)
    lr_folds.to_csv(results / "linear_regression_cv_folds.csv", index=False)
    ridge_folds.to_csv(results / "ridge_cv_folds.csv", index=False)
    summary = summarize_ridge(ridge_folds)
    summary.to_csv(results / "ridge_cv_by_alpha.csv", index=False)
    curve = summary.sort_values("alpha")
    fig, ax = plt.subplots(figsize=(7, 4))
    ax.semilogx(curve["alpha"], curve["mean_cv_rmse"], marker=".", color="steelblue")
    ax.set(xlabel="Ridge penalty (alpha)", ylabel="Mean three-fold CV RMSE",
           title="Ridge tuning without player ID")
    fig.tight_layout()
    (root / "figures").mkdir(exist_ok=True)
    fig.savefig(root / "figures" / "ridge_alpha_rmse.png", dpi=300)
    plt.close(fig)


def save_validation_comparison(root, train_x, train_y, val_x, val_y, models):
    """Write the fixed validation comparison after CV tuning."""
    predictions = {"Baseline: train mean": np.full(len(val_y), train_y.mean()),
                   "Baseline: last-5 average": val_x[train_x.filter(like="FG3M_lag").columns].mean(axis=1)}
    for name, reg in models.items():
        predictions[name] = reg.predict(val_x)
    rows = []
    for name, pred in predictions.items():
        rmse, mae, r2 = get_scores(val_y, pred)
        rows.append(dict(model=name, val_RMSE=rmse, val_MAE=mae, val_R2=r2))
    pd.DataFrame(rows).to_csv(root / "results" / "linear_models.csv", index=False)
    pipe = models["Ridge"]
    weights = pd.Series(pipe.named_steps["model"].coef_,
                        index=pipe.named_steps["preprocessor"].get_feature_names_out())
    weights.reindex(weights.abs().sort_values(ascending=False).index).rename_axis("feature").to_csv(
        root / "results" / "ridge_coefficients.csv", header=["coef"])


def fit_candidates(train_x, train_y, alpha):
    lags = train_x.filter(like="_lag").columns
    estimators = {"Linear Regression": LinearRegression(), "Ridge": Ridge(alpha=alpha)}
    return {name: make_model(reg, lags).fit(train_x, train_y) for name, reg in estimators.items()}


if __name__ == "__main__":
    split = runpy.run_path(str(ROOT / "src" / "Splitting" / "splitting.py"))
    raw = split["read_player_gamelogs"]()
    cols, lagged = split["develop_feature_cols"](split["addTimeLevels"](raw))
    xtrain, ytrain, xval, yval, _, _ = split["lag_time_split"](lagged, cols)
    dates = lagged.loc[xtrain.index, "GAME_DATE"].reset_index(drop=True)
    unique_dates = pd.Index(dates.unique()).sort_values()
    folds = [(np.flatnonzero(dates.isin(unique_dates[a])), np.flatnonzero(dates.isin(unique_dates[b])))
             for a, b in TimeSeriesSplit(n_splits=3).split(unique_dates)]
    train_x, val_x = add_rest_features(xtrain), add_rest_features(xval)
    lr_folds, ridge_folds = cross_validate(train_x, ytrain, folds)
    save_cv(ROOT, lr_folds, ridge_folds)
    best = summarize_ridge(ridge_folds).iloc[0]
    models = fit_candidates(train_x, ytrain, best["alpha"])
    save_validation_comparison(ROOT, train_x, ytrain, val_x, yval, models)
    print(f"Best no-ID Ridge alpha: {best['alpha']:.8g}; mean CV RMSE: {best['mean_cv_rmse']:.12f}")
