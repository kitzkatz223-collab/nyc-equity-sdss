import os
import json
from pathlib import Path
from decimal import Decimal

import psycopg2
from psycopg2.extras import RealDictCursor


OUTPUT = Path(__file__).parent / "docs" / "data"
OUTPUT.mkdir(parents=True, exist_ok=True)

password = os.environ.get("SDSS_DB_PASSWORD")
if not password:
    raise RuntimeError("Set SDSS_DB_PASSWORD before running this script.")

def save_json(filename, data):
    path = OUTPUT / filename
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, default=float)
    print(f"Exported {path} ({path.stat().st_size:,} bytes)")

conn = psycopg2.connect(
    host=os.environ.get("SDSS_DB_HOST", "127.0.0.1"),
    port=os.environ.get("SDSS_DB_PORT", "5432"),
    dbname=os.environ.get("SDSS_DB_NAME", "nyc_sdss"),
    user=os.environ.get("SDSS_DB_USER", "sdss_reader"),
    password=password,
)

try:
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        # 1. Export neighborhood attributes and WGS84 geometry.
        cur.execute("""
            SELECT
                nta2020,
                neighborhood,
                borough,
                sq_mi,
                stations_qtr_mi,
                ada_qtr_mi,
                stations_per_sqmi,
                pct_ada_nearby,
                pct_parkland,
                f_transit,
                f_ada,
                f_parks,
                ST_AsGeoJSON(ST_Transform(geom, 4326))::json AS geometry
            FROM sdss_api.mv_nta_equity_base
            ORDER BY borough, neighborhood;
        """)

        features = []
        for row in cur.fetchall():
            geometry = row.pop("geometry")
            features.append({
                "type": "Feature",
                "geometry": geometry,
                "properties": dict(row),
            })

        save_json("nyc_nta_base.geojson", {
            "type": "FeatureCollection",
            "features": features,
        })

        # 2. Export the Hunter College five-minute isochrone.
        cur.execute("""
            SELECT
                id,
                reachable_intersections,
                area_sq_mi,
                ST_AsGeoJSON(geom)::json AS geometry
            FROM sdss_api.v_hunter_5min_isochrone;
        """)

        rows = cur.fetchall()
        isochrone_features = []
        for row in rows:
            geometry = row.pop("geometry")
            isochrone_features.append({
                "type": "Feature",
                "geometry": geometry,
                "properties": dict(row),
            })

        save_json("isochrone_5min.geojson", {
            "type": "FeatureCollection",
            "features": isochrone_features,
        })

        # 3. Export normal and Lexington-closure route scenarios.
        route_scenarios = {
            "start": {
                "longitude": -73.9678966,
                "latitude": 40.7711075,
            },
            "end": {
                "longitude": -73.9630639,
                "latitude": 40.7690695,
            },
            "scenarios": {},
        }

        for name, close_lexington in [
            ("normal", False),
            ("lexington_closed", True),
        ]:
            cur.execute("""
                SELECT
                    seq,
                    street_name,
                    seg_sec,
                    total_sec,
                    ST_AsGeoJSON(geom)::json AS geometry
                FROM sdss_api.fn_route_nyc(
                    %s::double precision,
                    %s::double precision,
                    %s::double precision,
                    %s::double precision,
                    %s
                );
            """, (
                -73.9678966,
                40.7711075,
                -73.9630639,
                40.7690695,
                close_lexington,
            ))

            route_rows = []
            for row in cur.fetchall():
                geometry = row.pop("geometry")
                route_rows.append({
                    "type": "Feature",
                    "geometry": geometry,
                    "properties": dict(row),
                })

            route_scenarios["scenarios"][name] = {
                "count": len(route_rows),
                "features": route_rows,
            }

        save_json("routes_scenarios.json", route_scenarios)

finally:
    conn.close()

print("Static data export completed.")
