import json
import os
from pathlib import Path

from dotenv import load_dotenv
from influxdb_client import InfluxDBClient
from influxdb_client import Point
from influxdb_client.client.write_api import SYNCHRONOUS


# lädt immer die .env aus dem api-ordner, egal von wo das projekt gestartet wird
ENV_PATH = Path(__file__).resolve().parent / ".env"
load_dotenv(ENV_PATH)

class DBConnector:
    def __init__(self):
        # holt die komplette influx-konfiguration aus der .env
        self.url = os.getenv("INFLUX_URL_TEST", "").rstrip("/")
        self.token = os.getenv("INFLUX_TOKEN_TEST", "")
        self.org = os.getenv("INFLUX_ORG_TEST", "")
        self.bucket = os.getenv("INFLUX_BUCKET_TEST", "")
        self.measurement = os.getenv("INFLUX_MEASUREMENT", "")
        self.bed_tag = os.getenv("INFLUX_DEVICE_TAG_TEST", "")
        self.timeout = int(os.getenv("INFLUX_TIMEOUT_MS", "5000"))

        # links steht der name für die api und rechts das echte feld aus influx
        self.fields = {
                        "soil_temperature": os.getenv("INFLUX_FIELD_TEMPERATURE", ""),
                        "soil_moisture": os.getenv("INFLUX_FIELD_SOIL_MOISTURE", ""),
                        "soil_ec": os.getenv("INFLUX_FIELD_SOIL_EC", ""),
                        # Optionales Feld für SPH01-LB; bei Bedarf in der .env
                        # auf den tatsächlichen _field-Namen der InfluxDB setzen.
                        "soil_ph": os.getenv("INFLUX_FIELD_SOIL_PH", "soil_ph"),
                        "battery_voltage": os.getenv("INFLUX_FIELD_BATTERY_VOLTAGE", ""),
                    }

    def check_connection(self):
        # fragt nur einen kleinen zeitraum ab, damit der test schnell fertig ist
        try:
            self._check_settings()
            query = (
                f"from(bucket: {self._text(self.bucket)}) "
                "|> range(start: -1m) |> limit(n: 1)"
            )

            # with macht den client danach automatisch wieder zu
            with self._client() as client:
                client.query_api().query(query=query, org=self.org)

            return True
        except Exception as error:
            # die api darf auch starten, wenn influx gerade nicht erreichbar ist
            print(f"influxdb ist gerade nicht erreichbar: {error}")
            return False

    # downlink und versandstatus speichern
    def speichere_intervallaenderung(
        self,
        sensor_id,
        minuten,
        zeitpunkt,
        benutzer="unbekannt",
        versandstatus="an_broker_uebergeben",
    ):
        self._check_settings()

        punkt = (
            Point("sensor_interval_changes")
            .tag("controlled_sensor_id", sensor_id)
            .field("requested_interval_minutes", minuten)
            .field("benutzer", benutzer)
            .field("versandstatus", versandstatus)
            .time(zeitpunkt)
        )

        with self._client() as client:
            with client.write_api(write_options=SYNCHRONOUS) as write_api:
                write_api.write(
                    bucket=self.bucket,
                    org=self.org,
                    record=punkt,
                )

    # bisherige intervalländerungen aus influx holen
    def hole_intervallhistorie(
        self,
        sensor_id=None,
        nur_bestaetigt=False,
        limit=50,
    ):
        self._check_settings()

        sensor_filter = ""

        if sensor_id:
            sensor_filter = (
                f"|> filter(fn: (r) => "
                f"r.controlled_sensor_id == {self._text(sensor_id)})"
            )

        status_filter = ""

        if nur_bestaetigt:
            status_filter = '''
  |> filter(fn: (r) =>
      if exists r.versandstatus then
          r.versandstatus == "an_broker_uebergeben"
      else true
  )
'''

        query = f'''
from(bucket: {self._text(self.bucket)})
  |> range(start: 1970-01-01T00:00:00Z)
  |> filter(fn: (r) => r._measurement == "sensor_interval_changes")
  {sensor_filter}
  |> filter(fn: (r) =>
      r._field == "requested_interval_minutes" or
      r._field == "benutzer" or
      r._field == "versandstatus"
  )
  |> pivot(
      rowKey: ["_time"],
      columnKey: ["_field"],
      valueColumn: "_value"
  )
  |> filter(fn: (r) => exists r.requested_interval_minutes)
  {status_filter}
  |> sort(columns: ["_time"], desc: true)
  |> limit(n: {int(limit)})
'''

        with self._client() as client:
            tables = client.query_api().query(
                query=query,
                org=self.org,
            )

        historie = []

        for table in tables:
            for record in table.records:
                werte = record.values

                historie.append({
                    "sensor_id": werte["controlled_sensor_id"],
                    "minuten": int(werte["requested_interval_minutes"]),
                    "benutzer": werte.get("benutzer") or "Unbekannt",
                    "versandstatus": (
                        werte.get("versandstatus")
                        or "nicht_protokolliert"
                    ),
                    "zeitpunkt": record.get_time().isoformat(),
                })

        # neueste einträge zuerst
        historie.sort(
            key=lambda eintrag: eintrag["zeitpunkt"],
            reverse=True,
        )

        return historie[:limit]

    # letzte erfolgreiche mqtt-übergabe eines sensors holen
    def hole_letzte_intervallaenderung(self, sensor_id):
        historie = self.hole_intervallhistorie(
            sensor_id,
            nur_bestaetigt=True,
            limit=1,
        )

        if not historie:
            return None

        return {
            "minuten": historie[0]["minuten"],
            "gesendet_am": historie[0]["zeitpunkt"],
        }
    
    def get_latest_values_by_id(self, sensor_id):
        # holt die neuesten werte für eine einzelne sensor-id aus influx
        result = self.get_latest_values_by_ids([sensor_id])
        return result.get(sensor_id)

    def get_history_by_id(self, sensor_id, time_range="-5d"):
        # holt alle historischen werte für eine einzelne sensor-id aus influx
        result = self.get_history_by_ids([sensor_id], time_range=time_range)
        return result.get(sensor_id, [])

    def get_dashboard_history(self, sensor_ids, time_range="-5d"):
        # holt alle historischen werte für das dashboard (liste aller sensor-ids) aus influx
        return self.get_history_by_ids(sensor_ids, time_range=time_range)

    def get_history_by_ids(self, sensor_ids, time_range="-5d"):
        # holt alle historischen werte für eine liste von sensor-ids aus influx
        self._check_settings()

        if not sensor_ids:
            return {}

        start_range = time_range.strip()
        if not start_range.startswith("-") and not (start_range.startswith('"') or start_range.startswith("'")):
            start_range = f"-{start_range}"

        # baut die listen für die beiden influx-filter zusammen
        id_values = ", ".join(self._text(sid) for sid in sensor_ids)
        field_values = ", ".join(
            self._text(name) for name in self.fields.values()
        )

        measurement_filter = ""
        if self.measurement:
            measurement_filter = (
                "  |> filter(fn: (r) => r._measurement == "
                f"{self._text(self.measurement)})\n"
            )

        query = f'''\
from(bucket: {self._text(self.bucket)})
  |> range(start: {start_range})
{measurement_filter}\
  |> filter(fn: (r) => exists r[{self._text(self.bed_tag)}] and contains(value: r[{self._text(self.bed_tag)}], set: [{id_values}]))
  |> filter(fn: (r) => contains(value: r._field, set: [{field_values}]))
  |> group(columns: [{self._text(self.bed_tag)}, "_field"])
  |> sort(columns: ["_time"])'''.strip()

        with self._client() as client:
            tables = client.query_api().query(
                query=query,
                org=self.org,
            )

        history_by_sensor = {sid: {} for sid in sensor_ids}
        field_by_db_name = {
            db_name: api_name
            for api_name, db_name in self.fields.items()
        }

        for table in tables:
            for record in table.records:
                sid = record.values.get(self.bed_tag)
                api_name = field_by_db_name.get(record.get_field())

                if sid not in history_by_sensor or api_name is None:
                    continue

                record_time = record.get_time()
                if not record_time:
                    continue

                time_str = record_time.isoformat()
                if time_str not in history_by_sensor[sid]:
                    history_by_sensor[sid][time_str] = {
                        "timestamp": time_str,
                        "values": {api_name: None for api_name in self.fields},
                    }

                history_by_sensor[sid][time_str]["values"][api_name] = record.get_value()

        result = {}
        for sid in sensor_ids:
            sorted_points = sorted(
                history_by_sensor[sid].values(),
                key=lambda point: point["timestamp"],
            )
            result[sid] = sorted_points

        return result

    def get_latest_values_by_ids(self, sensor_ids):
        # holt die neuesten werte für eine liste von sensor-ids aus influx
        # prüft erst die .env, damit fehlende einträge direkt auffallen
        self._check_settings()

        if not sensor_ids:
            return {}

        # baut die listen für die beiden influx-filter zusammen
        id_values = ", ".join(self._text(sid) for sid in sensor_ids)
        field_values = ", ".join(
            self._text(name) for name in self.fields.values()
        )
        
        # ein leeres measurement bedeutet, dass im ganzen bucket gesucht wird
        measurement_filter = ""
        if self.measurement:
            measurement_filter = (
                "  |> filter(fn: (r) => r._measurement == "
                f"{self._text(self.measurement)})\n"
            )

        # holt pro sensor-id und feld genau den neuesten vorhandenen wert
        # sort() ist vor last() überflüssig, da influx daten bereits nach zeit sortiert sind
        query = f'''\
from(bucket: {self._text(self.bucket)})
  |> range(start: -3d)
{measurement_filter}\
  |> filter(fn: (r) => exists r[{self._text(self.bed_tag)}] and contains(value: r[{self._text(self.bed_tag)}], set: [{id_values}]))
  |> filter(fn: (r) => contains(value: r._field, set: [{field_values}]))
  |> group(columns: [{self._text(self.bed_tag)}, "_field"])
  |> last()'''.strip()

        # schickt eine gemeinsame abfrage für alle sensor-ids an influx
        with self._client() as client:
            tables = client.query_api().query(
                query=query,
                org=self.org,
            )

        # legt alle felder vorher mit none an, falls mal ein messwert fehlt
        result = {
            sid: {
                "sensor_id": sid,
                "values": {
                    api_name: None for api_name in self.fields
                },
                "updated_at": None,
            }
            for sid in sensor_ids
        }
        field_by_db_name = {
            db_name: api_name
            for api_name, db_name in self.fields.items()
        }
        newest_by_id = {sid: None for sid in sensor_ids}

        # sortiert jeden influx-datensatz beim passenden sensor ein
        for table in tables:
            for record in table.records:
                sid = record.values.get(self.bed_tag)
                api_name = field_by_db_name.get(record.get_field())

                if sid not in result or api_name is None:
                    continue

                result[sid]["values"][api_name] = record.get_value()

                # merkt sich pro sensor den neuesten zeitpunkt von allen vier feldern
                record_time = record.get_time()
                newest = newest_by_id[sid]
                if record_time and (newest is None or record_time > newest):
                    newest_by_id[sid] = record_time

        # macht aus den zeitpunkten strings, die fastapi direkt als json senden kann
        for sid, newest in newest_by_id.items():
            if newest:
                result[sid]["updated_at"] = newest.isoformat()

        return result

    def _check_settings(self):
        # measurement darf leer bleiben, alle anderen werte werden gebraucht
        settings = {
                    "INFLUX_URL_TEST": self.url,
                    "INFLUX_TOKEN_TEST": self.token,
                    "INFLUX_ORG_TEST": self.org,
                    "INFLUX_BUCKET_TEST": self.bucket,
                    "INFLUX_DEVICE_TAG_TEST": self.bed_tag,
                    "INFLUX_FIELD_TEMPERATURE": self.fields["soil_temperature"],
                    "INFLUX_FIELD_SOIL_MOISTURE": self.fields["soil_moisture"],
                    "INFLUX_FIELD_SOIL_EC": self.fields["soil_ec"],
                    "INFLUX_FIELD_BATTERY_VOLTAGE": self.fields["battery_voltage"],
                }
        missing = [
                    name for name, value in settings.items() if not value or not str(value).strip()
                ]

        # zeigt direkt an, welche zeile in der .env noch fehlt
        if missing:
            raise ValueError(
                "fehlt noch in der .env: " + ", ".join(missing)
            )

    def _client(self):
        # baut für jede kurze abfrage einen client mit begrenzter wartezeit
        return InfluxDBClient(
            url=self.url,
            token=self.token,
            org=self.org,
            timeout=self.timeout,
        )

    def get_history_by_ids_range(self, sensor_ids, start_iso, stop_iso, fields=None):
        # holt historische werte für eine liste von sensor-ids aus influx
        self._check_settings()

        if not sensor_ids:
            return {}

        name_alias = {
            "temperature": "soil_temperature",
            "soil_temperature": "soil_temperature",
            "soil_moisture": "soil_moisture",
            "conductivity": "soil_ec",
            "soil_ec": "soil_ec",
            "ph": "soil_ph",
            "soil_ph": "soil_ph",
        }

        if fields:
            resolved_fields = {name_alias.get(f, f) for f in fields}
            target_fields = {
                api_name: db_name
                for api_name, db_name in self.fields.items()
                if api_name in resolved_fields or db_name in resolved_fields
            }
        else:
            target_fields = self.fields

        if not target_fields:
            return {sid: [] for sid in sensor_ids}

        # baut die listen für die beiden influx-filter zusammen
        id_values = ", ".join(self._text(sid) for sid in sensor_ids)
        field_values = ", ".join(
            self._text(name) for name in target_fields.values()
        )

        measurement_filter = ""
        if self.measurement:
            measurement_filter = (
                "  |> filter(fn: (r) => r._measurement == "
                f"{self._text(self.measurement)})\n"
            )

        query = f'''\
from(bucket: {self._text(self.bucket)})
  |> range(start: {start_iso}, stop: {stop_iso})
{measurement_filter}\
  |> filter(fn: (r) => exists r[{self._text(self.bed_tag)}] and contains(value: r[{self._text(self.bed_tag)}], set: [{id_values}]))
  |> filter(fn: (r) => contains(value: r._field, set: [{field_values}]))
  |> group(columns: [{self._text(self.bed_tag)}, "_field"])
  |> sort(columns: ["_time"])'''.strip()

        with self._client() as client:
            tables = client.query_api().query(
                query=query,
                org=self.org,
            )

        history_by_sensor = {sid: {} for sid in sensor_ids}
        field_by_db_name = {
            db_name: api_name
            for api_name, db_name in target_fields.items()
        }

        for table in tables:
            for record in table.records:
                sid = record.values.get(self.bed_tag)
                api_name = field_by_db_name.get(record.get_field())

                if sid not in history_by_sensor or api_name is None:
                    continue

                record_time = record.get_time()
                if not record_time:
                    continue

                time_str = record_time.isoformat()
                if time_str not in history_by_sensor[sid]:
                    history_by_sensor[sid][time_str] = {
                        "timestamp": time_str,
                        "values": {api_name: None for api_name in self.fields},
                    }

                history_by_sensor[sid][time_str]["values"][api_name] = record.get_value()

        result = {}
        for sid in sensor_ids:
            sorted_points = sorted(
                history_by_sensor[sid].values(),
                key=lambda point: point["timestamp"],
            )
            result[sid] = sorted_points

        return result

    @staticmethod
    def _text(value):
        # setzt strings sicher in flux ein, auch wenn ein feld ein % enthält
        return json.dumps(value)