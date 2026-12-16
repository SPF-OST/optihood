import logging
import warnings
import oemof
import pandas as pd

import re
from typing import Optional, Match

# Suppress FutureWarnings from oemof
warnings.filterwarnings("ignore", category=FutureWarning, module="oemof")


def pattern_at_start_followed_by_number(pattern: str, label: str) -> Optional[Match[str]]:
    """ TODO: this function should be replaced with LabelStringManipulator.component_name"""
    return re.match(fr"^{pattern}(\d+)?$", label)


def int_at_end_of_string(label: str) -> int:
    """ TODO: this function should be replaced with LabelStringManipulator.building_nr"""
    match = re.search(r'(\d+)$', label)
    if not match:
        raise ValueError(f"Label does not have a nr at the end: {label}")

    return int(match.group(1))


_LABEL_SEPARATOR = "__"


class LabelStringManipulator:
    def __init__(self, label):
        self.full_name = label
        splitted_label = label.split(_LABEL_SEPARATOR)
        self.prefix = splitted_label[0]
        self.building = splitted_label[1]

    def strip_trailing_digits_from_prefix(self):
        return self.prefix.rstrip("0123456789")

    @property
    def component_name(self):
        return self.strip_trailing_digits_from_prefix()


def create_label_string(component_label: str, building_label: str) -> LabelStringManipulator:
    if not isinstance(building_label, str) or "Building" not in building_label:
        raise ValueError(
            f"\nReceived unexpected building_label: {building_label} with type {type(building_label)}. "
            f"\nPlease, use {create_building_label.__name__} to create the building label."
        )

    label = component_label + _LABEL_SEPARATOR + str(building_label)

    return LabelStringManipulator(label)


def create_building_label(building_info: str | int) -> str:
    """Method to create consistent building labels."""
    try:
        building_nr = str(int(str(building_info)))
        # int("1.3") fails, while int(1.3) returns 1.
    except Exception as e:
        raise ValueError(f"received incorrect building info: {building_info}") from e

    return "Building" + building_nr


def has_valid_value(s: dict, label: str) -> bool:
    """Returns True if the label exists, is not NaN, and is not 'x' or 'X'."""
    return (
            label in s
            and pd.notna(s[label])
            and s[label] not in ('x', 'X')
    )


def feed_in_revenue(node_results: dict, cost_param: dict, electricity_bus_label: str,
                    excess_bus_label: str) -> float:
    """Feed-in value of a building, with the cost sign of the model (negative = revenue).

    The feed-in flow and its price are taken from the results of the electricity bus and from the cost parameters.

    :param node_results: results of the electricity bus, as returned by ``solph.views.node``; its "sequences" hold
        the flow from the electricity bus to the excess bus.
    :param cost_param: cost parameters of the network; the price of the feed-in is stored under the label of the
        excess bus. A number is a constant cost in CHF/kWh, a Series holds one cost per time step (the revenue of a
        feed-in price is negative).
    :param electricity_bus_label: label of the electricity bus of the building.
    :param excess_bus_label: label of the excess bus (the feed-in sink) of the building.
    :return: sum(flow) * price for a number, sum(flow * price) for a Series. The indices of flow and price are
        ignored; they are matched by position. TODO: match them by time stamp in the future.
    :raises ValueError: if the price is a Series with a different length than the flow.
    """
    flow = node_results["sequences"][(electricity_bus_label, excess_bus_label), "flow"]
    price = cost_param[excess_bus_label]
    if isinstance(price, pd.Series):
        if len(flow) != len(price):
            raise ValueError(f"The feed-in price has {len(price)} values, but the feed-in flow has {len(flow)} "
                             f"time steps.")
        return float((flow.reset_index(drop=True) * price.reset_index(drop=True)).sum())

    return float(flow.sum()) * float(price)


def log_error(message: str, error_type: type[Exception] = ValueError) -> Exception:
    """Log a message as an error and return the exception, without raising it.

    Returning it lets the caller collect several problems and raise them together, for example
    ``errors.append(log_error(...))`` followed by ``raise ExceptionGroup("found ...", errors)``. To raise at once,
    use ``raise log_error(...)``.

    :param message: the error message; it is logged and becomes the message of the exception.
    :param error_type: type of the returned exception.
    :return: the exception, not raised.
    """
    logging.error(message)
    return error_type(message)
