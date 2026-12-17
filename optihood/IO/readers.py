import configparser as _cp
import dataclasses as _dc
import datetime as _dt
import logging as _log
import os as _os
import pathlib as _pl
import typing as _tp

import numpy as _np
import pandas as _pd

import optihood.entities as ent
import optihood._helpers as hlpr


# TODO: extract other stuff from set_using_nodal_data.
# TODO: make excelReader
# TODO: make ConfigConverter and have CsvReader and CsvWriter be standalone.
#       ConfigConverter. read, .convert, .write_to_csv, .write_to_excel.
# TODO: merge ProfileAndOtherDataReader into other readers though:
#       - Inheritance.
#       - Structure
#         CsvScenarioReader = ScenarioReaderAbstract(reader=CsvReader,
#                             ProfileAndOtherDataReader=ProfileAndOtherDataReader)


@_dc.dataclass
class CsvReader:
    """ use_function is currently implemented to deal with deprecation of a pandas feature
    (_pd.to_numeric, errors="ignore").
    This can be set to 'current' or 'future'.
    """

    dir_path: _pl.Path

    def read(self, file_name: str) -> _pd.DataFrame:
        # read_csv does not have as strong a parser as ExcelFile.parse.
        # One issue the following addresses, is the "nr as string" outputs.

        df = _pd.read_csv(self.dir_path / file_name)
        [self.make_nrs_numeric(df, column) for column in df.columns]

        return df

    @staticmethod
    def safe_to_numeric(value):
        # Suggested by pandas developers
        # https://github.com/pandas-dev/pandas/issues/59221#issuecomment-2755021659
        try:
            return _pd.to_numeric(value)
        except (ValueError, TypeError):
            return value

    @staticmethod
    def make_nrs_numeric(df: _pd.DataFrame, column_name: str) -> None:
        df[column_name] = df[column_name].apply(CsvReader.safe_to_numeric)


@_dc.dataclass
class CsvScenarioReader(CsvReader):
    """Very simplified implementation.
    Each CSV file inherently has its own data model.
    This needs to be incorporated into a validation of these inputs.
    """

    relative_file_paths: dict[str, str] = _dc.field(init=False)

    def __post_init__(self):
        paths = ent.CsvInputFilePathsRelative
        self.relative_file_paths = {
            ent.NodeKeys.buses: paths.buses,
            ent.NodeKeys.grid_connection: paths.grid_connection,
            ent.NodeKeys.commodity_sources: paths.commodity_sources,
            ent.NodeKeys.solar: paths.solar,
            ent.NodeKeys.transformers: paths.transformers,
            ent.NodeKeys.demand: paths.demand,
            ent.NodeKeys.ice_storage: paths.ice_storage,
            ent.NodeKeys.storages: paths.storages,
            ent.NodeKeys.stratified_storage: paths.stratified_storage,
            ent.NodeKeys.profiles: paths.profiles,
            ent.NodeKeys.links: paths.links,
            ent.NodeKeys.ice_storage: paths.ice_storage,
        }

    def read_scenario(self) -> dict[str, _pd.DataFrame]:
        # Fine-grained feedback could be provided using validators for the individual files.
        # This would include information related to the models,
        # e.g. T range should be between 7 and 12 deg C for chillers.

        data = {}
        errors = []
        for key, rel_path in self.relative_file_paths.items():
            try:
                data[key] = self.read(rel_path)
                # df_current = _pd.read_csv(path)
            except FileNotFoundError as e:
                if key not in (ent.NodeKeys.links, ent.NodeKeys.ice_storage):
                    errors.append(e)

            # validation_error = self.validate(key, df_current)
            # if not validation_error:
            #     data[key] = df_current
            # else:
            #     errors.append(validation_error)

        if errors:
            # Should this be added to logging as well?
            raise ExceptionGroup("Issues with CSV files.", errors)

        return data


def parse_config(configFilePath: str):
    # Making this a class method would allow us to provide the parser.
    config = _cp.ConfigParser()
    config.read(configFilePath)
    configData = {}
    for section in config.sections():
        configData[section] = config.items(section)
    configData = {k.lower(): v for k, v in configData.items()}

    return configData


def add_unique_label_columns(nodal_data: dict[str, _pd.DataFrame]) -> dict[str, _pd.DataFrame]:
    """Provides new columns with unique labels for "label", "to", "from", "connect"
    This function also adds a unique label for the buildings in "building_model_parameters".

    The DataFrames in the sheets are updated automatically as each df is a pointer to that sheet.
    """
    sheets = list(nodal_data.keys())
    building_sheet_name = ent.NodeKeysOptional.building_model_parameters

    if building_sheet_name in sheets:
        sheets.remove(building_sheet_name)
        df = nodal_data[building_sheet_name]
        df[ent.BuildingModelParameters.building_unique] = get_unique_buildings(df)

    sheets_with_no_need_for_unique_labels = [ent.NodeKeys.ice_storage, ent.NodeKeys.stratified_storage,
                                             ent.NodeKeys.profiles, ent.NodeKeys.links]
    # TODO: maybe remove time_step_data from sheets as well.

    [sheets.remove(x) for x in sheets_with_no_need_for_unique_labels if x in sheets]
    for sheet in sheets:
        df = nodal_data[sheet]
        df[ent.CommonLabels.label_unique] = get_unique_labels(
            df[[ent.CommonLabels.label, ent.CommonLabels.building]])

        if ent.CommonLabels.from_bus in df.columns:
            df[ent.CommonLabels.from_unique] = get_unique_buses(
                df[[ent.CommonLabels.from_bus, ent.CommonLabels.building]], ent.CommonLabels.from_bus)

        if ent.CommonLabels.to in df.columns:
            df[ent.CommonLabels.to_unique] = get_unique_buses(df[[ent.CommonLabels.to, ent.CommonLabels.building]],
                                                              ent.CommonLabels.to)

        if ent.CommonLabels.connect in df.columns:
            df[ent.CommonLabels.connect_unique] = get_unique_buses(
                df[[ent.CommonLabels.connect, ent.CommonLabels.building]], ent.CommonLabels.connect)

    return nodal_data


def get_unique_labels(df: _pd.DataFrame) -> list[str]:
    return [f"{row[ent.CommonLabels.label.value]}__B{str(row[ent.CommonLabels.building.value]).zfill(3)}" for _, row
            in df.iterrows()]


def get_unique_buses(df: _pd.DataFrame, buses_column: str) -> list[list[str]]:
    """Returns lists of strings for all cases, to simplify usage later."""
    buses = []
    for _, row in df.iterrows():
        row_buses = []
        for bus in row[buses_column].split(","):
            row_buses.append(f"{bus}__B{str(row[ent.CommonLabels.building.value]).zfill(3)}")
        buses.append(row_buses)
    return buses


def get_unique_buildings(df: _pd.DataFrame) -> list[str]:
    """Returns strings for both cases, to simplify usage later."""
    if ent.BuildingModelParameters.Circuit in df.columns:
        return [
            (f"Building_model__B{str(row[ent.BuildingModelParameters.Building_Number]).zfill(3)}"
             f"_C{str(row[ent.BuildingModelParameters.Circuit]).zfill(3)}")
            for _, row in df.iterrows()]

    return [f"Building_model__B{str(row[ent.BuildingModelParameters.Building_Number]).zfill(3)}"
            for _, row in df.iterrows()]


class ProfileAndOtherDataReader:
    @staticmethod
    def get_values_from_dataframe(df: _pd.DataFrame, identifier: str, identifier_column: str, desired_column: str,
                                  message: str,
                                  desired_instances: _tp.Tuple = (str, float, int, _np.int64, _np.float64),
                                  nan_allowed: bool = False,
                                  ) -> float | int | str:
        f""" Find any {identifier} entries in the {identifier_column} and return the 
             {desired_column} value of those rows."""
        row_indices = df[identifier_column] == identifier
        values = df.loc[row_indices, desired_column].iloc[0]

        try:
            # This makes this method less reusable.
            # It could be put into a wrapper function instead.
            # We currently pass a tuple for the assert for flexibility instead.
            assert isinstance(values, desired_instances)
        except AssertionError:
            message += f"\n Corrupt value in: \n{df.loc[row_indices]}"
            _log.error(message)
            raise ValueError(message)

        if not nan_allowed and isinstance(values, (float, _np.float64)) and _np.isnan(values):
            message += f"\n Value empty in: \n{df.loc[row_indices]}"
            _log.error(message)
            raise ValueError(message)

        return values

    def read_profiles_and_other_data(self, nodal_data: dict[str, _pd.DataFrame], file_or_folder_path: _pl.Path,
                                     num_buildings: int, cluster_size: dict[str, int] | None,
                                     time_index: _pd.DatetimeIndex,
                                     ) -> dict[str, _pd.DataFrame | dict[str, _pd.DataFrame]]:

        self.drop_inactive_rows(nodal_data)
        self.update_indices(nodal_data)

        # ====================================================
        # extract input data from CSVs
        # TODO: how would this change when getting data from an api connection?
        # first, so that an unsupported combination (feed-in price file with clustering) fails before other work
        nodal_data = self.add_feed_in_price(nodal_data, cluster_size, time_index)
        nodal_data = self.add_demand_profiles(nodal_data, cluster_size, num_buildings, time_index)
        nodal_data = self.add_electricity_impact(nodal_data, cluster_size, time_index)
        nodal_data = self.add_electricity_cost(nodal_data, cluster_size, time_index)
        nodal_data = self.add_weather_profiles(nodal_data, cluster_size, time_index)

        nodal_data = self.maybe_add_natural_gas(nodal_data, cluster_size, time_index)
        nodal_data = self.maybe_add_building_model_with_internal_gains(nodal_data, num_buildings, cluster_size,
                                                                       time_index)
        nodal_data = self.maybe_add_fixed_source_profiles(nodal_data, cluster_size, time_index)
        nodal_data = self.maybe_add_cop_profiles(nodal_data, cluster_size, time_index)

        # ====================================================

        _log.info(f"Data from file {file_or_folder_path} imported.")

        return nodal_data

    @staticmethod
    def drop_inactive_rows(nodal_data):
        for key, df in nodal_data.items():
            if ent.BusesLabels.active not in df.columns:
                continue
            nodal_data[key] = df.where(df[ent.BusesLabels.active] == 1).dropna(how="all")
        return nodal_data

    @staticmethod
    def update_indices(nodal_data):
        """Stratified storages need the labels as indices."""
        # TODO: adjust this at the reading stage.  # pylint: disable=fixme
        nodal_data[ent.NodeKeys.stratified_storage.value].set_index(ent.StratifiedStorageLabels.label.value,
                                                                    inplace=True)
        if ent.NodeKeys.ice_storage.value in nodal_data:
            nodal_data[ent.NodeKeys.ice_storage.value].set_index(ent.IceStorageLabels.label.value, inplace=True)

    def add_weather_profiles(self, nodesData, clusterSize, time_index: _pd.DatetimeIndex):
        weatherDataPath = self.get_values_from_dataframe(
            df=nodesData[ent.NodeKeys.profiles],
            identifier_column=ent.ProfileLabels.name,
            identifier=ent.MandatoryProfileTypes.weather,
            desired_column=ent.ProfileLabels.path,
            message="Error in weather data file path",
        )

        if not _os.path.exists(weatherDataPath):
            _log.error("Error in weather data file path")
            raise FileNotFoundError(weatherDataPath)

        df = _pd.read_csv(weatherDataPath, delimiter=";")
        if 'time.MM' not in df.columns:
            df['time.MM'] = 0

        # add a timestamp column to the dataframe
        for index, row in df.iterrows():
            time = (f"{int(row['time.yy'])}.{int(row['time.mm']):02}.{int(row['time.dd']):02} {int(row['time.hh']):02}:"
                    f"{int(row['time.MM'])}:00")
            df.at[index, 'timestamp'] = _dt.datetime.strptime(time, "%Y.%m.%d  %H:%M:%S")
            # set datetime index
        df.timestamp = _pd.to_datetime(df.timestamp, format='%Y.%m.%d %H:%M:%S')
        df.set_index("timestamp", inplace=True)
        if not clusterSize:
            # for data with typical years; we might have 2 years if summer of 1st yr and winter of 2nd yr is considered
            # we need to change index if len > 2 years
            if df.index.year.unique().__len__() > 2:
                new_index = _pd.to_datetime({
                    'year': time_index.year[0],
                    'month': df.index.month,
                    'day': df.index.day,
                    'hour': df.index.hour,
                    'minute': df.index.minute,

                })
                df.index = new_index
            df = self.clip_to_time_index(df, time_index)

        if clusterSize:
            weatherData = _pd.concat([df[
                                         df['time.mm'] == int(d.split('-')[1])][
                                         df['time.dd'] == int(d.split('-')[2])][
                                         ['gls', 'str.diffus', 'tre200h0', 'ground_temp']] for d in clusterSize.keys()])

            df = weatherData

        nodesData["weather_data"] = df
        return nodesData

    def add_electricity_cost(self, nodesData, cluster_size, time_index: _pd.DatetimeIndex):
        electricityCost = self.get_values_from_dataframe(
            df=nodesData[ent.NodeKeys.commodity_sources],
            identifier_column=ent.CommonLabels.label,
            identifier=ent.CommoditySourceTypes.electricityResource,
            desired_column=ent.CommoditySourcesLabels.variable_costs,
            message="Error in electricity cost."
        )

        # int64 is not an instance of int!!
        # float64 is not an instance of float!!
        if isinstance(electricityCost, (float, int, _np.float64, _np.int64)):
            # for constant cost
            _log.info("Constant value for electricity cost")
            df = _pd.DataFrame()
            df["cost"] = (nodesData["demandProfiles"][1].shape[0]) * [electricityCost]
            df.index = nodesData["demandProfiles"][1].index
        elif not _os.path.exists(electricityCost):
            _log.error("Error in electricity cost file path")
            raise FileNotFoundError(electricityCost)
        else:
            df = _pd.read_csv(electricityCost, delimiter=";")
            # set datetime index
            df.set_index("timestamp", inplace=True)
            df.index = _pd.to_datetime(df.index, format='%d.%m.%Y %H:%M')
            df = self.clip_to_time_index(df, time_index)

        if cluster_size:
            df = self.cluster_and_multiply_desired_column(df, cluster_size)

        nodesData["electricity_cost"] = df

        return nodesData

    def add_feed_in_price(self, nodesData, cluster_size, time_index: _pd.DatetimeIndex):
        """Read the time-varying feed-in price, if the 'excess costs' of an electricityBus holds a file path.

        The price series are stored in nodesData[NodesDataKeys.feed_in_price] as a dict {building number: Series}, with
        an entry only for buildings whose electricityBus row holds a path. The key is always present (an empty dict
        if there is no path). A number in 'excess costs' is left alone and keeps working as before.

        The 'excess' flag is not checked: 'excess' can be switched off for a scenario while the path stays in the
        input. Without excess there is no sink, so the price is read and validated but not used.

        :param nodesData: nodal data with the buses table.
        :param cluster_size: clustering of days; a path together with clustering is not supported yet.
        :param time_index: time index of the energy network, including its inferred last point.
        :return: nodesData, with the key feed_in_price added.
        :raises ValueError: for a path on another bus than electricityBus and for a path together with clustering.
        :raises ExceptionGroup: for invalid price files (see _read_feed_in_price_file).
        :raises FileNotFoundError: if the price file does not exist.
        """
        paths = {}
        buses = nodesData[ent.NodeKeys.buses]
        for _, row in buses.iterrows():
            value = row[ent.BusesLabels.excess_costs]
            if not self._is_file_path(value):
                continue
            label = row[ent.BusesLabels.label]
            building = int(row[ent.BusesLabels.building])
            if label != ent.BusTypes.electricityBus:
                message = (f"A file path in 'excess costs' is only allowed for the {ent.BusTypes.electricityBus}, "
                           f"but it is given for {label} of building {building}: {value}")
                raise hlpr.log_error(message)
            paths[building] = value

        if paths and cluster_size:
            message = "A time-varying feed-in price (file path in 'excess costs') is not supported with clustering yet."
            raise hlpr.log_error(message)

        nodesData[ent.NodesDataKeys.feed_in_price] = {
            building: self._read_feed_in_price_file(path, time_index) for building, path in paths.items()}

        return nodesData

    @staticmethod
    def _is_file_path(value) -> bool:
        """True for a non-empty text that is not a number; numbers, numeric texts and NaN are no paths."""
        if not isinstance(value, str) or not value.strip():
            return False
        try:
            float(value)
        except ValueError:
            return True
        return False

    @staticmethod
    def _read_feed_in_price_file(path: str, time_index: _pd.DatetimeIndex) -> _pd.Series:
        """Read a feed-in price file and return it as cost per simulated time step.

        The file has a ';' delimiter, a column 'timestamp' (format %d.%m.%Y %H:%M) and the column
        'feed in price [CHF/kWh]' (ent.FEED_IN_PRICE_COLUMN) with the final feed-in price in CHF/kWh (positive =
        revenue). Rows outside the simulated period are dropped.

        :param path: path to the price file, relative to the working directory or absolute.
        :param time_index: time index of the energy network, including its inferred last point, which is not
            simulated and therefore not required in the file.
        :return: the price multiplied by -1 (cost sign, negative = revenue), indexed by time_index[:-1].
        :raises FileNotFoundError: if the file does not exist.
        :raises ExceptionGroup: of ValueError, one for each problem found: missing columns, unreadable timestamps or
            prices, duplicate timestamps, simulated time steps that are missing and empty prices. The checks that
            need readable columns are not run if the columns are missing or unreadable.
        """
        if not _os.path.exists(path):
            _log.error("Error in feed-in price file path")
            raise FileNotFoundError(path)

        def error(text: str) -> Exception:
            return hlpr.log_error(f"Error in feed-in price file {path}: {text}")

        errors = []
        prices = None
        df = _pd.read_csv(path, delimiter=";")
        missing_columns = [c for c in ("timestamp", ent.FEED_IN_PRICE_COLUMN) if c not in df.columns]
        if missing_columns:
            errors.append(error(f"column(s) {missing_columns} not found, the file has the columns {list(df.columns)}"))
        else:
            try:
                df.index = _pd.to_datetime(df["timestamp"], format="%d.%m.%Y %H:%M")
                prices = _pd.to_numeric(df[ent.FEED_IN_PRICE_COLUMN])
            except (ValueError, TypeError) as e:
                errors.append(error(f"the timestamps (format %d.%m.%Y %H:%M) or the prices cannot be read: {e}"))

        # the checks below need readable columns
        if prices is not None:
            simulated_steps = time_index[:-1]
            prices = prices[(prices.index >= simulated_steps[0]) & (prices.index <= simulated_steps[-1])]

            duplicated = prices.index.duplicated()
            if duplicated.any():
                errors.append(error(f"duplicates were found, e.g. the timestamp {prices.index[duplicated][0]}"))
                prices = prices[~duplicated]
            missing_steps = simulated_steps.difference(prices.index)
            if len(missing_steps):
                errors.append(error(f"{len(missing_steps)} simulated time step(s) are missing, "
                                    f"the first is {missing_steps[0]}"))
            prices = prices.reindex(simulated_steps)
            if prices.isna().any():
                errors.append(error(f"the price is empty for the time step {prices.index[prices.isna()][0]}"))

        if errors:
            raise ExceptionGroup(f"Error in feed-in price file {path}: found {len(errors)} error(s)", errors)

        return -prices.astype(float)

    def add_electricity_impact(self, nodesData, cluster_size, time_index: _pd.DatetimeIndex):
        electricityImpact = self.get_values_from_dataframe(
            df=nodesData[ent.NodeKeys.commodity_sources],
            identifier_column=ent.CommoditySourcesLabels.label,
            identifier=ent.CommoditySourceTypes.electricityResource,
            desired_column=ent.CommoditySourcesLabels.CO2_impact,
            message="Error in electricity impact.",
        )

        if isinstance(electricityImpact, (float, int, _np.float64, _np.int64)):
            _log.info("Constant value for electricity impact")
            df = _pd.DataFrame()
            df["impact"] = (nodesData["demandProfiles"][1].shape[0]) * [electricityImpact]
            df.index = nodesData["demandProfiles"][1].index
        elif not _os.path.exists(electricityImpact):
            _log.error("Error in electricity impact file path")
            raise FileNotFoundError("Error in electricity impact file path")
        else:
            df = _pd.read_csv(electricityImpact, delimiter=";")
            df.set_index("timestamp", inplace=True)
            df.index = _pd.to_datetime(df.index, format='%d.%m.%Y %H:%M')
            df = self.clip_to_time_index(df, time_index)

        if cluster_size:
            df = self.cluster_and_multiply_desired_column(df, cluster_size)

        nodesData["electricity_impact"] = df

        return nodesData

    @staticmethod
    def cluster_desired_column(df: _pd.DataFrame, clusterSize: dict[str, int]) -> _pd.DataFrame:
        return _pd.concat([df.loc[d] for d in clusterSize.keys()])

    @staticmethod
    def cluster_and_multiply_desired_column(df: _pd.DataFrame,  cluster_size: dict[str, int]) -> _pd.DataFrame:
        return _pd.concat([df.loc[d] * v for d, v in cluster_size.items()])

    def add_demand_profiles(self, nodesData, clusterSize, numBuildings, time_index: _pd.DatetimeIndex):
        # demandProfilesPath should contain csv file(s) (one for each building's profiles)
        demandProfilesPath = self.get_values_from_dataframe(
            df=nodesData[ent.NodeKeys.profiles],
            identifier_column=ent.ProfileLabels.name,
            identifier=ent.MandatoryProfileTypes.demand,
            desired_column=ent.ProfileLabels.path,
            message="Error in the demand profiles path."
        )

        if not _os.path.exists(demandProfilesPath) or not _os.listdir(demandProfilesPath):
            _log.error(f"Error in the demand profiles path: The folder is either empty or does not exist: "
                       f"{demandProfilesPath}")
            raise FileNotFoundError(f"Error in the demand profiles path: The folder is either empty or does not exist: "
                                    f"{demandProfilesPath}")

        demandProfiles = {}  # dictionary of dataframes for each building's demand profiles
        i = 0
        for filename in _os.listdir(demandProfilesPath):
            i += 1  # Building number
            if i > numBuildings:
                _log.warning("Demand profiles folder has more files than the number of buildings specified")
                break
            demandProfiles.update({i: _pd.read_csv(_os.path.join(demandProfilesPath, filename), delimiter=";")})


        # set datetime index
        for i in range(numBuildings):
            demandProfiles[i + 1].timestamp = _pd.to_datetime(demandProfiles[i + 1].timestamp,
                                                              format='%Y-%m-%d %H:%M:%S')
            demandProfiles[i + 1].set_index("timestamp", inplace=True)
            if not clusterSize:
                demandProfiles[i + 1] = self.clip_to_time_index(demandProfiles[i + 1], time_index)
        if clusterSize:
            demandProfiles = {}
            for i in range(1, numBuildings + 1):
                demandProfiles[i] = self.cluster_desired_column(demandProfiles[i], clusterSize)

        nodesData["demandProfiles"] = demandProfiles

        return nodesData

    def maybe_add_natural_gas(self, nodesData, cluster_size, time_index: _pd.DatetimeIndex):
        if "naturalGasResource" not in nodesData["commodity_sources"]["label"].values:
            return nodesData

        # Making this a wrapper function simplifies testing.
        nodesData = self.add_natural_gas_impact(nodesData, cluster_size, time_index)
        nodesData = self.add_natural_gas_costs(nodesData, cluster_size, time_index)

        return nodesData

    def maybe_add_fixed_source_profiles(self, nodesData, cluster_size, time_index: _pd.DatetimeIndex):
        if "fixed" not in nodesData["commodity_sources"].columns:
            return nodesData
        if not (nodesData["commodity_sources"]["fixed"].eq(1)).any():
            return nodesData

        fixed_source_profiles_path = self.get_values_from_dataframe(
            df=nodesData[ent.NodeKeys.profiles],
            identifier_column=ent.ProfileLabels.name,
            identifier=ent.NonMandatoryProfileTypes.fixed_sources,
            desired_column=ent.ProfileLabels.path,
            message="Error in the fixed source profiles path."
        )

        if not _os.path.exists(fixed_source_profiles_path) or not _os.listdir(fixed_source_profiles_path):
            _log.error(f"Error in the fixed sources profile path: The folder is either empty or does not exist: "
                       f"{fixed_source_profiles_path}")
            raise FileNotFoundError(f"Error in the fixed sources profile path: The folder is either empty or does not exist: "
                                    f"{fixed_source_profiles_path}")

        fixed_sources_data = {}
        for filename in _os.listdir(fixed_source_profiles_path):
            fixed_sources_data.update({filename.split(".csv")[0]: _pd.read_csv(_os.path.join(fixed_source_profiles_path, filename), delimiter=";")})

        for i in fixed_sources_data.keys():
            fixed_sources_data[i].timestamp = _pd.to_datetime(fixed_sources_data[i].timestamp,
                                                              format='%Y-%m-%d %H:%M:%S')
            fixed_sources_data[i].set_index("timestamp", inplace=True)
            if not cluster_size:
                fixed_sources_data[i] = self.clip_to_time_index(fixed_sources_data[i], time_index)

        if cluster_size:
            fixed_sources_data = {}
            for i in fixed_sources_data.keys():
                fixed_sources_data[i] = self.cluster_desired_column(fixed_sources_data[i], cluster_size)

        nodesData["fixed_sources"] = fixed_sources_data

        return nodesData

    def maybe_add_cop_profiles(self, nodesData, cluster_size, time_index: _pd.DatetimeIndex):
        if ent.HeatPumpCoefficientLabels.COP not in nodesData[ent.NodeKeys.transformers].columns:
            return nodesData

        # cop_profiles_data Stores COP profile data for each heat pump/chiller transformer.
        # Keys are full transformer labels, e.g. "HP__Building1" or "GWHP1__Building2".
        # Values are DataFrames read from the corresponding COP profile files.
        # Supported COP profile formats are:
        # - one "COP" column used for all output buses,
        # - one column per full output bus label, e.g. "spaceHeatingBus__Building1",
        # - one column per raw output bus label, e.g. "spaceHeatingBus".
        cop_profiles_data = {}

        for _, transformer in nodesData[ent.NodeKeys.transformers].iterrows():
            building_label = hlpr.create_building_label(transformer[ent.TransformerLabels.building])
            label = hlpr.create_label_string(transformer[ent.TransformerLabels.label], building_label)

            if label.component_name not in [
                ent.TransformerTypes.HP,
                ent.TransformerTypes.GWHP,
                ent.TransformerTypes.Chiller,
            ]:
                continue

            cop_filepath = transformer.get(ent.HeatPumpCoefficientLabels.COP)

            # The COP column is used only for COP profile file paths
            # Non-string values, such as numeric fixed COP values, are not supported and ignored
            if not (_pd.notna(cop_filepath) and isinstance(cop_filepath, str)):
                _log.warning(
                    f"The COP value {cop_filepath} for '{transformer[ent.TransformerLabels.label]}' is ignored. "
                    f"COP values must be non-empty strings containing a valid file path."
                )
                continue

            if not _os.path.exists(cop_filepath):
                _log.error(f"Error in COP profile file path: {cop_filepath}")
                raise FileNotFoundError(f"Error in COP profile file path: {cop_filepath}")

            transformer_label = label.full_name
            cop_profiles_data[transformer_label] = _pd.read_csv(cop_filepath)
            cop_profiles_data[transformer_label].timestamp = _pd.to_datetime(
                cop_profiles_data[transformer_label].timestamp,
                format='%Y-%m-%d %H:%M:%S'
            )

            cop_profiles_data[transformer_label].set_index("timestamp", inplace=True)

            if not cluster_size:
                cop_profiles_data[transformer_label] = self.clip_to_time_index(
                    cop_profiles_data[transformer_label],
                    time_index
                )

        if cluster_size:
            for i in cop_profiles_data.keys():
                cop_profiles_data[i] = self.cluster_desired_column(
                    cop_profiles_data[i],
                    cluster_size
                )

        if cop_profiles_data:
            nodesData[ent.NonMandatoryProfileTypes.cop_profiles] = cop_profiles_data

        return nodesData

    def add_natural_gas_costs(self, nodesData, cluster_size, time_index):
        natGasCost = self.get_values_from_dataframe(
            df=nodesData[ent.NodeKeys.commodity_sources],
            identifier_column=ent.CommonLabels.label,
            identifier=ent.CommoditySourceTypes.naturalGasResource,
            desired_column=ent.CommoditySourcesLabels.variable_costs,
            message="Error in natural gas cost.",
        )
        if isinstance(natGasCost, (int, float, _np.float64, _np.int64)):
            # for constant cost
            natGasCostValue = natGasCost
            _log.info("Constant value for natural gas cost")
            df = _pd.DataFrame()
            df["cost"] = (nodesData["demandProfiles"][1].shape[0]) * [natGasCostValue]
            df.index = nodesData["demandProfiles"][1].index
        elif not _os.path.exists(natGasCost):
            _log.error("Error in natural gas cost file path")
            raise FileNotFoundError(f"Error in natural gas cost file path: {natGasCost}")

        else:
            df = _pd.read_csv(natGasCost, delimiter=";")
            # set datetime index
            df.set_index("timestamp", inplace=True)
            df.index = _pd.to_datetime(df.index, format='%d.%m.%Y %H:%M')
            df = self.clip_to_time_index(df, time_index)
        if cluster_size:
            df = self.cluster_and_multiply_desired_column(df, cluster_size)

        nodesData["natGas_cost"] = df

        return nodesData

    def add_natural_gas_impact(self, nodesData, cluster_size, time_index):
        natGasImpact = self.get_values_from_dataframe(
            df=nodesData[ent.NodeKeys.commodity_sources],
            identifier_column=ent.CommonLabels.label,
            identifier=ent.CommoditySourceTypes.naturalGasResource,
            desired_column=ent.CommoditySourcesLabels.CO2_impact,
            message="Error in natural gas impact.",
        )
        if isinstance(natGasImpact, (int, float, _np.float64, _np.int64)) or (
                natGasImpact.split('.')[0].replace('-', '').isdigit() and
                natGasImpact.split('.')[1].replace('-', '').isdigit()
        ):
            _log.info("Constant value for natural gas impact")
            df = _pd.DataFrame()
            df["impact"] = (nodesData["demandProfiles"][1].shape[0]) * [float(natGasImpact)]
            df.index = nodesData["demandProfiles"][1].index
        elif not _os.path.exists(natGasImpact):
            _log.error("Error in natural gas impact file path")
            raise FileNotFoundError(f"Error in natural gas impact file path: {natGasImpact}")
        else:
            df = _pd.read_csv(natGasImpact, delimiter=";")
            df.set_index("timestamp", inplace=True)
            df.index = _pd.to_datetime(df.index, format='%d.%m.%Y %H:%M')
            df = self.clip_to_time_index(df, time_index)
        if cluster_size:
            df = self.cluster_and_multiply_desired_column(df, cluster_size)

        nodesData["natGas_impact"] = df

        return nodesData

    def maybe_add_building_model_with_internal_gains(self, nodesData, numBuildings, clusterSize,
                                                     time_index: _pd.DatetimeIndex):
        nodesData["building_model"] = {}
        if not nodesData['demand']['building model'].notna().any() or not (
                nodesData['demand']['building model'] == 'Yes').any():
            _log.info("Building model either not selected or invalid string value entered")
        else:
            nodesData, internalGains = self.add_internal_gains(nodesData, clusterSize, time_index)

            nodesData = self.add_building_models(nodesData, numBuildings, internalGains)

        return nodesData

    def add_internal_gains(self, nodesData, clusterSize, time_index):
        internalGainsPath = self.get_values_from_dataframe(
            df=nodesData[ent.NodeKeys.profiles],
            identifier_column=ent.ProfileLabels.name,
            identifier=ent.NonMandatoryProfileTypes.internal_gains,
            desired_column=ent.ProfileLabels.path,
            message="Error in internal gains file path for the building model."
        )
        if not _os.path.exists(internalGainsPath):
            _log.error("Error in internal gains file path for the building model.")
            raise FileNotFoundError(f"Error in internal gains file path for the building model{internalGainsPath}")
        internalGains = _pd.read_csv(internalGainsPath, delimiter=';')
        internalGains.timestamp = _pd.to_datetime(internalGains.timestamp, format='%d.%m.%Y %H:%M')
        internalGains.set_index("timestamp", inplace=True)
        if not clusterSize:
            internalGains = self.clip_to_time_index(internalGains, time_index)
        return nodesData, internalGains

    def add_building_models(self, nodesData, numBuildings, internalGains):
        b_model_params_Path = self.get_values_from_dataframe(
            df=nodesData[ent.NodeKeys.profiles],
            identifier_column=ent.ProfileLabels.name,
            identifier=ent.NonMandatoryProfileTypes.building_model_params,
            desired_column=ent.ProfileLabels.path,
            message="Error in building model parameters file path."
        )
        if not _os.path.exists(b_model_params_Path):
            _log.error("Error in building model parameters file path.")
            raise FileNotFoundError(f"Error in building model parameters file path: {b_model_params_Path}")

        bmParamers = _pd.read_csv(b_model_params_Path, delimiter=';')
        building_data = nodesData["building_model"]
        for i in range(numBuildings):
            building_data[i + 1] = {}
            building_data[i + 1]["timeseries"] = _pd.DataFrame()
            building_data[i + 1]["timeseries"]["tAmb"] = _np.array(nodesData["weather_data"]["tre200h0"])
            building_data[i + 1]["timeseries"]["IrrH"] = _np.array(nodesData["weather_data"]["gls"]) / 1000  # conversion from W/m2 to kW/m2
            building_data[i + 1]["timeseries"][f"Qocc"] = internalGains[f'Total (kW) {i + 1}'].values

            if "tIndoorDay" in bmParamers.columns:
                tIndoorDay = float(bmParamers[bmParamers["Building Number"] == (i + 1)]['tIndoorDay'].iloc[0])
                tIndoorNight = float(bmParamers[bmParamers["Building Number"] == (i + 1)]['tIndoorNight'].iloc[0])
                tIndoorSet = [tIndoorNight, tIndoorNight, tIndoorNight, tIndoorNight, tIndoorNight, tIndoorNight,
                              tIndoorNight, tIndoorDay, tIndoorDay, tIndoorDay, tIndoorDay, tIndoorDay, tIndoorDay,
                              tIndoorDay, tIndoorDay, tIndoorDay, tIndoorDay, tIndoorDay, tIndoorDay, tIndoorDay,
                              tIndoorNight, tIndoorNight, tIndoorNight, tIndoorNight] * 365
                building_data[i + 1]["timeseries"]["tIndoorSet"] = _pd.DataFrame(tIndoorSet).values
            paramList = ['gAreaWindows', 'rDistribution', 'cDistribution', 'rWall', 'cWall', 'rIndoor',
                         'cIndoor',
                         'qDistributionMin', 'qDistributionMax', 'tIndoorMin', 'tIndoorMax', 'tIndoorInit',
                         'tWallInit', 'tDistributionInit']

            for param in paramList:
                building_data[i + 1][param] = float(
                    bmParamers[bmParamers["Building Number"] == (i + 1)][param].iloc[0])

        return nodesData

    @staticmethod
    def clip_to_time_index(df: _pd.DataFrame, time_index: _pd.DatetimeIndex):
        return df[time_index[0]:time_index[-1]]


def convert_excel_to_csvs(excel_file_path: str | _pl.Path, output_folder: str | _pl.Path) -> None:
    """
    Prepares CSV scenario from a given Excel scenario
    Reads an optihood scenario Excel file and saves each sheet as a separate CSV file.
    """
    excel_path = _pl.Path(excel_file_path)
    out_dir = _pl.Path(output_folder)

    if not excel_path.exists():
        raise FileNotFoundError(f"Could not find the Excel file: {excel_path}")

    out_dir.mkdir(parents=True, exist_ok=True)
    _log.info(f"Converting {excel_path.name} to CSVs in {out_dir.name}...")

    all_sheets = _pd.read_excel(excel_path, sheet_name=None)

    for sheet_name, df in all_sheets.items():
        csv_file_path = out_dir / f"{sheet_name}.csv"
        df.to_csv(csv_file_path, index=False)

