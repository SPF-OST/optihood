import logging as _logging
import pandas as _pd
import pytest as _pt
from pytest_check import check as _check

import optihood._helpers as hlpr


@_pt.mark.parametrize("component_label, building_info, expected_full_name, expected_building, expected_component_name",
                      [
                          ("Chiller1", "Building1", "Chiller1__Building1", "Building1", "Chiller"),
                          ("HeatPump2", "Building3", "HeatPump2__Building3", "Building3", "HeatPump"),
                      ])
def test_create_label_string(component_label, building_info, expected_full_name, expected_building,
                             expected_component_name
                             ):
    label = hlpr.create_label_string(component_label, building_info)

    errors = []
    try:
        assert label.full_name == expected_full_name
    except AssertionError as e:
        errors.append(e)

    try:
        assert label.component_name == expected_component_name
    except AssertionError as e:
        errors.append(e)

    try:
        assert label.building == expected_building
    except AssertionError as e:
        errors.append(e)

    try:
        assert label.prefix == component_label
    except AssertionError as e:
        errors.append(e)

    if errors:
        raise ExceptionGroup(f"Found {len(errors)} issues: ", errors)


@_pt.mark.parametrize("component_label, building_info", [
    ("Chiller", "stuff"),
    ("Chiller", 1.3),
    ("Chiller", 2),
])
def test_create_label_string_raises(component_label, building_info):
    with _pt.raises(ValueError):
        hlpr.create_label_string(component_label, building_info)


@_pt.mark.parametrize("building_info, expected_label", [
    (1, "Building1"),
    ("2", "Building2"),
    ("02", "Building2"),
])
def test_create_building_label(building_info, expected_label):
    label = hlpr.create_building_label(building_info)
    assert label == expected_label


@_pt.mark.parametrize("building_info", [
    1.3,
    "1.3",
    "Building2",
])
def test_create_building_label_raises(building_info):
    with _pt.raises(ValueError):
        hlpr.create_building_label(building_info)


@_pt.mark.parametrize("label, expected", [
    ("gasBoiler_B1", 1),
    ("exEl_B2", 2),
    ("Q_el_B003", 3),
    ("solarCollectorSH__Building1", 1),
])
def test_int_at_end_of_string(label, expected):
    assert hlpr.int_at_end_of_string(label) == expected


def _feed_in_revenue(flow: _pd.Series, price) -> float:
    """Call hlpr.feed_in_revenue with node results and cost parameters built around the flow and the price."""
    node_results = {"sequences": {(("electricityBus__Building1", "excesselectricityBus__Building1"), "flow"): flow}}
    cost_param = {"excesselectricityBus__Building1": price}
    return hlpr.feed_in_revenue(node_results, cost_param, "electricityBus__Building1",
                                "excesselectricityBus__Building1")


def test_feed_in_revenue_float():
    flow = _pd.Series([1.0, 2.0, 3.0])

    result = _feed_in_revenue(flow, -0.09)

    _check.almost_equal(result, -0.54)


def test_feed_in_revenue_series():
    flow = _pd.Series([1.0, 2.0, 3.0])
    price = _pd.Series([-0.1, -0.2, -0.3])

    result = _feed_in_revenue(flow, price)

    _check.almost_equal(result, -1.4)


def test_feed_in_revenue_series_other_index():
    """The indices are ignored: the values are matched by position, nothing becomes NaN.

    TODO: this behaviour should be fixed in the future: flow and price should be matched by their time stamps, and
    different indices should be an error.
    """
    flow = _pd.Series([1.0, 2.0, 3.0], index=_pd.date_range("2018-01-01", periods=3, freq="h"))
    price = _pd.Series([-0.1, -0.2, -0.3], index=_pd.date_range("2019-06-01", periods=3, freq="h"))

    result = _feed_in_revenue(flow, price)

    _check.almost_equal(result, -1.4)


def test_feed_in_revenue_length_mismatch_raises():
    flow = _pd.Series([1.0, 2.0, 3.0])
    price = _pd.Series([-0.1, -0.2])

    with _pt.raises(ValueError, match="3 time steps"):
        _feed_in_revenue(flow, price)


def test_feed_in_revenue_empty():
    result = _feed_in_revenue(_pd.Series([], dtype=float), _pd.Series([], dtype=float))

    _check.equal(result, 0.0)


def test_feed_in_revenue_positive_cost_value():
    """A positive price value is a cost (negative feed-in price): the result is positive.

    feed_in_revenue converts nothing: it takes a cost. The sign flip from the feed-in price of the csv file (positive =
    revenue) to a cost happens once, in the reader. This test therefore uses the positive values 0.05 and 0.10 as costs.
    """
    flow = _pd.Series([2.0, 2.0])
    price = _pd.Series([0.05, 0.10])

    result = _feed_in_revenue(flow, price)

    _check.almost_equal(result, 0.30)


def test_feed_in_revenue_inputs_unchanged():
    flow = _pd.Series([1.0, 2.0], index=_pd.date_range("2018-01-01", periods=2, freq="h"))
    price = _pd.Series([-0.1, -0.2], index=_pd.date_range("2018-01-01", periods=2, freq="h"))
    flow_before, price_before = flow.copy(), price.copy()

    _feed_in_revenue(flow, price)

    with _check:
        _pd.testing.assert_series_equal(flow, flow_before)
    with _check:
        _pd.testing.assert_series_equal(price, price_before)


def test_log_error_returns_exception_and_logs(caplog):
    with caplog.at_level(_logging.ERROR):
        error = hlpr.log_error("something is wrong")

    with _check:
        assert type(error) is ValueError
    with _check:
        assert str(error) == "something is wrong"
    with _check:
        assert "something is wrong" in caplog.text


def test_log_error_other_type():
    assert type(hlpr.log_error("missing", FileNotFoundError)) is FileNotFoundError
