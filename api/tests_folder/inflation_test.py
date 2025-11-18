import pytest
import pandas as pd
from types import SimpleNamespace

from api.engines import InflationEngine


def make_df_long(rows):
    """Utility: создаёт df_long с колонками Country Name, Year, Inflation"""
    return pd.DataFrame(rows, columns=["Country Name", "Year", "Inflation"])


def test_calculate_forward_simple():
    # 2020 -> 2022: инфляции 2021 = 10%, 2022 = 5%:
    rows = [
        ("Testland", 2021, 10.0),
        ("Testland", 2022, 5.0),
    ]
    df = make_df_long(rows)
    res = InflationEngine.calculate_real_salary(df, "Testland", 1000.0, 2020, 2022)
    # Ожидаем: 1000 * 1.10 * 1.05 = 1155.0
    assert pytest.approx(res, rel=1e-9) == 1155.0

def test_calculate_backward_simple():
    # 2020 -> 2022 then back 2022 -> 2020
    rows = [
        ("Testland", 2021, 10.0),
        ("Testland", 2022, 5.0),
    ]
    df = make_df_long(rows)
    forward = InflationEngine.calculate_real_salary(df, "Testland", 1000.0, 2020, 2022)
    back = InflationEngine.calculate_real_salary(df, "Testland", forward, 2022, 2020)
    assert pytest.approx(back, rel=1e-9) == 1000.0


def test_same_year_returns_salary():
    df = make_df_long([("X", 2021, 10.0)])
    assert InflationEngine.calculate_real_salary(df, "X", 1234.56, 2021, 2021) == pytest.approx(1234.56)


def test_missing_country_raises():
    df = make_df_long([("Other", 2021, 10.0)])
    with pytest.raises(ValueError):
        InflationEngine.calculate_real_salary(df, "Missing", 1000.0, 2020, 2021)


def test_missing_year_raises():
    # нет инфляции за 2021
    rows = [
        ("Testland", 2022, 5.0),
    ]
    df = make_df_long(rows)
    with pytest.raises(ValueError):
        InflationEngine.calculate_real_salary(df, "Testland", 1000.0, 2020, 2022)


def test_compute_integration_and_rounding():
    # Проверим compute берет данные из session.data и округляет total_cost
    rows = [
        ("CountryA", 2021, 10.0),
        ("CountryA", 2022, 5.0),
    ]
    df = make_df_long(rows)

    # патчим load_inflation_data чтобы вернуть наш df (monkeypatch удобен)
    class DummyEngine(InflationEngine):
        @classmethod
        def load_inflation_data(cls):
            return df

    # Создаём "session" с .data
    sess = SimpleNamespace(data={
        "country": "CountryA",
        "salary_amount": 1000.0,
        "year_start": 2020,
        "year_end": 2022,
        "currency": "USD"
    })

    result = DummyEngine.compute(sess, participants=[])
    # 1000 * 1.10 * 1.05 = 1155.0 -> округлён до 1155.0
    assert "total_cost" in result
    assert result["total_cost"] == pytest.approx(1155.0)
    assert result["currency"] == "USD"
    assert result["per_participant"] == {}

def test_fractional_inflation():
    rows = [("FracLand", 2021, 0.5), ("FracLand", 2022, 2.25)]
    df = make_df_long(rows)
    res = InflationEngine.calculate_real_salary(df, "FracLand", 1000.0, 2020, 2022)
    expected = 1000.0 * 1.005 * 1.0225
    assert pytest.approx(res, rel=1e-9) == expected

def test_negative_inflation_deflation():
    rows = [("DLand", 2021, -2.0), ("DLand", 2022, -1.0)]
    df = make_df_long(rows)
    res = InflationEngine.calculate_real_salary(df, "DLand", 1000.0, 2020, 2022)
    expected = 1000.0 * 0.98 * 0.99
    assert pytest.approx(res, rel=1e-9) == expected

def test_zero_inflation_no_change():
    rows = [("NoInf", 2021, 0.0), ("NoInf", 2022, 0.0)]
    df = make_df_long(rows)
    res = InflationEngine.calculate_real_salary(df, "NoInf", 500.0, 2020, 2022)
    assert pytest.approx(res, rel=1e-9) == 500.0

def test_unordered_and_duplicates():
    rows = [
        ("DupLand", 2022, 5.0),
        ("DupLand", 2021, 10.0),
        ("DupLand", 2021, 10.0),  # дубликат
    ]
    df = make_df_long(rows)
    # Ваш код должен корректно работать: дубликат приведёт к использованию последнего/первого;
    # если хотите — перед тестом агрегируйте среднее для дублей.
    res = InflationEngine.calculate_real_salary(df, "DupLand", 1000.0, 2020, 2022)
    expected = 1000.0 * 1.10 * 1.05
    assert pytest.approx(res, rel=1e-9) == expected

def test_string_values_parsing():
    rows = [("S", "2021", "10.0"), ("S", "2022", "5")]
    df = make_df_long(rows)
    # если ваш тестовый helper не приводит типы — принудительно привести здесь:
    df["Year"] = pd.to_numeric(df["Year"], errors="coerce").astype(int)
    df["Inflation"] = pd.to_numeric(df["Inflation"], errors="coerce").astype(float)
    res = InflationEngine.calculate_real_salary(df, "S", 1000.0, 2020, 2022)
    assert pytest.approx(res, rel=1e-9) == 1000.0 * 1.10 * 1.05

def test_compute_missing_country_or_zero_salary():
    rows = [("C", 2021, 10.0)]
    df = make_df_long(rows)
    class Dummy(InflationEngine):
        @classmethod
        def load_inflation_data(cls):
            return df

    # missing country -> ожидаем ValueError из calculate_real_salary
    sess1 = SimpleNamespace(data={"salary_amount": 1000.0, "year_start": 2020, "year_end": 2021})
    with pytest.raises(Exception):
        Dummy.compute(sess1, [])

    # zero salary -> допустимо, результат 0
    sess2 = SimpleNamespace(data={"country": "C", "salary_amount": 0.0, "year_start": 2020, "year_end": 2021})
    res = Dummy.compute(sess2, [])
    assert res["total_cost"] == pytest.approx(0.0)