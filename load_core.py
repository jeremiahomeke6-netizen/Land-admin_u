"""Load the Objective Two 4D cadastral model into PostgreSQL/PostGIS (schema cadastre)."""
import json, psycopg
DSN = 'host=localhost dbname=cadastre user=o3 password=o3pass'
L = json.load(open('/home/claude/maps/db/load.json'))
SCHEMA = """
DROP SCHEMA IF EXISTS cadastre CASCADE; CREATE SCHEMA cadastre; SET search_path = cadastre, public;
CREATE EXTENSION IF NOT EXISTS btree_gist;
CREATE TABLE la_administrativesource(source_id text PRIMARY KEY, town text NOT NULL, sheet text, entry text, file_ref text, file_date date, map_date date NOT NULL, conf text);
CREATE TABLE lineage_event(event_id text PRIMARY KEY, source_id text NOT NULL REFERENCES la_administrativesource, town text NOT NULL, block text NOT NULL, type text,
  parents int[] NOT NULL, children int[] NOT NULL, valid_date date NOT NULL, recorded_date date NOT NULL, CHECK (valid_date <= recorded_date));
CREATE TABLE la_spatialunit(su_id text PRIMARY KEY, town text NOT NULL, block text NOT NULL, block_name text, parcel_no int, area_m2 numeric, regime text, number_source text,
  corridor_status text, eo_built_share numeric, verification_route text, g geometry(MultiPolygon,4326) NOT NULL);
CREATE TABLE la_spatialunit_version(version_id serial PRIMARY KEY, town text NOT NULL, block text NOT NULL, parcel_no int NOT NULL, su_id text REFERENCES la_spatialunit,
  kind text NOT NULL CHECK (kind IN ('mapped','reconstructed','proposed')), valid_time daterange NOT NULL, recorded_time tstzrange NOT NULL, event_id text REFERENCES lineage_event,
  g geometry(MultiPolygon,4326) NOT NULL,
  EXCLUDE USING gist (town WITH =, block WITH =, parcel_no WITH =, valid_time WITH &&, recorded_time WITH &&) WHERE (kind <> 'proposed'));
CREATE TABLE gnss_observation(obs_id text PRIMARY KEY, town text NOT NULL, distance_m numeric, domain text, g geometry(Point,4326) NOT NULL);
CREATE INDEX ON la_spatialunit USING gist(g); CREATE INDEX ON la_spatialunit_version USING gist(g); CREATE INDEX ON gnss_observation USING gist(g);
CREATE INDEX ON la_spatialunit_version(town, block, parcel_no);
CREATE FUNCTION parcels_asof(p_town text, p_valid date, p_known timestamptz) RETURNS SETOF la_spatialunit_version LANGUAGE sql STABLE AS
 $$ SELECT * FROM cadastre.la_spatialunit_version WHERE town = p_town AND kind <> 'proposed' AND valid_time @> p_valid AND recorded_time @> p_known $$;
"""
def nn(v): return None if v in (None, 'None', '', 'nan') else v
with psycopg.connect(DSN, autocommit=True) as c:
    c.execute(SCHEMA)
    def ins(sql, rows):
        rows = [{k: nn(v) for k, v in r.items()} for r in rows]
        for i in range(0, len(rows), 500): c.execute(sql, [json.dumps(rows[i:i + 500])])
    ins("""INSERT INTO cadastre.la_administrativesource SELECT source_id, town, sheet, entry, file_ref, file_date::date, map_date::date, conf FROM json_to_recordset(%s::json)
      AS x(source_id text, town text, sheet text, entry text, file_ref text, file_date text, map_date text, conf text)""", L['source'])
    ev = [dict(e, parents=json.loads(e['parents']) if isinstance(e['parents'], str) else e['parents'], children=json.loads(e['children']) if isinstance(e['children'], str) else e['children']) for e in L['event']]
    ins("""INSERT INTO cadastre.lineage_event SELECT event_id, source_id, town, block, type, ARRAY(SELECT json_array_elements_text(parents)::int), ARRAY(SELECT json_array_elements_text(children)::int), valid_date::date, recorded_date::date
      FROM json_to_recordset(%s::json) AS x(event_id text, source_id text, town text, block text, type text, parents json, children json, valid_date text, recorded_date text)""", ev)
    ins("""INSERT INTO cadastre.la_spatialunit SELECT su_id, town, block, block_name, parcel_no::int, area_m2::numeric, regime, number_source, corridor_status, eo_built_share::numeric, verification_route, ST_Multi(ST_MakeValid(ST_GeomFromText(wkt,4326)))
      FROM json_to_recordset(%s::json) AS x(su_id text, town text, block text, block_name text, parcel_no text, area_m2 text, regime text, number_source text, corridor_status text, eo_built_share text, verification_route text, wkt text)""", L['su'])
    ins("""INSERT INTO cadastre.la_spatialunit_version(town, block, parcel_no, su_id, kind, valid_time, recorded_time, event_id, g)
      SELECT town, block, parcel_no::int, su_id, kind, daterange(v_lo::date, v_hi::date), tstzrange(r_lo::timestamptz, r_hi::timestamptz), event_id, ST_Multi(ST_CollectionExtract(ST_MakeValid(ST_GeomFromText(wkt,4326)),3))
      FROM json_to_recordset(%s::json) AS x(town text, block text, parcel_no text, su_id text, kind text, v_lo text, v_hi text, r_lo text, r_hi text, event_id text, wkt text)""", L['version'])
    ins("""INSERT INTO cadastre.gnss_observation SELECT obs_id, town, distance_m::numeric, domain, ST_GeomFromText(wkt,4326) FROM json_to_recordset(%s::json) AS x(obs_id text, town text, distance_m text, domain text, wkt text)""", L['obs'])
    for t in ['la_administrativesource', 'lineage_event', 'la_spatialunit', 'la_spatialunit_version', 'gnss_observation']:
        print(t, c.execute(f'SELECT count(*) FROM cadastre.{t}').fetchone()[0])
