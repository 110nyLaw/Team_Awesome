import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
from pathlib import Path
from sklearn.compose import ColumnTransformer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.linear_model import LinearRegression, Ridge
from sklearn.metrics import mean_squared_error, mean_absolute_error, r2_score


#linear regression and ridge regression to predict FG3M in a player's next game
#uses the train/val/test sets made by src/Splitting/splitting.py
#all choices (alpha, player one hot or not) are made on val, test is only scored at the end


SPLITDATA = Path(__file__).resolve().parents[2] / "data" / "split"
RESULTS = Path(__file__).resolve().parents[2] / "results"
FIGURES = Path(__file__).resolve().parents[2] / "figures"
REST_CAP = 7          #days, rest effect assumed flat beyond a week
LONG_BREAK = 14       #days, off-season or return from injury
ALPHAS = np.logspace(-3, 6, 37)



#reads the train, val, and test sets
def read_split_data():
    data = {}
    for name in ["xtrainLag", "ytrainLag", "xvalLag", "yvalLag", "xtestLag", "ytestLag"]:
        splitFile = SPLITDATA / f"{name}.csv"
        if not splitFile.is_file():
            raise FileNotFoundError(splitFile)
        data[name] = pd.read_csv(splitFile)

    #returns xtrain, ytrain, xval, yval, xtest, ytest
    return (data["xtrainLag"], data["ytrainLag"]["FG3M"], data["xvalLag"], data["yvalLag"]["FG3M"],
            data["xtestLag"], data["ytestLag"]["FG3M"])


#caps DAYS_REST and flags long breaks
#DAYS_REST goes up to 1553 days (off-season, injuries), which would dominate a linear fit
#nothing is learned from the data here, so it is safe to apply to every set
def add_rest_features(x):
    x = x.copy()
    x["LONG_BREAK"] = (x["DAYS_REST"] > LONG_BREAK).astype(int)
    x.loc[x["DAYS_REST"] > REST_CAP, "DAYS_REST"] = REST_CAP
    return x


#preprocessing + model in one pipeline so the scaler/encoders are fit on train only
#PLAYER_ID is an id not a number, so it is either one hot encoded or left out
def make_model(model, lag_cols, use_player):
    onehot_ftrs = ["SEASON_PART", "LONG_BREAK"]
    std_ftrs = lag_cols + ["DAYS_REST"]
    transformers = [("onehot", OneHotEncoder(handle_unknown="ignore"), onehot_ftrs),
                    ("std", StandardScaler(), std_ftrs)]
    if use_player:
        #players not seen in train get all zeros (no player effect)
        transformers.append(("player", OneHotEncoder(handle_unknown="ignore"), ["PLAYER_ID"]))

    #columns not listed above (PLAYER_ID when use_player is False) are dropped
    preprocessor = ColumnTransformer(transformers=transformers)
    return Pipeline(steps=[("preprocessor", preprocessor), ("model", model)])


#returns rmse, mae, r2
def get_scores(y, ypred):
    rmse = np.sqrt(mean_squared_error(y, ypred))
    mae = mean_absolute_error(y, ypred)
    r2 = r2_score(y, ypred)
    return rmse, mae, r2


#val rmse of linear regression without and with the player one hot columns
def tune_linear_regression(xtrain, ytrain, xval, yval, lag_cols):
    val_rmse = {}
    for use_player in [False, True]:
        model = make_model(LinearRegression(), lag_cols, use_player)
        model.fit(xtrain, ytrain)
        val_rmse[use_player] = np.sqrt(mean_squared_error(yval, model.predict(xval)))
    return val_rmse


#train and val rmse of ridge for every alpha (same loop as lecture 8)
def ridge_alpha_curve(xtrain, ytrain, xval, yval, lag_cols, use_player):
    train_rmse = np.zeros(len(ALPHAS))
    val_rmse = np.zeros(len(ALPHAS))
    for i in range(len(ALPHAS)):
        model = make_model(Ridge(alpha=ALPHAS[i]), lag_cols, use_player)
        model.fit(xtrain, ytrain)
        train_rmse[i] = np.sqrt(mean_squared_error(ytrain, model.predict(xtrain)))
        val_rmse[i] = np.sqrt(mean_squared_error(yval, model.predict(xval)))
    return train_rmse, val_rmse


#predictions of the two baselines and the two models
def predict(name, x, ytrain, lr, ridge):
    if name == "Baseline: train mean":
        return np.ones(len(x)) * ytrain.mean()
    elif name == "Baseline: last-5 average":
        return x[["FG3M_lag1", "FG3M_lag2", "FG3M_lag3", "FG3M_lag4", "FG3M_lag5"]].mean(axis=1)
    elif name == "Linear regression":
        return lr.predict(x)
    else:
        return ridge.predict(x)


#full functionality
if __name__ == "__main__":
    xtrain, ytrain, xval, yval, xtest, ytest = read_split_data()
    xtrain = add_rest_features(xtrain)
    xval = add_rest_features(xval)
    xtest = add_rest_features(xtest)
    lag_cols = [c for c in xtrain.columns if "_lag" in c]

    #linear regression: player one hot or not, picked on val
    lr_val_rmse = tune_linear_regression(xtrain, ytrain, xval, yval, lag_cols)
    lr_player = lr_val_rmse[True] < lr_val_rmse[False]

    #ridge: alpha and player one hot or not, picked on val
    train_rmse_no, val_rmse_no = ridge_alpha_curve(xtrain, ytrain, xval, yval, lag_cols, False)
    train_rmse_pl, val_rmse_pl = ridge_alpha_curve(xtrain, ytrain, xval, yval, lag_cols, True)
    if val_rmse_pl.min() < val_rmse_no.min():
        ridge_player = True
        best_i = np.argmin(val_rmse_pl)
    else:
        ridge_player = False
        best_i = np.argmin(val_rmse_no)
    best_alpha = ALPHAS[best_i]
    if best_i == 0 or best_i == len(ALPHAS) - 1:
        print("warning: best alpha is at the edge of the grid")

    #final models, fit on train
    lr = make_model(LinearRegression(), lag_cols, lr_player)
    lr.fit(xtrain, ytrain)
    ridge = make_model(Ridge(alpha=best_alpha), lag_cols, ridge_player)
    ridge.fit(xtrain, ytrain)

    #scores on every set, test is only used here after all choices are made
    sets = [("train", xtrain, ytrain), ("val", xval, yval), ("test", xtest, ytest)]
    rows = []
    for name in ["Baseline: train mean", "Baseline: last-5 average", "Linear regression", "Ridge regression"]:
        row = [name]
        for setName, x, y in sets:
            rmse, mae, r2 = get_scores(y, predict(name, x, ytrain, lr, ridge))
            row = row + [rmse, mae, r2]
        rows.append(row)
    results = pd.DataFrame(rows, columns=["model",
                                          "train_RMSE", "train_MAE", "train_R2",
                                          "val_RMSE", "val_MAE", "val_R2",
                                          "test_RMSE", "test_MAE", "test_R2"])

    #ridge coefficients without the player columns, largest first
    names = ridge.named_steps["preprocessor"].get_feature_names_out()
    coefs = pd.Series(ridge.named_steps["model"].coef_, index=names)
    keep = [n for n in names if not n.startswith("player__")]
    coefs = coefs[keep]
    coefs = coefs[coefs.abs().sort_values(ascending=False).index]
    coefTable = pd.DataFrame({"feature": coefs.index, "coef": coefs.values})

    pd.set_option('display.max_columns', None) #do not truncate
    print(results.round(4))
    print(f"\nLR player one hot: {lr_player}, ridge player one hot: {ridge_player}, alpha: {best_alpha:.4g}\n")
    print(coefTable.round(4))

    RESULTS.mkdir(exist_ok=True)
    files = {"linear_models": results, "ridge_coefficients": coefTable}
    for name, part in files.items():
        part.to_csv(RESULTS / f"{name}.csv", index=False)

    #train and val rmse against alpha (same plot as lecture 8)
    plt.figure(figsize=(6, 4))
    plt.plot(ALPHAS, train_rmse_no, label="train, no player ids")
    plt.plot(ALPHAS, val_rmse_no, label="val, no player ids")
    plt.plot(ALPHAS, train_rmse_pl, label="train, player ids")
    plt.plot(ALPHAS, val_rmse_pl, label="val, player ids")
    plt.semilogx()
    plt.xlabel("alpha")
    plt.ylabel("RMSE (three-pointers)")
    plt.title("Ridge regression")
    plt.legend()
    plt.tight_layout()
    plt.savefig(FIGURES / "ridge_alpha_rmse.png", dpi=300)
