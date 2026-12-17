"""Helpers that build small energy networks from the basic CSV example, shared by the constraint and price tests."""
import contextlib as _cl
import logging as _log
import os as _os
import pathlib as _pl
import shutil as _sh
import typing as _tp

import pandas as _pd
import pytest as _pt

import optihood.energy_network as _en
import optihood.entities as _ent
import tests.xls_helpers as _xlsh

_INPUT_CSV_DIR = _xlsh.ROOT_DATA_DIR / "CSVs" / "basic_example_CSVs"

TIME_PERIOD = _pd.date_range("2018-01-02 00:00:00", "2018-01-02 23:00:00", freq="60min")
BUILDING_LABEL = "Building1"


def create_scenario(
        tmp_path: _pl.Path,
        feed_in_limit: _tp.Optional[float],
        with_curtailment_path: bool = True,
        with_pv: bool = True,
        with_feed_in_sink: bool = True,
) -> _pl.Path:
    """
    Copy the basic CSV example and adapt it for the feed-in tests.

    :param tmp_path: temporary folder provided by pytest.
    :param feed_in_limit: value for the column feed_in_limit of the PV, or None to leave out the column.
    :param with_curtailment_path: add an excess sink on electricityProdBus so that PV can be curtailed.
    :param with_pv: keep the PV row in the solar input; False removes it (the building has no PV).
    :param with_feed_in_sink: keep the excess sink (feed-in) on electricityBus; False switches it off.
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
    if not with_pv:
        solar = solar[~is_pv]
    solar.to_csv(solar_file, index=False)

    if not with_feed_in_sink:
        buses_file = scenario_dir / "buses.csv"
        buses = _pd.read_csv(buses_file)
        buses.loc[buses[_ent.CommonLabels.label] == _ent.BusTypes.electricityBus, _ent.BusesLabels.excess] = 0
        buses.to_csv(buses_file, index=False)

    if with_curtailment_path:
        buses_file = scenario_dir / "buses.csv"
        buses = _pd.read_csv(buses_file)
        is_prod_bus = buses[_ent.CommonLabels.label] == _ent.BusTypes.electricityProdBus
        buses.loc[is_prod_bus, _ent.BusesLabels.excess] = 1
        buses.loc[is_prod_bus, _ent.BusesLabels.excess_costs] = 0.0001
        buses.to_csv(buses_file, index=False)

    return scenario_dir


def build_network(scenario_dir: _pl.Path, monkeypatch: _pt.MonkeyPatch,
                  cluster_size: _tp.Optional[dict] = None) -> _en.EnergyNetworkClass:
    """Create an energy network with one building from the scenario folder.

    :param cluster_size: clustering of days, passed on to set_from_csv; None for no clustering.
    """
    # The profile paths in the example CSVs are relative to the examples folder.
    monkeypatch.chdir(_xlsh.EXAMPLE_SCRIPT_DIR)
    network = _en.EnergyNetworkClass(TIME_PERIOD)
    network.set_from_csv(scenario_dir, 1, clusterSize=cluster_size or {}, opt="costs")
    return network


@_cl.contextmanager
def attach_caplog(caplog: _pt.LogCaptureFixture, level: int = _log.WARNING):
    """Capture log records although creating the network resets the logging handlers (oemof define_logging).

    :param caplog: the pytest caplog fixture.
    :param level: minimum level to capture.
    """
    root_logger = _log.getLogger()
    root_logger.addHandler(caplog.handler)
    try:
        with caplog.at_level(level):
            yield
    finally:
        root_logger.removeHandler(caplog.handler)


def write_price_csv(path: _pl.Path, time_index: _pd.DatetimeIndex, prices: _tp.Sequence[float],
                    column: str = _ent.FEED_IN_PRICE_COLUMN) -> _pl.Path:
    """Write a feed-in price file in the documented format (';' delimiter, timestamp %d.%m.%Y %H:%M)."""
    _pd.DataFrame({"timestamp": time_index.strftime("%d.%m.%Y %H:%M"), column: list(prices)}
                  ).to_csv(path, sep=";", index=False)
    return path


def set_excess_costs(scenario_dir: _pl.Path, value, building: int = 1,
                     label: str = _ent.BusTypes.electricityBus) -> None:
    """Set 'excess costs' of a bus in buses.csv; for a price file use its path relative to data/examples."""
    buses_file = scenario_dir / "buses.csv"
    buses = _pd.read_csv(buses_file, dtype={_ent.BusesLabels.excess_costs: object})
    is_bus = (buses[_ent.CommonLabels.label] == label) & (buses[_ent.BusesLabels.building] == building)
    buses.loc[is_bus, _ent.BusesLabels.excess_costs] = value
    buses.to_csv(buses_file, index=False)


def relative_to_examples(path: _pl.Path) -> str:
    """Path as written in the scenario: relative to data/examples, where the network is built."""
    return _os.path.relpath(path, _xlsh.EXAMPLE_SCRIPT_DIR)
