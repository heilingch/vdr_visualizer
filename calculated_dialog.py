"""
Calculated Variables Dialog - UI for managing predefined and custom formulas.
"""
from typing import List, Optional, Set
import numpy as np
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QTableWidget, QTableWidgetItem,
    QHeaderView, QPushButton, QLabel, QLineEdit, QComboBox, QGroupBox,
    QFormLayout, QCheckBox, QDialogButtonBox, QMessageBox, QAbstractItemView
)
from PySide6.QtCore import Qt

from data_model import VDRDataModel
from formula_engine import (
    CalculatedVariable,
    PRESET_FORMULAS,
    is_valid_variable_name,
    validate_formula,
    evaluate_formula,
)
from theme import Theme


class CalculatedVariablesDialog(QDialog):
    """Dialog to add, edit, enable/disable, and preview calculated variables."""

    def __init__(self, model: VDRDataModel, theme: Theme, parent=None):
        super().__init__(parent)
        self.model = model
        self.theme = theme
        self.setWindowTitle("Calculated Variables & Formulas")
        self.resize(860, 620)

        self._vars: List[CalculatedVariable] = [
            CalculatedVariable(**c.to_dict()) for c in model.calculated_vars
        ]
        self._selected_row: Optional[int] = None
        self._syncing_editor = False

        self._build_ui()
        self._apply_theme()
        self._refresh_table()
        if self._vars:
            self.table.selectRow(0)
        else:
            self._clear_editor()

    def get_calculated_variables(self) -> List[CalculatedVariable]:
        return [CalculatedVariable(**c.to_dict()) for c in self._vars]

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        # ── Preset bar ──
        preset_grp = QGroupBox("Standard Marine Presets")
        pl = QHBoxLayout(preset_grp)

        self.combo_presets = QComboBox()
        for p in PRESET_FORMULAS:
            self.combo_presets.addItem(f"{p.name} [{p.unit}] — {p.description}", p.name)
        pl.addWidget(self.combo_presets, stretch=1)

        self.btn_add_preset = QPushButton("+ Add Preset")
        self.btn_add_preset.clicked.connect(self._on_add_preset)
        pl.addWidget(self.btn_add_preset)

        self.btn_add_avail_presets = QPushButton("+ Add All Applicable")
        self.btn_add_avail_presets.setToolTip(
            "Add all standard presets whose input variables exist in the loaded file"
        )
        self.btn_add_avail_presets.clicked.connect(self._on_add_applicable_presets)
        pl.addWidget(self.btn_add_avail_presets)

        layout.addWidget(preset_grp)

        # ── Configured variables table ──
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["On", "Name", "Formula", "Unit", "Status"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemChanged.connect(self._on_table_item_changed)
        self.table.itemSelectionChanged.connect(self._on_table_selection_changed)
        layout.addWidget(self.table, stretch=1)

        # Table action buttons
        tbl_btns = QHBoxLayout()
        self.btn_new = QPushButton("New Custom Formula")
        self.btn_new.clicked.connect(self._on_new_clicked)
        tbl_btns.addWidget(self.btn_new)

        self.btn_delete = QPushButton("Delete Selected")
        self.btn_delete.clicked.connect(self._on_delete_clicked)
        tbl_btns.addWidget(self.btn_delete)
        tbl_btns.addStretch()
        layout.addLayout(tbl_btns)

        # ── Formula Editor ──
        editor_grp = QGroupBox("Formula Editor")
        ef = QFormLayout(editor_grp)
        ef.setSpacing(6)

        name_row = QHBoxLayout()
        self.edit_name = QLineEdit()
        self.edit_name.setPlaceholderText("e.g. TWD or Heading_corr")
        self.edit_name.textChanged.connect(self._update_preview)
        name_row.addWidget(self.edit_name, stretch=2)

        name_row.addWidget(QLabel("Unit:"))
        self.edit_unit = QLineEdit()
        self.edit_unit.setPlaceholderText("e.g. °, kn, m")
        self.edit_unit.setMaximumWidth(90)
        name_row.addWidget(self.edit_unit)

        self.chk_overwrite = QCheckBox("Overwrite logged variable")
        self.chk_overwrite.setToolTip(
            "Allow replacing an existing logged variable with the same name (for in-place correction)"
        )
        self.chk_overwrite.toggled.connect(self._update_preview)
        name_row.addWidget(self.chk_overwrite)
        ef.addRow("Name:", name_row)

        formula_row = QHBoxLayout()
        self.edit_formula = QLineEdit()
        self.edit_formula.setPlaceholderText("e.g. twd(Heading, AWA, AWS, STW) or Heading + 2.5")
        self.edit_formula.textChanged.connect(self._update_preview)
        formula_row.addWidget(self.edit_formula, stretch=1)

        self.combo_insert_var = QComboBox()
        self._populate_insert_var_combo()
        formula_row.addWidget(self.combo_insert_var)

        self.btn_insert_var = QPushButton("Insert Var")
        self.btn_insert_var.clicked.connect(self._on_insert_var)
        formula_row.addWidget(self.btn_insert_var)
        ef.addRow("Formula:", formula_row)

        self.edit_desc = QLineEdit()
        self.edit_desc.setPlaceholderText("Optional description")
        ef.addRow("Description:", self.edit_desc)

        self.lbl_preview = QLabel("")
        self.lbl_preview.setWordWrap(True)
        ef.addRow("Preview:", self.lbl_preview)

        save_row = QHBoxLayout()
        self.btn_save_item = QPushButton("Save / Add Formula")
        self.btn_save_item.clicked.connect(self._on_save_editor)
        save_row.addWidget(self.btn_save_item)
        save_row.addStretch()
        ef.addRow("", save_row)

        layout.addWidget(editor_grp)

        # ── Function Reference ──
        ref_lbl = QLabel(
            "Functions: + - * / ** %  |  sind, cosd, tand, atan2d, sin, cos, tan, atan2, "
            "rad, deg, sqrt, abs, min, max, clip, where, wrap360, wrap180\n"
            "Marine helpers: twd(Heading, AWA, AWS, STW), twa(AWA, AWS, STW), "
            "tws(AWA, AWS, STW), vmg(AWA, AWS, STW), current_speed(SOG, COG, STW, Heading), "
            "current_dir(SOG, COG, STW, Heading)"
        )
        ref_lbl.setWordWrap(True)
        ref_lbl.setStyleSheet(f"color: {self.theme.fg_dim}; font-size: 11px;")
        layout.addWidget(ref_lbl)

        # ── Dialog Buttons ──
        btn_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        btn_box.accepted.connect(self._on_accept)
        btn_box.rejected.connect(self.reject)
        layout.addWidget(btn_box)

    def _apply_theme(self):
        c_bg_app = self.theme.bg_app
        c_bg_plot = self.theme.bg_plot
        c_fg_text = self.theme.fg_text
        c_fg_dim = self.theme.fg_dim
        c_accent = self.theme.curves[0] if self.theme.curves else "#00D4FF"

        self.setStyleSheet(f"""
            QDialog {{ background: {c_bg_app}; color: {c_fg_text}; }}
            QGroupBox {{
                font-weight: bold;
                color: {c_accent};
                border: 1px solid {c_fg_dim};
                border-radius: 4px;
                margin-top: 8px;
                padding-top: 14px;
                background: {c_bg_plot};
            }}
            QGroupBox::title {{
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 6px;
                color: {c_accent};
            }}
            QLabel {{ color: {c_fg_text}; background: transparent; }}
            QLineEdit {{
                background: {c_bg_app};
                color: {c_fg_text};
                border: 1px solid {c_fg_dim};
                border-radius: 3px;
                padding: 4px 6px;
            }}
            QTableWidget {{
                background: {c_bg_plot};
                color: {c_fg_text};
                border: 1px solid {c_fg_dim};
                gridline-color: {c_fg_dim};
                selection-background-color: {c_fg_dim};
            }}
            QHeaderView::section {{
                background: {c_bg_app};
                color: {c_fg_text};
                border: 1px solid {c_fg_dim};
                padding: 4px;
            }}
            QComboBox {{
                background: {c_bg_app};
                color: {c_fg_text};
                border: 1px solid {c_fg_dim};
                border-radius: 3px;
                padding: 4px 8px;
            }}
            QComboBox QAbstractItemView {{
                background: {c_bg_plot};
                color: {c_fg_text};
                selection-background-color: {c_fg_dim};
            }}
            QPushButton {{
                padding: 5px 12px;
                border: 1px solid {c_fg_dim};
                border-radius: 4px;
                background: {c_bg_plot};
                color: {c_fg_text};
                font-weight: bold;
            }}
            QPushButton:hover {{ border-color: {c_accent}; color: {c_accent}; }}
        """)

    def _known_variables(self, exclude_name: Optional[str] = None) -> List[str]:
        vars_set: Set[str] = set(self.model.raw_file_variables)
        for c in self._vars:
            if c.enabled and c.name and c.name != exclude_name:
                vars_set.add(c.name)
        return sorted(vars_set)

    def _populate_insert_var_combo(self):
        current = self.combo_insert_var.currentText()
        self.combo_insert_var.clear()
        for v in self._known_variables():
            self.combo_insert_var.addItem(v)
        if current:
            idx = self.combo_insert_var.findText(current)
            if idx >= 0:
                self.combo_insert_var.setCurrentIndex(idx)

    def _status_for_var(self, calc: CalculatedVariable) -> str:
        if not calc.enabled:
            return "Disabled"
        raw_cols = set(self.model.raw_file_variables)
        if raw_cols and calc.name in raw_cols and not calc.overwrite:
            return "Name exists in file"
        avail = self._known_variables(exclude_name=calc.name if not calc.overwrite else None)
        if not self.model.raw_file_variables:
            ok, err, _ = validate_formula(calc.formula)
            return "Syntax OK" if ok else err
        ok, err, _ = validate_formula(calc.formula, available_vars=avail)
        return "Ready" if ok else err

    def _refresh_table(self):
        self.table.blockSignals(True)
        self.table.setRowCount(len(self._vars))
        for row, calc in enumerate(self._vars):
            chk_item = QTableWidgetItem()
            chk_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            chk_item.setCheckState(Qt.CheckState.Checked if calc.enabled else Qt.CheckState.Unchecked)
            self.table.setItem(row, 0, chk_item)
            self.table.setItem(row, 1, QTableWidgetItem(calc.name))
            self.table.setItem(row, 2, QTableWidgetItem(calc.formula))
            self.table.setItem(row, 3, QTableWidgetItem(calc.unit))
            self.table.setItem(row, 4, QTableWidgetItem(self._status_for_var(calc)))
        self.table.blockSignals(False)
        self._populate_insert_var_combo()

    def _on_table_item_changed(self, item: QTableWidgetItem):
        if item.column() == 0:
            row = item.row()
            if 0 <= row < len(self._vars):
                self._vars[row].enabled = item.checkState() == Qt.CheckState.Checked
                self._refresh_table()
                self.table.selectRow(row)

    def _on_table_selection_changed(self):
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            self._selected_row = None
            return
        row = rows[0].row()
        if 0 <= row < len(self._vars):
            self._selected_row = row
            self._load_into_editor(self._vars[row])

    def _load_into_editor(self, calc: CalculatedVariable):
        self._syncing_editor = True
        self.edit_name.setText(calc.name)
        self.edit_unit.setText(calc.unit)
        self.edit_formula.setText(calc.formula)
        self.edit_desc.setText(calc.description)
        self.chk_overwrite.setChecked(calc.overwrite)
        self.btn_save_item.setText("Update Selected Formula")
        self._syncing_editor = False
        self._update_preview()

    def _clear_editor(self):
        self._syncing_editor = True
        self._selected_row = None
        self.table.clearSelection()
        self.edit_name.clear()
        self.edit_unit.clear()
        self.edit_formula.clear()
        self.edit_desc.clear()
        self.chk_overwrite.setChecked(False)
        self.btn_save_item.setText("Add Formula")
        self._syncing_editor = False
        self._update_preview()

    def _on_new_clicked(self):
        self._clear_editor()
        self.edit_name.setFocus()

    def _on_delete_clicked(self):
        if self._selected_row is None or not (0 <= self._selected_row < len(self._vars)):
            return
        del self._vars[self._selected_row]
        self._refresh_table()
        if self._vars:
            self.table.selectRow(min(self._selected_row, len(self._vars) - 1))
        else:
            self._clear_editor()

    def _on_insert_var(self):
        var = self.combo_insert_var.currentText()
        if not var:
            return
        cursor = self.edit_formula.cursorPosition()
        text = self.edit_formula.text()
        self.edit_formula.setText(text[:cursor] + var + text[cursor:])
        self.edit_formula.setCursorPosition(cursor + len(var))
        self.edit_formula.setFocus()

    def _on_add_preset(self):
        preset_name = self.combo_presets.currentData()
        preset = next((p for p in PRESET_FORMULAS if p.name == preset_name), None)
        if preset is None:
            return
        existing_idx = next((i for i, c in enumerate(self._vars) if c.name == preset.name), None)
        if existing_idx is not None:
            self.table.selectRow(existing_idx)
            return
        self._vars.append(CalculatedVariable(**preset.to_dict()))
        self._refresh_table()
        self.table.selectRow(len(self._vars) - 1)

    def _on_add_applicable_presets(self):
        avail = set(self._known_variables())
        existing_names = {c.name for c in self._vars}
        added = 0
        for preset in PRESET_FORMULAS:
            if preset.name in existing_names:
                continue
            if preset.name in set(self.model.raw_file_variables):
                continue
            ok, _, _ = validate_formula(preset.formula, available_vars=avail)
            if ok:
                self._vars.append(CalculatedVariable(**preset.to_dict()))
                existing_names.add(preset.name)
                avail.add(preset.name)
                added += 1
        self._refresh_table()
        if added > 0:
            self.table.selectRow(len(self._vars) - 1)

    def _validate_editor(self) -> tuple[bool, str]:
        name = self.edit_name.text().strip()
        formula = self.edit_formula.text().strip()
        overwrite = self.chk_overwrite.isChecked()

        ok_name, name_err = is_valid_variable_name(name)
        if not ok_name:
            return False, name_err

        for i, c in enumerate(self._vars):
            if i != self._selected_row and c.name == name:
                return False, f"A calculated variable named '{name}' already exists."

        raw_cols = set(self.model.raw_file_variables)
        if raw_cols and name in raw_cols and not overwrite:
            return False, (
                f"'{name}' exists in the loaded file. Pick a new name (e.g. '{name}_corr') "
                "or check 'Overwrite logged variable'."
            )

        if not self.model.raw_file_variables:
            ok_f, f_err, _ = validate_formula(formula)
            return ok_f, f_err

        avail = self._known_variables(exclude_name=name if not overwrite else None)
        ok_f, f_err, _ = validate_formula(formula, available_vars=avail)
        return ok_f, f_err

    def _update_preview(self):
        if self._syncing_editor:
            return
        name = self.edit_name.text().strip()
        formula = self.edit_formula.text().strip()
        unit = self.edit_unit.text().strip()
        if not name and not formula:
            self.lbl_preview.setText("Enter a variable name and formula above.")
            self.lbl_preview.setStyleSheet(f"color: {self.theme.fg_dim};")
            return

        ok, err = self._validate_editor()
        if not ok:
            self.lbl_preview.setText(f"⚠ {err}")
            self.lbl_preview.setStyleSheet("color: #FF922B;")
            return

        if self.model.raw_data is not None and not self.model.raw_data.empty:
            try:
                sample_df = self.model.raw_data
                arr = evaluate_formula(formula, sample_df)
                finite = arr[np.isfinite(arr)]
                u_str = f" {unit}" if unit else ""
                if len(finite) > 0:
                    self.lbl_preview.setText(
                        f"✓ Valid — range {finite.min():.2f} .. {finite.max():.2f}{u_str} "
                        f"(latest: {finite[-1]:.2f}{u_str}, {len(finite):,} pts)"
                    )
                else:
                    self.lbl_preview.setText("✓ Valid syntax (result is all NaN on current data)")
                self.lbl_preview.setStyleSheet("color: #51CF66;")
            except Exception as exc:
                self.lbl_preview.setText(f"⚠ {exc}")
                self.lbl_preview.setStyleSheet("color: #FF6B6B;")
        else:
            self.lbl_preview.setText("✓ Valid syntax (load a VDR file to preview values)")
            self.lbl_preview.setStyleSheet("color: #51CF66;")

    def _commit_editor(self, show_error: bool = True) -> bool:
        name = self.edit_name.text().strip()
        formula = self.edit_formula.text().strip()
        unit = self.edit_unit.text().strip()
        desc = self.edit_desc.text().strip()
        overwrite = self.chk_overwrite.isChecked()

        ok_name, name_err = is_valid_variable_name(name)
        if not ok_name:
            if show_error:
                QMessageBox.warning(self, "Invalid Name", name_err)
            return False

        for i, c in enumerate(self._vars):
            if i != self._selected_row and c.name == name:
                if show_error:
                    QMessageBox.warning(self, "Duplicate Name", f"'{name}' already exists in the list.")
                return False

        ok_f, f_err, _ = validate_formula(formula)
        if not ok_f:
            if show_error:
                QMessageBox.warning(self, "Invalid Formula", f_err)
            return False

        if self._selected_row is not None and 0 <= self._selected_row < len(self._vars):
            enabled = self._vars[self._selected_row].enabled
            self._vars[self._selected_row] = CalculatedVariable(
                name=name,
                formula=formula,
                unit=unit,
                enabled=enabled,
                description=desc,
                overwrite=overwrite,
            )
            target_row = self._selected_row
        else:
            self._vars.append(
                CalculatedVariable(
                    name=name,
                    formula=formula,
                    unit=unit,
                    enabled=True,
                    description=desc,
                    overwrite=overwrite,
                )
            )
            target_row = len(self._vars) - 1

        self._refresh_table()
        self.table.selectRow(target_row)
        return True

    def _on_save_editor(self):
        self._commit_editor(show_error=True)

    def _on_accept(self):
        # If user typed/modified something in the editor, commit it before closing
        name = self.edit_name.text().strip()
        formula = self.edit_formula.text().strip()
        if name or formula:
            if self._selected_row is not None and 0 <= self._selected_row < len(self._vars):
                cur = self._vars[self._selected_row]
                dirty = (
                    cur.name != name
                    or cur.formula != formula
                    or cur.unit != self.edit_unit.text().strip()
                    or cur.description != self.edit_desc.text().strip()
                    or cur.overwrite != self.chk_overwrite.isChecked()
                )
            else:
                dirty = True
            if dirty and not self._commit_editor(show_error=True):
                return
        self.accept()
