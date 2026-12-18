"""Точка входа конвертера валют.

Запуск:
    python currency.py
"""

from __future__ import annotations

import sys

from cli import main


def run() -> int:
    try:
        return main()
    except KeyboardInterrupt:
        print("\nРабота программы прервана. До свидания!")
        return 130
    except Exception as exc:  # страховка: пользователь не должен видеть стектрейс
        print(f"\nНепредвиденная ошибка: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(run())
