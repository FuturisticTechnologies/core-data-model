"""Operations dashboard: stock health, funnel, payment success, returns (SNOV-451).

One page for operations, so problems are visible without anyone asking. This module
holds the measures as pure functions over plain values, so each can be checked
without a database or a BI tool, and the Power BI page reads the same definitions.

Every rate says what it is a share of. The payment page in particular shows both
denominators (attempts and orders), because they answer different questions and
differ whenever a customer retries.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.core.report_export import csv_bytes

HUNDRED = Decimal(100)
PERCENT_PLACES = Decimal("0.01")

#: ABC classes take items in descending value until this share of total value is reached.
ABC_A_SHARE = Decimal("0.80")
ABC_B_SHARE = Decimal("0.95")
#: XYZ classes by coefficient of variation (standard deviation over mean demand).
XYZ_X_LIMIT = Decimal("0.5")
XYZ_Y_LIMIT = Decimal("1.0")

UNSPECIFIED = "unspecified"


class DashboardError(ValueError):
    """Bad input to the operations dashboard measures."""


def percent(part: int | Decimal, whole: int | Decimal) -> Decimal | None:
    """A share as a two-place percentage, or ``None`` when there is nothing to divide by."""
    if not whole:
        return None
    return (Decimal(part) * HUNDRED / Decimal(whole)).quantize(PERCENT_PLACES, ROUND_HALF_UP)


def _count(name: str, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise DashboardError(f"{name} must be a whole number of zero or more: {value!r}")
    return value


def _money_like(name: str, value: Any) -> Decimal:
    if isinstance(value, float):
        raise DashboardError(f"{name} must not be constructed from a float")
    try:
        amount = value if isinstance(value, Decimal) else Decimal(str(value))
    except Exception as exc:
        raise DashboardError(f"{name} is not a number: {value!r}") from exc
    if not amount.is_finite() or amount < 0:
        raise DashboardError(f"{name} must be zero or more: {value!r}")
    return amount


def _text(name: str, value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise DashboardError(f"{name} must be a non-empty string")
    return value.strip()


@dataclass(frozen=True)
class StockItem:
    """One stock keeping unit: what is on hand, its limits, and how it sells."""

    sku: str
    on_hand: int
    reorder_point: int
    max_stock: int
    annual_value: Decimal
    demand_mean: Decimal
    demand_stdev: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "sku", _text("sku", self.sku))
        for name in ("on_hand", "reorder_point", "max_stock"):
            object.__setattr__(self, name, _count(f"{self.sku} {name}", getattr(self, name)))
        if self.reorder_point > self.max_stock:
            raise DashboardError(f"{self.sku}: reorder point is above the maximum stock")
        for name in ("annual_value", "demand_mean", "demand_stdev"):
            object.__setattr__(self, name, _money_like(f"{self.sku} {name}", getattr(self, name)))


def stock_status(item: StockItem) -> str:
    """``below_reorder``, ``overstock`` or ``healthy``. Exactly at a limit is healthy."""
    if item.on_hand < item.reorder_point:
        return "below_reorder"
    if item.on_hand > item.max_stock:
        return "overstock"
    return "healthy"


def abc_classes(items: list[StockItem]) -> dict[str, str]:
    """ABC class by annual value: A to 80% of total value, B to 95%, then C.

    An item is in the class its cumulative share *before* it is added falls in, so
    the item that carries the total across a limit stays in the higher class. Equal
    values are ordered by SKU so the answer never depends on input order.
    """
    total = sum((i.annual_value for i in items), Decimal(0))
    classes: dict[str, str] = {}
    running = Decimal(0)
    for item in sorted(items, key=lambda i: (-i.annual_value, i.sku)):
        before = running / total if total else Decimal(1)
        classes[item.sku] = "A" if before < ABC_A_SHARE else "B" if before < ABC_B_SHARE else "C"
        running += item.annual_value
    return classes


def xyz_class(item: StockItem) -> str:
    """XYZ class by demand variability. No average demand at all counts as Z."""
    if not item.demand_mean:
        return "Z"
    variation = item.demand_stdev / item.demand_mean
    return "X" if variation <= XYZ_X_LIMIT else "Y" if variation <= XYZ_Y_LIMIT else "Z"


@dataclass(frozen=True)
class StockHealth:
    total: int
    below_reorder: tuple[str, ...]
    overstock: tuple[str, ...]
    healthy: int
    abc_xyz: dict[str, int]


def stock_health(items: list[StockItem]) -> StockHealth:
    """Items below reorder point and overstocked (by SKU), and the ABC-XYZ distribution."""
    skus = [i.sku for i in items]
    if len(set(skus)) != len(skus):
        raise DashboardError("a SKU appears more than once in the stock list")
    classes = abc_classes(items)
    matrix = Counter(classes[i.sku] + xyz_class(i) for i in items)
    return StockHealth(
        total=len(items),
        below_reorder=tuple(sorted(i.sku for i in items if stock_status(i) == "below_reorder")),
        overstock=tuple(sorted(i.sku for i in items if stock_status(i) == "overstock")),
        healthy=sum(1 for i in items if stock_status(i) == "healthy"),
        abc_xyz={a + x: matrix.get(a + x, 0) for a in "ABC" for x in "XYZ"},
    )


@dataclass(frozen=True)
class FunnelStage:
    stage: str
    count: int
    conversion_from_previous: Decimal | None
    conversion_from_first: Decimal | None
    drop_off: int
    drop_off_percent: Decimal | None


def funnel(stages: list[tuple[str, int]]) -> list[FunnelStage]:
    """Conversion and drop-off by stage, for stages given in order.

    Each stage is the number that *reached* it, so a stage cannot be larger than the
    one before. Where the data says otherwise the funnel is refused: a conversion above
    100% means the stages count different things and any rate would mislead.
    """
    if not stages:
        raise DashboardError("a funnel needs at least one stage")
    names = [_text("stage", name) for name, _ in stages]
    if len(set(names)) != len(names):
        raise DashboardError("a funnel stage appears more than once")
    result: list[FunnelStage] = []
    first = previous = None
    for name, raw in zip(names, (c for _, c in stages), strict=True):
        count = _count(f"{name} count", raw)
        if previous is not None and count > previous:
            raise DashboardError(
                f"{name} ({count}) is larger than the stage before it ({previous})"
            )
        drop = 0 if previous is None else previous - count
        result.append(
            FunnelStage(
                stage=name,
                count=count,
                conversion_from_previous=None if previous is None else percent(count, previous),
                conversion_from_first=None if first is None else percent(count, first),
                drop_off=drop,
                drop_off_percent=None if previous is None else percent(drop, previous),
            )
        )
        first = count if first is None else first
        previous = count
    return result


@dataclass(frozen=True)
class PaymentAttempt:
    order_id: str
    gateway: str
    succeeded: bool

    def __post_init__(self) -> None:
        object.__setattr__(self, "order_id", _text("order_id", self.order_id))
        object.__setattr__(self, "gateway", _text("gateway", self.gateway))
        if not isinstance(self.succeeded, bool):
            raise DashboardError("succeeded must be true or false")


@dataclass(frozen=True)
class GatewaySuccess:
    """Payment success for one gateway, with both denominators labelled.

    ``success_rate_of_attempts`` is successful attempts over all attempts, so a retry
    counts against the gateway each time. ``success_rate_of_orders`` is orders paid
    through the gateway over orders that tried it, so a retry that works counts once.
    """

    gateway: str
    attempts: int
    successful_attempts: int
    orders: int
    orders_paid: int
    success_rate_of_attempts: Decimal | None
    success_rate_of_orders: Decimal | None


def payment_success(attempts: list[PaymentAttempt]) -> list[GatewaySuccess]:
    """Success by gateway, in name order. An order tried on two gateways counts in both."""
    by_gateway: dict[str, list[PaymentAttempt]] = {}
    for attempt in attempts:
        by_gateway.setdefault(attempt.gateway, []).append(attempt)
    result = []
    for gateway in sorted(by_gateway):
        group = by_gateway[gateway]
        orders = {a.order_id for a in group}
        paid = {a.order_id for a in group if a.succeeded}
        wins = sum(1 for a in group if a.succeeded)
        result.append(
            GatewaySuccess(
                gateway=gateway,
                attempts=len(group),
                successful_attempts=wins,
                orders=len(orders),
                orders_paid=len(paid),
                success_rate_of_attempts=percent(wins, len(group)),
                success_rate_of_orders=percent(len(paid), len(orders)),
            )
        )
    return result


KINDS: tuple[str, ...] = ("return", "cancellation")


@dataclass(frozen=True)
class OrderException:
    """A return or a cancellation, with the reason given (blank is kept as unspecified)."""

    order_id: str
    kind: str
    reason: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "order_id", _text("order_id", self.order_id))
        if self.kind not in KINDS:
            raise DashboardError(f"kind must be one of {', '.join(KINDS)}: {self.kind!r}")
        reason = self.reason.strip() if isinstance(self.reason, str) else ""
        object.__setattr__(self, "reason", reason or UNSPECIFIED)


@dataclass(frozen=True)
class ReasonShare:
    kind: str
    reason: str
    count: int
    share_of_kind: Decimal | None


@dataclass(frozen=True)
class ExceptionSummary:
    total_orders: int
    totals: dict[str, int]
    rate_of_orders: dict[str, Decimal | None]
    reasons: tuple[ReasonShare, ...]


def exception_summary(exceptions: list[OrderException], total_orders: int) -> ExceptionSummary:
    """Returns and cancellations by reason, each as a share of its own kind and of all orders.

    The same order cannot be recorded twice for the same kind, and more exceptions than
    orders is refused, so the rates can never pass 100%.
    """
    total_orders = _count("total_orders", total_orders)
    pairs = [(e.order_id, e.kind) for e in exceptions]
    if len(set(pairs)) != len(pairs):
        raise DashboardError("an order is recorded twice for the same kind")
    totals = {kind: sum(1 for e in exceptions if e.kind == kind) for kind in KINDS}
    for kind, count in totals.items():
        if count > total_orders:
            raise DashboardError(f"{count} {kind}s is more than the {total_orders} orders")
    counts = Counter((e.kind, e.reason) for e in exceptions)
    reasons = tuple(
        ReasonShare(kind, reason, n, percent(n, totals[kind]))
        for (kind, reason), n in sorted(counts.items(), key=lambda kv: (kv[0][0], -kv[1], kv[0][1]))
    )
    return ExceptionSummary(
        total_orders=total_orders,
        totals=totals,
        rate_of_orders={kind: percent(totals[kind], total_orders) for kind in KINDS},
        reasons=reasons,
    )


@dataclass(frozen=True)
class OperationsDashboard:
    stock: StockHealth
    funnel: tuple[FunnelStage, ...]
    payments: tuple[GatewaySuccess, ...]
    exceptions: ExceptionSummary


def build_operations_dashboard(
    stock_items: list[StockItem],
    funnel_stages: list[tuple[str, int]],
    payment_attempts: list[PaymentAttempt],
    exceptions: list[OrderException],
    total_orders: int,
) -> OperationsDashboard:
    """All four sections. Any section with bad input stops the page rather than showing a gap."""
    return OperationsDashboard(
        stock=stock_health(stock_items),
        funnel=tuple(funnel(funnel_stages)),
        payments=tuple(payment_success(payment_attempts)),
        exceptions=exception_summary(exceptions, total_orders),
    )


EXPORT_COLUMNS: tuple[str, ...] = ("section", "group", "measure", "value", "basis")


def _text_of(value: Any) -> str:
    return "" if value is None else str(value)


def export_rows(dashboard: OperationsDashboard) -> list[dict[str, str]]:
    """The dashboard as long-format rows. ``basis`` says what each rate is a share of."""
    rows: list[dict[str, str]] = []

    def add(section: str, group: str, measure: str, value: Any, basis: str = "") -> None:
        rows.append(
            {"section": section, "group": group, "measure": measure,
             "value": _text_of(value), "basis": basis}
        )

    stock = dashboard.stock
    add("stock", "all", "skus", stock.total, "skus")
    add("stock", "all", "below_reorder", len(stock.below_reorder), "skus")
    add("stock", "all", "overstock", len(stock.overstock), "skus")
    add("stock", "all", "healthy", stock.healthy, "skus")
    for cell, count in stock.abc_xyz.items():
        add("stock", cell, "skus_in_abc_xyz", count, "skus")
    for stage in dashboard.funnel:
        add("funnel", stage.stage, "count", stage.count, "sessions")
        add("funnel", stage.stage, "conversion_from_previous", stage.conversion_from_previous,
            "percent of previous stage")
        add("funnel", stage.stage, "drop_off", stage.drop_off, "sessions")
    for pay in dashboard.payments:
        add("payments", pay.gateway, "attempts", pay.attempts, "attempts")
        add("payments", pay.gateway, "success_rate", pay.success_rate_of_attempts,
            "percent of attempts")
        add("payments", pay.gateway, "orders", pay.orders, "orders")
        add("payments", pay.gateway, "success_rate", pay.success_rate_of_orders,
            "percent of orders")
    summary = dashboard.exceptions
    for kind in KINDS:
        add("exceptions", kind, "count", summary.totals[kind], "orders")
        add("exceptions", kind, "rate", summary.rate_of_orders[kind], "percent of all orders")
    for share in summary.reasons:
        add("exceptions", share.kind, f"reason:{share.reason}", share.count, "orders")
        add("exceptions", share.kind, f"reason:{share.reason}:share", share.share_of_kind,
            f"percent of {share.kind}s")
    return rows


def export_csv(dashboard: OperationsDashboard) -> bytes:
    """The dashboard as the shared finance CSV (UTF-8 with BOM, every field quoted)."""
    return csv_bytes(EXPORT_COLUMNS, export_rows(dashboard))


__all__ = [
    "EXPORT_COLUMNS",
    "DashboardError",
    "ExceptionSummary",
    "FunnelStage",
    "GatewaySuccess",
    "OperationsDashboard",
    "OrderException",
    "PaymentAttempt",
    "StockHealth",
    "StockItem",
    "abc_classes",
    "build_operations_dashboard",
    "exception_summary",
    "export_csv",
    "export_rows",
    "funnel",
    "payment_success",
    "percent",
    "stock_health",
    "stock_status",
    "xyz_class",
]
