"""Constantes compartidas de AresTV."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ART = ROOT / "arte" / "figcraft"
TABS = {
    "TV en vivo": ("live", "get_live_streams", "get_live_categories"),
    "Películas": ("movie", "get_vod_streams", "get_vod_categories"),
    "Series": ("series", "get_series", "get_series_categories"),
}
FEATURE = "The Batman (2022)"
CACHE_TTL = 6 * 3600
PAGINA = 30
