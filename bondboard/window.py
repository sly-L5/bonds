from __future__ import annotations

import os

from PySide6.QtCore import QSortFilterProxyModel, Qt
from PySide6.QtGui import QAction, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDoubleSpinBox, QHBoxLayout, QHeaderView,
    QInputDialog, QLabel, QLineEdit, QMainWindow, QMenu, QPushButton,
    QTableView, QVBoxLayout, QWidget,
)

from . import settings, theme
from .feed import FeedWorker
from .table_model import COLUMNS, BondTableModel


class MainWindow(QMainWindow):
    def __init__(self, demo: bool) -> None:
        super().__init__()
        self.setWindowTitle("BondBoard — облигации")
        self.resize(1500, 820)
        self.demo = demo

        root = QWidget(objectName="root")
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(20, 18, 20, 10)
        layout.setSpacing(12)

        # ═══════════ ШАПКА ═══════════
        head = QHBoxLayout()
        head.setSpacing(10)

        titles = QVBoxLayout()
        titles.setSpacing(0)
        titles.addWidget(QLabel("Облигации", objectName="title"))
        self.subtitle = QLabel("Finam API · Smart-Lab · MOEX ISS", objectName="subtitle")
        titles.addWidget(self.subtitle)
        head.addLayout(titles)
        head.addStretch(1)

        self.search = QLineEdit(placeholderText="🔍  Поиск по названию или ISIN…")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(280)
        head.addWidget(self.search)

        head.addWidget(QLabel("Рейтинг от:"))
        self.rating_filter = QComboBox()
        self.rating_filter.addItems([
            "(все)", "B-", "B", "B+", "BB-", "BB", "BB+",
            "BBB-", "BBB", "BBB+", "A-", "A", "A+", "AA-", "AA", "AAA",
        ])
        self.rating_filter.setCurrentText("B")
        self.rating_filter.setFixedWidth(100)
        self.rating_filter.currentTextChanged.connect(self._on_rating_changed)
        head.addWidget(self.rating_filter)

        head.addWidget(QLabel("YTM ≥"))
        self.ytm_filter = QDoubleSpinBox()
        self.ytm_filter.setRange(0.0, 100.0)
        self.ytm_filter.setSingleStep(0.5)
        self.ytm_filter.setDecimals(1)
        self.ytm_filter.setValue(15.0)
        self.ytm_filter.setSuffix(" %")
        self.ytm_filter.setFixedWidth(90)
        self.ytm_filter.valueChanged.connect(self._on_ytm_changed)
        head.addWidget(self.ytm_filter)

        self.reload_btn = QPushButton("↻  Обновить")
        self.reload_btn.clicked.connect(self.start_feed)
        head.addWidget(self.reload_btn)

        self.token_btn = QPushButton("🔑  Токен")
        self.token_btn.clicked.connect(self.change_token)
        head.addWidget(self.token_btn)

        layout.addLayout(head)

        # ═══════════ ТАБЛИЦА ═══════════
        self.model = BondTableModel()
        self.proxy = QSortFilterProxyModel()
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortRole(BondTableModel.SORT_ROLE)
        self.proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.proxy.setFilterKeyColumn(-1)
        self.search.textChanged.connect(self.proxy.setFilterFixedString)

        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(36)

        hh = self.table.horizontalHeader()
        hh.setHighlightSections(False)
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hh.setStretchLastSection(True)
        hh.setFixedHeight(38)

        widths = {
            "name": 220, "isin": 120, "face_value": 90, "face_unit": 70,
            "quantity": 100, "maturity": 110, "ytm": 160,
            "coupon_rate": 90, "freq": 120, "rating": 80,
            "last": 100, "bid": 100, "bid_volume": 90,
            "ask": 100, "ask_volume": 90,
        }
        for i, (_, key) in enumerate(COLUMNS):
            self.table.setColumnWidth(i, widths.get(key, 100))

        # Контекстное меню и горячие клавиши для копирования
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._show_table_menu)

        QShortcut(QKeySequence("Ctrl+C"), self.table, activated=self._copy_selection)
        QShortcut(QKeySequence("Ctrl+Shift+C"), self.table,
                  activated=lambda: self._copy_selection(with_headers=True))

        layout.addWidget(self.table, 1)

        # ═══════════ СТАТУС-БАР ═══════════
        self.dot = QLabel("●")
        self.status_text = QLabel("Запуск…")
        self.statusBar().addWidget(self.dot)
        self.statusBar().addWidget(self.status_text, 1)
        self._set_status("ok", "Запуск…")

        self.model.set_min_rating("B")
        self.model.set_min_ytm(15.0)

        self.worker: FeedWorker | None = None
        self.start_feed()

    # ═══════════ КОПИРОВАНИЕ ═══════════
    def _selected_cells_by_row(self) -> dict[int, list[int]]:
        """Возвращает {row: [cols]} — выделенные ячейки, сгруппированные по строкам."""
        sel = self.table.selectionModel().selectedIndexes()
        rows: dict[int, list[int]] = {}
        for idx in sel:
            rows.setdefault(idx.row(), []).append(idx.column())
        for r in rows:
            rows[r] = sorted(set(rows[r]))
        return rows

    def _cell_text(self, proxy_index, raw: bool = True) -> str:
        """Текст одной ячейки для копирования."""
        source = self.proxy.mapToSource(proxy_index)
        if not source.isValid():
            return ""
        if raw:
            v = self.model.raw_value(source.row(), source.column())
            if v is None:
                return ""
            # Даты и Decimal → ISO/число
            from datetime import date
            from decimal import Decimal
            if isinstance(v, date):
                return v.strftime("%Y-%m-%d")
            if isinstance(v, Decimal):
                return str(v)
            return str(v)
        return str(self.model.data(source, Qt.ItemDataRole.DisplayRole) or "")

    def _build_tsv(self, rows: dict[int, list[int]], with_headers: bool) -> str:
        if not rows:
            return ""
        # Соберём минимальный прямоугольник (мин/макс колонок)
        all_cols = sorted({c for cs in rows.values() for c in cs})
        lines: list[str] = []

        if with_headers:
            headers = [COLUMNS[c][0] for c in all_cols]
            lines.append("\t".join(headers))

        for r in sorted(rows.keys()):
            cells: list[str] = []
            for c in all_cols:
                if c in rows[r]:
                    idx = self.proxy.index(r, c)
                    cells.append(self._cell_text(idx, raw=True))
                else:
                    cells.append("")
            lines.append("\t".join(cells))
        return "\n".join(lines)

    def _copy_to_clipboard(self, text: str) -> int:
        if not text:
            return 0
        QGuiApplication.clipboard().setText(text)
        return text.count("\n") + 1

    def _copy_selection(self, with_headers: bool = False) -> None:
        rows = self._selected_cells_by_row()
        if not rows:
            self._set_status("error", "Ничего не выделено для копирования")
            return
        text = self._build_tsv(rows, with_headers=with_headers)
        n = self._copy_to_clipboard(text)
        self._set_status("ok", f"Скопировано строк: {n}")

    def _copy_current_row(self) -> None:
        idx = self.table.currentIndex()
        if not idx.isValid():
            return
        rows = {idx.row(): list(range(len(COLUMNS)))}
        text = self._build_tsv(rows, with_headers=False)
        self._copy_to_clipboard(text)
        self._set_status("ok", "Строка скопирована")

    def _show_table_menu(self, pos) -> None:
        menu = QMenu(self.table)
        act_copy = QAction("Копировать выделенное (Ctrl+C)", self)
        act_copy.triggered.connect(self._copy_selection)
        menu.addAction(act_copy)

        act_copy_hdr = QAction("Копировать с заголовками (Ctrl+Shift+C)", self)
        act_copy_hdr.triggered.connect(lambda: self._copy_selection(with_headers=True))
        menu.addAction(act_copy_hdr)

        menu.addSeparator()

        act_copy_row = QAction("Копировать текущую строку целиком", self)
        act_copy_row.triggered.connect(self._copy_current_row)
        menu.addAction(act_copy_row)

        menu.exec(self.table.viewport().mapToGlobal(pos))

    # --- фильтры ---
    def _on_rating_changed(self, text: str) -> None:
        if text == "(все)":
            self.model.set_min_rating(None)
        else:
            self.model.set_min_rating(text)

    def _on_ytm_changed(self, value: float) -> None:
        if value <= 0.0:
            self.model.set_min_ytm(None)
        else:
            self.model.set_min_ytm(value)

    # --- данные ---
    def start_feed(self) -> None:
        self.stop_feed()
        secret = settings.load_secret()
        if not self.demo and not secret:
            secret = self._ask_secret()
            if not secret:
                self._set_status("error", "Нужен токен Finam: нажмите «🔑 Токен» или запустите с --demo")
                return
        symbols = [s for s in os.environ.get("BOND_SYMBOLS", "").split(",") if s.strip()]
        self.worker = FeedWorker(secret, [s.strip() for s in symbols], demo=self.demo)
        self.worker.loaded.connect(self.model.set_bonds)
        self.worker.details.connect(self.model.update_details)
        self.worker.quote.connect(self.model.update_quote)
        self.worker.status.connect(self._set_status)
        self.worker.start()

    def _ask_secret(self) -> str:
        text, ok = QInputDialog.getText(
            self, "Токен Finam API",
            "Вставьте секретный токен (создаётся на api.finam.ru/tokens).\n"
            "Он сохранится только на этом компьютере.",
            QLineEdit.EchoMode.Password,
        )
        text = text.strip()
        if ok and text:
            if not settings.save_secret(text):
                self._set_status("error", "Не удалось сохранить токен на диск")
            return text
        return ""

    def change_token(self) -> None:
        secret = self._ask_secret()
        if secret:
            self.demo = False
            os.environ["FINAM_SECRET"] = secret
            self.start_feed()

    def stop_feed(self) -> None:
        if self.worker is not None:
            self.worker.stop()
            self.worker.wait(3000)
            self.worker = None

    def _set_status(self, state: str, text: str) -> None:
        color = {"ok": theme.UP, "demo": theme.ACCENT, "error": theme.DOWN}.get(state, theme.MUTED)
        self.dot.setStyleSheet(f"color: {color}; padding-left: 6px; font-size: 14px;")
        self.status_text.setText(text)

    def closeEvent(self, event) -> None:  # noqa: N802
        self.stop_feed()
        super().closeEvent(event)