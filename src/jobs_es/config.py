"""User search profiles and TOML configuration loader for jobs-es."""
from dataclasses import dataclass, field
from pathlib import Path
import tomllib

PROFILES: dict[str, dict] = {
    "general": {
        "sources": None,
        "exclude_sectors": ["hosteleria"],
        "min_hourly": 0.0,
        "description": "Default Spain logistics, retail & industrial sources",
    },
    "logistics": {
        "sources": ["amazon", "correos", "randstad", "jobandtalent"],
        "exclude_sectors": ["hosteleria"],
        "min_hourly": 0.0,
        "description": "Logistics, warehouse & delivery focus",
    },
    "catalunya": {
        "sources": ["feinaactiva", "mercadona", "lidl", "dia", "amazon"],
        "exclude_sectors": ["hosteleria"],
        "min_hourly": 0.0,
        "description": "Catalunya (SOC Feina Activa) + national retail/logistics",
    },
    "hospitality": {
        "sources": ["jobeka", "randstad", "jobandtalent"],
        "exclude_sectors": [],
        "min_hourly": 0.0,
        "description": "Includes hospitality sector without default exclusion",
    },
    "all": {
        "sources": "ALL",
        "exclude_sectors": [],
        "min_hourly": 0.0,
        "description": "Every registered source without sector exclusion",
    },
}


@dataclass(frozen=True)
class SearchConfig:
    profile: str = "general"
    sources: list[str] | None = None
    exclude_sectors: list[str] = field(default_factory=lambda: ["hosteleria"])
    min_hourly: float = 0.0
    budget: int = 200
    pages: int = 12


def load_config(path: str | Path | None = None, profile: str = "general") -> SearchConfig:
    """Load a SearchConfig from a profile name and optional TOML file."""
    data: dict = {}
    if path is not None:
        raw = Path(path).read_text(encoding="utf-8")
        data = tomllib.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("TOML root must be a table")
        if profile == "general" and "profile" in data:
            profile = str(data["profile"])

    if profile not in PROFILES:
        raise ValueError(f"Unknown profile {profile!r}; expected one of {sorted(PROFILES)}")

    base = PROFILES[profile]
    sources = data.get("sources", base["sources"])
    if isinstance(sources, list):
        sources = [str(s).strip() for s in sources if str(s).strip()]
    elif sources not in (None, "ALL"):
        raise ValueError("'sources' must be a list of source names or 'ALL'")

    exclude_sectors = data.get("exclude_sectors", base["exclude_sectors"])
    if not isinstance(exclude_sectors, list):
        raise ValueError("'exclude_sectors' must be a list of sector names")
    exclude_sectors = [str(s).strip() for s in exclude_sectors if str(s).strip()]

    min_hourly = float(data.get("min_hourly", base["min_hourly"]))
    if min_hourly < 0:
        raise ValueError("'min_hourly' must be >= 0")

    budget = int(data.get("budget", 200))
    pages = int(data.get("pages", 12))
    if budget < 0 or pages < 1:
        raise ValueError("'budget' must be >= 0 and 'pages' >= 1")

    return SearchConfig(
        profile=profile,
        sources=sources,
        exclude_sectors=exclude_sectors,
        min_hourly=min_hourly,
        budget=budget,
        pages=pages,
    )
