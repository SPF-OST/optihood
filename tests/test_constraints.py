
import logging as _log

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


def _records(caplog, level: int) -> list:
    """Messages of the log records with exactly this level."""
    return [r.getMessage() for r in caplog.records if r.levelno == level]


def test_no_constraint_without_feed_in_limit(tmp_path, monkeypatch, caplog):
    scenario_dir = _create_scenario(tmp_path, feed_in_limit=None)
    om = _solph.Model(_build_network(scenario_dir, monkeypatch))
    with _sch.attach_caplog(caplog):
        _con.grid_feed_in_limit_constraint(om, 1)

    _check.is_false(hasattr(om, f"feed_in_limit_{_BUILDING_LABEL}"))
    errors = _records(caplog, _log.ERROR)
    _check.equal(len(errors), 1)
    _check.is_in(f"No feed_in_limit found for {_BUILDING_LABEL}", errors[0])
    _check.is_false(any("no PV found" in e for e in errors))


@_pt.mark.parametrize("feed_in_limit", [0, -0.2, 1.5])
def test_invalid_feed_in_limit_raises(tmp_path, monkeypatch, feed_in_limit):
    """The limit must be in (0, 1]: 0 and negative values are as invalid as values above 1."""
    scenario_dir = _create_scenario(tmp_path, feed_in_limit=feed_in_limit)
    om = _solph.Model(_build_network(scenario_dir, monkeypatch))

    with _pt.raises(ValueError, match="feed_in_limit"):
        _con.grid_feed_in_limit_constraint(om, 1)


def test_feed_in_limit_of_one_is_valid(tmp_path, monkeypatch):
    """Boundary: 1 (feed in up to the installed capacity) is the upper end of (0, 1]."""
    scenario_dir = _create_scenario(tmp_path, feed_in_limit=1)
    om = _solph.Model(_build_network(scenario_dir, monkeypatch))

    om = _con.grid_feed_in_limit_constraint(om, 1)

    _check.is_true(hasattr(om, f"feed_in_limit_{_BUILDING_LABEL}"))


def test_success_is_logged_for_the_building(tmp_path, monkeypatch, caplog):
    scenario_dir = _create_scenario(tmp_path, feed_in_limit=0.6)
    om = _solph.Model(_build_network(scenario_dir, monkeypatch))
    with _sch.attach_caplog(caplog, _log.INFO):
        _con.grid_feed_in_limit_constraint(om, 1)

    infos = _records(caplog, _log.INFO)
    _check.equal(
        [i for i in infos if "pv_feed_in_limit successfully added" in i],
        [f"Optional constraint pv_feed_in_limit successfully added to the optimization model for {_BUILDING_LABEL}"],
    )
    _check.equal(_records(caplog, _log.ERROR), [])


def test_no_pv_logs_error_and_adds_no_constraint(tmp_path, monkeypatch, caplog):
    scenario_dir = _create_scenario(tmp_path, feed_in_limit=0.6, with_pv=False)
    om = _solph.Model(_build_network(scenario_dir, monkeypatch))
    with _sch.attach_caplog(caplog):
        _con.grid_feed_in_limit_constraint(om, 1)

    _check.is_false(hasattr(om, f"feed_in_limit_{_BUILDING_LABEL}"))
    _check.equal(_records(caplog, _log.ERROR), ["Optional constraint pv_feed_in_limit selected and no PV found."])


def test_building_without_pv_is_skipped_when_another_building_has_one(tmp_path, monkeypatch, caplog):
    """Asked for two buildings, but only Building1 exists: Building1 is limited and nothing is reported as an error."""
    scenario_dir = _create_scenario(tmp_path, feed_in_limit=0.6)
    om = _solph.Model(_build_network(scenario_dir, monkeypatch))
    with _sch.attach_caplog(caplog):
        _con.grid_feed_in_limit_constraint(om, 2)

    _check.is_true(hasattr(om, f"feed_in_limit_{_BUILDING_LABEL}"))
    _check.is_false(hasattr(om, "feed_in_limit_Building2"))
    _check.equal(_records(caplog, _log.ERROR), [])


def test_no_feed_in_flow_warns_and_adds_no_constraint(tmp_path, monkeypatch, caplog):
    """Excess switched off on electricityBus: there is no feed-in flow to limit."""
    scenario_dir = _create_scenario(tmp_path, feed_in_limit=0.6, with_feed_in_sink=False)
    om = _solph.Model(_build_network(scenario_dir, monkeypatch))
    with _sch.attach_caplog(caplog):
        _con.grid_feed_in_limit_constraint(om, 1)

    _check.is_false(hasattr(om, f"feed_in_limit_{_BUILDING_LABEL}"))
    warnings = _records(caplog, _log.WARNING)
    _check.equal(len(warnings), 1)
    _check.is_in(f"No feed-in flow found for {_BUILDING_LABEL}", warnings[0])
    _check.equal(_records(caplog, _log.ERROR), [])


def test_warning_without_curtailment_path(tmp_path, monkeypatch, caplog):
    scenario_dir = _create_scenario(tmp_path, feed_in_limit=0.6, with_curtailment_path=False)
    om = _solph.Model(_build_network(scenario_dir, monkeypatch))
    with _sch.attach_caplog(caplog):
        _con.grid_feed_in_limit_constraint(om, 1)

    _check.is_in("no excess sink", caplog.text)
    _check.is_true(hasattr(om, f"feed_in_limit_{_BUILDING_LABEL}"))


def test_feed_in_stays_below_limit(tmp_path, monkeypatch, caplog):
    """Solves the model: feed-in never exceeds the limit, and the PV peaks above it are curtailed.

    The success of the constraint is logged once, by the constraint itself (not again by the energy network)."""
    feed_in_limit = 0.05
    scenario_dir = _create_scenario(tmp_path, feed_in_limit=feed_in_limit)
    network = _build_network(scenario_dir, monkeypatch)

    with _sch.attach_caplog(caplog, _log.INFO):
        network.optimize(numberOfBuildings=1, solver=_SOLVER, options={_SOLVER: {}},
                         optConstraints=["pv_feed_in_limit"])

    success_messages = [i for i in _records(caplog, _log.INFO) if "pv_feed_in_limit successfully added" in i]
    _check.equal(len(success_messages), 1)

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