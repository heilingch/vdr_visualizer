"""
Formula Engine - Safe AST-based formula evaluation and predefined marine formulas
for derived/calculated VDR variables.
"""
import ast
import functools
import operator
import re
from dataclasses import dataclass, asdict
from typing import Callable, Dict, Iterable, List, Optional, Set, Tuple, Any

import numpy as np
import pandas as pd


_VALID_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _wrap360(x):
    return np.mod(x, 360.0)


def _wrap180(x):
    return np.mod(np.asarray(x, dtype=float) + 180.0, 360.0) - 180.0


def _sind(x):
    return np.sin(np.radians(x))


def _cosd(x):
    return np.cos(np.radians(x))


def _tand(x):
    return np.tan(np.radians(x))


def _atan2d(y, x):
    return np.degrees(np.arctan2(y, x))


def _tw_components(awa, aws, stw):
    """Return (fwd, stbd) true-wind vector components (blowing FROM convention)."""
    awa_rad = np.radians(awa)
    wx = aws * np.cos(awa_rad) - stw
    wy = aws * np.sin(awa_rad)
    return wx, wy


def _tws(awa, aws, stw):
    wx, wy = _tw_components(awa, aws, stw)
    return np.hypot(wx, wy)


def _twa(awa, aws, stw):
    wx, wy = _tw_components(awa, aws, stw)
    return np.mod(np.degrees(np.arctan2(wy, wx)), 360.0)


def _twd(hdg, awa, aws, stw):
    return np.mod(hdg + _twa(awa, aws, stw), 360.0)


def _vmg(awa, aws, stw):
    wx, wy = _tw_components(awa, aws, stw)
    twa_rad = np.arctan2(wy, wx)
    return stw * np.cos(twa_rad)


def _current_components(sog, cog, stw, hdg):
    cog_rad = np.radians(cog)
    hdg_rad = np.radians(hdg)
    vn = sog * np.cos(cog_rad) - stw * np.cos(hdg_rad)
    ve = sog * np.sin(cog_rad) - stw * np.sin(hdg_rad)
    return vn, ve


def _current_speed(sog, cog, stw, hdg):
    vn, ve = _current_components(sog, cog, stw, hdg)
    return np.hypot(vn, ve)


def _current_dir(sog, cog, stw, hdg):
    vn, ve = _current_components(sog, cog, stw, hdg)
    return np.mod(np.degrees(np.arctan2(ve, vn)), 360.0)


def _safe_min(*args):
    if len(args) == 1:
        return np.nanmin(args[0])
    return functools.reduce(np.minimum, args)


def _safe_max(*args):
    if len(args) == 1:
        return np.nanmax(args[0])
    return functools.reduce(np.maximum, args)


# Mapping of function name -> (callable, min_args, max_args_or_None)
SAFE_FUNCTIONS: Dict[str, Tuple[Callable[..., Any], int, Optional[int]]] = {
    # Degree-based trigonometry
    "sind": (_sind, 1, 1),
    "cosd": (_cosd, 1, 1),
    "tand": (_tand, 1, 1),
    "atan2d": (_atan2d, 2, 2),
    # Radian-based trigonometry & conversions
    "sin": (np.sin, 1, 1),
    "cos": (np.cos, 1, 1),
    "tan": (np.tan, 1, 1),
    "asin": (np.arcsin, 1, 1),
    "acos": (np.arccos, 1, 1),
    "atan": (np.arctan, 1, 1),
    "atan2": (np.arctan2, 2, 2),
    "rad": (np.radians, 1, 1),
    "radians": (np.radians, 1, 1),
    "deg": (np.degrees, 1, 1),
    "degrees": (np.degrees, 1, 1),
    # Angle wrapping
    "wrap360": (_wrap360, 1, 1),
    "wrap180": (_wrap180, 1, 1),
    # General math
    "sqrt": (np.sqrt, 1, 1),
    "abs": (np.abs, 1, 1),
    "exp": (np.exp, 1, 1),
    "log": (np.log, 1, 1),
    "log10": (np.log10, 1, 1),
    "round": (np.round, 1, 2),
    "floor": (np.floor, 1, 1),
    "ceil": (np.ceil, 1, 1),
    "clip": (np.clip, 3, 3),
    "where": (np.where, 3, 3),
    "min": (_safe_min, 1, None),
    "max": (_safe_max, 1, None),
    # Marine / sailing helpers
    "tws": (_tws, 3, 3),
    "twa": (_twa, 3, 3),
    "twd": (_twd, 4, 4),
    "vmg": (_vmg, 3, 3),
    "current_speed": (_current_speed, 4, 4),
    "current_dir": (_current_dir, 4, 4),
}

SAFE_CONSTANTS: Dict[str, float] = {
    "pi": float(np.pi),
    "e": float(np.e),
    "nan": float(np.nan),
}

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.BitAnd: operator.and_,
    ast.BitOr: operator.or_,
}

_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
    ast.Invert: operator.invert,
}

_CMP_OPS = {
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
}


@dataclass
class CalculatedVariable:
    """Definition of a user-configured or preset calculated variable."""
    name: str
    formula: str
    unit: str = ""
    enabled: bool = True
    description: str = ""
    overwrite: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CalculatedVariable":
        return cls(
            name=str(data.get("name", "")).strip(),
            formula=str(data.get("formula", "")).strip(),
            unit=str(data.get("unit", "")),
            enabled=bool(data.get("enabled", True)),
            description=str(data.get("description", "")),
            overwrite=bool(data.get("overwrite", False)),
        )


PRESET_FORMULAS: List[CalculatedVariable] = [
    CalculatedVariable(
        name="TWD",
        formula="twd(Heading, AWA, AWS, STW)",
        unit="°",
        enabled=True,
        description="True Wind Direction 0–360° (from Heading, AWA, AWS, STW)",
    ),
    CalculatedVariable(
        name="TWA",
        formula="twa(AWA, AWS, STW)",
        unit="°",
        enabled=True,
        description="True Wind Angle 0–360° (from AWA, AWS, STW)",
    ),
    CalculatedVariable(
        name="TWS",
        formula="tws(AWA, AWS, STW)",
        unit="kn",
        enabled=True,
        description="True Wind Speed (from AWA, AWS, STW)",
    ),
    CalculatedVariable(
        name="VMG",
        formula="vmg(AWA, AWS, STW)",
        unit="kn",
        enabled=True,
        description="Velocity Made Good to True Wind (from AWA, AWS, STW)",
    ),
    CalculatedVariable(
        name="AWD",
        formula="wrap360(Heading + AWA)",
        unit="°",
        enabled=True,
        description="Apparent Wind Direction 0–360° (from Heading, AWA)",
    ),
    CalculatedVariable(
        name="GWD",
        formula="twd(COG, AWA, AWS, SOG)",
        unit="°",
        enabled=True,
        description="Ground Wind Direction 0–360° (from COG, AWA, AWS, SOG)",
    ),
    CalculatedVariable(
        name="GWS",
        formula="tws(AWA, AWS, SOG)",
        unit="kn",
        enabled=True,
        description="Ground Wind Speed (from AWA, AWS, SOG)",
    ),
    CalculatedVariable(
        name="Current_Speed",
        formula="current_speed(SOG, COG, STW, Heading)",
        unit="kn",
        enabled=True,
        description="Current Drift Speed (from SOG, COG, STW, Heading)",
    ),
    CalculatedVariable(
        name="Current_Dir",
        formula="current_dir(SOG, COG, STW, Heading)",
        unit="°",
        enabled=True,
        description="Current Set Direction 0–360° (from SOG, COG, STW, Heading)",
    ),
    CalculatedVariable(
        name="Course_Drift",
        formula="wrap180(Heading - COG)",
        unit="°",
        enabled=True,
        description="Heading minus COG wrapped to [-180°, +180°]",
    ),
    CalculatedVariable(
        name="SOG_minus_STW",
        formula="SOG - STW",
        unit="kn",
        enabled=True,
        description="Speed Over Ground minus Speed Through Water",
    ),
]


def default_calculated_variables() -> List[CalculatedVariable]:
    """Return initial default calculated variables (TWD, TWA, TWS, VMG)."""
    default_names = {"TWD", "TWA", "TWS", "VMG"}
    return [
        CalculatedVariable(**asdict(p))
        for p in PRESET_FORMULAS
        if p.name in default_names
    ]


def is_valid_variable_name(name: str) -> Tuple[bool, str]:
    """Check whether `name` is a valid calculated variable identifier."""
    if not name or not name.strip():
        return False, "Variable name cannot be empty."
    name = name.strip()
    if not _VALID_NAME_RE.match(name):
        return False, "Use letters, digits, and underscores only (must not start with a digit)."
    if name in SAFE_FUNCTIONS or name in SAFE_CONSTANTS:
        return False, f"'{name}' is a reserved function or constant name."
    return True, ""


def _validate_ast(node: ast.AST, referenced_vars: Set[str]) -> None:
    """Recursively validate AST nodes against the allowed expression subset."""
    if isinstance(node, ast.Expression):
        _validate_ast(node.body, referenced_vars)
    elif isinstance(node, ast.Constant):
        if not isinstance(node.value, (int, float)) or isinstance(node.value, bool):
            raise ValueError("Only numeric constants are allowed.")
    elif isinstance(node, ast.Name):
        if node.id not in SAFE_CONSTANTS:
            referenced_vars.add(node.id)
    elif isinstance(node, ast.BinOp):
        if type(node.op) not in _BIN_OPS:
            raise ValueError(f"Unsupported operator: {type(node.op).__name__}")
        _validate_ast(node.left, referenced_vars)
        _validate_ast(node.right, referenced_vars)
    elif isinstance(node, ast.UnaryOp):
        if type(node.op) not in _UNARY_OPS:
            raise ValueError(f"Unsupported unary operator: {type(node.op).__name__}")
        _validate_ast(node.operand, referenced_vars)
    elif isinstance(node, ast.Compare):
        for op in node.ops:
            if type(op) not in _CMP_OPS:
                raise ValueError(f"Unsupported comparison: {type(op).__name__}")
        _validate_ast(node.left, referenced_vars)
        for comp in node.comparators:
            _validate_ast(comp, referenced_vars)
    elif isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise ValueError("Only direct function calls by name are allowed.")
        fname = node.func.id
        if fname not in SAFE_FUNCTIONS:
            raise ValueError(f"Unknown function '{fname}'.")
        if node.keywords:
            raise ValueError("Keyword arguments are not supported in formulas.")
        _, min_args, max_args = SAFE_FUNCTIONS[fname]
        argc = len(node.args)
        if argc < min_args or (max_args is not None and argc > max_args):
            if min_args == max_args:
                raise ValueError(f"Function '{fname}' expects {min_args} argument(s), got {argc}.")
            elif max_args is None:
                raise ValueError(f"Function '{fname}' expects at least {min_args} argument(s), got {argc}.")
            else:
                raise ValueError(
                    f"Function '{fname}' expects {min_args}–{max_args} arguments, got {argc}."
                )
        for arg in node.args:
            _validate_ast(arg, referenced_vars)
    else:
        raise ValueError(f"Unsupported syntax element: {type(node).__name__}")


def extract_variables(formula: str) -> Set[str]:
    """Parse `formula` and return referenced column/variable names."""
    tree = ast.parse(formula.strip(), mode="eval")
    referenced: Set[str] = set()
    _validate_ast(tree, referenced)
    return referenced


def validate_formula(
    formula: str,
    available_vars: Optional[Iterable[str]] = None,
) -> Tuple[bool, str, Set[str]]:
    """
    Validate a formula string.
    Returns (is_valid, error_message, referenced_variables).
    """
    if not formula or not formula.strip():
        return False, "Formula cannot be empty.", set()
    try:
        referenced = extract_variables(formula)
    except SyntaxError as exc:
        return False, f"Syntax error: {exc.msg}", set()
    except ValueError as exc:
        return False, str(exc), set()

    if available_vars is not None:
        avail_set = set(available_vars)
        missing = sorted(referenced - avail_set)
        if missing:
            return False, f"Missing variable(s): {', '.join(missing)}", referenced

    return True, "", referenced


def _eval_ast(node: ast.AST, env: Dict[str, np.ndarray]):
    if isinstance(node, ast.Expression):
        return _eval_ast(node.body, env)
    if isinstance(node, ast.Constant):
        return float(node.value)
    if isinstance(node, ast.Name):
        if node.id in SAFE_CONSTANTS:
            return SAFE_CONSTANTS[node.id]
        if node.id not in env:
            raise KeyError(f"Unknown variable '{node.id}'")
        return env[node.id]
    if isinstance(node, ast.BinOp):
        left = _eval_ast(node.left, env)
        right = _eval_ast(node.right, env)
        return _BIN_OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp):
        val = _eval_ast(node.operand, env)
        return _UNARY_OPS[type(node.op)](val)
    if isinstance(node, ast.Compare):
        left = _eval_ast(node.left, env)
        result = None
        for op, comp in zip(node.ops, node.comparators):
            right = _eval_ast(comp, env)
            cmp_res = _CMP_OPS[type(op)](left, right)
            result = cmp_res if result is None else (result & cmp_res)
            left = right
        return result
    if isinstance(node, ast.Call):
        fn, _, _ = SAFE_FUNCTIONS[node.func.id]
        args = [_eval_ast(a, env) for a in node.args]
        return fn(*args)
    raise ValueError(f"Unsupported syntax element: {type(node).__name__}")


def evaluate_formula(formula: str, df: pd.DataFrame) -> np.ndarray:
    """
    Safely evaluate `formula` over DataFrame `df` and return a 1D float64 numpy array.
    """
    tree = ast.parse(formula.strip(), mode="eval")
    referenced: Set[str] = set()
    _validate_ast(tree, referenced)

    missing = sorted(referenced - set(df.columns))
    if missing:
        raise KeyError(f"Missing variable(s): {', '.join(missing)}")

    env: Dict[str, np.ndarray] = {
        col: df[col].to_numpy(dtype=np.float64, copy=False)
        for col in referenced
    }

    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        raw = _eval_ast(tree, env)

    arr = np.asarray(raw, dtype=np.float64)
    if arr.ndim == 0:
        arr = np.full(len(df), float(arr), dtype=np.float64)
    elif arr.shape != (len(df),):
        raise ValueError(f"Formula result shape {arr.shape} does not match data length {len(df)}.")
    return arr
