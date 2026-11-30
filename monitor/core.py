"""Travel constraints and alert decisions. No network calls or invented fares.

Prices are the final total for all adults in config, in BRL. Dates for the
22-day rule are local take-off dates (Brazil outbound; Japan return).
"""

from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re


DEFAULT_CONFIG = {
    "origin_airports": ["GRU", "CGH", "VCP"],
    "destination_airports": ["HND", "NRT", "KIX"],
    "departure_dates": ["2027-11-22", "2027-11-23", "2027-11-24"],
    "trip_days": 22,
    "adults": 2,
    "cabin": "economy",
    "target_per_person": 7200,
    "currency": "BRL",
    "drop_threshold_percent": 10,
}

# ISO 3166-1 alpha-2, including territories. ZZ/XX/UNKNOWN are not countries.
COUNTRIES = set("AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW".split())
KNOWN_COUNTRIES = {"GRU": "BR", "CGH": "BR", "VCP": "BR", "HND": "JP", "NRT": "JP", "KIX": "JP", "ITM": "JP", "UKB": "JP"}
KNOWN_COUNTRIES.update(dict.fromkeys("JFK EWR LGA MIA FLL ATL DFW DAL LAX IAH HOU ORD MDW SFO SJC OAK BOS SEA DEN PHX LAS MCO SLC DTW MSP PHL CLT IAD DCA BWI SAN PDX TPA HNL ANC AUS BNA RDU STL SNA RSW PIT CLE MCI IND SAT SMF CMH CVG BDL JAX BUF PBI ONT OGG SDF ORF ABQ TUS ELP OMA BOI GEG CHS SAV MEM GRR RNO OKC TUL PSP BHM ANC FAI JNU BET ADQ DLG AKN KTN SIT YAK CDV DUT OTZ OME BRW SCC VDZ WRG PSG IPL MRY SBA SBP FAT BFL EUG MFR RDM PSC BLI RAP FSD FAR BIS BZN BIL MSO GTF HLN IDA SUN GUC EGE ASE HDN MTJ DRO GJT COS PUB CPR CYS JAC PIH GCC LAR RIW RKS SLC HNL KOA LIH ITO MKK LNY JHM HNM KOA".split(), "US"))
# US territories also require US entry/transit consideration; exclude them.
EXCLUDED_COUNTRIES = {"US", "PR", "GU", "VI", "AS", "MP", "UM"}


def _config(config=None):
    result = deepcopy(DEFAULT_CONFIG)
    if config:
        result.update(config)
    return result


def _money(value):
    if isinstance(value, bool):
        raise ValueError("Preço inválido")
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("Preço inválido") from None
    if not amount.is_finite() or amount <= 0:
        raise ValueError("Preço deve ser positivo e finito")
    return amount


def _timestamp(value):
    if not isinstance(value, str):
        raise ValueError("Data/hora ausente")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Data/hora deve incluir fuso")
    return parsed


def generate_searches(config=None):
    """Return the explicit route/date matrix; it does not imply inventory exists."""
    cfg = _config(config)
    results = []
    for departure in cfg["departure_dates"]:
        outbound_date = date.fromisoformat(departure)
        return_date = outbound_date + timedelta(days=cfg["trip_days"])
        for origin in cfg["origin_airports"]:
            for destination in cfg["destination_airports"]:
                results.append({
                    "origin": origin,
                    "destination": destination,
                    "departure_date": outbound_date.isoformat(),
                    "return_date": return_date.isoformat(),
                    "adults": cfg["adults"],
                    "cabin": cfg["cabin"],
                    "currency": cfg["currency"],
                })
    return results


def _validate_journey(segments, label, cfg, reasons):
    if not isinstance(segments, list) or not segments:
        reasons.append(f"{label}: trechos completos ausentes")
        return None
    normalized = []
    for index, segment in enumerate(segments):
        prefix = f"{label}, trecho {index + 1}"
        if not isinstance(segment, dict):
            reasons.append(f"{prefix}: trecho inválido")
            return None
        for field in ("origin", "destination"):
            airport = segment.get(field)
            country = segment.get(field + "_country")
            if not isinstance(airport, str) or not re.fullmatch(r"[A-Z]{3}", airport):
                reasons.append(f"{prefix}: aeroporto {field} ausente ou inválido")
            if not isinstance(country, str) or country not in COUNTRIES:
                reasons.append(f"{prefix}: país de {field} ausente ou desconhecido")
            elif country in EXCLUDED_COUNTRIES:
                reasons.append(f"{prefix}: conexão/trecho nos EUA ou território dos EUA")
            if isinstance(airport, str) and airport in KNOWN_COUNTRIES and country != KNOWN_COUNTRIES[airport]:
                reasons.append(f"{prefix}: país incompatível com aeroporto {airport}")
        if segment.get("cabin", cfg["cabin"]) != cfg["cabin"]:
            reasons.append(f"{prefix}: cabine incompatível")
        try:
            departure = _timestamp(segment.get("departure"))
            arrival = _timestamp(segment.get("arrival"))
        except (ValueError, TypeError):
            reasons.append(f"{prefix}: datas/horários completos com fuso são obrigatórios")
            return None
        if arrival <= departure:
            reasons.append(f"{prefix}: chegada não ocorre após a partida")
        normalized.append({**segment, "_departure": departure, "_arrival": arrival})
    for previous, following in zip(normalized, normalized[1:]):
        if (previous.get("destination"), previous.get("destination_country")) != (following.get("origin"), following.get("origin_country")):
            reasons.append(f"{label}: trechos descontínuos; troca de aeroporto precisa de validação")
        if following["_departure"] < previous["_arrival"]:
            reasons.append(f"{label}: conexão com horários impossíveis")
    return normalized


def evaluate_offer(offer, config=None):
    """Return {eligible, target_met, reasons, price_per_person, ...}.

    eligible concerns constraints and data completeness, NOT the price target.
    Required offer keys: source, url, observed_at, total_price, currency,
    adults (or passengers), cabin, taxes_included, outbound and return.
    Each journey is a non-empty list of segment dictionaries. All segment
    countries and ISO8601 timestamps with timezone offsets are required.
    baggage_summary is optional for eligibility, required for price-drop
    comparisons. Optional fare_conditions also participate in comparison.
    """
    cfg = _config(config)
    reasons = []
    result = {
        "eligible": False, "target_met": False, "reasons": reasons,
        "price_per_person": None, "total_price": None,
        "comparison_key": None, "comparison_ready": False,
        "origin": None, "destination": None,
        "departure_date": None, "return_date": None,
    }
    if not isinstance(offer, dict):
        reasons.append("Oferta deve ser um objeto")
        return result
    if offer.get("currency") != cfg["currency"]:
        reasons.append("Moeda deve ser BRL; conversão estimada não é preço confirmado")
    adults = offer.get("adults", offer.get("passengers"))
    if isinstance(adults, bool) or adults != cfg["adults"]:
        reasons.append(f"Oferta deve corresponder a {cfg['adults']} adultos")
    if offer.get("cabin") != cfg["cabin"]:
        reasons.append("Oferta deve ser em classe econômica")
    if offer.get("taxes_included") is not True:
        reasons.append("Preço final com taxas não confirmado")
    if not isinstance(offer.get("source"), str) or not offer["source"].strip():
        reasons.append("Fonte da oferta ausente")
    if not isinstance(offer.get("url"), str) or not re.match(r"^https://[^\s/]+", offer["url"]):
        reasons.append("Link HTTPS da oferta ausente ou inválido")
    try:
        observed_at = _timestamp(offer.get("observed_at"))
        if observed_at > datetime.now(timezone.utc) + timedelta(minutes=5):
            reasons.append("Horário da coleta está no futuro")
    except (ValueError, TypeError):
        reasons.append("Horário da coleta com fuso ausente ou inválido")
    try:
        total = _money(offer.get("total_price"))
        result["total_price"] = float(total)
        result["price_per_person"] = float(total / cfg["adults"])
    except (ValueError, TypeError, ZeroDivisionError):
        reasons.append("Preço total inválido ou ausente")
        total = None
    outbound = _validate_journey(offer.get("outbound"), "Ida", cfg, reasons)
    inbound = _validate_journey(offer.get("return"), "Volta", cfg, reasons)
    if outbound and inbound:
        if outbound[0].get("origin") not in cfg["origin_airports"]:
            reasons.append("Origem da ida fora de São Paulo")
        if outbound[-1].get("destination") not in cfg["destination_airports"]:
            reasons.append("Destino da ida fora dos aeroportos configurados no Japão")
        if inbound[0].get("origin") != outbound[-1].get("destination"):
            reasons.append("Retorno sai de aeroporto diferente; open-jaw não configurado")
        if inbound[-1].get("destination") not in cfg["origin_airports"]:
            reasons.append("Destino da volta fora de São Paulo")
        departure_date = outbound[0]["_departure"].date()
        return_date = inbound[0]["_departure"].date()
        result.update(origin=outbound[0].get("origin"), destination=outbound[-1].get("destination"), departure_date=departure_date.isoformat(), return_date=return_date.isoformat())
        if departure_date.isoformat() not in cfg["departure_dates"]:
            reasons.append("Data de ida fora de 22–24/11/2027")
        if return_date != departure_date + timedelta(days=cfg["trip_days"]):
            reasons.append(f"Volta deve decolar do Japão {cfg['trip_days']} dias após a ida")
        if inbound[0]["_departure"] <= outbound[-1]["_arrival"]:
            reasons.append("Volta ocorre antes da chegada ao Japão")
        baggage = offer.get("baggage_summary")
        comparison_ready = isinstance(baggage, str) and baggage.strip().lower() not in ("", "unknown", "desconhecida", "não informado", "nao informado")
        comparison_ready = comparison_ready and all(isinstance(s.get("carrier"), str) and bool(s["carrier"].strip()) for s in outbound + inbound)
        comparison = {
            "adults": adults, "cabin": offer.get("cabin"),
            "currency": offer.get("currency"),
            "outbound": [[s.get("origin"), s.get("destination"), s.get("carrier"), s["_departure"].isoformat(), s["_arrival"].isoformat()] for s in outbound],
            "return": [[s.get("origin"), s.get("destination"), s.get("carrier"), s["_departure"].isoformat(), s["_arrival"].isoformat()] for s in inbound],
            "baggage_summary": baggage,
            "fare_conditions": offer.get("fare_conditions"),
        }
        result["comparison_key"] = hashlib.sha256(json.dumps(comparison, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        result["comparison_ready"] = bool(comparison_ready)
    result["eligible"] = not reasons
    result["target_met"] = bool(not reasons and total is not None and total <= _money(cfg["target_per_person"]) * cfg["adults"])
    return result


def assess_alert(current, previous=None, config=None):
    """Decide target/drop alert. Caller persists/deduplicates notification state.

    previous is a complete previous offer, not evaluate_offer's output. A drop
    compares only exactly matching itinerary/cabin/passengers/baggage conditions.
    """
    cfg = _config(config)
    evaluation = evaluate_offer(current, cfg)
    result = {**evaluation, "alert": False, "kind": None, "drop_percent": None}
    if not evaluation["eligible"]:
        return result
    if evaluation["target_met"]:
        result.update(alert=True, kind="target")
    if previous is not None:
        baseline = evaluate_offer(previous, cfg)
        if baseline["eligible"] and baseline["comparison_ready"] and evaluation["comparison_ready"] and baseline["comparison_key"] == evaluation["comparison_key"]:
            # Chronology avoids using a newer quote as an earlier baseline.
            if _timestamp(previous["observed_at"]) < _timestamp(current["observed_at"]):
                old_price = _money(previous["total_price"])
                new_price = _money(current["total_price"])
                drop = (old_price - new_price) / old_price * 100
                result["drop_percent"] = float(drop)
                if drop >= Decimal(str(cfg["drop_threshold_percent"])) and not result["alert"]:
                    result.update(alert=True, kind="drop")
    return result
