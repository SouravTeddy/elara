from __future__ import annotations
import functools
import json
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Neighborhood:
    id: str
    name: str
    lat: float
    lon: float


def _seed_path(city_id: str) -> Path:
    return Path(__file__).parent / "seed" / f"{city_id}.json"


@functools.lru_cache(maxsize=None)
def load_neighborhoods(city_id: str) -> list[Neighborhood]:
    path = _seed_path(city_id)
    if not path.exists():
        raise ValueError(f"city_not_found: {city_id}")
    data = json.loads(path.read_text())
    return [
        Neighborhood(id=n["id"], name=n["name"], lat=n["lat"], lon=n["lon"])
        for n in data["neighborhoods"]
    ]


def neighborhood_names(city_id: str) -> list[str]:
    return [n.name for n in load_neighborhoods(city_id)]


def find_neighborhood(city_id: str, name: str) -> Neighborhood | None:
    target = name.strip().lower()
    for n in load_neighborhoods(city_id):
        if n.name.strip().lower() == target:
            return n
    return None
