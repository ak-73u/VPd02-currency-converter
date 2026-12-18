"""Слой хранения: кэш курсов в файле currency_rate.json.

При сохранении в файл обязательно записываются:
* fetched_at — дата и время получения данных в читаемом формате "ДД.ММ.ГГГГ ЧЧ:ММ";
* timestamp  — техническая метка времени (Unix time, секунды).

Кэш считается актуальным, если файл существует, не повреждён, получен менее
12 часов назад (обновление не чаще 2 раз в сутки) и содержит актуальные данные
для запрошенной валюты (см. is_cache_valid_for).
"""

from __future__ import annotations

import json
import math
import os
import tempfile
import time
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

DEFAULT_CACHE_PATH = "currency_rate.json"
CACHE_TTL_HOURS = 12
CACHE_TTL_SECONDS = CACHE_TTL_HOURS * 60 * 60  # 43 200 секунд
FETCHED_AT_FORMAT = "%d.%m.%Y %H:%M"


def format_fetched_at(moment: datetime | None = None) -> str:
    """Возвращает дату и время в читаемом формате «ДД.ММ.ГГГГ ЧЧ:ММ»."""
    return (moment or datetime.now()).strftime(FETCHED_AT_FORMAT)


def _normalize_timestamp(data: dict) -> tuple[float, str]:
    """Берёт timestamp/fetched_at из данных или подставляет текущее время."""
    raw_ts = data.get("timestamp")
    raw_fetched = data.get("fetched_at")

    ts_valid = (
        isinstance(raw_ts, (int, float))
        and not isinstance(raw_ts, bool)
        and math.isfinite(raw_ts)
    )
    fetched_valid = isinstance(raw_fetched, str) and bool(raw_fetched.strip())

    if ts_valid and fetched_valid:
        return float(raw_ts), raw_fetched.strip()
    if ts_valid:
        ts = float(raw_ts)
        return ts, format_fetched_at(datetime.fromtimestamp(ts))

    # Нет корректного timestamp — фиксируем момент сохранения.
    ts = time.time()
    return ts, format_fetched_at(datetime.fromtimestamp(ts))


def save_to_file(data: dict, path: str = "currency_rate.json") -> bool:
    """Сохраняет данные в JSON-файл (UTF-8, ensure_ascii=False, indent=4).

    Автоматически добавляет поля fetched_at и timestamp, если их нет.
    Запись атомарная (через временный файл), чтобы не повредить кэш при сбое.
    Возвращает True при успехе и False при ошибке (с сообщением на русском).
    """
    if not isinstance(data, dict):
        print("Ошибка сохранения кэша: данные должны быть словарём.")
        return False

    ts, fetched_at = _normalize_timestamp(data)
    rest = {key: value for key, value in data.items() if key not in ("fetched_at", "timestamp")}
    payload = {"fetched_at": fetched_at, "timestamp": ts, **rest}

    tmp_path: str | None = None
    try:
        abs_path = os.path.abspath(path)
        directory = os.path.dirname(abs_path) or "."
        os.makedirs(directory, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=directory,
            prefix=".currency_rate_",
            suffix=".tmp",
            delete=False,
        ) as tmp_file:
            tmp_path = tmp_file.name
            json.dump(payload, tmp_file, ensure_ascii=False, indent=4)
            tmp_file.write("\n")
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
        os.replace(tmp_path, abs_path)
        tmp_path = None
        return True
    except (OSError, TypeError, ValueError) as exc:
        print(f"Не удалось сохранить кэш в файл «{path}»: {exc}")
        return False
    finally:
        if tmp_path is not None:
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def read_from_file(path: str = "currency_rate.json") -> dict | None:
    """Читает JSON-кэш (строго UTF-8). Возвращает dict или None.

    Отсутствие файла — нормальная ситуация (кэша ещё нет), поэтому сообщение
    не выводится. Повреждённый файл или ошибка чтения сопровождаются понятным
    сообщением на русском языке.
    """
    try:
        with open(path, "r", encoding="utf-8") as file:
            data = json.load(file)
    except FileNotFoundError:
        return None
    except json.JSONDecodeError:
        print(f"Файл кэша «{path}» повреждён (некорректный JSON) — он будет заменён свежими данными.")
        return None
    except UnicodeDecodeError:
        print(f"Файл кэша «{path}» повреждён (не удалось прочитать его как UTF-8) — он будет заменён.")
        return None
    except OSError as exc:
        print(f"Не удалось прочитать файл кэша «{path}»: {exc}")
        return None
    except (TypeError, ValueError):
        print(f"Файл кэша «{path}» повреждён — он будет заменён свежими данными.")
        return None

    if not isinstance(data, dict):
        print(f"Файл кэша «{path}» имеет неверный формат (ожидался JSON-объект) — он будет заменён.")
        return None
    return data


def get_cache_age(data: dict | None, now: float | None = None) -> float | None:
    """Возвращает возраст кэша в секундах или None, если метка некорректна."""
    if not isinstance(data, dict):
        return None
    raw_ts = data.get("timestamp")
    if isinstance(raw_ts, bool) or not isinstance(raw_ts, (int, float)):
        return None
    if not math.isfinite(raw_ts):
        return None
    current = time.time() if now is None else now
    return current - float(raw_ts)


def is_cache_fresh(data: dict | None, now: float | None = None) -> bool:
    """Проверяет, что кэш не повреждён и получен менее 12 часов назад."""
    if not isinstance(data, dict):
        return False
    fetched_at = data.get("fetched_at")
    if not isinstance(fetched_at, str) or not fetched_at.strip():
        return False
    age = get_cache_age(data, now=now)
    if age is None:
        return False
    # Отрицательный возраст означает сбитые часы или метку из будущего —
    # такому кэшу не доверяем и обновляем данные.
    return 0 <= age < CACHE_TTL_SECONDS


def _is_positive_rate(value: Any) -> bool:
    if isinstance(value, bool) or value is None:
        return False
    try:
        number = value if isinstance(value, Decimal) else Decimal(str(value).strip())
    except (InvalidOperation, ValueError, TypeError):
        return False
    return number.is_finite() and number > 0


def is_cache_valid_for(data: dict | None, base: str = "USD", now: float | None = None) -> bool:
    """Проверяет, что кэш актуален и содержит данные для запрошенной валюты.

    Условия актуальности:
    * файл (словарь) существует и не повреждён;
    * ему меньше 12 часов (CACHE_TTL_SECONDS);
    * в кэше есть таблица Forex, полученная относительно валюты base,
      и в ней присутствует сама валюта base;
    * в кэше есть таблица ЦБ РФ с курсом RUB.
    """
    if not is_cache_fresh(data, now=now):
        return False
    if not isinstance(data, dict):
        return False

    requested = str(base or "").strip().upper()
    if not requested:
        return False

    forex = data.get("forex")
    if not isinstance(forex, dict):
        return False
    if str(forex.get("base_code") or "").strip().upper() != requested:
        return False
    rates = forex.get("conversion_rates")
    if not isinstance(rates, dict) or not rates:
        return False
    if requested not in rates or not _is_positive_rate(rates.get(requested)):
        return False

    cbr = data.get("cbr")
    if not isinstance(cbr, dict) or not cbr:
        return False
    if not _is_positive_rate(cbr.get("RUB")):
        return False
    return True
