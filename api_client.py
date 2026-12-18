"""Сетевой слой конвертера валют.

Модуль отвечает только за получение курсов из двух источников:
* Forex — открытый API https://open.er-api.com (домен сервиса er-api.com);
* ЦБ РФ — ежедневные курсы https://www.cbr-xml-daily.ru/daily_json.js.

Все сетевые ошибки и невалидные ответы перехватываются: функция печатает
понятное сообщение на русском языке и возвращает None.

Курсы возвращаются строками (например, "83.2852"), чтобы десятичные значения
не проходили через float. Денежные расчёты выполняются в cli.py через Decimal.
"""

from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation
from typing import Any

import requests

USER_AGENT = "CurrencyConverter/1.0 (Python; educational project)"
TIMEOUT = 10

# Публичный адрес Forex-API. Домен er-api.com — витрина сервиса,
# сам API доступен на поддомене open.er-api.com.
FOREX_API_URL = "https://open.er-api.com/v6/latest/{base}"

# Ежедневная сводка курсов ЦБ РФ (JSON, обновляется несколько раз в день).
CBR_API_URL = "https://www.cbr-xml-daily.ru/daily_json.js"

_HEADERS = {"User-Agent": USER_AGENT, "Accept": "application/json"}

_FOREX_ERROR_HINTS = {
    "unsupported-code": "неподдерживаемый код валюты",
    "malformed-request": "некорректный запрос",
    "invalid-key": "недействительный ключ API",
    "inactive-account": "неактивный аккаунт",
    "quota-reached": "исчерпана квота запросов",
}


def _to_positive_decimal(value: Any) -> Decimal | None:
    """Преобразует значение курса в положительный конечный Decimal."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = value if isinstance(value, Decimal) else Decimal(str(value).strip())
    except (InvalidOperation, ValueError, TypeError):
        return None
    if not number.is_finite() or number <= 0:
        return None
    return number


def _loads_json(content: bytes) -> Any:
    """Разбирает JSON, сохраняя дробные числа как строки (без float)."""
    text = content.decode("utf-8-sig")
    return json.loads(text, parse_float=str)


def get_currency_rates(base: str = "USD") -> dict | None:
    """Получает курсы Forex относительно базовой валюты base.

    Делает GET-запрос к открытому API open.er-api.com с User-Agent и
    timeout=10, проверяет status_code == 200 и result == "success".

    Возвращает нормализованный словарь с ключами result, base_code,
    time_last_update_utc, time_next_update_utc, time_last_update_unix,
    time_next_update_unix и conversion_rates (код -> строка с курсом).
    При любой ошибке печатает сообщение на русском и возвращает None.
    """
    if not isinstance(base, str):
        print("Ошибка Forex API: код базовой валюты должен быть строкой.")
        return None

    base_code = base.strip().upper()
    if len(base_code) != 3 or not base_code.isascii() or not base_code.isalpha():
        print(
            f"Ошибка Forex API: некорректный код базовой валюты «{base}». "
            "Ожидается три латинские буквы, например USD."
        )
        return None

    url = FOREX_API_URL.format(base=base_code)
    try:
        response = requests.get(url, headers=_HEADERS, timeout=TIMEOUT)
    except requests.exceptions.Timeout:
        print(f"Ошибка Forex API: превышено время ожидания ответа ({TIMEOUT} с). Попробуйте позже.")
        return None
    except requests.exceptions.ConnectionError:
        print(
            "Ошибка Forex API: не удалось подключиться к серверу. "
            "Проверьте подключение к интернету."
        )
        return None
    except requests.exceptions.RequestException as exc:
        print(f"Ошибка Forex API: сбой сетевого запроса ({exc.__class__.__name__}).")
        return None
    except Exception as exc:  # страховка: программа не должна падать из-за сети
        print(f"Ошибка Forex API: непредвиденная сетевая ошибка ({exc.__class__.__name__}).")
        return None

    if response.status_code != 200:
        print(f"Ошибка Forex API: сервер вернул HTTP-статус {response.status_code} вместо 200.")
        return None

    try:
        data = _loads_json(response.content)
    except (UnicodeDecodeError, ValueError, TypeError):
        print("Ошибка Forex API: сервер вернул некорректный ответ (не удалось разобрать JSON).")
        return None

    if not isinstance(data, dict):
        print("Ошибка Forex API: неожиданный формат ответа (ожидался JSON-объект).")
        return None

    if data.get("result") != "success":
        error_type = str(data.get("error-type") or "неизвестная ошибка")
        hint = _FOREX_ERROR_HINTS.get(error_type)
        details = f"{error_type} — {hint}" if hint else error_type
        print(f'Ошибка Forex API: запрос не выполнен (result != "success", причина: {details}).')
        return None

    # В актуальном ответе open.er-api.com таблица курсов называется rates,
    # в задании и старых примерах — conversion_rates. Поддерживаем оба имени.
    raw_rates = data.get("conversion_rates")
    if raw_rates is None:
        raw_rates = data.get("rates")
    if not isinstance(raw_rates, dict) or not raw_rates:
        print("Ошибка Forex API: в ответе отсутствует таблица курсов (conversion_rates/rates).")
        return None

    conversion_rates: dict[str, str] = {}
    for code, raw_value in raw_rates.items():
        if not isinstance(code, str):
            continue
        rate = _to_positive_decimal(raw_value)
        if rate is not None:
            conversion_rates[code.strip().upper()] = format(rate, "f")
    if not conversion_rates:
        print("Ошибка Forex API: в таблице курсов нет ни одного корректного значения.")
        return None

    returned_base = str(data.get("base_code") or base_code).strip().upper()
    if returned_base != base_code:
        print(f"Ошибка Forex API: запрошена база {base_code}, а в ответе указана {returned_base}.")
        return None
    if base_code not in conversion_rates:
        print(f"Ошибка Forex API: в ответе нет курса для базовой валюты {base_code}.")
        return None

    return {
        "result": "success",
        "base_code": returned_base,
        "time_last_update_utc": str(data.get("time_last_update_utc") or ""),
        "time_next_update_utc": str(data.get("time_next_update_utc") or ""),
        "time_last_update_unix": data.get("time_last_update_unix"),
        "time_next_update_unix": data.get("time_next_update_unix"),
        "conversion_rates": conversion_rates,
    }


def get_cbr_rates() -> dict | None:
    """Получает официальные курсы ЦБ РФ, приведённые к 1 единице валюты.

    Делает GET-запрос к cbr-xml-daily.ru с User-Agent и timeout=10.
    Для каждой валюты считает Value / Nominal (рублей за 1 единицу валюты),
    например для JPY (Nominal=100) или VND (Nominal=10000), и добавляет
    "RUB": "1.0" (рубль сам себе курс 1).

    Возвращает словарь {код валюты: строка с курсом в рублях} или None
    при сетевой ошибке / невалидном ответе (с сообщением на русском).
    """
    try:
        response = requests.get(CBR_API_URL, headers=_HEADERS, timeout=TIMEOUT)
    except requests.exceptions.Timeout:
        print(f"Ошибка API ЦБ РФ: превышено время ожидания ответа ({TIMEOUT} с). Попробуйте позже.")
        return None
    except requests.exceptions.ConnectionError:
        print(
            "Ошибка API ЦБ РФ: не удалось подключиться к серверу. "
            "Проверьте подключение к интернету."
        )
        return None
    except requests.exceptions.RequestException as exc:
        print(f"Ошибка API ЦБ РФ: сбой сетевого запроса ({exc.__class__.__name__}).")
        return None
    except Exception as exc:  # страховка: программа не должна падать из-за сети
        print(f"Ошибка API ЦБ РФ: непредвиденная сетевая ошибка ({exc.__class__.__name__}).")
        return None

    if response.status_code != 200:
        print(f"Ошибка API ЦБ РФ: сервер вернул HTTP-статус {response.status_code} вместо 200.")
        return None

    try:
        data = _loads_json(response.content)
    except (UnicodeDecodeError, ValueError, TypeError):
        print("Ошибка API ЦБ РФ: сервер вернул некорректный ответ (не удалось разобрать JSON).")
        return None

    if not isinstance(data, dict):
        print("Ошибка API ЦБ РФ: неожиданный формат ответа (ожидался JSON-объект).")
        return None

    valute = data.get("Valute")
    if not isinstance(valute, dict) or not valute:
        print("Ошибка API ЦБ РФ: в ответе отсутствует таблица курсов (Valute).")
        return None

    rates: dict[str, str] = {}
    for char_code, info in valute.items():
        if not isinstance(info, dict):
            continue
        code = str(info.get("CharCode") or char_code).strip().upper()
        value = _to_positive_decimal(info.get("Value"))
        nominal = _to_positive_decimal(info.get("Nominal"))
        if not code or value is None or nominal is None:
            continue
        try:
            per_unit = value / nominal
        except (InvalidOperation, ZeroDivisionError):
            continue
        if per_unit > 0 and per_unit.is_finite():
            rates[code] = format(per_unit, "f")

    if not rates:
        print("Ошибка API ЦБ РФ: не удалось получить ни одного корректного курса.")
        return None

    rates["RUB"] = "1.0"
    return rates
