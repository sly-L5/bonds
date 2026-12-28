from __future__ import annotations

import os
from datetime import date

from PySide6.QtCore import QByteArray, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDoubleSpinBox, QHBoxLayout, QHeaderView,
    QInputDialog, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox, QPushButton,
    QSpinBox, QTableView, QVBoxLayout, QWidget,
)

from . import log as log_module
from . import settings, theme
from .feed import FeedWorker
from .ratings import RATING_CHOICES
from .table_model import COLUMNS, KEYS, BondFilterProxy, BondTableModel

log = log_module.get("ui")

DEFAULT_YTM = 0.0
MAX_MONTHS = 1200
ALL_RATINGS = "(все)"
PAYOUTS = {"all": (), "monthly": (12,), "quarterly": (4,), "both": (12, 4)}

COLUMN_WIDTHS = {
    "name": 210, "isin": 125, "rating": 80, "maturity": 105, "months": 60,
    "trade_time": 175, "ytm": 180, "real_yield": 95, "coupon_rate": 90, "freq": 120, "face_value": 85,
    "face_unit": 80, "price": 105, "change_pct": 80, "bid": 90, "bid_volume": 80,
    "ask": 90, "ask_volume": 80, "updated": 90,
}


class MainWindow(QMainWindow):
    def __init__(self, demo: bool = False, log_file=None) -> None:
        super().__init__()
        self.log_file = log_file
        self.setWindowTitle("BondBoard 1.1 — облигации")
        self.resize(1500, 820)
        self.demo = demo
        self._secret = settings.load_secret()
        self.worker: FeedWorker | None = None
        self._retired: list[FeedWorker] = []     # остановленные потоки, ещё дорабатывающие
        ui = settings.load_ui()

        root = QWidget(objectName="root")
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(20, 18, 20, 10)
        layout.setSpacing(12)

        # ═══════════ ШАПКА ═══════════
        head = QHBoxLayout()
        head.setSpacing(10)
        filters = QHBoxLayout()
        filters.setSpacing(7)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        titles.addWidget(QLabel("Облигации", objectName="title"))
        self.subtitle = QLabel("", objectName="subtitle")
        titles.addWidget(self.subtitle)
        head.addLayout(titles)
        head.addStretch(1)

        self.search = QLineEdit(placeholderText="🔍  Поиск по названию или ISIN…")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(260)
        head.addWidget(self.search)

        filters.addWidget(QLabel("Рейтинг от:"))
        self.rating_filter = QComboBox()
        self.rating_filter.addItems([ALL_RATINGS, *RATING_CHOICES])
        self.rating_filter.setFixedWidth(95)
        filters.addWidget(self.rating_filter)

        self.rating_filter.setToolTip("При выборе порога бумаги без рейтинга скрываются")
        filters.addWidget(QLabel("Валюта"))
        self.currency_filter = QComboBox()
        self.currency_filter.addItem("Все", "")
        self.currency_filter.addItem("RUB", "RUB")
        self.currency_filter.setToolTip("Валюта номинала облигации")
        filters.addWidget(self.currency_filter)

        filters.addWidget(QLabel("Выплаты"))
        self.payout_filter = QComboBox()
        self.payout_filter.addItem("Все", "all")
        self.payout_filter.addItem("Ежемесячно", "monthly")
        self.payout_filter.addItem("Ежеквартально", "quarterly")
        self.payout_filter.addItem("Месяц или квартал", "both")
        self.payout_filter.setToolTip("Частота выплаты купона по числу выплат в год")
        filters.addWidget(self.payout_filter)

        filters.addWidget(QLabel("YTM ≥"))
        self.ytm_filter = QDoubleSpinBox()
        self.ytm_filter.setRange(0.0, 500.0)
        self.ytm_filter.setSingleStep(0.5)
        self.ytm_filter.setDecimals(1)
        self.ytm_filter.setSuffix(" %")
        self.ytm_filter.setFixedWidth(95)
        self.ytm_filter.setToolTip("0 — не фильтровать по доходности")
        filters.addWidget(self.ytm_filter)

        filters.addWidget(QLabel("Срок, мес. от"))
        self.months_min = QSpinBox()
        self.months_min.setRange(0, MAX_MONTHS)
        self.months_min.setFixedWidth(80)
        self.months_min.setToolTip("Не меньше стольких месяцев до погашения (0 — без ограничения)")
        filters.addWidget(self.months_min)
        filters.addWidget(QLabel("до"))
        self.months_max = QSpinBox()
        self.months_max.setRange(0, MAX_MONTHS)
        self.months_max.setSpecialValueText("∞")
        self.months_max.setFixedWidth(80)
        self.months_max.setToolTip("Не больше стольких месяцев до погашения (∞ — без ограничения)")
        filters.addWidget(self.months_max)
        filters.addStretch(1)

        self.reload_btn = QPushButton("↻  Обновить")
        self.reload_btn.setToolTip("Перезагрузить всё, включая рейтинги Smart-Lab (F5)")
        self.reload_btn.clicked.connect(lambda: self.start_feed(force=True))
        head.addWidget(self.reload_btn)

        self.token_btn = QPushButton("🔑  Токен")
        self.token_btn.setToolTip("Токен Finam (необязателен): ограничивает список бумагами Finam")
        self.token_btn.clicked.connect(self.change_token)
        head.addWidget(self.token_btn)
        self.log_btn = QPushButton("📄  Лог")
        self.log_btn.setToolTip("Открыть папку с журналом работы (ответы серверов, отброшенные данные)")
        self.log_btn.clicked.connect(self._open_log_folder)
        head.addWidget(self.log_btn)
        layout.addLayout(head)
        layout.addLayout(filters)

        # ═══════════ ТАБЛИЦА ═══════════
        self.model = BondTableModel()
        self.proxy = BondFilterProxy(self)
        self.proxy.setSourceModel(self.model)

        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(KEYS.index("ytm"), Qt.SortOrder.DescendingOrder)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(34)
        hh = self.table.horizontalHeader()
        hh.setHighlightSections(False)
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hh.setStretchLastSection(True)
        hh.setFixedHeight(38)
        for i, key in enumerate(KEYS):
            self.table.setColumnWidth(i, COLUMN_WIDTHS.get(key, 100))
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._show_table_menu)
        layout.addWidget(self.table, 1)

        QShortcut(QKeySequence.StandardKey.Copy, self.table, activated=self._copy_selection)
        QShortcut(QKeySequence("Ctrl+Shift+C"), self.table,
                  activated=lambda: self._copy_selection(with_headers=True))
        QShortcut(QKeySequence("F5"), self, activated=lambda: self.start_feed(force=True))
        QShortcut(QKeySequence("Ctrl+F"), self,
                  activated=lambda: (self.search.setFocus(), self.search.selectAll()))

        # ═══════════ СТАТУС-БАР ═══════════
        self.dot = QLabel("●")
        self.status_text = QLabel("Запуск…")
        self.count_label = QLabel("")
        self.count_label.setStyleSheet(f"color: {theme.TEXT_DIM}; padding-right: 8px;")
        self.statusBar().addWidget(self.dot)
        self.statusBar().addWidget(self.status_text, 1)
        self.statusBar().addPermanentWidget(self.count_label)
        self._set_status("busy", "Запуск…")

        # счётчик «показано X из Y» — с задержкой, чтобы не дёргаться на каждом обновлении
        self._count_timer = QTimer(self, singleShot=True, interval=120)
        self._count_timer.timeout.connect(self._update_count)
        for sig in (self.proxy.rowsInserted, self.proxy.rowsRemoved,
                    self.proxy.modelReset, self.proxy.layoutChanged):
            sig.connect(lambda *_: self._count_timer.start())

        self._restore_ui(ui)
        self.search.textChanged.connect(self.proxy.set_text)
        self.rating_filter.currentTextChanged.connect(self._on_rating_changed)
        self.currency_filter.currentIndexChanged.connect(self._on_terms_changed)
        self.payout_filter.currentIndexChanged.connect(self._on_terms_changed)
        self.ytm_filter.valueChanged.connect(self.proxy.set_min_ytm)
        self.months_min.valueChanged.connect(self._on_months_changed)
        self.months_max.valueChanged.connect(self._on_months_changed)

        self._update_subtitle()
        self.start_feed()

    # ═══════════ СОХРАНЕНИЕ ИНТЕРФЕЙСА ═══════════
    def _restore_ui(self, ui: dict) -> None:
        rating = ui.get("min_rating", ALL_RATINGS)
        if rating not in [ALL_RATINGS, *RATING_CHOICES]:
            rating = ALL_RATINGS
        self.rating_filter.setCurrentText(rating)
        try:
            ytm = float(ui.get("min_ytm", DEFAULT_YTM))
        except (TypeError, ValueError):
            ytm = DEFAULT_YTM
        self.ytm_filter.setValue(min(max(ytm, 0.0), 500.0))
        for box, key in ((self.currency_filter, "currency"), (self.payout_filter, "payout")):
            box.setCurrentIndex(max(0, box.findData(ui.get(key, ""))))
        self.months_min.setValue(self._int_in_range(ui.get("min_months"), 0, MAX_MONTHS))
        self.months_max.setValue(self._int_in_range(ui.get("max_months"), 0, MAX_MONTHS))

        self.proxy.set_min_rating(None if rating == ALL_RATINGS else rating)
        self.proxy.set_min_ytm(self.ytm_filter.value())
        self._on_terms_changed()
        self._on_months_changed()

        geometry = ui.get("geometry")
        if isinstance(geometry, str):
            self.restoreGeometry(QByteArray.fromBase64(geometry.encode("ascii", "ignore")))

    def _save_ui(self) -> None:
        settings.save_ui({
            "min_rating": self.rating_filter.currentText(),
            "min_ytm": self.ytm_filter.value(),
            "currency": self.currency_filter.currentData(),
            "payout": self.payout_filter.currentData(),
            "min_months": self.months_min.value(),
            "max_months": self.months_max.value(),
            "geometry": bytes(self.saveGeometry().toBase64()).decode("ascii"),
        })

    # ═══════════ КОПИРОВАНИЕ ═══════════
    def _selection_rows(self) -> dict[int, set[int]]:
        rows: dict[int, set[int]] = {}
        for idx in self.table.selectionModel().selectedIndexes():
            rows.setdefault(idx.row(), set()).add(idx.column())
        return rows

    @staticmethod
    def _plain(value) -> str:
        if value is None:
            return ""
        if isinstance(value, date):
            return value.isoformat()
        return str(value)

    def _build_tsv(self, rows: dict[int, set[int]], with_headers: bool) -> str:
        if not rows:
            return ""
        cols = sorted({c for cs in rows.values() for c in cs})
        lines: list[str] = []
        if with_headers:
            lines.append("\t".join(COLUMNS[c][0] for c in cols))
        for r in sorted(rows):
            cells = [
                self._plain(self.proxy.index(r, c).data(BondTableModel.RAW_ROLE)) if c in rows[r] else ""
                for c in cols
            ]
            lines.append("\t".join(cells))
        return "\n".join(lines)

    def _copy_selection(self, with_headers: bool = False) -> None:
        rows = self._selection_rows()
        if not rows:
            self._set_status("warn", "Ничего не выделено для копирования")
            return
        QGuiApplication.clipboard().setText(self._build_tsv(rows, with_headers))
        log.debug("Скопировано строк: %d", len(rows))
        self._set_status("ok", f"Скопировано строк: {len(rows)}")

    def _copy_current_row(self) -> None:
        idx = self.table.currentIndex()
        if idx.isValid():
            QGuiApplication.clipboard().setText(
                self._build_tsv({idx.row(): set(range(len(COLUMNS)))}, with_headers=False))
            self._set_status("ok", "Строка скопирована")

    def _show_table_menu(self, pos) -> None:
        menu = QMenu(self.table)
        for text, slot in (
            ("Копировать выделенное (Ctrl+C)", self._copy_selection),
            ("Копировать с заголовками (Ctrl+Shift+C)", lambda: self._copy_selection(True)),
            ("Копировать текущую строку целиком", self._copy_current_row),
        ):
            action = QAction(text, menu)
            action.triggered.connect(slot)
            menu.addAction(action)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    # ═══════════ ФИЛЬТРЫ ═══════════
    def _open_log_folder(self) -> None:
        folder = (self.log_file.parent if self.log_file else log_module.LOG_DIR)
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
            self._set_status("warn", f"Лог: {folder}")

    @staticmethod
    def _int_in_range(value, low: int, high: int) -> int:
        try:
            return min(max(int(value), low), high)
        except (TypeError, ValueError):
            return low

    def _on_months_changed(self, *_) -> None:
        self.proxy.set_months_range(self.months_min.value(), self.months_max.value())

    def _on_rating_changed(self, text: str) -> None:
        self.proxy.set_min_rating(None if text == ALL_RATINGS else text)

    def _on_terms_changed(self) -> None:
        self.proxy.set_terms(self.currency_filter.currentData(), PAYOUTS[self.payout_filter.currentData()])

    def _update_count(self) -> None:
        total, shown = self.model.rowCount(), self.proxy.rowCount()
        text = f"Показано {shown} из {total}" if total else ""
        if total and not shown and self.ytm_filter.value():
            text += " · Сбросьте YTM до 0, чтобы увидеть бумаги без доходности"
        self.count_label.setText(text)

    def _update_subtitle(self) -> None:
        if self.demo:
            self.subtitle.setText("Демо-режим · данные не настоящие")
        else:
            finam = "Finam (токен задан)" if self._secret else "Finam не подключён"
            self.subtitle.setText(f"MOEX ISS · Smart-Lab · {finam}")

    # ═══════════ ДАННЫЕ ═══════════
    def start_feed(self, force: bool = False) -> None:
        log.info("Загрузка запущена (полное обновление=%s)", force)
        self.stop_feed()
        self._set_status("busy", "Загрузка…")
        only = [s for s in os.environ.get("BOND_SYMBOLS", "").split(",") if s.strip()]
        worker = FeedWorker(self._secret, only, demo=self.demo, force_refresh=force)
        worker.loaded.connect(self.model.set_bonds)
        worker.quotes.connect(self.model.update_quotes)
        worker.status.connect(self._set_status)
        self.worker = worker
        worker.start()

    def stop_feed(self) -> None:
        """Останавливает поток, не блокируя интерфейс; отключает его сигналы."""
        worker, self.worker = self.worker, None
        if worker is None:
            return
        worker.stop()
        for sig in (worker.loaded, worker.quotes, worker.status):
            try:
                sig.disconnect()
            except (RuntimeError, TypeError):
                pass
        if worker.isRunning():
            self._retired.append(worker)
            worker.finished.connect(lambda w=worker: self._retired.remove(w) if w in self._retired else None)

    def change_token(self) -> None:
        text, ok = QInputDialog.getText(
            self, "Токен Finam API",
            "Секретный токен Finam (создаётся на api.finam.ru/tokens).\n"
            "Он необязателен: без него приложение показывает все облигации MOEX.\n"
            "С токеном список ограничивается бумагами, доступными в Finam.\n\n"
            "Оставьте поле пустым и нажмите OK, чтобы удалить сохранённый токен.",
            QLineEdit.EchoMode.Password,
        )
        if not ok:
            return
        secret = settings.clean_secret(text)
        log.info("Токен Finam %s", "изменён" if secret else "удалён")   # сам токен в лог не пишем
        if secret:
            if not settings.save_secret(secret):
                QMessageBox.warning(self, "BondBoard", "Не удалось сохранить токен на диск. "
                                    "Он будет использован только до закрытия программы.")
            self._secret = secret
            self.demo = False
        else:
            settings.clear_secret()
            self._secret = os.environ.get("FINAM_SECRET", "").strip()
        self._update_subtitle()
        self.start_feed()

    def _set_status(self, state: str, text: str) -> None:
        color = {"ok": theme.UP, "demo": theme.ACCENT, "busy": theme.ACCENT,
                 "warn": theme.WARN, "error": theme.DOWN}.get(state, theme.MUTED)
        self.dot.setStyleSheet(f"color: {color}; padding-left: 6px; font-size: 14px;")
        self.status_text.setText(text)
        self.status_text.setToolTip(text)

    def closeEvent(self, event) -> None:  # noqa: N802
        self._save_ui()
        self.stop_feed()
        for w in list(self._retired):
            if not w.wait(4000):
                w.terminate()
                w.wait(1000)
        super().closeEvent(event)
