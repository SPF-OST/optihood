"""Tests for the time-varying feed-in price (a price file path in 'excess costs' of the electricityBus)."""
import oemof.solph as _solph
import pandas as _pd
import pytest as _pt
from pytest_check import check as _check

import optihood.energy_network as _en
import optihood.entities as _ent
import tests.scenario_helpers as _sch
import tests.xls_helpers as _xlsh

_SOLVER = _xlsh.TEST_SOLVER
_ELECTRICITY_BUS = f"{_ent.BusTypes.electricityBus}__{_sch.BUILDING_LABEL}"
_EXCESS_SINK = f"excess{_ELECTRICITY_BUS}"
_SIMULATED_STEPS = _sch.TIME_PERIOD
# the network time index has one inferred point after the last simulated step
_NETWORK_TIME_INDEX = _pd.date_range(_SIMULATED_STEPS[0], periods=len(_SIMULATED_STEPS) + 1, freq="60min")
_PRICES = [round(0.05 + 0.01 * (t % 6), 2) for t in range(len(_SIMULATED_STEPS))]


def _scenario_with_price_file(tmp_path, prices=None, feed_in_limit=None):
    """Scenario whose electricityBus 'excess costs' holds the path of a generated price file."""
    scenario_dir = _sch.create_scenario(tmp_path, feed_in_limit=feed_in_limit)
    price_file = _sch.write_price_csv(tmp_path / "price.csv", _SIMULATED_STEPS, _PRICES if prices is None else prices)
    _sch.set_excess_costs(scenario_dir, _sch.relative_to_examples(price_file))
    return scenario_dir


def _excess_sink_costs(network) -> list:
    """The variable costs of the flow into the electricityBus excess sink."""
    sink = next(n for n in network.nodes if n.label == _EXCESS_SINK)
    costs = next(iter(sink.inputs.values())).variable_costs
    if isinstance(costs, _pd.Series):  # a Series has a time-stamp index; [t] would look up by position
        return costs.tolist()
    return [costs[t] for t in range(len(_SIMULATED_STEPS))]


def _cost_param(network, label):
    """Entry of the network's cost parameters (private attribute)."""
    return network._EnergyNetworkClass__costParam[label]


def _feed_in_flow(network) -> _pd.Series:
    """Solved flow from the electricityBus into its excess sink."""
    node_results = _solph.views.node(network._optimizationResults, _ELECTRICITY_BUS)
    return node_results["sequences"][(_ELECTRICITY_BUS, _EXCESS_SINK), "flow"]


def test_network_with_price_csv_builds(tmp_path, monkeypatch):
    network = _sch.build_network(_scenario_with_price_file(tmp_path), monkeypatch)

    _check.equal(_excess_sink_costs(network)[:len(_PRICES)], _pt.approx([-p for p in _PRICES]))


def test_add_bus_sets_cost_param_series(tmp_path, monkeypatch):
    network = _sch.build_network(_scenario_with_price_file(tmp_path), monkeypatch)

    cost_param = _cost_param(network, _EXCESS_SINK)
    _check.is_instance(cost_param, _pd.Series)
    _check.equal(cost_param.tolist(), _pt.approx([-p for p in _PRICES]))


def test_add_bus_env_mode_ignores_price_for_sink(tmp_path, monkeypatch):
    scenario_dir = _scenario_with_price_file(tmp_path)
    monkeypatch.chdir(_xlsh.EXAMPLE_SCRIPT_DIR)
    network = _en.EnergyNetworkClass(_SIMULATED_STEPS)
    network.set_from_csv(scenario_dir, 1, opt="env")

    _check.equal(set(_excess_sink_costs(network)), {0})
    _check.is_instance(_cost_param(network, _EXCESS_SINK), _pd.Series)


def test_add_bus_with_number_in_excess_costs_keeps_constant_cost(tmp_path, monkeypatch):
    scenario_dir = _sch.create_scenario(tmp_path, feed_in_limit=None)
    network = _sch.build_network(scenario_dir, monkeypatch)

    _check.equal(_cost_param(network, _EXCESS_SINK), -0.09)
    _check.equal(set(_excess_sink_costs(network)), {-0.09})


def test_price_csv_with_clustering_raises(tmp_path, monkeypatch):
    # TODO: a time-varying feed-in price is not supported with clustering yet. When clustering is supported, replace
    #  this test by tests of the supported behaviour.
    scenario_dir = _scenario_with_price_file(tmp_path)

    with _pt.raises(ValueError, match="clustering"):
        _sch.build_network(scenario_dir, monkeypatch, cluster_size={"2018-01-02": 3})


def test_invalid_csv_stops_network_creation(tmp_path, monkeypatch):
    scenario_dir = _scenario_with_price_file(tmp_path, prices=_PRICES)
    # a file with a missing time step
    short_file = tmp_path / "short.csv"
    _sch.write_price_csv(short_file, _SIMULATED_STEPS[:-1], _PRICES[:-1])
    _sch.set_excess_costs(scenario_dir, _sch.relative_to_examples(short_file))

    with _pt.raises(ExceptionGroup) as error:
        _sch.build_network(scenario_dir, monkeypatch)
    _check.is_true(error.group_contains(ValueError, match="missing"))


def test_excess_off_with_price_csv_builds_without_sink(tmp_path, monkeypatch):
    """The excess flag decides if the price is used: without excess there is no sink and no error."""
    scenario_dir = _scenario_with_price_file(tmp_path)
    buses_file = scenario_dir / "buses.csv"
    buses = _pd.read_csv(buses_file, dtype={_ent.BusesLabels.excess_costs: object})
    buses.loc[buses[_ent.CommonLabels.label] == _ent.BusTypes.electricityBus, _ent.BusesLabels.excess] = 0
    buses.to_csv(buses_file, index=False)

    network = _sch.build_network(scenario_dir, monkeypatch)

    _check.is_false(any(n.label == _EXCESS_SINK for n in network.nodes))


def test_solved_feed_in_revenue_equals_sum_flow_times_price(tmp_path, monkeypatch):
    """End-to-end: the reported feed-in cost is the sum over time of flow times price (negative = revenue)."""
    network = _sch.build_network(_scenario_with_price_file(tmp_path), monkeypatch)

    network.optimize(numberOfBuildings=1, solver=_SOLVER, options={_SOLVER: {}})

    flow = _feed_in_flow(network).to_numpy()
    expected = -float(sum(f * p for f, p in zip(flow, _PRICES)))
    _check.greater(flow.sum(), 0)
    _check.almost_equal(network.calculate_costs()[1], expected, abs=1e-6)


def test_solved_with_price_csv_and_feed_in_limit(tmp_path, monkeypatch):
    """End-to-end: price file and the PV feed-in limit work together."""
    network = _sch.build_network(_scenario_with_price_file(tmp_path, feed_in_limit=0.05), monkeypatch)

    network.optimize(numberOfBuildings=1, solver=_SOLVER, options={_SOLVER: {}},
                     optConstraints=["pv_feed_in_limit"])

    flow = _feed_in_flow(network).to_numpy()
    # TODO: this calculation is repeated from test_solved_feed_in_revenue_equals_sum_flow_times_price. If another test
    #  needs it, turn it into a helper.
    expected = -float(sum(f * p for f, p in zip(flow, _PRICES)))
    _check.almost_equal(network.calculate_costs()[1], expected, abs=1e-6)


def test_solved_number_matches_constant_series(tmp_path, monkeypatch):
    """End-to-end: a constant price file gives the same feed-in cost as the same number."""
    number_dir = _sch.create_scenario(tmp_path / "number", feed_in_limit=None)
    (tmp_path / "series").mkdir()
    series_dir = _scenario_with_price_file(tmp_path / "series", prices=[0.09] * len(_SIMULATED_STEPS))

    costs = []
    for scenario_dir in (number_dir, series_dir):
        network = _sch.build_network(scenario_dir, monkeypatch)
        network.optimize(numberOfBuildings=1, solver=_SOLVER, options={_SOLVER: {}})
        costs.append(network.calculate_costs()[1])

    _check.almost_equal(costs[0], costs[1], abs=1e-6)


def _curtailment_flow(network) -> _pd.Series:
    """Solved flow from the electricityProdBus into its curtailment sink (PV that is not used or fed in)."""
    prod_bus = f"{_ent.BusTypes.electricityProdBus}__{_sch.BUILDING_LABEL}"
    curtailment_sink = f"excess{prod_bus}"
    node_results = _solph.views.node(network._optimizationResults, prod_bus)
    return node_results["sequences"][(prod_bus, curtailment_sink), "flow"]


def test_solved_pv_is_curtailed_when_price_is_negative(tmp_path, monkeypatch):
    """End-to-end: in hours with a negative price (feeding in costs money) PV goes to the curtailment sink, not to
    the grid; in the other hours the PV is fed in as usual."""
    negative_hours = [12, 13]
    prices = [-0.05 if t in negative_hours else 0.10 for t in range(len(_SIMULATED_STEPS))]
    network = _sch.build_network(_scenario_with_price_file(tmp_path, prices=prices), monkeypatch)

    network.optimize(numberOfBuildings=1, solver=_SOLVER, options={_SOLVER: {}})

    is_negative = _pd.Series([t in negative_hours for t in range(len(_SIMULATED_STEPS))])
    feed_in = _feed_in_flow(network).reset_index(drop=True)
    curtailed = _curtailment_flow(network).reset_index(drop=True)
    with _check:
        assert feed_in[is_negative].sum() == _pt.approx(0, abs=1e-6)
    with _check:
        assert curtailed[is_negative].sum() > 0
    with _check:
        assert feed_in[~is_negative].sum() > 0
