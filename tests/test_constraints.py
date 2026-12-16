
import oemof.solph as _solph
import pytest as _pt
from pyomo import environ as _pyo
from pytest_check import check as _check

import optihood.constraints as _con
import optihood.entities as _ent
import tests.scenario_helpers as _sch
import tests.xls_helpers as _xlsh

_SOLVER = _xlsh.TEST_SOLVER
_BUILDING_LABEL = _sch.BUILDING_LABEL
_TIME_PERIOD = _sch.TIME_PERIOD
_create_scenario = _sch.create_scenario
_build_network = _sch.build_network


def test_constraint_added_for_every_time_step(tmp_path, monkeypatch):
    scenario_dir = _create_scenario(tmp_path, feed_in_limit=0.6)
    om = _solph.Model(_build_network(scenario_dir, monkeypatch))

    om = _con.grid_feed_in_limit_constraint(om, 1)

    constraint = getattr(om, f"feed_in_limit_{_BUILDING_LABEL}")
    _check.equal(len(constraint), len(_TIME_PERIOD))


def test_no_constraint_without_feed_in_limit(tmp_path, monkeypatch):
    scenario_dir = _create_scenario(tmp_path, feed_in_limit=None)
    om = _solph.Model(_build_network(scenario_dir, monkeypatch))

    om = _con.grid_feed_in_limit_constraint(om, 1)

    _check.is_false(hasattr(om, f"feed_in_limit_{_BUILDING_LABEL}"))


def test_invalid_feed_in_limit_raises(tmp_path, monkeypatch):
    scenario_dir = _create_scenario(tmp_path, feed_in_limit=1.5)
    om = _solph.Model(_build_network(scenario_dir, monkeypatch))

    with _pt.raises(ValueError, match="feed_in_limit"):
        _con.grid_feed_in_limit_constraint(om, 1)


def test_warning_without_curtailment_path(tmp_path, monkeypatch, caplog):
    scenario_dir = _create_scenario(tmp_path, feed_in_limit=0.6, with_curtailment_path=False)
    om = _solph.Model(_build_network(scenario_dir, monkeypatch))
    with _sch.attach_caplog(caplog):
        _con.grid_feed_in_limit_constraint(om, 1)

    _check.is_in("no excess sink", caplog.text)
    _check.is_true(hasattr(om, f"feed_in_limit_{_BUILDING_LABEL}"))


def test_feed_in_stays_below_limit(tmp_path, monkeypatch):
    """Solves the model: feed-in never exceeds the limit, and the PV peaks above it are curtailed."""
    feed_in_limit = 0.05
    scenario_dir = _create_scenario(tmp_path, feed_in_limit=feed_in_limit)
    network = _build_network(scenario_dir, monkeypatch)

    network.optimize(numberOfBuildings=1, solver=_SOLVER, options={_SOLVER: {}},
                     optConstraints=["pv_feed_in_limit"])

    om = network._optimizationModel
    feed_in_flow = _con._find_feed_in_flow(om, _BUILDING_LABEL)
    pv_flow = _con._find_pv_flow(om, _BUILDING_LABEL)
    curtailment_sink = f"{_ent.BusesLabels.excess}{_ent.BusTypes.electricityProdBus}__{_BUILDING_LABEL}"
    curtailment_flow = next((i, o) for i, o in om.flows if o.label == curtailment_sink)

    pv_capacity = _pyo.value(om.InvestmentFlowBlock.invest[pv_flow])
    max_feed_in = max(_pyo.value(om.flow[feed_in_flow[0], feed_in_flow[1], t]) for t in om.TIMESTEPS)
    curtailed = sum(_pyo.value(om.flow[curtailment_flow[0], curtailment_flow[1], t]) for t in om.TIMESTEPS)

    _check.greater(pv_capacity, 0)
    _check.less_equal(max_feed_in, feed_in_limit * pv_capacity + 1e-6)
    _check.greater(curtailed, 0)