"""Small bounded tools that can be called by the model."""
import ast
import datetime
import operator
from decimal import Decimal, DecimalException

TOOLS = [
    {"type": "function", "function": {"name": "current_date", "description": "Get today's date in the server's local timezone.", "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
    {"type": "function", "function": {"name": "calculate", "description": "Evaluate arithmetic using numbers, parentheses, +, -, *, and /.", "parameters": {"type": "object", "properties": {"expression": {"type": "string"}}, "required": ["expression"], "additionalProperties": False}}},
]
OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}


def calculate(expression: str) -> str:
    if not isinstance(expression, str) or len(expression) > 200:
        raise ValueError("Expression must be a string of at most 200 characters")
    try:
        tree = ast.parse(expression, mode="eval")
        if sum(1 for _ in ast.walk(tree)) > 100:
            raise ValueError("Expression is too complex")
        def evaluate(node):
            if isinstance(node, ast.Constant) and type(node.value) in (int, float):
                return Decimal(str(node.value))
            if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
                value = evaluate(node.operand)
                return value if isinstance(node.op, ast.UAdd) else -value
            if isinstance(node, ast.BinOp) and type(node.op) in OPS:
                return OPS[type(node.op)](evaluate(node.left), evaluate(node.right))
            raise ValueError("Only numbers and basic arithmetic are supported")
        result = evaluate(tree.body)
        if not result.is_finite() or abs(result.adjusted()) > 100:
            raise ValueError("Result is outside the supported range")
        return str(result)
    except (SyntaxError, DecimalException, ZeroDivisionError, OverflowError, RecursionError) as exc:
        raise ValueError("Invalid arithmetic expression") from exc


def call_tool(name: str, arguments: dict) -> str:
    if not isinstance(arguments, dict):
        raise ValueError("Tool arguments must be an object")
    if name == "current_date" and not arguments:
        now = datetime.datetime.now().astimezone()
        return f"{now.date().isoformat()} (server timezone: {now.tzname()})"
    if name == "calculate" and set(arguments) == {"expression"}:
        return calculate(arguments["expression"])
    raise ValueError("Unknown tool or invalid arguments")
