
import os
from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS
import psycopg2
from psycopg2.extras import RealDictCursor

app = Flask(__name__, static_folder="docs")
CORS(app)

DB_CONFIG = {
    "host": os.getenv("SDSS_DB_HOST", "127.0.0.1"),
    "port": int(os.getenv("SDSS_DB_PORT", "5432")),
    "dbname": os.getenv("SDSS_DB_NAME", "nyc_sdss"),
    "user": os.getenv("SDSS_DB_USER", "sdss_reader"),
    "password": os.getenv("SDSS_DB_PASSWORD", ""),
    "connect_timeout": 5,
}

def get_db():
    if not DB_CONFIG["password"]:
        raise RuntimeError("Set the SDSS_DB_PASSWORD environment variable.")
    conn = psycopg2.connect(**DB_CONFIG)
    conn.set_session(readonly=True, autocommit=True)
    with conn.cursor() as cur:
        cur.execute("SET statement_timeout = 8000")
    return conn

@app.route("/")
def index():
    return send_from_directory("docs", "index.html")

@app.route("/data/<path:filename>")
def data_files(filename):
    return send_from_directory("docs/data", filename)

@app.route("/api/health")
def health():
    try:
        conn = get_db()
        with conn.cursor() as cur:
            cur.execute("SELECT PostGIS_Version()")
            version = cur.fetchone()[0]
        conn.close()
        return jsonify(status="ok", database="connected",
                       postgis=version)
    except Exception as e:
        return jsonify(status="error", message=str(e)), 500

@app.route("/api/score")
def score():
    try:
        method = request.args.get("method", "wlc").lower()
        if method not in ("wlc", "fuzzy_and"):
            return jsonify(error="method must be wlc or fuzzy_and"), 400

        weights = [
            float(request.args.get("w_transit", 0.34)),
            float(request.args.get("w_ada", 0.33)),
            float(request.args.get("w_parks", 0.33)),
        ]
        min_score = float(request.args.get("min_score", 0.0))

        if any(w < 0 or w > 1 for w in weights):
            return jsonify(error="Weights must be between 0 and 1"), 400
        if not 0 <= min_score <= 1:
            return jsonify(error="min_score must be between 0 and 1"), 400
        if method == "wlc" and abs(sum(weights) - 1) > 0.005:
            return jsonify(error="WLC weights must sum to 1"), 400

        conn = get_db()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """SELECT neighborhood, borough, stations_per_sqmi,
                              pct_ada_nearby, pct_parkland, sdss_score,
                              boro_rank,
                              ST_AsGeoJSON(geom_wgs84)::json AS geometry
                       FROM sdss_api.fn_score_nyc_mcda(%s,%s,%s,%s,%s)""",
                    (*weights, min_score, method)
                )
                rows = cur.fetchall()
            return jsonify(method=method, count=len(rows), results=rows)
        finally:
            conn.close()
    except ValueError:
        return jsonify(error="Invalid numeric parameter"), 400
    except Exception as e:
        return jsonify(error=str(e)), 500

@app.route("/api/isochrone")
def isochrone():
    try:
        conn = get_db()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """SELECT ST_AsGeoJSON(geom)::json AS geometry
                       FROM sdss_api.v_hunter_5min_isochrone"""
                )
                rows = cur.fetchall()
            return jsonify(count=len(rows), results=rows)
        finally:
            conn.close()
    except Exception as e:
        return jsonify(error=str(e)), 500

@app.route("/api/route")
def route():
    try:
        start_lon = float(request.args.get("lon1", -73.98502720))
        start_lat = float(request.args.get("lat1", 40.75866790))
        end_lon = float(request.args.get("lon2", -73.98507950))
        end_lat = float(request.args.get("lat2", 40.75859680))
        close_lexington = request.args.get(
            "close_lexington", "false"
        ).lower() in ("true", "1", "yes")

        coords = [start_lon, start_lat, end_lon, end_lat]
        if not all(-180 <= x <= 180 for x in coords):
            return jsonify(error="Coordinates out of range"), 400
        if not (-90 <= start_lat <= 90 and -90 <= end_lat <= 90):
            return jsonify(error="Latitude out of range"), 400

        conn = get_db()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """SELECT seq, street_name, seg_sec, total_sec,
                              ST_AsGeoJSON(geom)::json AS geometry
                       FROM sdss_api.fn_route_nyc(
                           %s::double precision, %s::double precision,
                           %s::double precision, %s::double precision,
                           %s
                       )""",
                    (start_lon, start_lat, end_lon, end_lat,
                     close_lexington)
                )
                rows = cur.fetchall()
            return jsonify(count=len(rows), results=rows)
        finally:
            conn.close()
    except ValueError:
        return jsonify(error="Invalid coordinate"), 400
    except Exception as e:
        return jsonify(error=str(e)), 500

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
