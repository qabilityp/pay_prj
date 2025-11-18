import pandas as pd
import os


def compute(self=None, session=None, participants=None):
    file_path = os.path.join(os.path.dirname(__file__), "data_inflation", "inflation_test_2.csv")

    # читаем CSV
    df = pd.read_csv(file_path, sep=",", encoding="latin1")

    # оставляем только строки со странами
    countries = ["Ukraine", "Poland", "Germany", "France", "Spain", "Italy"]
    df_clean = df[df["Country Name"].isin(countries)]

    # убираем лишние колонки
    df_clean = df_clean.drop(columns=["Series Name", "Series Code", "Country Code"])

    # переименовываем колонки (оставляем только год)
    df_clean.columns = [col.split()[0] if "[YR" in col else col for col in df_clean.columns]

    # переводим в long format
    df_long = df_clean.melt(id_vars=["Country Name"], var_name="Year", value_name="Inflation")

    # чистим NaN
    df_long = df_long.dropna()

    print(df_long)

if __name__ == "__main__":
    compute()