import pandas as pd
import numpy as np
from pathlib import Path





RAWDATA = Path(__file__).resolve().parents[2] / "data" / "raw"
SPLITDATA = Path(__file__).resolve().parents[2] / "data" / "split"
START_SEASON = "2015-16"
PAUSE = 1.5          # seconds between requests; stats.nba.com throttles bursts
TIMEOUT = 60
RETRIES = 3



#returns the dataframe with the games divided into series parts, early (1), middle(2), late season(3) 
def addTimeLevels(rawData):
    data = rawData.copy()
    data["GAME_DATE"] = pd.to_datetime(data["GAME_DATE"])
    data = data.sort_values(["SEASON_ID", "GAME_DATE", "GAME_ID"]).reset_index(drop=True)

    #explicit game 1, 2, etc with same dates getting same val
    date_rank = data.groupby("SEASON_ID")["GAME_DATE"].rank(method="dense") - 1

    total_dates = data.groupby("SEASON_ID")["GAME_DATE"].transform("nunique")

    #(1 = Early, 2 = Mid, 3 = Late) part of the season
    data["SEASON_PART"] = ((date_rank * 3) // total_dates).astype(int) + 1 

    return data


#splits based on time
def lag_time_split(df, feature_cols, target="FG3M", date_col="GAME_DATE",
               train_frac = 0.70, val_frac=0.15):
    
    #chronological split on unique dates
    #prevents leak of dates across sets
    dates = np.sort(df[date_col].unique())
    n = len(dates)
    train_end = dates[int(n * train_frac) - 1]
    val_end   = dates[int(n * (train_frac + val_frac)) - 1]

    #splitting data
    #https://apxml.com/courses/time-series-analysis-forecasting/chapter-6-model-evaluation-selection/train-test-split-time-series
    train = df[df[date_col] <= train_end]
    val   = df[(df[date_col] > train_end) & (df[date_col] <= val_end)]
    test  = df[df[date_col] > val_end]

    #returns xtrain, ytrain, xval, yval, xtest, ytest
    return train[feature_cols], train[target], val[feature_cols], val[target], test[feature_cols], test[target]


#develops feature columns
def develop_feature_cols(data):
    data = data.sort_values("GAME_DATE").reset_index(drop = True)

    #
    data["GAME_DATE"] = pd.to_datetime(data["GAME_DATE"])
    data = data.sort_values(["GAME_DATE", "GAME_ID", "PLAYER_ID"]).reset_index(drop = True)

    #days since the player's previous game
    data["DAYS_REST"] = (data.groupby("PLAYER_ID")["GAME_DATE"].diff().dt.days)

    #lags
    n_lags = 5 #lags are by game not date
    for col in ["FG3M", "FG3A", "MIN"]: #correlated
        for k in range(1, n_lags + 1):
            data[f"{col}_lag{k}"] = data.groupby("PLAYER_ID")[col].shift(k) #shift by games not dates

    #drop lags with missings
    feature_lag_cols = [c for c in data.columns if "_lag" in c] 
    all_feature_cols = feature_lag_cols + ["DAYS_REST"] + ["PLAYER_ID"] + ["SEASON_PART"]
    data = data.dropna(subset=feature_lag_cols + ["DAYS_REST"]).reset_index(drop=True)

    return all_feature_cols, data


#read only the player game logs
def read_player_gamelogs():
    pd.set_option('display.max_columns', None) #do not truncate
    playerFile = RAWDATA / "player_gamelogs_regular.csv"
    if not playerFile.is_file():
        raise FileNotFoundError(playerFile)
    return pd.read_csv(playerFile, parse_dates=["GAME_DATE"])

            
#full functionality
if __name__ == "__main__":
    raw = read_player_gamelogs()
    rawLeveled = addTimeLevels(raw)
    feature_cols, laggedDf = develop_feature_cols(rawLeveled)
    xtrain, ytrain, xval, yval, xtest, ytest = lag_time_split(laggedDf, feature_cols)
   
    files = {
        "xtrainLag": xtrain, "ytrainLag": ytrain,
        "xvalLag":   xval,   "yvalLag":   yval,
        "xtestLag":  xtest,  "ytestLag":  ytest,
    }
    for name, part in files.items():
        part.to_csv(SPLITDATA / f"{name}.csv", index=False)