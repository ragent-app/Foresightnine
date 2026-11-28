"""Method packs available after an issuer's disclosure qualifies for a sector plugin."""

from dataclasses import dataclass
from enum import StrEnum


class SectorPluginId(StrEnum):
    US_LARGE_BANK = "us_large_bank_v4a"
    US_REIT = "us_reit_v4b"
    US_INSURER = "us_insurer_v4c"


@dataclass(frozen=True)
class SectorMethod:
    pack_id: str
    candidate_sic: tuple[range, ...]

    def accepts_sic(self, sic: str | None) -> bool:
        if not sic or len(sic) != 4 or not sic.isascii() or not sic.isdecimal():
            return False
        code = int(sic)
        return any(code in candidates for candidates in self.candidate_sic)


SECTOR_METHODS = {
    SectorPluginId.US_LARGE_BANK: SectorMethod("kpi_us_large_banks", (range(6020, 6037), range(6211, 6212))),
    SectorPluginId.US_REIT: SectorMethod("kpi_us_reits", (range(6798, 6799),)),
    SectorPluginId.US_INSURER: SectorMethod("kpi_us_insurers", (range(6300, 6411),)),
}


def qualified_method(plugin_id: str | None, sic: str | None) -> SectorMethod | None:
    """Look up a method for an already-qualified issuer, checking its SIC scope."""
    method = SECTOR_METHODS.get(plugin_id)
    return method if method and method.accepts_sic(sic) else None
