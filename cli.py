"""Простой конвертер валют: ЦБ РФ и Forex (open.er-api.com)."""

from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, getcontext

import api_client, storage

MAIN = ("USD", "EUR", "RUB", "CNY", "GBP")
EXIT_WORDS = {"exit", "выход"}
QUANT = Decimal("0.0001")
SEP = "-" * 64
getcontext().prec = 60

def parse_rates(mapping: object) -> dict[str, Decimal]:
    rates = {}
    for code, raw in (mapping.items() if isinstance(mapping, dict) else ()):
        try: value = Decimal(str(raw).strip())
        except InvalidOperation: continue
        if isinstance(code, str) and value.is_finite() and value > 0:
            rates[code.strip().upper()] = value
    return rates

def forex_rates(section: object) -> dict[str, Decimal]:
    return parse_rates(section.get("conversion_rates") or section.get("rates")) if isinstance(section, dict) else {}

def load_rates(base: str) -> tuple[dict, dict, str, str]:
    """Возвращает (forex, cbr, fetched_at, источник): кэш (<12 ч) или сеть."""
    cached = storage.read_from_file(storage.DEFAULT_CACHE_PATH)
    if storage.is_cache_valid_for(cached, base):
        return forex_rates(cached["forex"]), parse_rates(cached.get("cbr")), cached["fetched_at"], "кэш"
    fx_raw, cbr_raw = api_client.get_currency_rates(base), api_client.get_cbr_rates()
    forex, cbr = forex_rates(fx_raw), parse_rates(cbr_raw)
    if not forex or not cbr:
        raise RuntimeError("Не удалось загрузить курсы ни из сети, ни из кэша.")
    fetched_at = storage.format_fetched_at(datetime.now())
    payload = {"fetched_at": fetched_at, "base": base, "forex": fx_raw, "cbr": cbr_raw}
    storage.save_to_file(payload, storage.DEFAULT_CACHE_PATH)
    return forex, cbr, fetched_at, "сеть"

def quantize(value: Decimal) -> Decimal: return value.quantize(QUANT, rounding=ROUND_HALF_UP)

def cross(rates: dict, src: str, dst: str, cbr: bool = True) -> Decimal | None:
    if src not in rates or dst not in rates: return None
    return rates[src] / rates[dst] if cbr else rates[dst] / rates[src]

def fmt(value: Decimal | None) -> str: return "—" if value is None else f"{quantize(value):.4f}"

def ask(prompt: str) -> str:
    try: answer = input(prompt).strip()
    except EOFError: raise SystemExit from None
    if answer.lower() in EXIT_WORDS: raise SystemExit
    return answer

def ask_code(prompt: str, default: str, available: set[str]) -> str:
    while True:
        code = ask(f"{prompt} [{default}]: ").upper() or default
        valid = len(code) == 3 and code.isascii() and code.isalpha()
        if valid and code in available: return code
        print(f"Валюта {code} не найдена." if valid else "Код валюты — три латинские буквы.")

def ask_amount() -> Decimal:
    while True:
        raw = ask("Сумма: ").replace(" ", "").replace("\u00a0", "")
        raw = raw.replace(",", "") if "," in raw and "." in raw else raw.replace(",", ".")
        try: amount = Decimal(raw)
        except InvalidOperation:
            print("Введите число, например 100 или 100.50."); continue
        if amount.is_finite() and amount >= 0: return amount
        print("Сумма должна быть неотрицательным числом.")

def print_header(base: str, fetched_at: str, source: str, forex: dict, cbr: dict) -> None:
    print(SEP)
    print("КОНВЕРТЕР ВАЛЮТ: ЦБ РФ и Forex (open.er-api.com)")
    print(f"Данные получены: {fetched_at} (источник: {source})")
    print(f"Базовая валюта: {base}")
    print(SEP)
    print(f"Курсы к {base}: сколько единиц валюты дают за 1 {base}")
    print(f"  {'Валюта':<8}{'ЦБ РФ':>14}{'Forex':>14}")
    for code in MAIN:
        print(f"  {code:<8}{fmt(cross(cbr, base, code)):>14}{fmt(cross(forex, base, code, False)):>14}")
    print(SEP)

def convert_loop(base: str, forex: dict, cbr: dict) -> None:
    available = set(forex) | set(cbr)
    if not available:
        print("Нет доступных валют."); return
    print("Конвертация сумм. Для выхода введите exit или выход.")
    src = base if base in available else sorted(available)[0]
    dst = "RUB" if "RUB" in available and src != "RUB" else sorted(available - {src})[0]
    while True:
        src = ask_code("Из валюты", src, available)
        dst = ask_code("В валюту", dst, available)
        amount = ask_amount()
        print(f"\n{fmt(amount)} {src} -> {dst}")
        for name, rates, cbr_flag in (("ЦБ РФ", cbr, True), ("Forex", forex, False)):
            ratio = cross(rates, src, dst, cbr_flag)
            if ratio is None: print(f"  {name}: нет данных для {src} -> {dst}")
            else: print(f"  {name}: {fmt(amount * ratio)} {dst}")
        print()

def main() -> int:
    try:
        while True:
            base = input("Базовая валюта [USD]: ").strip().upper() or "USD"
            if base.lower() in EXIT_WORDS: raise SystemExit
            if len(base) == 3 and base.isascii() and base.isalpha(): break
            print("Код валюты — три латинские буквы, например USD.")
        forex, cbr, fetched_at, source = load_rates(base)
        print_header(base, fetched_at, source, forex, cbr)
        if base not in set(forex) | set(cbr):
            print(f"Валюта {base} не найдена ни в Forex, ни в ЦБ РФ."); return 1
        convert_loop(base, forex, cbr)
        return 0
    except (SystemExit, EOFError):
        print("До свидания!"); return 0
    except RuntimeError as exc:
        print(f"Ошибка: {exc}"); return 1
