import pathlib as _pl
import unittest as _ut
import pytest as _pt

import logging as _log
import re as _re
import numpy as _np
import pandas as _pd

import optihood.IO.readers as ior
import optihood.IO.writers as wr
import optihood.energy_network as en
import optihood.entities as ent
import tests.xls_helpers as xlsh
from pytest_check import check

_CSV_DIR_PATH = xlsh.ROOT_DATA_DIR / "CSVs" / "basic_example_CSVs"
_input_data_dir = xlsh.ROOT_DATA_DIR / "excels" / "basic_example"
_input_data_path = _input_data_dir / "scenario.xls"


def join_if_multiple(x):
    """Needed to overcome changes when using subsequent IO for tests."""
    if isinstance(x, str):
        x = eval(x)

    if len(x) > 1:
        return ', '.join(x)

    return x[0]


def write_expected_file(nodal_data_with_unique_labels, expected_files_path: _pl.Path) -> None:
    """Helper function to update the expected files."""
    writer = wr.ScenarioFileWriterCSV(_pl.Path("irrelevant"), "individual")
    writer.data = nodal_data_with_unique_labels
    writer._write_scenario_to_file(expected_files_path)


class TestCsvScenarioReader(_ut.TestCase):
    def setUp(self):
        self.maxDiff = None

        network = en.EnergyNetworkClass(None)
        data = _pd.ExcelFile(str(_input_data_path))
        self.expected_nodal_data = network.get_nodal_data_from_Excel(data)
        data.close()

    def test_read(self):
        """Test to ensure new reader produces 'identical' inputs to optihood."""
        csvReader = ior.CsvScenarioReader(_CSV_DIR_PATH)
        nodal_data = csvReader.read_scenario()

        errors = []

        xlsh.check_assertion(self, errors, nodal_data.keys(), self.expected_nodal_data.keys())

        for key, df_current in nodal_data.items():
            # check_dtype=False to simplify comparison between Excel and CSV files.
            xlsh.check_dataframe_assertion(errors, df_current, self.expected_nodal_data[key], check_dtype=False)

        if errors:
            raise ExceptionGroup(f"found {len(errors)} errors", errors)

    def test_get_unique_labels(self):
        """unit test"""
        df = _pd.DataFrame({ent.CommonLabels.label: ["a", "a", "b", "c"],
                            ent.CommonLabels.building: ["1", "2", "1", "1"],
                            })
        results = ior.get_unique_labels(df)
        self.assertListEqual(results, ['a__B001', 'a__B002', 'b__B001', 'c__B001'])

    def test_get_unique_buses(self):
        """unit test"""
        df = _pd.DataFrame({ent.CommonLabels.to: ["a", "a,b", "b,d,e", "c"],
                            ent.CommonLabels.building: ["1", "2", "1", "1"],
                            })
        results = ior.get_unique_buses(df, ent.CommonLabels.to)
        self.assertListEqual(results, [['a__B001'],
                                       ['a__B002', 'b__B002'],
                                       ['b__B001', 'd__B001', 'e__B001'],
                                       ['c__B001']])

    def test_add_unique_label_columns(self):
        """end2end test
        Unfortunately, the reader adds quotes to the entries.
        This leads to very strange behavior in assert_frame_equal:
        At positional index 0, first diff: ['electricityProdBus__B001'] != ['electricityProdBus__B001']
        Thus, this test undoes the work of putting strings in lists, to put them back to a single string again.
        """
        csvReader = ior.CsvScenarioReader(_CSV_DIR_PATH)
        nodal_data = csvReader.read_scenario()

        nodal_data_with_unique_labels = ior.add_unique_label_columns(nodal_data)

        expected_files_path = _pl.Path(__file__).parent / "expected_files" / "without_building_csvs"
        # =================================
        # TODO: Use this to update the expected files.  # pylint: disable=fixme
        # write_expected_file(nodal_data_with_unique_labels, expected_files_path)
        # =================================

        csvReader = ior.CsvScenarioReader(expected_files_path)
        expected_data = csvReader.read_scenario()

        errors = []

        xlsh.check_assertion(self, errors, nodal_data_with_unique_labels.keys(), expected_data.keys())

        for key, df_current in nodal_data_with_unique_labels.items():
            # check_dtype=False to simplify comparison between Excel and CSV files.
            df_expected = expected_data[key]
            from_unique = ent.CommonLabels.from_unique
            if from_unique in df_current.columns:
                df_expected[from_unique] = df_expected[from_unique].apply(join_if_multiple)
                df_current[from_unique] = df_current[from_unique].apply(join_if_multiple)

            to_unique = ent.CommonLabels.to_unique
            if to_unique in df_current.columns:
                df_expected[to_unique] = df_expected[to_unique].apply(join_if_multiple)
                df_current[to_unique] = df_current[to_unique].apply(join_if_multiple)

            connect_unique = ent.CommonLabels.connect_unique
            if connect_unique in df_current.columns:
                df_expected[connect_unique] = df_expected[connect_unique].apply(join_if_multiple)
                df_current[connect_unique] = df_current[connect_unique].apply(join_if_multiple)

            xlsh.check_dataframe_assertion(errors, df_current, df_expected, check_dtype=False)

        if errors:
            raise ExceptionGroup(f"found {len(errors)} errors", errors)

    def test_get_unique_buildings_with_circuits(self):
        """unit test"""
        df = _pd.DataFrame({ent.BuildingModelParameters.Building_Number: [1, 1, 2, 3],
                            ent.BuildingModelParameters.Circuit: [1, 2, 1, 1],
                            })
        results = ior.get_unique_buildings(df)
        self.assertListEqual(results, ['Building_model__B001_C001', 'Building_model__B001_C002',
                                       'Building_model__B002_C001', 'Building_model__B003_C001'])

    def test_get_unique_buildings_without_circuits(self):
        """unit test"""
        df = _pd.DataFrame({ent.BuildingModelParameters.Building_Number: [1, 1, 2, 3],
                            })
        results = ior.get_unique_buildings(df)
        self.assertListEqual(results, ['Building_model__B001', 'Building_model__B001', 'Building_model__B002',
                                       'Building_model__B003'])

    def test_add_unique_label_columns_including_buildings(self):
        """End2end test"""
        csvReader = ior.CsvScenarioReader(_CSV_DIR_PATH)
        nodal_data = csvReader.read_scenario()
        building_df = _pd.DataFrame({ent.BuildingModelParameters.Building_Number: [1, 1, 2, 3],
                                     ent.BuildingModelParameters.Circuit: [1, 2, 1, 1],
                                     })
        nodal_data[ent.NodeKeysOptional.building_model_parameters] = building_df

        nodal_data_with_unique_labels = ior.add_unique_label_columns(nodal_data)

        expected_files_path = _pl.Path(__file__).parent / "expected_files" / "without_building_csvs"

        # =================================
        # TODO: Use this to update the expected files.  # pylint: disable=fixme
        # write_expected_file(nodal_data_with_unique_labels, expected_files_path)
        # =================================

        csvReader = ior.CsvScenarioReader(expected_files_path)
        expected_data = csvReader.read_scenario()

        building_df_expected = building_df.copy()
        building_df_expected[ent.BuildingModelParameters.building_unique] = ['Building_model__B001_C001',
                                                                             'Building_model__B001_C002',
                                                                             'Building_model__B002_C001',
                                                                             'Building_model__B003_C001',
                                                                             ]
        expected_data[ent.NodeKeysOptional.building_model_parameters] = building_df_expected

        errors = []

        xlsh.check_assertion(self, errors, nodal_data_with_unique_labels.keys(), expected_data.keys())

        for key, df_current in nodal_data_with_unique_labels.items():
            # check_dtype=False to simplify comparison between Excel and CSV files.
            df_expected = expected_data[key]
            from_unique = ent.CommonLabels.from_unique
            if from_unique in df_current.columns:
                df_expected[from_unique] = df_expected[from_unique].apply(join_if_multiple)
                df_current[from_unique] = df_current[from_unique].apply(join_if_multiple)

            to_unique = ent.CommonLabels.to_unique
            if to_unique in df_current.columns:
                df_expected[to_unique] = df_expected[to_unique].apply(join_if_multiple)
                df_current[to_unique] = df_current[to_unique].apply(join_if_multiple)

            connect_unique = ent.CommonLabels.connect_unique
            if connect_unique in df_current.columns:
                df_expected[connect_unique] = df_expected[connect_unique].apply(join_if_multiple)
                df_current[connect_unique] = df_current[connect_unique].apply(join_if_multiple)

            xlsh.check_dataframe_assertion(errors, df_current, df_expected, check_dtype=False)

        if errors:
            raise ExceptionGroup(f"found {len(errors)} errors", errors)


class TestProfileAndOtherDataReader:
    def setUp(self):
        self.maxDiff = None

    def test_get_values_from_dataframe(self):
        """unit test"""
        df = _pd.DataFrame({"label": ["thing", "stuff"],
                            "desired_value": [1, 2],
                            })
        results = ior.ProfileAndOtherDataReader().get_values_from_dataframe(df, "stuff", "label",
                                                                            "desired_value", message="Test issue")
        assert results == 2

    def test_get_values_from_dataframe_nan_raises(self, caplog):
        """unit test"""
        df = _pd.DataFrame({"label": ["thing", "stuff"],
                            "desired_value": [1, _np.nan],
                            })
        with caplog.at_level(_log.ERROR):
            with _pt.raises(ValueError):
                ior.ProfileAndOtherDataReader().get_values_from_dataframe(df, "stuff", "label",
                                                                          "desired_value", message="Test issue")
            assert "Value empty in:" in caplog.text

    def test_get_values_from_dataframe_nan_allowed(self):
        """unit test"""
        df = _pd.DataFrame({"label": ["thing", "stuff"],
                            "desired_value": [1, _np.nan],
                            })
        results = ior.ProfileAndOtherDataReader().get_values_from_dataframe(df, "stuff", "label",
                                                                            "desired_value", message="Test issue",
                                                                            nan_allowed=True)
        assert _np.isnan(results)

    def test_get_values_from_dataframe_path(self):
        """unit test"""
        df = _pd.DataFrame({"label": ["thing", "stuff"],
                            "desired_value": [1, "path_to_profile.csv"],
                            })
        results = ior.ProfileAndOtherDataReader().get_values_from_dataframe(df, "stuff", "label",
                                                                            "desired_value", message="Test issue")
        assert results == "path_to_profile.csv"

    def test_get_values_from_dataframe_change_types(self, caplog):
        """unit test"""
        df = _pd.DataFrame({"label": ["thing", "stuff"],
                            "desired_value": [1, True],
                            })

        with caplog.at_level(_log.ERROR):
            with _pt.raises(ValueError):
                ior.ProfileAndOtherDataReader().get_values_from_dataframe(df, "stuff", "label",
                                                                          "desired_value", message="Test issue",
                                                                          desired_instances=(float))
            assert "Corrupt value in:" in caplog.text

    @_pt.mark.manual
    def test_add_weather_profiles(self):
        """Integration test without errors"""
        # TODO: implement test
        ior.ProfileAndOtherDataReader().add_weather_profiles()
        assert False

    def test_add_weather_profiles_raises(self, caplog):
        """unit test"""
        nodal_data = {ent.NodeKeys.profiles: _pd.DataFrame({ent.ProfileLabels.name: [ent.MandatoryProfileTypes.weather],
                                                            ent.ProfileLabels.path: ["no_such_path.no_such_suffix"],
                                                            })}

        with caplog.at_level(_log.ERROR):
            with _pt.raises(FileNotFoundError):
                ior.ProfileAndOtherDataReader().add_weather_profiles(nodal_data, {}, None)
            assert "Error in weather data file path" in caplog.text

    @_pt.mark.manual
    def test_add_electricity_cost(self):
        """Integration test without errors"""
        # TODO: implement test
        ior.ProfileAndOtherDataReader().add_electricity_cost()
        assert False

    def test_add_electricity_cost_raises(self, caplog):
        """unit test"""
        nodal_data = {ent.NodeKeys.commodity_sources: _pd.DataFrame(
            {ent.CommonLabels.label: [ent.CommoditySourceTypes.electricityResource],
             ent.CommoditySourcesLabels.variable_costs: ["no_such_path.no_such_suffix"],
             })}
        with caplog.at_level(_log.ERROR):
            with _pt.raises(FileNotFoundError):
                ior.ProfileAndOtherDataReader().add_electricity_cost(nodal_data, {}, None)
            assert "Error in electricity cost file path" in caplog.text

    @_pt.mark.manual
    def test_add_electricity_impact(self):
        """Integration test without errors"""
        # TODO: implement test
        ior.ProfileAndOtherDataReader().add_electricity_impact()
        assert False

    def test_add_electricity_impact_raises(self, caplog):
        """unit test"""
        nodal_data = {ent.NodeKeys.commodity_sources: _pd.DataFrame(
            {ent.CommonLabels.label: [ent.CommoditySourceTypes.electricityResource],
             ent.CommoditySourcesLabels.CO2_impact: ["no_such_path.no_such_suffix"],
             })}
        with caplog.at_level(_log.ERROR):
            with _pt.raises(FileNotFoundError):
                ior.ProfileAndOtherDataReader().add_electricity_impact(nodal_data, {}, None)
            assert "Error in electricity impact file path" in caplog.text

    @_pt.mark.manual
    def test_cluster_desired_column(self):
        """unit test"""
        # TODO: implement test
        ior.ProfileAndOtherDataReader().cluster_desired_column()
        assert False

    @_pt.mark.manual
    def test_cluster_and_multiply_desired_column(self):
        """unit test"""
        # TODO: implement test
        ior.ProfileAndOtherDataReader().cluster_and_multiply_desired_column()
        assert False

    @_pt.mark.manual
    def test_add_demand_profiles(self):
        """Integration test without errors"""
        # TODO: implement test
        ior.ProfileAndOtherDataReader().add_demand_profiles()
        assert False

    def test_add_demand_profiles_raises(self, caplog):
        """unit test"""
        nodal_data = {ent.NodeKeys.profiles: _pd.DataFrame({ent.ProfileLabels.name: [ent.MandatoryProfileTypes.demand],
                                                            ent.ProfileLabels.path: ["no_such_path.no_such_suffix"],
                                                            })}
        with caplog.at_level(_log.ERROR):
            with _pt.raises(FileNotFoundError):
                ior.ProfileAndOtherDataReader().add_demand_profiles(nodal_data, {}, 1, None)
            assert "Error in the demand profiles path" in caplog.text

    @_pt.mark.manual
    def test_maybe_add_natural_gas(self):
        """Integration test without errors"""
        # TODO: implement test
        ior.ProfileAndOtherDataReader().maybe_add_natural_gas()
        assert False

    def test_add_natural_gas_impact_raises(self, caplog):
        """unit test"""
        nodal_data = {ent.NodeKeys.commodity_sources: _pd.DataFrame(
            {ent.CommonLabels.label: [ent.CommoditySourceTypes.naturalGasResource],
             ent.CommoditySourcesLabels.CO2_impact: ["no_such_path.no_such_suffix"],
             })}

        with caplog.at_level(_log.ERROR):
            with _pt.raises(FileNotFoundError):
                ior.ProfileAndOtherDataReader().add_natural_gas_impact(nodal_data, {}, None)
            assert "Error in natural gas impact file path" in caplog.text

    def test_maybe_add_natural_gas_cost_raises(self, caplog):
        """unit test"""
        nodal_data = {ent.NodeKeys.commodity_sources: _pd.DataFrame(
            {ent.CommonLabels.label: [ent.CommoditySourceTypes.naturalGasResource],
             ent.CommoditySourcesLabels.variable_costs: ["no_such_path.no_such_suffix"],
             })}

        with caplog.at_level(_log.ERROR):
            with _pt.raises(FileNotFoundError):
                ior.ProfileAndOtherDataReader().add_natural_gas_costs(nodal_data, {}, None)
            assert "Error in natural gas cost file path" in caplog.text

    @_pt.mark.manual
    def test_maybe_add_building_model_with_internal_gains(self):
        """Integration test without errors"""
        # TODO: implement test
        ior.ProfileAndOtherDataReader().maybe_add_building_model_with_internal_gains()
        assert False

    def test_add_internal_gains_raises(self, caplog):
        """unit test"""
        nodal_data = {ent.NodeKeys.profiles: _pd.DataFrame(
            {ent.ProfileLabels.name: [ent.NonMandatoryProfileTypes.internal_gains],
             ent.ProfileLabels.path: ["no_such_path.no_such_suffix"],
             })}

        with caplog.at_level(_log.ERROR):
            with _pt.raises(FileNotFoundError):
                ior.ProfileAndOtherDataReader().add_internal_gains(nodal_data, {}, None)
            assert "Error in internal gains file path for the building model." in caplog.text

    def test_add_building_models_raises(self, caplog):
        """unit test"""
        nodal_data = {ent.NodeKeys.profiles: _pd.DataFrame(
            {ent.ProfileLabels.name: [ent.NonMandatoryProfileTypes.building_model_params],
             ent.ProfileLabels.path: ["no_such_path.no_such_suffix"],
             })}

        with caplog.at_level(_log.ERROR):
            with _pt.raises(FileNotFoundError):
                ior.ProfileAndOtherDataReader().add_building_models(nodal_data, {}, None)
            assert "Error in building model parameters file path." in caplog.text

    def test_clip_to_time_index(self):
        """unit test"""
        example_time_steps = _pd.date_range("2018-01-01 00:00:00", "2018-01-01 12:00:00", freq="60min")
        df = _pd.DataFrame(index=example_time_steps)
        reduced_time_steps = _pd.date_range("2018-01-01 00:00:00", "2018-01-01 02:00:00", freq="60min")
        df_result = ior.ProfileAndOtherDataReader().clip_to_time_index(df, reduced_time_steps)
        assert str(df_result.index[-1]) == "2018-01-01 02:00:00"
        assert len(df_result.index) == 3

    def test_maybe_add_cop_profile_single(self):
        """
        Integration test without errors.

        Provided file includes a single COP column.
        """
        input_file_path = _pl.Path(__file__).parent / "input_data" / "cop_001.csv"
        nodal_data = {ent.NodeKeys.transformers: _pd.DataFrame(
            {
                ent.TransformerLabels.label: ent.TransformerTypes.HP,
                ent.TransformerLabels.building: "1",
                ent.HeatPumpCoefficientLabels.COP: str(input_file_path)
            }, index=[0])
        }
        reduced_time_steps = _pd.date_range("2024-01-01 00:00:00", "2024-01-01 02:00:00", freq="60min")
        nodal_data = ior.ProfileAndOtherDataReader().maybe_add_cop_profiles(nodal_data, {}, reduced_time_steps)
        cop_profiles = nodal_data[ent.NonMandatoryProfileTypes.cop_profiles]

        errors = []
        try:
            assert len(cop_profiles.keys()) == 1
        except AssertionError as e:
            errors.append(e)

        try:
            cop_data = cop_profiles["HP__Building1"][ent.HeatPumpCoefficientLabels.COP]
            _ut.TestCase().assertListEqual(
                list(cop_data), [5.97765441224433, 5.97765441224433, 5.97765441224433, 6.00327294119265,
                                 6.0353353379665, 6.06154660728058, 6.08089925801413]
            )
        except Exception as e:
            errors.append(e)

        if errors:
            raise ExceptionGroup(f"Found {len(errors)} issues: ", errors)

    def test_maybe_add_cop_profiles_raises(self, caplog):
        """Unit test"""
        nodal_data = {ent.NodeKeys.transformers: _pd.DataFrame(
            {
                ent.TransformerLabels.label: ent.TransformerTypes.HP,
                ent.TransformerLabels.building: "1",
                ent.HeatPumpCoefficientLabels.COP: "no_such_file"
            }, index=[0])}

        with caplog.at_level(_log.ERROR):
            with _pt.raises(FileNotFoundError):
                ior.ProfileAndOtherDataReader().maybe_add_cop_profiles(nodal_data, {}, None)
            assert "Error in COP profile file path:" in caplog.text

    # ---- time-varying feed-in price (excess costs holds a file path) ----

    @staticmethod
    def _price_time_index(steps: int = 4) -> _pd.DatetimeIndex:
        """Network time index: the simulated steps plus the inferred last point."""
        return _pd.date_range("2018-01-01 00:00", periods=steps + 1, freq="h")

    @staticmethod
    def _write_price_file(path, timestamps, prices, column=ent.FEED_IN_PRICE_COLUMN):
        """Write a price file in the documented format."""
        _pd.DataFrame({"timestamp": _pd.DatetimeIndex(timestamps).strftime("%d.%m.%Y %H:%M"), column: prices}
                      ).to_csv(path, sep=";", index=False)

    @staticmethod
    def _buses(rows) -> dict:
        """nodal data with a buses sheet; rows are (label, building, excess, excess costs)."""
        return {ent.NodeKeys.buses: _pd.DataFrame(
            rows, columns=[ent.BusesLabels.label, ent.BusesLabels.building, ent.BusesLabels.excess,
                           ent.BusesLabels.excess_costs])}

    def test_add_feed_in_price_reads_series(self, tmp_path):
        """unit test: price becomes cost (sign flipped), indexed by the simulated steps only"""
        time_index = self._price_time_index()
        path = tmp_path / "price.csv"
        self._write_price_file(path, time_index[:-1], [0.1, 0.2, 0.3, 0.4])
        nodal = self._buses([("electricityBus", 1, 1, str(path)), ("electricityBus", 2, 1, -0.09)])

        result = ior.ProfileAndOtherDataReader().add_feed_in_price(nodal, {}, time_index)

        series = result[ent.NodesDataKeys.feed_in_price]
        with check:
            assert list(series) == [1]
        with check:
            assert series[1].tolist() == [-0.1, -0.2, -0.3, -0.4]
        with check:
            assert series[1].index.equals(time_index[:-1])

    def test_add_feed_in_price_without_path_gives_empty_dict(self):
        """unit test: numbers keep working, key is always present"""
        nodal = self._buses([("electricityBus", 1, 1, -0.09), ("gridBus", 1, 0, 0)])
        result = ior.ProfileAndOtherDataReader().add_feed_in_price(nodal, {}, self._price_time_index())
        assert result[ent.NodesDataKeys.feed_in_price] == {}

    def test_add_feed_in_price_numeric_text_is_no_path(self):
        """unit test: a number stored as text is not a path"""
        nodal = self._buses([("electricityBus", 1, 1, "-0.09")])
        result = ior.ProfileAndOtherDataReader().add_feed_in_price(nodal, {}, self._price_time_index())
        assert result[ent.NodesDataKeys.feed_in_price] == {}

    def test_add_feed_in_price_drops_rows_outside_period(self, tmp_path):
        """unit test: rows before and after the simulated period are ignored"""
        time_index = self._price_time_index()
        path = tmp_path / "price.csv"
        self._write_price_file(path, _pd.date_range("2017-12-31 22:00", periods=10, freq="h"), list(range(10)))
        nodal = self._buses([("electricityBus", 1, 1, str(path))])
        result = ior.ProfileAndOtherDataReader().add_feed_in_price(nodal, {}, time_index)
        assert result[ent.NodesDataKeys.feed_in_price][1].tolist() == [-2.0, -3.0, -4.0, -5.0]

    def test_add_feed_in_price_missing_file_raises(self, caplog, tmp_path):
        """unit test"""
        nodal = self._buses([("electricityBus", 1, 1, str(tmp_path / "no_such_file.csv"))])
        with caplog.at_level(_log.ERROR):
            with _pt.raises(FileNotFoundError):
                ior.ProfileAndOtherDataReader().add_feed_in_price(nodal, {}, self._price_time_index())
            assert "Error in feed-in price file path" in caplog.text

    def test_add_feed_in_price_missing_column_raises(self, caplog, tmp_path):
        """unit test: the message lists the columns found"""
        time_index = self._price_time_index()
        path = tmp_path / "price.csv"
        self._write_price_file(path, time_index[:-1], [1, 2, 3, 4], column="other column")
        nodal = self._buses([("electricityBus", 1, 1, str(path))])
        with caplog.at_level(_log.ERROR):
            with _pt.raises(ExceptionGroup) as error:
                ior.ProfileAndOtherDataReader().add_feed_in_price(nodal, {}, time_index)
            assert error.group_contains(ValueError, match="other column")
            assert ent.FEED_IN_PRICE_COLUMN in caplog.text

    def test_add_feed_in_price_duplicate_timestamp_raises(self, tmp_path):
        """unit test"""
        time_index = self._price_time_index()
        path = tmp_path / "price.csv"
        self._write_price_file(path, list(time_index[:-1]) + [time_index[1]], [1, 2, 3, 4, 5])
        nodal = self._buses([("electricityBus", 1, 1, str(path))])
        with _pt.raises(ExceptionGroup) as error:
            ior.ProfileAndOtherDataReader().add_feed_in_price(nodal, {}, time_index)
        assert error.group_contains(ValueError, match=f"duplicates were found, e.g. the timestamp {time_index[1]}")

    def test_add_feed_in_price_missing_step_raises(self, tmp_path):
        """unit test: message names the file, the first missing step and the count"""
        time_index = self._price_time_index()
        path = tmp_path / "price.csv"
        self._write_price_file(path, [time_index[0], time_index[3]], [1, 2])
        nodal = self._buses([("electricityBus", 1, 1, str(path))])
        with _pt.raises(ExceptionGroup) as error:
            ior.ProfileAndOtherDataReader().add_feed_in_price(nodal, {}, time_index)
        with check:
            assert error.group_contains(ValueError, match=_re.escape(str(path)))
        with check:
            assert error.group_contains(ValueError, match=_re.escape("2 simulated time step(s)"))
        with check:
            assert error.group_contains(ValueError, match=_re.escape(str(time_index[1])))

    def test_add_feed_in_price_file_may_end_at_last_simulated_step(self, tmp_path):
        """unit test: boundary, the file ends at the last simulated step

        The network time index has one extra point after the last simulated step (oemof infers the end of the last
        interval). That point is not simulated, so the file needs no row for it.
        """
        time_index = self._price_time_index(steps=1)
        path = tmp_path / "price.csv"
        self._write_price_file(path, time_index[:-1], [0.5])
        nodal = self._buses([("electricityBus", 1, 1, str(path))])
        result = ior.ProfileAndOtherDataReader().add_feed_in_price(nodal, {}, time_index)
        assert result[ent.NodesDataKeys.feed_in_price][1].tolist() == [-0.5]

    def test_add_feed_in_price_empty_or_text_price_raises(self, tmp_path):
        """unit test"""
        time_index = self._price_time_index()
        empty = tmp_path / "empty.csv"
        self._write_price_file(empty, time_index[:-1], [1, None, 3, 4])
        text = tmp_path / "text.csv"
        self._write_price_file(text, time_index[:-1], [1, "abc", 3, 4])
        for path in (empty, text):
            nodal = self._buses([("electricityBus", 1, 1, str(path))])
            with _pt.raises(ExceptionGroup):
                ior.ProfileAndOtherDataReader().add_feed_in_price(nodal, {}, time_index)

    def test_add_feed_in_price_collects_all_problems(self, tmp_path):
        """unit test: a duplicate, a missing step and an empty price are reported together"""
        time_index = self._price_time_index(steps=6)
        path = tmp_path / "price.csv"
        steps = [time_index[0], time_index[0], time_index[1], time_index[2], time_index[4], time_index[5]]
        self._write_price_file(path, steps, [1, 1, None, 3, 5, 6])
        nodal = self._buses([("electricityBus", 1, 1, str(path))])
        with _pt.raises(ExceptionGroup) as error:
            ior.ProfileAndOtherDataReader().add_feed_in_price(nodal, {}, time_index)
        with check:
            assert len(error.value.exceptions) == 3
        with check:
            assert error.group_contains(ValueError, match="duplicates were found")
        with check:
            assert error.group_contains(ValueError, match="1 simulated time step")
        with check:
            assert error.group_contains(ValueError, match="price is empty")

    def test_add_feed_in_price_other_bus_raises(self, caplog):
        """unit test: names the bus and the building"""
        nodal = self._buses([("gridBus", 2, 1, "price.csv")])
        with caplog.at_level(_log.ERROR):
            with _pt.raises(ValueError, match="gridBus.*building 2"):
                ior.ProfileAndOtherDataReader().add_feed_in_price(nodal, {}, self._price_time_index())
            assert "gridBus" in caplog.text

    def test_add_feed_in_price_without_excess_is_read(self, tmp_path):
        """unit test: 'excess' is not checked; the price is read and validated, the sink decides if it is used"""
        time_index = self._price_time_index()
        path = tmp_path / "price.csv"
        self._write_price_file(path, time_index[:-1], [0.1, 0.2, 0.3, 0.4])
        nodal = self._buses([("electricityBus", 1, 0, str(path))])
        result = ior.ProfileAndOtherDataReader().add_feed_in_price(nodal, {}, time_index)
        assert result[ent.NodesDataKeys.feed_in_price][1].tolist() == [-0.1, -0.2, -0.3, -0.4]

    def test_add_feed_in_price_with_clustering_raises_before_reading(self):
        """unit test: file does not exist, but the clustering error comes first"""
        nodal = self._buses([("electricityBus", 1, 1, "no_such_file.csv")])
        with _pt.raises(ValueError, match="clustering"):
            ior.ProfileAndOtherDataReader().add_feed_in_price(nodal, {"2018-01-01": 3}, self._price_time_index())

    def test_add_feed_in_price_number_with_clustering_unchanged(self):
        """unit test"""
        nodal = self._buses([("electricityBus", 1, 1, -0.09)])
        result = ior.ProfileAndOtherDataReader().add_feed_in_price(nodal, {"2018-01-01": 3}, self._price_time_index())
        assert result[ent.NodesDataKeys.feed_in_price] == {}
