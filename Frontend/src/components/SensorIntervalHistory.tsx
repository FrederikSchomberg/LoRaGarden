import { useEffect, useState } from "react";
import { holeIntervallHistorie } from "../api";
import type { IntervallHistorie } from "../api";

const statusTexte = {
  an_broker_uebergeben: "An Broker übergeben",
  versand_nicht_bestaetigt: "Versand nicht bestätigt",
  nicht_protokolliert: "Nicht protokolliert",
};

export function SensorIntervalHistory() {
  const [sensorId, setSensorId] = useState("");
  const [daten, setDaten] = useState<IntervallHistorie | null>(null);
  const [laedt, setLaedt] = useState(true);
  const [fehler, setFehler] = useState("");
  const [aktualisierung, setAktualisierung] = useState(0);

  // historie beim sensorwechsel oder aktualisieren neu laden
  useEffect(() => {
    const controller = new AbortController();

    setLaedt(true);
    setFehler("");

    holeIntervallHistorie(sensorId, controller.signal)
      .then((ergebnis) => {
        if (!controller.signal.aborted) {
          setDaten(ergebnis);
        }
      })
      .catch((error) => {
        if (!controller.signal.aborted) {
          setFehler(
            error instanceof Error
              ? error.message
              : "Historie konnte nicht geladen werden.",
          );
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLaedt(false);
        }
      });

    return () => controller.abort();
  }, [sensorId, aktualisierung]);

  return (
    <article className="intern-karte intern-historie">
      <h3>Historie der Intervalländerungen</h3>

      <p>Übersicht der bisherigen Steuerbefehle.</p>

      <div className="intern-historie-filter">
        <select
          aria-label="Historie nach Sensor filtern"
          value={sensorId}
          onChange={(e) => setSensorId(e.target.value)}
        >
          <option value="">Alle Sensoren</option>

          {daten?.sensoren.map((sensor) => (
            <option key={sensor.id} value={sensor.id}>
              {sensor.name}
            </option>
          ))}
        </select>

        <button
          type="button"
          disabled={laedt}
          onClick={() => setAktualisierung((wert) => wert + 1)}
        >
          Aktualisieren
        </button>
      </div>

      {laedt ? (
        <p>Historie wird geladen...</p>
      ) : fehler ? (
        <p className="intern-sensor-fehler">{fehler}</p>
      ) : !daten?.historie.length ? (
        <p>Keine Intervalländerungen vorhanden.</p>
      ) : (
        <>
          <div className="intern-historie-tabelle">
            <table>
              <thead>
                <tr>
                  <th>Zeitpunkt</th>
                  <th>Sensor</th>
                  <th>Intervall</th>
                  <th>Benutzer</th>
                  <th>Versandstatus</th>
                </tr>
              </thead>

              <tbody>
                {daten.historie.map((eintrag) => (
                  <tr key={`${eintrag.sensor_id}-${eintrag.zeitpunkt}`}>
                    <td>
                      {new Date(eintrag.zeitpunkt).toLocaleString("de-DE")}
                    </td>

                    <td>{eintrag.sensor_name}</td>

                    <td>{eintrag.minuten} Min.</td>

                    <td>{eintrag.benutzer}</td>

                    <td>
                      <span
                        className={`intern-historie-status ${eintrag.versandstatus}`}
                      >
                        {statusTexte[eintrag.versandstatus]}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <small>{daten.historie.length} Einträge</small>
        </>
      )}
    </article>
  );
}
