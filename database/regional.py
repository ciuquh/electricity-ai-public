"""Persistence for markets with UTC timestamps and market-specific factors."""

import json
from datetime import datetime

from database.db import get_connection

SCHEMA = """
CREATE TABLE IF NOT EXISTS regional_observations (
    region VARCHAR(48) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    utc_datetime DATETIME NOT NULL,
    load_mw DOUBLE,
    price DOUBLE,
    factors JSON NOT NULL,
    PRIMARY KEY (region, utc_datetime)
) ENGINE=InnoDB
"""

UPSERT = """
INSERT INTO regional_observations (region, utc_datetime, load_mw, price, factors)
VALUES (%s, %s, %s, %s, %s) AS incoming
ON DUPLICATE KEY UPDATE
    load_mw = COALESCE(incoming.load_mw, regional_observations.load_mw),
    price = COALESCE(incoming.price, regional_observations.price),
    factors = JSON_MERGE_PATCH(regional_observations.factors, incoming.factors)
"""


def import_rows(region, rows):
    with get_connection() as connection, connection.cursor() as cursor:
        cursor.execute(SCHEMA)
        batch = []
        count = 0
        for timestamp, load, price, factors in rows:
            batch.append((region, timestamp, load, price, json.dumps(factors, allow_nan=False)))
            if len(batch) == 1000:
                cursor.executemany(UPSERT, batch)
                count += len(batch)
                batch.clear()
        if batch:
            cursor.executemany(UPSERT, batch)
            count += len(batch)
        connection.commit()
    return count


def observations(region: str, start: datetime | None = None, end: datetime | None = None):
    conditions = ["region = %s"]
    parameters = [region]
    if start is not None:
        conditions.append("utc_datetime >= %s")
        parameters.append(start)
    if end is not None:
        conditions.append("utc_datetime <= %s")
        parameters.append(end)
    with get_connection() as connection, connection.cursor() as cursor:
        cursor.execute(SCHEMA)
        cursor.execute(
            "SELECT utc_datetime, load_mw, price, factors FROM regional_observations WHERE "
            + " AND ".join(conditions) + " ORDER BY utc_datetime",
            parameters,
        )
        return [
            (timestamp, load, price, json.loads(factors))
            for timestamp, load, price, factors in cursor.fetchall()
        ]


def latest_actual(region: str):
    with get_connection() as connection, connection.cursor() as cursor:
        cursor.execute(SCHEMA)
        cursor.execute(
            """SELECT MAX(utc_datetime) FROM regional_observations
               WHERE region = %s AND (load_mw IS NOT NULL OR price IS NOT NULL)""",
            (region,),
        )
        return cursor.fetchone()[0]
