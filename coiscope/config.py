"""Run configuration.

All behaviour that a researcher might reasonably want to vary is collected
here, persisted to ``coiscope.json`` in the working directory, and recorded
in every output file so that runs can be reproduced exactly.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, asdict, field


CONFIG_FILENAME = "coiscope.json"


@dataclass
class Config:
    # --- SEC EDGAR access -------------------------------------------------
    # The SEC requires a User-Agent that identifies the requester, e.g.
    # "Bocconi University research alessandro@example.com".
    contact: str = ""
    requests_per_second: float = 5.0
    max_retries: int = 4
    timeout: int = 30
    cache_dir: str = field(default_factory=lambda: os.path.join(os.getcwd(), "edgar_cache"))
    # Parallel workers for batch runs. Threads share one rate-limited EDGAR
    # client, so this overlaps latency/parsing without exceeding the SEC
    # request budget.
    parallel_workers: int = 4

    # --- Scoring options --------------------------------------------------
    # Count "received customary fees" style statements (no dollar amount)
    # toward the Past-Fees sub-item of COI_Material_Ties. Appendix-style
    # coding instructions require "past fees paid" to be disclosed but do
    # not require an amount; set False for the stricter amount-only reading.
    count_unquantified_past_fees: bool = True
    # Treat fees expressed as a percentage of transaction value
    # (e.g. "0.75% of the transaction value") as a disclosed amount.
    percentage_counts_as_amount: bool = True

    # --- Output -----------------------------------------------------------
    output_dir: str = field(default_factory=os.getcwd)

    def user_agent(self) -> str:
        """The User-Agent sent to EDGAR. The contact is never made up: the
        client refuses to send a request while it is empty."""
        return f"COIScope academic research {self.contact.strip()}".strip()

    # --- persistence --------------------------------------------------

    def save(self, directory: str | None = None) -> str:
        path = os.path.join(directory or os.getcwd(), CONFIG_FILENAME)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(asdict(self), fh, indent=2)
        return path

    @classmethod
    def load(cls, directory: str | None = None) -> "Config":
        path = os.path.join(directory or os.getcwd(), CONFIG_FILENAME)
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as fh:
                    data = json.load(fh)
                known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
                return cls(**{k: v for k, v in data.items() if k in known})
            except (json.JSONDecodeError, TypeError, OSError):
                pass
        return cls()

    def scoring_fingerprint(self) -> dict:
        """The subset of options that affect scores (for the audit trail)."""
        return {
            "count_unquantified_past_fees": self.count_unquantified_past_fees,
            "percentage_counts_as_amount": self.percentage_counts_as_amount,
        }
