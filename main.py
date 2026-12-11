import argparse
import sys

from PySide6.QtWidgets import QApplication

from bondboard import log, theme
from bondboard.window import MainWindow


def main() -> int:
    parser = argparse.ArgumentParser(description="BondBoard — таблица облигаций (MOEX ISS, Smart-Lab, Finam)")
    parser.add_argument("--demo", action="store_true", help="демо-данные без интернета и токена")
    parser.add_argument("--debug", action="store_true", help="подробный лог (примеры отклонённых данных)")
    args = parser.parse_args()
    log_file = log.setup(debug=args.debug)

    app = QApplication(sys.argv)
    app.setApplicationName("BondBoard")
    app.setStyle("Fusion")
    app.setStyleSheet(theme.STYLESHEET)
    window = MainWindow(demo=args.demo, log_file=log_file)
    window.show()
    code = app.exec()
    log.get("app").info("Выход, код %s", code)
    return code


if __name__ == "__main__":
    sys.exit(main())
