import logging as _log
import pathlib as _pl
import shutil as _sh
import typing as _tp

import oemof.solph as _solph
import pandas as _pd
import pytest as _pt
from pyomo import environ as _pyo
from pytest_check import check as _check

import optihood as _oh
import optihood.constraints as _con
import optihood.energy_network as _en
import optihood.entities as _ent

_PACKAGE_DIR = _pl.Path(_oh.__file__).resolve().parent
_INPUT_CSV_DIR = _PACKAGE_DIR / ".." / "data" / "CSVs" / "basic_example_CSVs"
# The profile paths in the example CSVs are relative to the examples folder.
_EXAMPLES_DIR = _PACKAGE_DIR / ".." / "data" / "examples"

_TIME_PERIOD = _pd.date_range("2018-01-02 00:00:00", "2018-01-02 23:00:00", freq="60min")
_BUILDING_LABEL = "Building1"
_SOLVER = "gurobi"


def _create_scenario(
        tmp_path: _pl.Path,
        feed_in_limit: _tp.Optional[float],
        with_curtailment_path: bool = True,
) -> _pl.Path:
    """
    Copy the basic CSV example and adapt it for the feed-in limit tests.

    :param tmp_path: temporary folder provided by pytest.
    :param feed_in_limit: value for the column feed_in_limit of the PV, or None to leave out the column.
    :param with_curtailment_path: add an excess sink on electricityProdBus so that PV can be curtailed.
    :return: path to the adapted scenario folder.
    """
    scenario_dir = tmp_path / "scenario"
    _sh.copytree(_INPUT_CSV_DIR, scenario_dir)

    # Keep building 1 only, to keep the model small.
    for csv_file in scenario_dir.glob("*.csv"):
        df = _pd.read_csv(csv_file)
        if _ent.CommonLabels.building in df.columns:
            df[df[_ent.CommonLabels.building] == 1].to_csv(csv_file, index=False)

    solar_file = scenario_dir / "solar.csv"
    solar = _pd.read_csv(solar_file)
    is_pv = solar[_ent.CommonLabels.label] == _ent.SolarTypes.pv
    # Make PV cheap, so that the optimizer builds it even in January and the limit is reached.
    solar.loc[is_pv, _ent.SolarLabels.invest_base] = 0
    solar.loc[is_pv, _ent.SolarLabels.invest_cap] = 1
    if feed_in_limit is not None:
        solar[_ent.SolarLabels.feed_in_limit] = float("nan")
        solar.loc[is_pv, _ent.SolarLabels.feed_in_limit] = feed_in_limit
    solar.to_csv(solar_file, index=False)

    if with_curtailment_path:
        buses_file = scenario_dir / "buses.csv"
        buses = _pd.read_csv(buses_file)
        is_prod_bus = buses[_ent.CommonLabels.label] == _ent.BusTypes.electricityProdBus
        buses.loc[is_prod_bus, _ent.BusesLabels.excess] = 1
        buses.loc[is_prod_bus, _ent.BusesLabels.excess_costs] = 0.0001
        buses.to_csv(buses_file, index=False)

    return scenario_dir


def _build_network(scenario_dir: _pl.Path, monkeypatch: _pt.MonkeyPatch) -> _en.EnergyNetworkClass:
    """Create an energy network with one building from the scenario folder."""
    monkeypatch.chdir(_EXAMPLES_DIR)
    network = _en.EnergyNetworkClass(_TIME_PERIOD)
    network.set_from_csv(scenario_dir, 1, opt="costs")
    return network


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
    # Creating the network resets the logging handlers (oemof define_logging), so attach caplog again.
    root_logger = _log.getLogger()
    root_logger.addHandler(caplog.handler)

    try:
        with caplog.at_level(_log.WARNING):
            _con.grid_feed_in_limit_constraint(om, 1)
    finally:
        root_logger.removeHandler(caplog.handler)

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