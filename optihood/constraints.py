import logging
import logging as _log
import re as _re
import typing as _tp
from math import pi

import numpy as _np
import oemof.solph as _solph
from pyomo import environ as pyo
from oemof.solph._plumbing import sequence
from oemof.solph.constraints.flow_count_limit import limit_active_flow_count

import optihood._helpers as _hlp
import optihood.entities as _ent
from optihood._helpers import *


def dailySHStorageConstraint(om):
    """
    Function to limit the SH storage capacity to 2 days
    :param om: optimization model
    :return: om: optimization model
    """
    for s in om.NODES:
        if "shStorage" in s.label:
            constr = s.label.replace("__Building","") + "_constraint_"
            for t in om.TIMESTEPS:
                if t % 48 == 0 and t!=0:
                    setattr(
                        om,
                        constr + str(t),
                        pyo.Constraint(expr=(om.GenericInvestmentStorageBlock.storage_content[s, t] == 0)),
                    )

    return om

def multiTemperatureStorageCapacityConstaint(om, storageNodes, optType):
    """Constraint on thermal storage capacity when multiple temperature levels exist"""
    storageCapacityDict = {}
    storageMaxCapacity = {}
    storageMinCapacity = {}
    #storageBaseInvestment = {}
    for x in om.GenericInvestmentStorageBlock.INVESTSTORAGES:
        if "thermalStorage" in x.label:
            if x.label.split("__")[1] not in storageCapacityDict:
                storageCapacityDict[x.label.split("__")[1]] = [x]
                storageMaxCapacity[x.label.split("__")[1]] = [s.capacityMax for s in storageNodes if x.label.split("__")[1] in s.label][0]
                storageMinCapacity[x.label.split("__")[1]] = [s.capacityMin for s in storageNodes if x.label.split("__")[1] in s.label][0]
                #storageBaseInvestment[x.label.split("__")[1]] = [s.baseInvestment for s in storageNodes if x.label.split("__")[1] in s.label][0]
            else:
                storageCapacityDict[x.label.split("__")[1]].append(x)

    for building in storageCapacityDict:
        storageCapacity =sum(om.GenericInvestmentStorageBlock.invest[x] for x in storageCapacityDict[building])
        setattr(
            om,
             "ThermalStorage_maxConstraint" + building[8:],
            pyo.Constraint(expr=(storageCapacity <= storageMaxCapacity[building])),
        )
        setattr(
            om,
            "ThermalStorage_minConstraint" + building[8:],
            pyo.Constraint(expr=(storageCapacity >= storageMinCapacity[building])),
        )
        # if storage is selected then add offset to objective function
        """if optType == "costs":
            offsetThermalStorage = storageBaseInvestment[building]*storageCapacity         #*(storageCapacity>0.001)
            om.objective += offsetThermalStorage"""

    return om

def connectInvestmentRule(om):
    """Constraint to equate the investment objects of all the output flows of a Link"""

    elLinkOutputFlows = [(i, o) for (i, o) in om.flows if (i.label == "electricityLink" or i.label == "elLink")]
    shLinkOutputFlows = [(i, o) for (i, o) in om.flows if i.label == "shLink"]
    dhwLinkOutputFlows = [(i, o) for (i, o) in om.flows if i.label == "dhwLink"]

    if elLinkOutputFlows:
        first = om.InvestmentFlowBlock.invest[next(iter(elLinkOutputFlows))]
        for (i, o) in elLinkOutputFlows:
            expr = (first == om.InvestmentFlowBlock.invest[i, o])
            setattr(
                om,
                "elLinkConstr_" + o.label,
                pyo.Constraint(expr=expr),
            )

    if shLinkOutputFlows:
        first = om.InvestmentFlowBlock.invest[next(iter(shLinkOutputFlows))]
        for (i, o) in shLinkOutputFlows:
            expr = (first == om.InvestmentFlowBlock.invest[i, o])
            setattr(
                om,
                "shLinkConstr_" + o.label,
                pyo.Constraint(expr=expr),
            )

    if dhwLinkOutputFlows:
        first = om.InvestmentFlowBlock.invest[next(iter(dhwLinkOutputFlows))]
        for (i, o) in dhwLinkOutputFlows:
            expr = (first == om.InvestmentFlowBlock.invest[i, o])
            setattr(
                om,
                "dhwLinkConstr_" + o.label,
                pyo.Constraint(expr=expr),
            )

    return om


def environmentalImpactlimit(om, keyword1, keyword2, limit):
    """
    Based on: oemof.solph.constraints.emission_limit
    Function to limit the environmental impacts during the multi-objective optimization
    :param om: model
    :param keyword1: keyword for environmental impacts per flow, placed in a solph.Flow() object
    :param keyword2: keyword for environmental impacts per capacity installed, placed in a solph.Investment() object
    :param limit: limit not to be reached
    :return:
    """
    flows = {}
    transformerFlowCapacityDictNonConvex = {}
    transformerFlowCapacityDictConvex = {}
    storageCapacityDict1 = {}
    storageCapacityDict2 = {}
    for (i, o) in om.flows:
        if hasattr(om.flows[i, o], keyword1):
            flows[(i, o)] = om.flows[i, o]
        if hasattr(om.flows[i, o].investment, keyword2):
            if om.flows[i, o].nonconvex is not None:
                transformerFlowCapacityDictNonConvex[(i, o)] = om.flows[i, o].investment
            else:
                transformerFlowCapacityDictConvex[(i, o)] = om.flows[i, o].investment

    if hasattr(om, 'GenericInvestmentStorageBlock'):
        for x in om.GenericInvestmentStorageBlock.INVESTSTORAGES:
            if hasattr(x.investment, keyword2):
                storageCapacityDict1[x] = om.GenericInvestmentStorageBlock.invest[x]

    if hasattr(om, 'GenericInvestmentStorageBlockPit'):
        for x in om.GenericInvestmentStorageBlockPit.INVESTSTORAGES:
            if hasattr(x.investment, keyword2):
                storageCapacityDict2[x] = om.GenericInvestmentStorageBlockPit.invest[x]

    envImpact = "totalEnvironmentalImpact"

    setattr(
        om,
        envImpact,
        pyo.Expression(
            expr=sum(
                # Environmental inpact of input flows
                om.flow[inflow, outflow, t]
                * om.timeincrement[t]
                * sequence(getattr(flows[inflow, outflow], keyword1))[t]
                for (inflow, outflow) in flows
                for t in om.TIMESTEPS
            )
                 # fix Environmental impact per transformer capacity from convex and nonconvex flows
                 + sum(om.InvestmentFlowBlock.invest[inflow, outflow] * getattr(
                transformerFlowCapacityDictConvex[inflow, outflow], keyword2)
                       for (inflow, outflow) in transformerFlowCapacityDictConvex)
                 + sum(om.InvestNonConvexFlowBlock.invest[inflow, outflow] * getattr(
                transformerFlowCapacityDictNonConvex[inflow, outflow], keyword2)
                       for (inflow, outflow) in transformerFlowCapacityDictNonConvex)
                 # fix Environmental impact per storage capacity
                 + sum(om.GenericInvestmentStorageBlock.invest[x] * getattr(x.investment, keyword2) for x in
                       storageCapacityDict1)
                 + sum(om.GenericInvestmentStorageBlockPit.invest[x] * getattr(x.investment, keyword2) for x in
                       storageCapacityDict2)
        ),
    )
    if limit is not None:
        setattr(
            om,
            envImpact + "_constraint",
            pyo.Constraint(expr=(getattr(om, envImpact) <= limit)),
        )

    transformerFlowCapacityDictNonConvex.update(transformerFlowCapacityDictConvex)

    storageCapacityDict = storageCapacityDict1 | storageCapacityDict2

    return om, flows, transformerFlowCapacityDictNonConvex, storageCapacityDict


def roof_area_limit(model, keyword1, keyword2, nb):
    r"""
    Based on: oemof.solph.constraints.additional_investment_flow_limit
    Constraint to limit the capacity of solar panels installed considering the roof area available
    Parameters
    ----------
    model : oemof.solph.Model
        Model to which constraints are added.
    keyword1 : attribute to consider
        Coefficient representing the area used by one unit of capacity of a solar panel
    keyword2 : attribute to consider
        Total roof area available for panels.
    nb : int
        Number of buildings in the neighbourhood

    Note
    ----
    The Investment attribute of the considered (Investment-)flows requires an
    attribute named like keyword!
    """

    for b in range(1, nb+1):
        limit = 0
        invest_flows = {}
        for (i, o) in model.flows:
            if str(b) in str(i):
                if hasattr(model.flows[i, o].investment, keyword1):
                    invest_flows[(i, o)] = model.flows[i, o].investment
                    limit = getattr(model.flows[i, o].investment, keyword2)

        limit_name = "invest_limit_" + keyword1 + "_building" + str(b)

        setattr(
            model,
            limit_name,
            pyo.Expression(
                expr=sum(
                    model.InvestmentFlowBlock.invest[inflow, outflow]
                    * getattr(invest_flows[inflow, outflow], keyword1)
                    for (inflow, outflow) in invest_flows
                )
            ),
        )

        setattr(
            model,
            limit_name + "_constraint",
            pyo.Constraint(expr=(getattr(model, limit_name) <= limit)),
        )


    return model

def electricRodCapacityConstaint(om, numBuildings):
    """constraint to set the total capacity of electric rod equal to sum of total capacity selected for HP"""
    electricRodInputFlows = [(i, o) for (i, o) in om.flows if ("ElectricRod" in o.label)]
    airHeatPumpInputFlows = [(i, o) for (i, o) in om.flows if ("HP" in o.label and "CHP" not in o.label and "GWHP" not in o.label)]
    groundHeatPumpInputFlows = [(i, o) for (i, o) in om.flows if ("GWHP" in o.label and not any([c.isdigit() for c in o.label.split("__")[0]]))]
    groundHeatPumpOutFlows = [(i, o) for (i, o) in om.flows if ("GWHP" in i.label and any([c.isdigit() for c in i.label.split("__")[0]]))]     # for splitted GSHPs

    elRodCapacityTotal = 0
    airHeatPumpCapacityTotal = 0
    groundHeatPumpCapacityTotal = 0

    for b in range(1,numBuildings+1):
        elRodCapacity = [om.InvestmentFlowBlock.invest[i, o] for (i, o) in electricRodInputFlows if ((f'__Building{b}') in o.label)]
        airHeatPumpCapacity = [om.InvestmentFlowBlock.invest[i, o] for (i, o) in airHeatPumpInputFlows if ((f'__Building{b}') in o.label)]
        if groundHeatPumpInputFlows:
            groundHeatPumpCapacity = [om.InvestmentFlowBlock.invest[i, o] for (i, o) in groundHeatPumpInputFlows if ((f'__Building{b}') in o.label)]
        else:
            groundHeatPumpCapacity = [om.InvestmentFlowBlock.invest[i, o] for (i, o) in groundHeatPumpOutFlows if ((f'__Building{b}') in i.label)]
        if elRodCapacity:
            elRodCapacity = elRodCapacity[0]
            airHeatPumpCapacity = airHeatPumpCapacity[0] if airHeatPumpCapacity else 0
            if groundHeatPumpInputFlows:
                groundHeatPumpCapacity = groundHeatPumpCapacity[0] if groundHeatPumpCapacity else 0
            else:
                groundHeatPumpCapacity = groundHeatPumpCapacity[0] + groundHeatPumpCapacity[1] if groundHeatPumpCapacity else 0
            elRodCapacityTotal = elRodCapacityTotal + elRodCapacity
            airHeatPumpCapacityTotal = airHeatPumpCapacityTotal + airHeatPumpCapacity
            groundHeatPumpCapacityTotal = groundHeatPumpCapacityTotal + groundHeatPumpCapacity

    expr = (elRodCapacityTotal <= (airHeatPumpCapacityTotal + groundHeatPumpCapacityTotal))
    setattr(
        om,
        "electricRodSizeConstr",
        pyo.Constraint(expr=expr),
    )
    return om

def totalPVCapacityConstraint(om, numBuildings):
    pvOutFlows = [(i, o) for (i, o) in om.flows if ("pv" in i.label)]
    pvCapacityTotal = 0
    for b in range(1,numBuildings+1):
        pvCapacity = [om.InvestmentFlowBlock.invest[i, o] for (i, o) in pvOutFlows if ((f'__Building{b}') in o.label)]
        if pvCapacity:
            pvCapacity = pvCapacity[0]
            pvCapacityTotal = pvCapacityTotal + pvCapacity
    expr = (pvCapacityTotal <= 205)
    setattr(
        om,
        "PVSizeConstr",
        pyo.Constraint(expr=expr),
    )
    return om

def PVTElectricalThermalCapacityConstraint(om, numBuildings):
    pvtElOutFlows = [(i, o) for (i, o) in om.flows if ("elSource_pvt" in i.label)]
    pvtShOutFlows = [(i, o) for (i, o) in om.flows if ("heatSource_SHpvt" in i.label)]
    pvtDhwOutFlows = [(i, o) for (i, o) in om.flows if ("heatSource_DHWpvt" in i.label)]
    pvtT2OutFlows = [(i, o) for (i, o) in om.flows if ("heatSource_T2pvt" in i.label)]
    for b in range(1, numBuildings + 1):
        elCapacity = [om.InvestmentFlowBlock.invest[i, o] for (i, o) in pvtElOutFlows if ((f'__Building{b}') in o.label)]
        shCapacity = [om.InvestmentFlowBlock.invest[i, o] for (i, o) in pvtShOutFlows if ((f'__Building{b}') in o.label)]
        dhwCapacity = [om.InvestmentFlowBlock.invest[i, o] for (i, o) in pvtDhwOutFlows if ((f'__Building{b}') in o.label)]
        T2Capacity = [om.InvestmentFlowBlock.invest[i, o] for (i, o) in pvtT2OutFlows if ((f'__Building{b}') in o.label)]
        areaUnitCapEl = [getattr(om.flows[i, o].investment, 'space_el') for (i, o) in pvtElOutFlows if ((f'__Building{b}') in o.label)]
        areaUnitCapSh = [getattr(om.flows[i, o].investment, 'space') for (i, o) in pvtShOutFlows if ((f'__Building{b}') in o.label)]
        if elCapacity or shCapacity:
            elCapacity = elCapacity[0]
            shCapacity = shCapacity[0]
            areaUnitCapEl = areaUnitCapEl[0]
            areaUnitCapSh = areaUnitCapSh[0]
            expr1 = (elCapacity * areaUnitCapEl == shCapacity * areaUnitCapSh)
            setattr(
                om,
                "PVTSizeConstrElTh_B" + str(b),
                pyo.Constraint(expr=expr1),
            )
            if dhwCapacity:
                dhwCapacity = dhwCapacity[0]
                expr2 = (dhwCapacity == shCapacity)
                setattr(
                    om,
                    "PVTSizeConstrDhwSh_B" + str(b),
                    pyo.Constraint(expr=expr2),
                )
            if T2Capacity:
                T2Capacity = T2Capacity[0]
                expr3 = (T2Capacity == shCapacity)
                setattr(
                    om,
                    "PVTSizeConstrT2Sh_B" + str(b),
                    pyo.Constraint(expr=expr3),
                )
    return om

def STCThermalCapacityConstraint(om, numBuildings):
    stcShOutFlows = [(i, o) for (i, o) in om.flows if ("heatSource_SHsolarCollector" in i.label)]
    stcDhwOutFlows = [(i, o) for (i, o) in om.flows if ("heatSource_DHWsolarCollector" in i.label)]
    stcT2OutFlows = [(i, o) for (i, o) in om.flows if ("heatSource_T2solarCollector" in i.label)]
    for b in range(1, numBuildings + 1):
        shCapacity = [om.InvestmentFlowBlock.invest[i, o] for (i, o) in stcShOutFlows if ((f'__Building{b}') in o.label)]
        dhwCapacity = [om.InvestmentFlowBlock.invest[i, o] for (i, o) in stcDhwOutFlows if ((f'__Building{b}') in o.label)]
        T2Capacity = [om.InvestmentFlowBlock.invest[i, o] for (i, o) in stcT2OutFlows if ((f'__Building{b}') in o.label)]
        if shCapacity:
            shCapacity = shCapacity[0]
            if dhwCapacity:
                dhwCapacity = dhwCapacity[0]
                expr1 = (dhwCapacity == shCapacity)
                setattr(
                    om,
                    "STCSizeConstrDhwSh_B" + str(b),
                    pyo.Constraint(expr=expr1),
                )

            if T2Capacity:
                T2Capacity = T2Capacity[0]
                expr2 = (T2Capacity == shCapacity)
                setattr(
                    om,
                    "STCSizeConstrT2Sh_B" + str(b),
                    pyo.Constraint(expr=expr2),
                )
    return om


def grid_feed_in_limit_constraint(
        om: _solph.Model,
        number_of_buildings: int
) -> _solph.Model:
    """
    Limit the electricity fed into the grid to a share of the installed PV capacity.

    For every building with a feed-in limit and every time step t:

        feed-in(t) <= feed_in_limit * installed PV capacity

    feed_in_limit is read from the column ``feed_in_limit`` of the PV in the solar input
    (e.g. Top40: 0.6, FlexPV50: 0.5). Buildings without a value are not limited.
    The installed PV capacity (kWp) is the PV investment variable of the building.
    For a fixed PV size, set capacity_min = capacity_max in the solar input.

    Base version: one PV per building, buses not merged.
    The model needs a curtailment path (excess sink on electricityProdBus). Without it,
    the optimizer builds a smaller PV system to avoid the limit, or the model becomes
    infeasible if the PV size is fixed.

    :param om: oemof optimization model, built but not yet solved.
    :param number_of_buildings: number of buildings in the energy network.

    :return: the optimization model with one constraint ``feed_in_limit_<building>`` per limited building.

    :raises ValueError: if a feed_in_limit is not in (0, 1].
    """
    no_pv_found = True
    for building_nr in range(1, number_of_buildings + 1):
        building_label = _hlp.create_building_label(building_nr)
        pv_flow = _find_pv_flow(om, building_label)
        if pv_flow is None:
            continue
        no_pv_found = False
        feed_in_limit = getattr(om.flows[pv_flow].investment, _ent.SolarLabels.feed_in_limit, _np.nan)
        if _np.isnan(feed_in_limit):
            _log.error(f"No feed_in_limit found for {building_label}: PV feed-in limit not applied.")
            continue
        if not 0 < feed_in_limit <= 1:
            raise ValueError(f"feed_in_limit of {building_label} must be in (0, 1], got {feed_in_limit}")

        feed_in_flow = _find_feed_in_flow(om, building_label)
        if feed_in_flow is None:
            _log.warning(f"No feed-in flow found for {building_label}: PV feed-in limit not applied.")
            continue
        if not _has_curtailment_path(om, building_label):
            _log.warning(
                f"{building_label}: PV feed-in limit is active, but electricityProdBus has no excess sink. "
                f"Set excess = 1 on electricityProdBus, otherwise the optimizer may build a smaller "
                f"PV system or the model may become infeasible."
            )

        pv_capacity = om.InvestmentFlowBlock.invest[pv_flow]

        # Default arguments bind the values of this building (avoids late binding in the loop)
        def feed_in_limit_rule(model, t, flow=feed_in_flow, capacity=pv_capacity, limit=feed_in_limit):
            return model.flow[flow[0], flow[1], t] <= limit * capacity

        setattr(
            om,
            f"feed_in_limit_{building_label}",
            pyo.Constraint(om.TIMESTEPS, rule=feed_in_limit_rule),
        )
        logging.info(f"Optional constraint pv_feed_in_limit successfully added to the optimization model for {building_label}")

    if no_pv_found:
        logging.error(f"Optional constraint pv_feed_in_limit selected and no PV found.")

    return om


def _find_feed_in_flow(om: _solph.Model, building_label: str) -> _tp.Optional[tuple[_tp.Any, _tp.Any]]:
    """Return the feed-in flow (electricityBus -> excess sink) of a building, or None."""
    bus_label = f"{_ent.BusTypes.electricityBus}__{building_label}"
    sink_label = f"{_ent.BusesLabels.excess}{bus_label}"
    # TODO (next steps): merged buses / EnergyNetworkGroup -> one feed-in point without building suffix
    for inflow, outflow in om.flows:
        if inflow.label == bus_label and outflow.label == sink_label:
            return inflow, outflow
    return None


def _find_pv_flow(om: _solph.Model, building_label: str) -> _tp.Optional[tuple[_tp.Any, _tp.Any]]:
    """Return the output flow of the PV source of a building (pv, pv1, pv2, ...), or None."""
    pattern = _re.compile(rf"^{_ent.SolarTypes.pv}\d*__{building_label}$")
    pv_flows = [(inflow, outflow) for inflow, outflow in om.flows if pattern.match(inflow.label)]
    # TODO (next steps): more than one PV per building -> sum of the capacities
    return pv_flows[0] if pv_flows else None


def _has_curtailment_path(om: _solph.Model, building_label: str) -> bool:
    """Return True if electricityProdBus of a building has an excess sink to curtail PV."""
    sink_label = f"{_ent.BusesLabels.excess}{_ent.BusTypes.electricityProdBus}__{building_label}"
    return any(outflow.label == sink_label for _, outflow in om.flows)