from qfluentwidgets import TableWidget


class CompactTable(TableWidget):
    def __init__(self, parent=None, *, row_height=28):
        super().__init__(parent)
        self.verticalHeader().setDefaultSectionSize(row_height)
        # Fluent styles the header from the table, so this override belongs on the header.
        self.horizontalHeader().setStyleSheet(
            "QHeaderView::section { height: 26px; padding: 0 6px; }"
        )
