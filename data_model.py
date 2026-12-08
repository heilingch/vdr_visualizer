"""
VDR Data Model - Manages parsed data with filtering, resampling, and calculated variables.
"""
import pandas as pd
from typing import List, Optional, Dict, Set
from vdr_parser import VDRParser, VARIABLE_CATEGORIES, get_category
from formula_engine import (
    CalculatedVariable,
    evaluate_formula,
    validate_formula,
)


class VDRDataModel:
    def __init__(self):
        self._base_data: Optional[pd.DataFrame] = None
        self.raw_data: Optional[pd.DataFrame] = None
        self.parser = VDRParser()
        self.calculated_vars: List[CalculatedVariable] = []
        self._active_calculated_names: Set[str] = set()
        self._calculated_errors: Dict[str, str] = {}

    def load_files(self, filepaths: List[str]):
        """Load and merge multiple VDR files."""
        dfs = []
        for fp in filepaths:
            df = self.parser.parse_file(fp)
            if not df.empty:
                dfs.append(df)

        if dfs:
            self._base_data = pd.concat(dfs).sort_index()
            # Forward-fill sparse sensor data (up to 5 rows) so that
            # rows recorded at the same second can be plotted together.
            self._base_data = self._base_data.ffill(limit=5)
        else:
            self._base_data = pd.DataFrame()

        self.apply_calculated_variables()

    def set_calculated_variables(self, calc_vars: List[CalculatedVariable]):
        """Update configured calculated variables and recompute derived columns."""
        self.calculated_vars = list(calc_vars)
        self.apply_calculated_variables()

    def apply_calculated_variables(self):
        """Evaluate enabled calculated variables on top of loaded file data."""
        self._active_calculated_names.clear()
        self._calculated_errors.clear()

        if self._base_data is None or self._base_data.empty:
            self.raw_data = self._base_data
            return

        df = self._base_data.copy()
        base_cols = set(self._base_data.columns)

        enabled_calcs = [c for c in self.calculated_vars if c.enabled]
        pending: List[tuple[CalculatedVariable, Set[str]]] = []

        for calc in enabled_calcs:
            if not calc.name:
                continue
            if calc.name in base_cols and not calc.overwrite:
                self._calculated_errors[calc.name] = (
                    f"'{calc.name}' already exists in file (enable Overwrite or rename)."
                )
                continue
            valid, err, refs = validate_formula(calc.formula)
            if not valid:
                self._calculated_errors[calc.name] = err
                continue
            pending.append((calc, refs))

        # Resolve in dependency order so chained and overwrite formulas evaluate cleanly.
        while pending:
            pending_names = {c.name for c, _ in pending}
            next_pending: List[tuple[CalculatedVariable, Set[str]]] = []
            progressed = False

            for calc, refs in pending:
                ext_refs = refs - {calc.name}
                # Wait if another pending formula produces one of our inputs
                if ext_refs & pending_names:
                    next_pending.append((calc, refs))
                    continue

                missing = sorted(refs - set(df.columns))
                if missing:
                    self._calculated_errors[calc.name] = (
                        f"Missing variable(s): {', '.join(missing)}"
                    )
                    progressed = True
                    continue

                try:
                    df[calc.name] = evaluate_formula(calc.formula, df)
                    self._active_calculated_names.add(calc.name)
                except Exception as exc:
                    self._calculated_errors[calc.name] = str(exc)
                progressed = True

            pending = next_pending
            if not progressed:
                for calc, refs in pending:
                    missing = sorted((refs - set(df.columns)) - pending_names)
                    if missing:
                        self._calculated_errors[calc.name] = (
                            f"Missing variable(s): {', '.join(missing)}"
                        )
                    else:
                        self._calculated_errors[calc.name] = (
                            "Circular or unresolved formula dependency."
                        )
                break

        self.raw_data = df

    def get_data(
        self,
        variables: List[str],
        time_range_hours: Optional[float] = None,
        downsample_str: Optional[str] = None,
        moving_average_window: Optional[int] = None,
    ) -> pd.DataFrame:
        """
        Retrieve data for specific variables, optionally filtered by time
        and downsampled.
        """
        if self.raw_data is None or self.raw_data.empty:
            return pd.DataFrame()

        cols = [c for c in variables if c in self.raw_data.columns]
        if not cols:
            return pd.DataFrame()

        df = self.raw_data[cols].copy()

        # Time-range filter
        if time_range_hours is not None and time_range_hours > 0:
            end_time = df.index.max()
            start_time = end_time - pd.Timedelta(hours=time_range_hours)
            df = df.loc[start_time:end_time]

        # Downsample
        if downsample_str:
            df = df.resample(downsample_str).mean()
            
        # Moving Average
        if moving_average_window is not None and moving_average_window > 1:
            df = df.rolling(window=moving_average_window, min_periods=1).mean()

        # Drop rows where ALL selected variables are NaN
        df = df.dropna(how='all')
        return df

    @property
    def raw_file_variables(self) -> List[str]:
        if self._base_data is not None and not self._base_data.empty:
            return sorted(self._base_data.columns.tolist())
        return []

    def get_calculated_units(self) -> Dict[str, str]:
        """Return {var_name: unit} for active calculated variables with non-empty units."""
        return {
            c.name: c.unit
            for c in self.calculated_vars
            if c.enabled and c.name in self._active_calculated_names and c.unit
        }

    def get_calculated_errors(self) -> Dict[str, str]:
        """Return {var_name: error_msg} for calculated variables that failed or were skipped."""
        return dict(self._calculated_errors)

    @property
    def available_variables(self) -> List[str]:
        if self.raw_data is not None and not self.raw_data.empty:
            return sorted(self.raw_data.columns.tolist())
        return []

    @property
    def available_categories(self) -> Dict[str, List[str]]:
        """Return available variables grouped by category."""
        base_cols = set(self._base_data.columns) if self._base_data is not None else set()
        cats: Dict[str, List[str]] = {}
        for var in self.available_variables:
            if var in self._active_calculated_names and var not in base_cols:
                cat = 'Calculated'
            else:
                cat = get_category(var)
            cats.setdefault(cat, []).append(var)
        return cats
