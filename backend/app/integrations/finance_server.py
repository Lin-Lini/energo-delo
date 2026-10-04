"""Exact arithmetic MCP; no conclusions about legal enforceability."""

from decimal import Decimal, InvalidOperation
from typing import Annotated

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from app.integrations.contracts import FinanceResult

server = MCPServer("ЭнергоДело: арифметика", version="1.0")
Amount = Annotated[str, Field(max_length=30)]


@server.tool(annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False))
def check_amounts(total: Amount, components: Annotated[list[Amount], Field(max_length=5)]) -> FinanceResult:
    """Compare known nonnegative debt components to total using Decimal."""
    try:
        values = [Decimal(s) for s in [total, *components]]
        if any(
            not n.is_finite() or n < 0 or n > Decimal("1e12") or n.as_tuple().exponent < -2 for n in values
        ):
            raise ValueError
    except (InvalidOperation, ValueError):
        raise ToolError("Ожидаются неотрицательные суммы с точностью до копейки.") from None
    amount = sum(values[1:], Decimal(0))
    return FinanceResult(
        total=str(values[0]),
        known_components=str(amount),
        exceeds_total=amount > values[0],
        partial_components=True,
    )


if __name__ == "__main__":
    server.run()
