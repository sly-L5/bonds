import argparse
import sys

from PySide6.QtWidgets import QApplication

from bondboard import theme
from bondboard.window import MainWindow


def main() -> int:
    parser = argparse.ArgumentParser(description="BondBoard — таблица облигаций (MOEX ISS, Smart-Lab, Finam)")
    parser.add_argument("--demo", action="store_true", help="демо-данные без интернета и токена")
    args = parser.parse_args()

    app = QApplication(sys.argv)
    app.setApplicationName("BondBoard")
    app.setStyle("Fusion")
    app.setStyleSheet(theme.STYLESHEET)
    window = MainWindow(demo=args.demo)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
