"""Data sources. To add one, create a module with this contract and register it below:

    NAME: str                                   # used in config.yaml
    fetch(regions: list[str]) -> DataFrame      # monthly rows dated the 1st of the month:
                                                #   date, [region,] numeric columns...
                                                #   include `region` only for regional data
    validate(df, regions, today=None) -> None   # raise ValueError listing every problem

Every numeric column then becomes a model feature (level + 3-month change) automatically.
"""
from infra.sources import aeso_pool, boc_fx, boc_rates, eia, fred_commodities, imf_lithium

SOURCES = {m.NAME: m for m in (fred_commodities, boc_rates, boc_fx, imf_lithium, eia, aeso_pool)}
