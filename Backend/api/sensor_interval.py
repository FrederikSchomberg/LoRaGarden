from datetime import datetime, timezone
from statistics import median


def ermittle_sendeintervall(history):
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

    if len(zeitpunkte) < 6:
        return ergebnis

    abstaende = [
        (zeitpunkte[i] - zeitpunkte[i - 1]).total_seconds()
        for i in range(1, len(zeitpunkte))
    ]

    intervall = median(abstaende)
    toleranz = max(30, intervall * 0.1)

    passende_abstaende = sum(
        abs(abstand - intervall) <= toleranz
        for abstand in abstaende
    )

    alter = (
        datetime.now(timezone.utc) - zeitpunkte[-1]
    ).total_seconds()

    if passende_abstaende < 4:
        return ergebnis

    if alter > intervall * 3:
        return ergebnis

    ergebnis["intervall_minuten"] = round(intervall / 60, 1)

    return ergebnis


def pruefe_intervallaenderung(history, aenderung):
    
    # noch kein downlink gespeichert
    if aenderung is None:
        return "keine_aenderung"

    gesendet_am = datetime.fromisoformat(
        aenderung["gesendet_am"].replace("Z", "+00:00")
    )

    # nur messungen nach dem downlink berücksichtigen
    neue_messungen = [
        messung
        for messung in history
        if datetime.fromisoformat(
            messung["timestamp"].replace("Z", "+00:00")
        ) > gesendet_am
    ]

    ergebnis = ermittle_sendeintervall(neue_messungen)

    aktuell = ergebnis["intervall_minuten"]
    gewuenscht = aenderung["minuten"]

    # kleine abweichungen beim sendeintervall erlauben
    toleranz = max(0.5, gewuenscht * 0.1)

    if aktuell is not None:
        if abs(aktuell - gewuenscht) <= toleranz:
            return "wahrscheinlich_uebernommen"

    # dem sensor ausreichend zeit für neue messungen geben
    vergangen = (
        datetime.now(timezone.utc) - gesendet_am
    ).total_seconds()

    if vergangen > 4 * 60 * 60:
        return "nicht_bestaetigt"

    return "ausstehend"