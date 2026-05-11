from __future__ import annotations

import csv
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

from ant_upload_checker.discovery_clients import TmdbMovie


DISCOVERY_MEMORY_COLUMNS = [
    "TMDb ID",
    "IMDb ID",
    "Movie title",
    "Movie year",
    "Release date",
    "Searched at",
    "Outcome",
]


class DiscoveryMemory:
    def __init__(
        self,
        memory_file_path: Path,
        now_function: Optional[Callable[[], datetime]] = None,
    ):
        self.memory_file_path = memory_file_path
        self.now_function = now_function or _utc_now

    def load_tmdb_ids(self) -> set[int]:
        if not self.memory_file_path.exists():
            return set()

        tmdb_ids = set()
        with self.memory_file_path.open(
            "r", newline="", encoding="utf-8-sig"
        ) as memory_file:
            reader = csv.DictReader(memory_file)
            for row in reader:
                try:
                    tmdb_ids.add(int(row.get("TMDb ID") or ""))
                except ValueError:
                    continue

        return tmdb_ids

    def append_movie(self, movie: TmdbMovie, outcome: str) -> None:
        self.memory_file_path.parent.mkdir(parents=True, exist_ok=True)
        should_write_header = (
            not self.memory_file_path.exists()
            or self.memory_file_path.stat().st_size == 0
        )

        with self.memory_file_path.open(
            "a", newline="", encoding="utf-8"
        ) as memory_file:
            writer = csv.DictWriter(
                memory_file, fieldnames=DISCOVERY_MEMORY_COLUMNS
            )
            if should_write_header:
                writer.writeheader()
            writer.writerow(
                {
                    "TMDb ID": movie.tmdb_id,
                    "IMDb ID": movie.imdb_id,
                    "Movie title": movie.title,
                    "Movie year": movie.year or "",
                    "Release date": movie.release_date,
                    "Searched at": self.now_function()
                    .replace(microsecond=0)
                    .isoformat(),
                    "Outcome": outcome,
                }
            )


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)
