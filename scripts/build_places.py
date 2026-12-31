"""Build van_display/data/places.tsv from a GeoNames country dump (CC BY 4.0).

    curl -O https://download.geonames.org/export/dump/NZ.zip && unzip NZ.zip
    python scripts/build_places.py NZ.txt

Keeps named, current populated places (towns, villages, localities, suburbs) as
name, lat, lon, population, kind. Used offline for "Near Lake Tekapo".
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "van_display" / "data" / "places.tsv"
# Populated places, minus historical (PPLH), abandoned (PPLQ), destroyed (PPLW),
# religious (PPLR), farm villages (PPLF) and unnamed areas.
KEEP = {"PPL", "PPLA", "PPLA2", "PPLA3", "PPLA4", "PPLC", "PPLL", "PPLS", "PPLX"}
# Known errors in the GeoNames data, by geonameid.
BAD = {
    "2180221",  # "Waikowhai", pop. 5550, in the Southern Alps: an Auckland suburb misplaced
}


def main(src: str) -> None:
    rows = []
    with open(src, encoding="utf-8", newline="") as f:
        for r in csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE):
            if len(r) < 15 or r[6] != "P" or r[7] not in KEEP or r[0] in BAD:
                continue
            name = r[1].strip()
            if not name or "\t" in name:
                continue
            kind = "suburb" if r[7] == "PPLX" else "place"
            rows.append((name, round(float(r[4]), 5), round(float(r[5]), 5), int(r[14] or 0), kind))
    rows.sort(key=lambda row: (row[1], row[2]))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8", newline="") as f:
        f.write("# GeoNames (geonames.org), CC BY 4.0. Built by scripts/build_places.py\n")
        writer = csv.writer(f, delimiter="\t", lineterminator="\n")
        writer.writerows(rows)
    print(f"wrote {len(rows)} places to {OUT}")


if __name__ == "__main__":
    main(sys.argv[1])
