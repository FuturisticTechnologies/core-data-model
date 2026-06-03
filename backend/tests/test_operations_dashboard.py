"""Operations dashboard measures (SNOV-451).

Checks stock health and the ABC-XYZ split, funnel conversion and drop-off, payment
success with both denominators, returns and cancellations by reason, and the export.
"""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from app.core.operations_dashboard import (
    EXPORT_COLUMNS,
    DashboardError,
    OrderException,
    PaymentAttempt,
    StockItem,
    abc_classes,
    build_operations_dashboard,
    exception_summary,
    export_csv,
    export_rows,
    funnel,
    payment_success,
    percent,
    stock_health,
    stock_status,
    xyz_class,
)

D = Decimal
HANDBOOK = Path(__file__).resolve().parents[2] / "docs" / "handbook"


def item(sku: str, on_hand: int, reorder: int, maximum: int, value: str, mean: str, stdev: str):
    return StockItem(sku, on_hand, reorder, maximum, D(value), D(mean), D(stdev))


def stock_items() -> list[StockItem]:
    return [
        item("A1", 5, 10, 100, "50000", "100", "20"),
        item("B1", 150, 20, 100, "30000", "50", "40"),
        item("C1", 50, 10, 100, "15000", "10", "15"),
        item("D1", 10, 10, 100, "5000", "20", "10"),
    ]


def test_percent_is_two_places_and_empty_when_there_is_nothing_to_divide_by() -> None:
    assert percent(1, 3) == D("33.33")
    assert percent(2, 3) == D("66.67")
    assert percent(0, 5) == D("0.00")
    assert percent(3, 0) is None


def test_counts_must_be_whole_numbers_of_zero_or_more() -> None:
    for bad in (-1, 1.5, True, "3"):
        with pytest.raises(DashboardError, match="whole number"):
            StockItem("S", bad, 1, 2, D(1), D(1), D(1))  # type: ignore[arg-type]


def test_stock_status_treats_exactly_at_a_limit_as_healthy() -> None:
    a1, b1, c1, d1 = stock_items()
    assert stock_status(a1) == "below_reorder"
    assert stock_status(b1) == "overstock"
    assert stock_status(c1) == "healthy"
    assert stock_status(d1) == "healthy"
    assert stock_status(item("E", 100, 10, 100, "1", "1", "1")) == "healthy"


def test_abc_takes_items_by_value_until_eighty_and_ninety_five_percent() -> None:
    assert abc_classes(stock_items()) == {"A1": "A", "B1": "A", "C1": "B", "D1": "C"}


def test_abc_is_the_same_whatever_order_the_items_come_in() -> None:
    assert abc_classes(list(reversed(stock_items()))) == abc_classes(stock_items())


def test_equal_values_are_ordered_by_sku() -> None:
    same = [item("Z", 1, 0, 9, "10", "1", "1"), item("A", 1, 0, 9, "10", "1", "1")]
    assert abc_classes(same) == {"A": "A", "Z": "A"}


def test_no_value_at_all_puts_every_item_in_c() -> None:
    assert set(abc_classes([item("A", 1, 0, 9, "0", "1", "1")]).values()) == {"C"}


def test_xyz_uses_the_coefficient_of_variation_with_inclusive_limits() -> None:
    a1, b1, c1, d1 = stock_items()
    assert [xyz_class(i) for i in (a1, b1, c1, d1)] == ["X", "Y", "Z", "X"]
    assert xyz_class(item("E", 1, 0, 9, "1", "10", "10")) == "Y"
    assert xyz_class(item("E", 1, 0, 9, "1", "0", "5")) == "Z"


def test_stock_health_lists_the_skus_and_the_distribution() -> None:
    health = stock_health(stock_items())
    assert health.total == 4 and health.healthy == 2
    assert health.below_reorder == ("A1",) and health.overstock == ("B1",)
    assert health.abc_xyz["AX"] == 1 and health.abc_xyz["AY"] == 1
    assert health.abc_xyz["BZ"] == 1 and health.abc_xyz["CX"] == 1
    assert sum(health.abc_xyz.values()) == 4 and len(health.abc_xyz) == 9


def test_a_sku_twice_and_a_reorder_point_above_the_maximum_are_refused() -> None:
    with pytest.raises(DashboardError, match="more than once"):
        stock_health([*stock_items(), stock_items()[0]])
    with pytest.raises(DashboardError, match="reorder point is above"):
        item("X", 1, 50, 10, "1", "1", "1")


def test_floats_and_negative_values_are_refused() -> None:
    with pytest.raises(DashboardError, match="float"):
        StockItem("S", 1, 1, 2, 1.5, D(1), D(1))  # type: ignore[arg-type]
    with pytest.raises(DashboardError, match="zero or more"):
        item("S", 1, 1, 2, "-1", "1", "1")


STAGES = [
    ("visit", 1000), ("product_view", 600), ("add_to_cart", 200), ("checkout", 100), ("paid", 80)
]


def test_funnel_conversion_and_drop_off_by_stage() -> None:
    rows = funnel(STAGES)
    previous = [r.conversion_from_previous for r in rows]
    assert previous == [None, D("60.00"), D("33.33"), D("50.00"), D("80.00")]
    first = [r.conversion_from_first for r in rows]
    assert first == [None, D("60.00"), D("20.00"), D("10.00"), D("8.00")]
    assert [r.drop_off for r in rows] == [0, 400, 400, 100, 20]
    percents = [r.drop_off_percent for r in rows]
    assert percents == [None, D("40.00"), D("66.67"), D("50.00"), D("20.00")]


def test_a_stage_with_nobody_gives_no_rate_for_the_next_stage() -> None:
    rows = funnel([("visit", 10), ("cart", 0), ("paid", 0)])
    assert rows[1].conversion_from_previous == D("0.00")
    assert rows[2].conversion_from_previous is None and rows[2].drop_off_percent is None


def test_a_stage_larger_than_the_one_before_is_refused() -> None:
    with pytest.raises(DashboardError, match="larger than the stage before"):
        funnel([("visit", 10), ("cart", 11)])


def test_funnel_needs_stages_with_distinct_names() -> None:
    with pytest.raises(DashboardError, match="at least one"):
        funnel([])
    with pytest.raises(DashboardError, match="more than once"):
        funnel([("visit", 5), ("visit", 4)])


def attempts() -> list[PaymentAttempt]:
    rows = [
        ("O1", "card_a", False), ("O1", "card_a", True), ("O2", "card_a", True),
        ("O3", "card_a", False), ("O4", "card_a", False), ("O4", "card_a", False),
        ("O5", "card_b", True), ("O6", "card_b", True), ("O7", "card_b", False),
    ]
    return [PaymentAttempt(*row) for row in rows]


def test_each_gateway_shows_both_denominators() -> None:
    a, b = payment_success(attempts())
    assert (a.gateway, a.attempts, a.successful_attempts, a.success_rate_of_attempts) == (
        "card_a", 6, 2, D("33.33")
    )
    assert (a.orders, a.orders_paid, a.success_rate_of_orders) == (4, 2, D("50.00"))
    assert (b.attempts, b.orders) == (3, 3)
    assert b.success_rate_of_attempts == b.success_rate_of_orders == D("66.67")


def test_a_retry_that_works_counts_against_attempts_but_once_for_orders() -> None:
    (only,) = payment_success([PaymentAttempt("O1", "g", False), PaymentAttempt("O1", "g", True)])
    assert only.success_rate_of_attempts == D("50.00")
    assert only.success_rate_of_orders == D("100.00")


def test_an_order_tried_on_two_gateways_counts_in_both() -> None:
    first, second = payment_success(
        [PaymentAttempt("O1", "a", False), PaymentAttempt("O1", "b", True)]
    )
    assert first.orders == second.orders == 1
    assert first.success_rate_of_orders == D("0.00")
    assert second.success_rate_of_orders == D("100.00")


def test_no_attempts_is_an_empty_list_and_bad_attempts_are_refused() -> None:
    assert payment_success([]) == []
    with pytest.raises(DashboardError, match="true or false"):
        PaymentAttempt("O1", "g", "yes")  # type: ignore[arg-type]
    with pytest.raises(DashboardError, match="order_id"):
        PaymentAttempt(" ", "g", True)


def exceptions() -> list[OrderException]:
    return [
        OrderException("O10", "return", "damaged"),
        OrderException("O11", "return", "damaged"),
        OrderException("O12", "return", "wrong_item"),
        OrderException("O13", "cancellation", "changed_mind"),
        OrderException("O14", "cancellation", ""),
    ]


def test_reasons_are_shares_of_their_own_kind_biggest_first() -> None:
    summary = exception_summary(exceptions(), 200)
    assert [(r.kind, r.reason, r.count, r.share_of_kind) for r in summary.reasons] == [
        ("cancellation", "changed_mind", 1, D("50.00")),
        ("cancellation", "unspecified", 1, D("50.00")),
        ("return", "damaged", 2, D("66.67")),
        ("return", "wrong_item", 1, D("33.33")),
    ]


def test_a_blank_reason_is_kept_as_unspecified_not_dropped() -> None:
    summary = exception_summary(exceptions(), 200)
    assert sum(r.count for r in summary.reasons if r.kind == "cancellation") == 2


def test_rates_are_shares_of_all_orders() -> None:
    summary = exception_summary(exceptions(), 200)
    assert summary.totals == {"return": 3, "cancellation": 2}
    assert summary.rate_of_orders == {"return": D("1.50"), "cancellation": D("1.00")}


def test_reason_counts_add_up_to_the_kind_totals() -> None:
    summary = exception_summary(exceptions(), 200)
    for kind, total in summary.totals.items():
        assert sum(r.count for r in summary.reasons if r.kind == kind) == total


def test_more_exceptions_than_orders_and_double_records_are_refused() -> None:
    with pytest.raises(DashboardError, match="more than the 2 orders"):
        exception_summary(exceptions(), 2)
    with pytest.raises(DashboardError, match="twice"):
        exception_summary(
            [OrderException("O1", "return", "a"), OrderException("O1", "return", "b")], 5
        )
    with pytest.raises(DashboardError, match="kind must be one of"):
        OrderException("O1", "refund", "a")


def test_no_orders_gives_no_rate() -> None:
    assert exception_summary([], 0).rate_of_orders == {"return": None, "cancellation": None}


def dashboard():
    return build_operations_dashboard(stock_items(), STAGES, attempts(), exceptions(), 200)


def test_the_dashboard_has_all_four_sections() -> None:
    page = dashboard()
    assert page.stock.total == 4 and len(page.funnel) == 5
    assert len(page.payments) == 2 and page.exceptions.total_orders == 200


def test_any_section_with_bad_input_stops_the_page() -> None:
    with pytest.raises(DashboardError):
        build_operations_dashboard(
            stock_items(), [("a", 1), ("b", 2)], attempts(), exceptions(), 200
        )


def test_every_rate_row_says_what_it_is_a_share_of() -> None:
    rows = export_rows(dashboard())
    words = ("rate", "conversion", "share")
    rates = [r for r in rows if any(w in r["measure"] for w in words)]
    assert rates and all(r["basis"].startswith("percent of") for r in rates)
    both = [
        r for r in rows
        if (r["section"], r["group"], r["measure"]) == ("payments", "card_a", "success_rate")
    ]
    assert [r["basis"] for r in both] == ["percent of attempts", "percent of orders"]


def test_export_file_is_utf8_with_a_bom_and_the_columns_in_order() -> None:
    data = export_csv(dashboard())
    assert data.startswith(b"\xef\xbb\xbf")
    assert data.decode("utf-8-sig").splitlines()[0] == ",".join(f'"{c}"' for c in EXPORT_COLUMNS)


def example_bytes() -> bytes:
    return export_csv(dashboard())


def test_worked_example_is_what_the_dashboard_produces() -> None:
    assert (HANDBOOK / "operations-dashboard-example.csv").read_bytes() == example_bytes()
