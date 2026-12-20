from typing import Optional
from contextlib import asynccontextmanager
import re
from datetime import datetime, timezone

# pyrefly: ignore [missing-import]
from fastapi import FastAPI, HTTPException, Query, Request
# pyrefly: ignore [missing-import]
from fastapi.middleware.cors import CORSMiddleware
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from db_connector import DBConnector
from auth_routes import router as auth_router, _get_current_user
from mqtt_controller import sende_intervall_downlink, DownlinkFehler
from auth import create_default_users
from sensor_interval import (
    ermittle_sendeintervall,
    pruefe_intervallaenderung,
)
import json


# die ids bleiben metadaten, die influx-abfrage läuft über tag "name"
SENSORS = {
    "0060294B": {
        "city": "Bochum",
        "area": "RUB",
        "place": "Botanischer Garten",
        "bed": "Berta",
        "bed_position": "Unten",
        "substrate": "5 % Pflanzenkohle",
    },
    "00612B28": {
        "city": "Bochum",
        "area": "RUB",
        "place": "Botanischer Garten",
        "bed": "Berta",
        "bed_position": "Oben",
        "substrate": "5 % Pflanzenkohle",
    },
    "0060294C": {
        "city": "Bochum",
        "area": "RUB",
        "place": "Botanischer Garten",
        "bed": "Carla",
        "bed_position": "Unten",
        "substrate": "10 % Pflanzenkohle",
    },
    "00612B1F": {
        "city": "Bochum",
        "area": "RUB",
        "place": "Botanischer Garten",
        "bed": "Carla",
        "bed_position": "Oben",
        "substrate": "10 % Pflanzenkohle",
    },
    "0060294E": {
        "city": "Bochum",
        "area": "RUB",
        "place": "Botanischer Garten",
        "bed": "Ilse",
        "bed_position": "Unten",
        "substrate": "Sand",
    },
    "0060294A": {
        "city": "Bochum",
        "area": "RUB",
        "place": "Botanischer Garten",
        "bed": "Ilse",
        "bed_position": "Oben",
        "substrate": "Sand",
    },
    # Neuer Standort: BOase. Diese Sensoren sind keine Positionen der
    # bisherigen Beete und werden deshalb nicht in BEDS eingetragen.
    "00612240": {
        "city": "Bochum",
        "area": "RUB",
        "place": "BOase",
        "bed": "BBB",
        "bed_position": "Oben",
        "substrate": "Sand",
        "display_name": "E01-LB",
        "sensor_type": "E01-LB",
        "measurements": ["soil_moisture", "soil_temperature", "soil_ec"],
    },
    "00603595": {
        "city": "Bochum",
        "area": "RUB",
        "place": "BOase",
        "bed": "PH",
        "bed_position": "Oben",
        "substrate": "Sand",
        "display_name": "SPH01-LB",
        "sensor_type": "SPH01-LB",
        "measurements": ["soil_ph", "soil_temperature"],
    },
}


# hier stehen nur infos, die nicht als messwert aus influx kommen
BEDS = {
    "carla": {
        "substrate": "10 % Pflanzenkohle",
        "unten": "0060294C",
        "oben": "00612B1F"
    },
    "berta": {
        "substrate": "5 % Pflanzenkohle",
        "unten": "0060294B",
        "oben" : "00612B28"
    },
    "ilse": {
        "substrate": "Sand",
        "oben": "0060294A",
        "unten": "0060294E" 
    },
}

db_connector = DBConnector()


@asynccontextmanager
async def lifespan(_app):
    # testet beim start einmal die db, beendet die api bei einem fehler aber nicht
    if db_connector.check_connection():
        print("influxdb ist verbunden")

        try:
            create_default_users()
        except Exception as error:
            print(f"user konnten nicht angelegt werden: {error}")
    else:
        print("api läuft, aber influxdb ist noch nicht erreichbar")

    yield


app = FastAPI(
    title="Smart Gardening API",
    version="2.0.0",
    lifespan=lifespan,
)


# cors erlaubt dem getrennt gestarteten frontend die api-abfragen
# allow_credentials muss True sein damit der browser den httponly-cookie mitsenden darf
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://sr-labor.ddns.net:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# auth-routen einbinden
app.include_router(auth_router)


def validate_time_range(time_range: str) -> str:
    cleaned = time_range.strip()
    # erlaubt z.B. 5d, 2h, 30m, 10s, 1w, 1mo, 1y (auch mit führendem Minus -5d)
    if re.match(r"^-?\d+([smhdwMy]|mo)$", cleaned, re.IGNORECASE):
        return cleaned
    raise HTTPException(
        status_code=400,
        detail=f"Ungültiger time_range '{time_range}'. Erlaubt sind z. B. 5d (5 Tage), 2h (2 Stunden), 30m, 1w.",
    )


def query_sensor_from_database(sensor_id):
    # fragt einen einzelnen sensor per id aus influx ab
    try:
        return db_connector.get_latest_values_by_id(sensor_id)
    except Exception as error:
        print(f"influxdb-abfrage fehlgeschlagen: {error}")
        raise HTTPException(
            status_code=503,
            detail="InfluxDB ist gerade nicht erreichbar.",
        ) from error


def query_all_sensors_from_database():
    # fragt alle bekannten sensoren per id aus influx ab
    try:
        all_ids = list(SENSORS.keys())
        return db_connector.get_latest_values_by_ids(all_ids)
    except Exception as error:
        print(f"influxdb-abfrage fehlgeschlagen: {error}")
        raise HTTPException(
            status_code=503,
            detail="InfluxDB ist gerade nicht erreichbar.",
        ) from error


def query_sensor_history_from_database(sensor_id: str, time_range: str = "5d"):
    # fragt die historischen werte eines einzelnen sensors aus influx ab
    try:
        return db_connector.get_history_by_id(sensor_id, time_range=time_range)
    except Exception as error:
        print(f"influxdb-abfrage fehlgeschlagen: {error}")
        raise HTTPException(
            status_code=503,
            detail="InfluxDB ist gerade nicht erreichbar.",
        ) from error


def query_sensors_history_from_database(sensor_ids: list, time_range: str = "5d"):
    # fragt die historischen werte mehrerer sensoren aus influx ab
    try:
        return db_connector.get_history_by_ids(sensor_ids, time_range=time_range)
    except Exception as error:
        print(f"influxdb-abfrage fehlgeschlagen: {error}")
        raise HTTPException(
            status_code=503,
            detail="InfluxDB ist gerade nicht erreichbar.",
        ) from error


def query_all_sensors_history_from_database(time_range: str = "5d"):
    # fragt die historischen werte aller bekannten sensoren für das dashboard aus influx ab
    try:
        all_ids = list(SENSORS.keys())
        return db_connector.get_dashboard_history(all_ids, time_range=time_range)
    except Exception as error:
        print(f"influxdb-abfrage fehlgeschlagen: {error}")
        raise HTTPException(
            status_code=503,
            detail="InfluxDB ist gerade nicht erreichbar.",
        ) from error


def build_sensor_response(sensor_id, db_data):
    # baut die api-antwort für einen einzelnen sensor zusammen
    metadata = SENSORS[sensor_id]
    return {
        "sensor_id": sensor_id,
        **metadata,
        "values": db_data["values"],
        "updated_at": db_data["updated_at"],
    }


def build_sensor_history_response(sensor_id: str, history_data: list):
    # baut die api-antwort für die historie eines einzelnen sensors zusammen
    metadata = SENSORS[sensor_id]
    return {
        "sensor_id": sensor_id,
        **metadata,
        "history": history_data,
        "count": len(history_data),
    }


def build_bed_response(bed_name, bed_config, all_db_data):
    # baut die api-antwort für ein beet mit oben/unten zusammen
    sensors = []
    for position in ("oben", "unten"):
        sid = bed_config.get(position)
        if sid and sid in all_db_data:
            sensors.append(build_sensor_response(sid, all_db_data[sid]))
    return {
        "name": bed_name,
        "substrate": bed_config["substrate"],
        "sensors": sensors,
    }


def build_bed_history_response(bed_name: str, bed_config: dict, all_history_data: dict, time_range: str):
    # baut die api-antwort für die historie aller sensoren eines beetes zusammen
    sensors = []
    for position in ("oben", "unten"):
        sid = bed_config.get(position)
        if sid and sid in all_history_data:
            sensors.append(build_sensor_history_response(sid, all_history_data[sid]))
    return {
        "name": bed_name,
        "substrate": bed_config["substrate"],
        "time_range": time_range,
        "sensors": sensors,
    }


def build_dashboard_history_response(all_history_data: dict, time_range: str):
    # baut die api-antwort für die dashboard-historie mit allen beeten zusammen
    beds = []
    for bed_name, bed_config in BEDS.items():
        beds.append(build_bed_history_response(bed_name, bed_config, all_history_data, time_range))
    return {
        "database": {
            "type": "InfluxDB",
            "connected": True,
        },
        "time_range": time_range,
        "beds": beds,
    }


@app.get("/")
async def root():
    return {
        "message": "Smart Gardening API läuft",
        "data_source": "InfluxDB",
    }


@app.get("/api/health")
async def get_health():
    # dieser endpoint zeigt getrennt, ob api und datenbank erreichbar sind
    return {
        "api": "ok",
        "database": {
            "type": "InfluxDB",
            "connected": db_connector.check_connection(),
        },
    }


@app.get("/api/beds")
async def get_beds():
    # liefert alle beete mit allen sensoren
    all_db_data = query_all_sensors_from_database()
    beds = []
    for bed_name, bed_config in BEDS.items():
        beds.append(build_bed_response(bed_name, bed_config, all_db_data))
    return {"beds": beds}


@app.get("/api/beds/{bed_name}/history")
async def get_bed_history(
    bed_name: str,
    time_range: str = Query(
        default="5d",
        description="Zeitraum für historische Daten, z. B. 5d (5 Tage), 2h (2 Stunden), 30m, 1w",
    ),
    bed_position: str | None = Query(
        default=None,
        description="Optionale Position: oben oder unten",
    ),
):
    # liefert historische messwerte für ein beet (oder eine bestimmte position) aus influxdb
    bed_key = bed_name.lower()
    if bed_key not in BEDS:
        raise HTTPException(
            status_code=404,
            detail=f"Beet '{bed_name}' nicht gefunden. Vorhandene Beete: {', '.join(BEDS.keys())}.",
        )

    valid_range = validate_time_range(time_range)
    bed_config = BEDS[bed_key]

    if bed_position:
        position_key = bed_position.lower()
        sensor_id = bed_config.get(position_key)
        if sensor_id is None:
            raise HTTPException(
                status_code=404,
                detail=f"Position '{bed_position}' nicht gefunden. Vorhandene Positionen: oben, unten.",
            )
        sensor_history = query_sensor_history_from_database(sensor_id, valid_range)
        return {
            "name": bed_name,
            "substrate": bed_config["substrate"],
            "time_range": time_range,
            "sensor": build_sensor_history_response(sensor_id, sensor_history),
        }

    # alle sensoren des beetes abfragen
    sensor_ids = [
        bed_config[pos] for pos in ("oben", "unten") if bed_config.get(pos)
    ]
    all_history = query_sensors_history_from_database(sensor_ids, valid_range)
    return build_bed_history_response(bed_name, bed_config, all_history, time_range)


@app.get("/api/beds/{bed_name}/{bed_position}/history")
async def get_bed_position_history(
    bed_name: str,
    bed_position: str,
    time_range: str = Query(
        default="5d",
        description="Zeitraum für historische Daten, z. B. 5d (5 Tage), 2h (2 Stunden), 30m, 1w",
    ),
):
    # direkte route für die historie einer bestimmten position (oben/unten)
    return await get_bed_history(
        bed_name=bed_name,
        time_range=time_range,
        bed_position=bed_position,
    )


@app.get("/api/beds/{bed_name}/{bed_position}")
async def get_bed(bed_name: str, bed_position: str):
    # liefert die daten eines einzelnen sensors anhand beet-name und position
    # der url-name darf klein sein, in BEDS steht alles klein
    bed_key = bed_name.lower()
    position_key = bed_position.lower()

    if bed_key not in BEDS:
        raise HTTPException(
            status_code=404,
            detail=f"Beet '{bed_name}' nicht gefunden. Vorhandene Beete: {', '.join(BEDS.keys())}.",
        )

    bed_config = BEDS[bed_key]
    sensor_id = bed_config.get(position_key)

    if sensor_id is None:
        raise HTTPException(
            status_code=404,
            detail=f"Position '{bed_position}' nicht gefunden. Vorhandene Positionen: oben, unten.",
        )

    # fragt direkt per sensor-id aus influx ab
    db_data = query_sensor_from_database(sensor_id)

    if db_data is None:
        raise HTTPException(
            status_code=404,
            detail="Keine Daten für diesen Sensor gefunden.",
        )

    return build_sensor_response(sensor_id, db_data)


@app.get("/api/dashboard")
async def get_dashboard():
    # behält die alte dashboard-url, liefert jetzt aber influx-daten statt mqtt
    all_db_data = query_all_sensors_from_database()
    
    beds = []
    for bed_name, bed_config in BEDS.items():
        beds.append(build_bed_response(bed_name, bed_config, all_db_data))
    return {
        "database": {
            "type": "InfluxDB",
            "connected": True,
        },
        "beds": beds,
    }


@app.get("/api/dashboard/history")
async def get_dashboard_history(
    time_range: str = Query(
        default="5d",
        description="Zeitraum für historische Daten, z. B. 5d (5 Tage), 2h (2 Stunden), 30m, 1w",
    ),
):
    # liefert historische messwerte aller beete und sensoren für das dashboard
    valid_range = validate_time_range(time_range)
    all_history = query_all_sensors_history_from_database(time_range=valid_range)
    return build_dashboard_history_response(all_history, time_range)

# liefert historische daten in chunks für bestimmte zeitblöcke
@app.get("/api/dashboard/history/chunk")
async def get_dashboard_history_chunk(
    start_date: str = Query(
        description="ISO-8601 Startdatum des Chunks, z. B. 2026-07-01T00:00:00Z",
    ),
    end_date: str = Query(
        description="ISO-8601 Enddatum des Chunks, z. B. 2026-08-01T00:00:00Z",
    ),
    beds: Optional[str] = Query(
        None,
        description="Kommagetrennte Liste der Beete, z.B. berta,ilse. Wenn nicht angegeben, alle Beete.",
    ),
    fields: Optional[str] = Query(
        None,
        description="Kommagetrennte Liste der Messwerte, z.B. soil_temperature,soil_moisture. Wenn nicht angegeben, alle Messwerte.",
    ),
):
    try:
        if beds:
            requested_beds = {b.strip().lower() for b in beds.split(",") if b.strip()}
            active_beds = {k: v for k, v in BEDS.items() if k.lower() in requested_beds}
        else:
            active_beds = BEDS

        sensor_ids = []
        for bed_cfg in active_beds.values():
            for pos in ("oben", "unten"):
                sid = bed_cfg.get(pos)
                if sid:
                    sensor_ids.append(sid)

        field_list = [f.strip() for f in fields.split(",") if f.strip()] if fields else None

        all_history = db_connector.get_history_by_ids_range(
            sensor_ids,
            start_iso=start_date,
            stop_iso=end_date,
            fields=field_list,
        )
    except Exception as error:
        print(f"influxdb-abfrage fehlgeschlagen (chunk): {error}")
        raise HTTPException(
            status_code=503,
            detail="InfluxDB ist gerade nicht erreichbar.",
        ) from error

    # gleiche antwortstruktur wie der normale history-endpoint, gefiltert nach den angeforderten Beeten
    beds_response = []
    for bed_name, bed_config in active_beds.items():
        beds_response.append(build_bed_history_response(
            bed_name, bed_config, all_history,
            time_range=f"{start_date} - {end_date}",
        ))

    return {
        "database": {
            "type": "InfluxDB",
            "connected": True,
        },
        "chunk": {
            "start_date": start_date,
            "end_date": end_date,
            "beds": list(active_beds.keys()),
            "fields": field_list,
        },
        "beds": beds_response,
    }

class IntervallAnfrage(BaseModel):
    minuten: int


@app.post("/api/sensors/{sensor_id}/interval")
async def setze_intervall(
    sensor_id: str,
    anfrage: IntervallAnfrage,
    request: Request,
):
    # für steuerbefehle einen bearer-token verlangen, kein reiner cookie-zugriff
    if not request.headers.get("authorization", "").startswith("Bearer "):
        raise HTTPException(
            status_code=401,
            detail="Bitte mit gültigem Token anmelden.",
        )

    # nur projektaccounts dürfen die sensoren umstellen
    user = _get_current_user(request)

    if user["username"] not in ("admin", "loragarden"):
        raise HTTPException(
            status_code=403,
            detail="Keine Berechtigung für die Sensorsteuerung.",
        )

    # nur die bereits bekannten sensoren erlauben
    sensor_id = sensor_id.upper()

    if sensor_id not in SENSORS:
        raise HTTPException(
            status_code=404,
            detail="Sensor nicht bekannt.",
        )

    # nur intervalle aus unserem frontend erlauben
    if anfrage.minuten not in (5, 10, 15, 20, 25, 30):
        raise HTTPException(
            status_code=400,
            detail="Erlaubt sind 5, 10, 15, 20, 25 oder 30 Minuten.",
        )

    try:
        # mqtt ist blockierend, daher in einen separaten thread auslagern
        ergebnis = await run_in_threadpool(
            sende_intervall_downlink,
            sensor_id,
            anfrage.minuten,
        )

    except DownlinkFehler as error:
        # auch versuche ohne broker-bestätigung speichern
        try:
            await run_in_threadpool(
                db_connector.speichere_intervallaenderung,
                sensor_id,
                anfrage.minuten,
                datetime.now(timezone.utc),
                user["username"],
                "versand_nicht_bestaetigt",
            )

        except Exception as db_error:
            print(f"historie konnte nicht gespeichert werden: {db_error}")

        raise HTTPException(
            status_code=503,
            detail=str(error),
        ) from error

    # zeitpunkt der erfolgreichen mqtt-übergabe speichern
    zeitpunkt = datetime.now(timezone.utc)

    ergebnis["gesendet_am"] = zeitpunkt.isoformat()

    try:
        await run_in_threadpool(
            db_connector.speichere_intervallaenderung,
            sensor_id,
            anfrage.minuten,
            zeitpunkt,
            user["username"],
            "an_broker_uebergeben",
        )

        ergebnis["gespeichert"] = True

    except Exception as error:
        print(f"intervalländerung konnte nicht gespeichert werden: {error}")
        ergebnis["gespeichert"] = False

    return ergebnis

# aktuelles sendeintervall und letzte änderung abrufen
@app.get("/api/sensors/{sensor_id}/interval")
async def get_sensor_interval(sensor_id: str):
    sensor_id = sensor_id.upper()

    if sensor_id not in SENSORS:
        raise HTTPException(
            status_code=404,
            detail="Sensor nicht bekannt.",
        )

    # historische messdaten holen
    history = await run_in_threadpool(
        query_sensor_history_from_database,
        sensor_id,
        "3h",
    )

    ergebnis = ermittle_sendeintervall(history)

    # letzte gespeicherte intervalländerung holen
    try:
        aenderung = await run_in_threadpool(
            db_connector.hole_letzte_intervallaenderung,
            sensor_id,
        )
    except Exception as error:
        print(f"intervalländerung konnte nicht geladen werden: {error}")

        raise HTTPException(
            status_code=503,
            detail="Intervalländerung konnte nicht geladen werden.",
        ) from error

    status = pruefe_intervallaenderung(history, aenderung)

    return {
        "sensor_id": sensor_id,
        **ergebnis,
        "letzte_aenderung": aenderung,
        "aenderungsstatus": status,
    }

# historie der intervalländerungen abrufen
@app.get("/api/sensor-interval/history")
async def get_interval_history(
    request: Request,
    sensor_id: Optional[str] = Query(default=None),
):
    # nur berechtigte projektaccounts dürfen die historie sehen
    user = _get_current_user(request)

    if user["username"] not in ("admin", "loragarden"):
        raise HTTPException(
            status_code=403,
            detail="Keine Berechtigung für die Intervallhistorie.",
        )

    # optional nach einem sensor filtern
    if sensor_id:
        sensor_id = sensor_id.upper()

        if sensor_id not in SENSORS:
            raise HTTPException(
                status_code=404,
                detail="Sensor nicht bekannt.",
            )

    try:
        historie = await run_in_threadpool(
            db_connector.hole_intervallhistorie,
            sensor_id,
        )

    except Exception as error:
        print(f"intervallhistorie konnte nicht geladen werden: {error}")

        raise HTTPException(
            status_code=503,
            detail="Intervallhistorie konnte nicht geladen werden.",
        ) from error

    # sensornamen anhand der vorhandenen metadaten ergänzen
    for eintrag in historie:
        metadaten = SENSORS.get(eintrag["sensor_id"])

        eintrag["sensor_name"] = (
            metadaten.get(
                "display_name",
                f"{metadaten['bed']} {metadaten['bed_position']}",
            )
            if metadaten
            else eintrag["sensor_id"]
        )

    return {
        "historie": historie,
        "sensoren": [
            {
                "id": sid,
                "name": daten.get(
                    "display_name",
                    f"{daten['bed']} {daten['bed_position']}",
                ),
            }
            for sid, daten in SENSORS.items()
        ],
    }