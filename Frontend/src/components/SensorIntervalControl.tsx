import { useEffect, useRef, useState } from "react";
import { beispielDaten } from "../data/mockData";
import { holeSensorIntervall, setzeSensorIntervall } from "../api";
import type { SensorIntervall } from "../api";
import radioTowerIcon from "../assets/radio-tower.svg";

const sensoren = [
  ...beispielDaten.beds.flatMap((beet) =>
    beet.sensors.map((sensor) => ({
      id: sensor.sensor_id,
      name: `${sensor.bed} ${sensor.bed_position}`,
    })),
  ),
  {
    id: "00612240",
    name: "SE01-LB - BOase",
  },
  {
    id: "00603595",
    name: "SPH01-LB – BOase",
  },
];

const intervalle = [5, 10, 15, 20, 25, 30];

const statusTexte = {
  keine_aenderung: "Keine bisherige Änderung",
  ausstehend: "Übernahme ausstehend",
  wahrscheinlich_uebernommen: "Übernommen",
  nicht_bestaetigt: "Nicht bestätigt",
};

export function SensorIntervalControl() {
  const [sensorId, setSensorId] = useState("0060294A");
  const [intervall, setIntervall] = useState(5);
  const [sendet, setSendet] = useState(false);
  const [hinweis, setHinweis] = useState("");
  const [fehler, setFehler] = useState(false);
  const [aktuellesIntervall, setAktuellesIntervall] =
    useState<SensorIntervall | null>(null);
  const [aktualisierung, setAktualisierung] = useState(0);

  const [intervallLaedt, setIntervallLaedt] = useState(true);
  const [intervallFehler, setIntervallFehler] = useState("");
  const dialogRef = useRef<HTMLDialogElement>(null);

  const ausgewaehlterSensor = sensoren.find((sensor) => sensor.id === sensorId);

  // intervall regelmäßig aktualisieren
  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;

    setIntervallLaedt(true);
    setAktuellesIntervall(null);
    setIntervallFehler("");

    const ladeIntervall = async () => {
      try {
        const daten = await holeSensorIntervall(sensorId, controller.signal);

        if (!controller.signal.aborted) {
          setAktuellesIntervall(daten);
          setIntervallFehler("");
        }
      } catch (error) {
        if (!controller.signal.aborted) {
          setIntervallFehler(
            error instanceof Error
              ? error.message
              : "Intervall konnte nicht geladen werden.",
          );
        }
      } finally {
        if (!controller.signal.aborted) {
          setIntervallLaedt(false);

          // nach 30 sekunden erneut abfragen
          timer = setTimeout(ladeIntervall, 30000);
        }
      }
    };

    void ladeIntervall();

    // abfragen beim verlassen oder sensorwechsel beenden
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [sensorId, aktualisierung]);

  const intervallSenden = async () => {
    const sensor = sensoren.find((eintrag) => eintrag.id === sensorId);
    const name = sensor?.name ?? sensorId;

    // dialog schließen und mehrfaches senden verhindern
    if (sendet) return;

    dialogRef.current?.close();

    setSendet(true);
    setHinweis("");
    setFehler(false);

    try {
      const ergebnis = await setzeSensorIntervall(sensorId, intervall);

      setHinweis(
        ergebnis.gespeichert === false
          ? `Downlink für ${name} wurde gesendet, konnte aber nicht gespeichert werden.`
          : `Downlink für ${name} (${intervall} Min.) an MQTT übergeben. Die Übernahme wird automatisch überprüft.`,
      );

      // neue intervalländerung sofort abrufen
      setAktualisierung((wert) => wert + 1);
    } catch (error) {
      setFehler(true);

      setHinweis(
        error instanceof Error ? error.message : "Downlink fehlgeschlagen.",
      );
    } finally {
      setSendet(false);
    }
  };

  return (
    <article className="intern-karte intern-sensor-karte">
      <div className="intern-icon">
        <img src={radioTowerIcon} alt="" aria-hidden="true" />
      </div>

      <h3>Sensorsteuerung</h3>

      <p>Sendeintervall eines Sensors per LoRaWAN-Downlink ändern.</p>

      <div className="intern-sensor-felder">
        <label htmlFor="intern-sensor">Sensor auswählen</label>

        <select
          id="intern-sensor"
          value={sensorId}
          disabled={sendet}
          onChange={(e) => {
            setSensorId(e.target.value);
            setHinweis("");
          }}
        >
          {sensoren.map((sensor) => (
            <option key={sensor.id} value={sensor.id}>
              {sensor.name} ({sensor.id})
            </option>
          ))}
        </select>

        <div className="intern-aktuelles-intervall" role="status">
          <span>Aktuelles Sendeintervall (geschätzt)</span>

          <strong>
            {intervallLaedt
              ? "Wird ermittelt..."
              : intervallFehler
                ? "Nicht verfügbar"
                : aktuellesIntervall?.intervall_minuten != null
                  ? `${aktuellesIntervall.intervall_minuten} Minuten`
                  : "Unbekannt"}
          </strong>

          <small>
            {intervallFehler
              ? intervallFehler
              : intervallLaedt
                ? "Messdaten werden geladen."
                : aktuellesIntervall?.intervall_minuten != null
                  ? `Ermittelt anhand der letzten ${aktuellesIntervall.anzahl_messungen} Messungen`
                  : "Nicht genügend aktuelle oder regelmäßige Messdaten."}
          </small>
        </div>
        <div className="intern-letzte-aenderung" role="status">
          <span>Letzte angeforderte Intervalländerung</span>

          {!intervallFehler &&
          aktuellesIntervall?.sensor_id === sensorId &&
          aktuellesIntervall.letzte_aenderung ? (
            <>
              <strong>
                {aktuellesIntervall.letzte_aenderung.minuten} Minuten
              </strong>

              <small>
                {new Date(
                  aktuellesIntervall.letzte_aenderung.gesendet_am,
                ).toLocaleString("de-DE")}
              </small>

              <div
                className={`intern-aenderungsstatus ${aktuellesIntervall.aenderungsstatus}`}
              >
                {statusTexte[aktuellesIntervall.aenderungsstatus]}
              </div>
            </>
          ) : (
            <small>
              {intervallLaedt
                ? "Wird geladen..."
                : intervallFehler
                  ? "Nicht verfügbar."
                  : "Noch keine Intervalländerung gespeichert."}
            </small>
          )}
        </div>
        <label htmlFor="intern-intervall">Sendeintervall</label>

        <select
          id="intern-intervall"
          value={intervall}
          disabled={sendet}
          onChange={(e) => {
            setIntervall(Number(e.target.value));
            setHinweis("");
          }}
        >
          {intervalle.map((minuten) => (
            <option key={minuten} value={minuten}>
              {minuten} Minuten
            </option>
          ))}
        </select>
      </div>

      <button
        type="button"
        disabled={sendet}
        onClick={() => dialogRef.current?.showModal()}
      >
        {sendet ? "Downlink wird gesendet..." : "Intervall ändern"}
      </button>

      {hinweis && (
        <p
          className={`intern-sensor-hinweis${
            fehler ? " intern-sensor-fehler" : ""
          }`}
          role="status"
        >
          {hinweis}
        </p>
      )}
      <dialog
        ref={dialogRef}
        className="intern-bestaetigung"
        aria-labelledby="intervall-dialog-titel"
      >
        <h3 id="intervall-dialog-titel">Intervalländerung bestätigen</h3>

        <p>Möchtest du das Sendeintervall dieses Sensors wirklich ändern?</p>

        <div className="intern-dialog-details">
          <div>
            <span>Sensor</span>
            <strong>{ausgewaehlterSensor?.name ?? sensorId}</strong>
          </div>

          <div>
            <span>Device-ID</span>
            <strong>{sensorId}</strong>
          </div>

          <div>
            <span>Neues Intervall</span>
            <strong>{intervall} Minuten</strong>
          </div>
        </div>

        <p className="intern-dialog-hinweis">
          Die Änderung wird per LoRaWAN-Downlink an den Sensor übertragen.
        </p>

        <div className="intern-dialog-buttons">
          <button
            type="button"
            className="intern-dialog-abbrechen"
            autoFocus
            onClick={() => dialogRef.current?.close()}
          >
            Abbrechen
          </button>

          <button
            type="button"
            disabled={sendet}
            onClick={() => void intervallSenden()}
          >
            Bestätigen
          </button>
        </div>
      </dialog>
    </article>
  );
}
