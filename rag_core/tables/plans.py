"""A single interpretation and precision policy for file and SQL queries."""

from decimal import Decimal, localcontext, ROUND_HALF_EVEN
import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class TableQuery:
    operation: str = "rows"
    column: str = ""
    equals: dict[str, str] = field(default_factory=dict)
    columns: tuple[str, ...] = ()




def operation_for(question, names):
    """Recognize explicit calculations and stop on ambiguity before reading any rows."""
    text = re.sub(r'\b[\w.]+\s*[:=]\s*(?:"[^"]*"|[\w.-]+)', ' ', question.lower())
    patterns = {"count": r"how many|count|number of (?:rows|records|entries)",
                "sum": r"sum|total", "avg": r"average|avg|mean of",
                "min": r"minimum|min|lowest", "max": r"maximum|max|highest"}
    if re.search(r"\b(median|percentile|variance|standard deviation|group by|ratio|distinct|percentage)\b", text):
        raise ValueError("Unsupported calculation. Choose an available calculation or rephrase the question.")
    text = re.sub(r"\btotal (?:number of )?(rows|records|entries)\b", "count", text)
    ops = [op for op, pattern in patterns.items() if re.search(rf"\b(?:{pattern})\b", text)]
    if not ops:
        return "rows", ""
    if len(ops) != 1:
        raise ValueError("Multiple calculations detected. Choose one calculation and column.")
    if ops[0] == "count":
        return "count", ""
    fields = [name for name in names if re.search(rf"(?<!\w){re.escape(name.lower()).replace('_', '[ _]')}(?!\w)", text)]
    if len(fields) != 1:
        raise ValueError("Choose a single numeric column in Table lookups and calculations.")
    return ops[0], fields[0]


def validate(plan, headers, operations, limit):
    if plan.operation not in operations or not 1 <= limit <= 20:
        raise ValueError("Invalid operation or row limit.")
    if not isinstance(plan.equals, dict) or not all(isinstance(v, str) for v in plan.equals.values()):
        raise ValueError("Filter values must be strings.")
    for key in [*plan.equals, *plan.columns] + ([plan.column] if plan.operation not in {"rows", "count"} else []):
        if key not in headers:
            raise ValueError(f"Unknown column {key!r}.")
    if (plan.operation in {"count", "rows"} and plan.column) or (plan.operation != "rows" and plan.columns):
        raise ValueError("Choose either row columns or a single calculation.")


def numeric_text(value, operation, used):
    if not used:
        return "no numeric result"
    with localcontext() as context:
        context.prec = 60
        if operation == "avg":
            value = (Decimal(value) / used).quantize(Decimal("0.0000000001"), rounding=ROUND_HALF_EVEN)
        return format(value, "f")


def decimal_query(cursor, field, operation, column, clause, args):
    """DuckDB SUM stays decimal. Divide the integer-scaled total outside DuckDB for AVG."""
    expr = f"nullif(trim(CAST({field} AS VARCHAR)), '')"
    fn = "sum" if operation == "avg" else operation
    valid = f"regexp_full_match({expr}, '[+-]?[0-9]+([.][0-9]{{1,10}})?')"
    amount = f"try_cast({expr} AS DECIMAL(38,10))"
    sql = (f"SELECT count(*), count({expr}), {fn}({amount}), "
           f"count(*) FILTER (WHERE {expr} IS NOT NULL AND (NOT {valid} OR {amount} IS NULL)) {clause}")
    total, used, value, invalid = cursor.execute(sql, args).fetchone()
    if invalid:
        raise ValueError(f"Non-numeric or out-of-range value in {column}. Use plain decimals with up to 10 decimal places.")
    return f"{operation}({column}) = {numeric_text(value, operation, used)}. {total} matching rows, {used} numeric values."
