from datetime import datetime, timezone
from statistics import median


def ermittle_sendeintervall(history):
    # zeitstempel sammeln und doppelte entfernen
    zeitpunkte = sorted({
        datetime.fromisoformat(
            messung["timestamp"].replace("Z", "+00:00")
        )
        for messung in history
    })[-6:]

    ergebnis = {
        "intervall_minuten": None,
        "anzahl_messungen": len(zeitpunkte),
        "letzte_messung": (
            zeitpunkte[-1].isoformat() if zeitpunkte else None
        ),
    }

    # mindestens sechs messungen werden benötigt
    if len(zeitpunkte) < 6:
        return ergebnis

    # abstände zwischen den messungen in sekunden
    abstaende = [
        (zeitpunkte[i] - zeitpunkte[i - 1]).total_seconds()
        for i in range(1, len(zeitpunkte))
    ]

    # median ist weniger anfällig für ausreißer
    intervall = median(abstaende)

    # kleine verzögerungen erlauben
    toleranz = max(30, intervall * 0.1)

    passende_abstaende = sum(
        abs(abstand - intervall) <= toleranz
        for abstand in abstaende
    )

    # mindestens vier der fünf abstände müssen passen
    if passende_abstaende < 4:
        return ergebnis

    # alte messungen nicht als aktuelles intervall ausgeben
    alter = (
        datetime.now(timezone.utc) - zeitpunkte[-1]
    ).total_seconds()

    if alter > intervall * 3:
        return ergebnis

    ergebnis["intervall_minuten"] = round(intervall / 60, 1)

    return ergebnis