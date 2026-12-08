"""
Collapsible Section Widget - Compact, theme-aware collapsible container for sidebar panels.
"""
from PySide6.QtWidgets import QFrame, QWidget, QVBoxLayout, QPushButton, QSizePolicy
from PySide6.QtCore import Qt, Signal


class CollapsibleSection(QFrame):
    """A compact, bordered section with a clickable header to expand/collapse its content."""

    toggled = Signal(bool)

    def __init__(
        self,
        title: str,
        expanded: bool = True,
        expandable_content: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self.setObjectName("CollapsibleSection")
        self._title = title
        self._expandable_content = expandable_content

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.btn_header = QPushButton()
        self.btn_header.setObjectName("SectionHeader")
        self.btn_header.setCheckable(True)
        self.btn_header.setChecked(expanded)
        self.btn_header.setCursor(Qt.PointingHandCursor)
        self.btn_header.toggled.connect(self._on_toggled)
        outer.addWidget(self.btn_header)

        self.content = QWidget()
        self.content.setObjectName("SectionContent")
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(8, 2, 8, 8)
        self.content_layout.setSpacing(5)
        outer.addWidget(self.content, stretch=1 if expandable_content else 0)

        self._apply_state(expanded)

    def isExpanded(self) -> bool:
        return self.btn_header.isChecked()

    def setExpanded(self, expanded: bool):
        self.btn_header.blockSignals(True)
        self.btn_header.setChecked(expanded)
        self.btn_header.blockSignals(False)
        self._apply_state(expanded)

    def _on_toggled(self, checked: bool):
        self._apply_state(checked)
        self.toggled.emit(checked)

    def _apply_state(self, expanded: bool):
        arrow = "▼" if expanded else "▶"
        self.btn_header.setText(f"{arrow}  {self._title}")
        self.content.setVisible(expanded)
        if expanded and self._expandable_content:
            self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        else:
            self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.updateGeometry()
