"""Opt-in SerpApi candidate collection; never turns scraped rows into verified offers.

Docs: https://serpapi.com/google-flights-api and https://serpapi.com/pricing
SERPAPI_API_KEY and SERPAPI_PRICE_BASIS=per_person|total are required. The
operator must verify the price basis against a matching two-adult UI search.
The first round-trip response contains outbound choices; departure_token
retrieves inbound choices. No quote is complete until that second request.

The caller must persist state_path between Actions runs and serialize runs.
Quota is conservative: every attempt, including a failed request, is reserved
on disk BEFORE network access. Daily UTC cap is at most 8 (248 in 31 days).
Other users of the same API key can still consume the account's monthly quota.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import json
import os
from pathlib import Path
import re
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen


MAX_DAILY_REQUESTS = 8
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
LIMITATIONS = [
    "Candidatos não verificados: não geram alertas de compra.",
    "Países, fusos, taxas finais, bagagem e condições de trânsito exigem validação.",
    "Busca limitada e rotativa; não cobre todo o inventário nem garante menor preço.",
]


class ProviderError(Exception):
    """Safe exception whose text must not contain a request URL or credential."""


def _request(params):
    request = Request("https://serpapi.com/search.json?" + urlencode(params),
                      headers={"Accept": "application/json"})
    try:
        with urlopen(request, timeout=45) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ProviderError("Resposta excede o tamanho permitido")
        result = json.loads(raw)
    except ProviderError:
        raise
    except Exception:
        # HTTP errors often include the request URL, which contains the key.
        raise ProviderError("Falha de comunicação ou resposta inválida da fonte") from None
    return result


def _save(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp, path)


def _state(path, day):
    if not path.exists():
        return {"day_utc": day, "used": 0, "cursor": 0}
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        valid = (isinstance(state, dict) and isinstance(state.get("day_utc"), str)
                 and type(state.get("used")) is int and state["used"] >= 0
                 and type(state.get("cursor")) is int and state["cursor"] >= 0)
        if not valid:
            raise ValueError
        date.fromisoformat(state["day_utc"])
        if state["day_utc"] > day:
            raise ValueError
        if state["day_utc"] != day:
            state.update(day_utc=day, used=0)
        return state
    except (ValueError, TypeError, OSError, json.JSONDecodeError):
        raise ProviderError("Estado da cota inválido; não foi reiniciado automaticamente") from None


def _items(payload):
    if not isinstance(payload, dict) or payload.get("error"):
        raise ProviderError("Fonte retornou erro; consulta não validada")
    if payload.get("search_metadata", {}).get("status") != "Success":
        raise ProviderError("Fonte não confirmou conclusão da consulta")
    rows = []
    for key in ("best_flights", "other_flights"):
        group = payload.get(key, [])
        if not isinstance(group, list):
            raise ProviderError("Formato de itinerários inesperado")
        rows.extend(row for row in group if isinstance(row, dict))
    return rows


def _segments(row):
    flights = row.get("flights")
    if not isinstance(flights, list) or not flights:
        return None
    result = []
    for flight in flights:
        if not isinstance(flight, dict):
            return None
        departure = flight.get("departure_airport")
        arrival = flight.get("arrival_airport")
        if not isinstance(departure, dict) or not isinstance(arrival, dict):
            return None
        if any(not re.fullmatch(r"[A-Z]{3}", airport.get("id", ""))
               for airport in (departure, arrival)):
            return None
        if any(not isinstance(airport.get("time"), str)
               for airport in (departure, arrival)):
            return None
        try:
            for airport in (departure, arrival):
                datetime.strptime(airport["time"], "%Y-%m-%d %H:%M")
        except ValueError:
            return None
        result.append({
            "origin": departure["id"], "destination": arrival["id"],
            "departure_local": departure["time"], "arrival_local": arrival["time"],
            "carrier": flight.get("airline"), "flight_number": flight.get("flight_number"),
            "cabin_raw": flight.get("travel_class"),
        })
    return result


def _params(search):
    if any(not isinstance(search.get(k), str) or not re.fullmatch(r"[A-Z]{3}", search[k])
           for k in ("origin", "destination")):
        raise ProviderError("Aeroportos da consulta inválidos")
    try:
        departure = date.fromisoformat(search["departure_date"])
        inbound = date.fromisoformat(search["return_date"])
    except (ValueError, KeyError, TypeError):
        raise ProviderError("Datas da consulta inválidas") from None
    if inbound <= departure or search.get("adults") != 2 or search.get("cabin") != "economy" or search.get("currency") != "BRL":
        raise ProviderError("Consulta deve ser ida/volta em BRL para dois adultos em econômica")
    return {"engine": "google_flights", "type": 1, "departure_id": search["origin"],
            "arrival_id": search["destination"], "outbound_date": departure.isoformat(),
            "return_date": inbound.isoformat(), "adults": 2, "travel_class": 1,
            "currency": "BRL", "hl": "pt-br", "gl": "br", "sort_by": 2}


def collect_candidates(searches, state_path, *, api_key=None, price_basis=None,
                       daily_budget=8, requester=None, now=None):
    """Collect at most one outbound option and three inbound options per search.

    Returns status, candidates, offers (ALWAYS []), requests_used, summary,
    limitations. An empty candidate list is never evidence that no flights exist.
    Inject requester(params)->dict in tests. No live calls occur without opt-in.
    """
    result = {"status": "disabled", "candidates": [], "offers": [], "requests_used": 0,
              "summary": "", "limitations": list(LIMITATIONS), "errors": []}
    api_key = api_key if api_key is not None else os.getenv("SERPAPI_API_KEY", "")
    price_basis = price_basis if price_basis is not None else os.getenv("SERPAPI_PRICE_BASIS", "")
    if not api_key:
        result["summary"] = "Fonte opcional desativada: SERPAPI_API_KEY ausente."
        return result
    if price_basis not in ("per_person", "total"):
        result.update(status="configuration_required", summary="Defina SERPAPI_PRICE_BASIS após verificar a base do preço na interface da fonte.")
        return result
    if type(daily_budget) is not int or not 1 <= daily_budget <= MAX_DAILY_REQUESTS:
        result.update(status="configuration_required", summary="Cota diária deve ser um inteiro de 1 a 8.")
        return result
    if not isinstance(searches, list) or not searches:
        result.update(status="configuration_required", summary="Nenhuma consulta configurada.")
        return result
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        result.update(status="configuration_required", summary="Horário da execução deve incluir fuso.")
        return result
    day = moment.astimezone(timezone.utc).date().isoformat()
    path = Path(state_path)
    request = requester or _request
    try:
        state = _state(path, day)
        validated = [_params(search) for search in searches]
        initial_cursor = state["cursor"] % len(searches)
        seen = set()
        for offset in range(len(searches)):
            # Reserve two calls so an outbound can always have its return fetched.
            if state["used"] + 2 > daily_budget:
                break
            index = (initial_cursor + offset) % len(searches)
            params = validated[index]
            state["cursor"] = (index + 1) % len(searches)

            def fetch(extra=None):
                state["used"] += 1
                _save(path, state)
                result["requests_used"] += 1
                return request({**params, **(extra or {}), "api_key": api_key})

            try:
                outbound_payload = fetch()
                outbounds = _items(outbound_payload)
                if not outbounds:
                    continue
                outbound = outbounds[0]
                outbound_segments = _segments(outbound)
                token = outbound.get("departure_token")
                if not outbound_segments or not isinstance(token, str) or not token:
                    result["errors"].append("Ida sem trechos completos ou token para consultar a volta.")
                    continue
                inbound_payload = fetch({"departure_token": token})
                for inbound in _items(inbound_payload)[:3]:
                    inbound_segments = _segments(inbound)
                    if not inbound_segments:
                        continue
                    try:
                        if isinstance(inbound.get("price"), bool):
                            raise ValueError
                        price = Decimal(str(inbound.get("price")))
                        if not price.is_finite() or price <= 0:
                            raise ValueError
                    except (ValueError, InvalidOperation):
                        continue
                    total = price * 2 if price_basis == "per_person" else price
                    signature = json.dumps([outbound_segments, inbound_segments, str(total)], sort_keys=True)
                    if signature in seen:
                        continue
                    seen.add(signature)
                    url = inbound_payload.get("search_metadata", {}).get("google_flights_url", "")
                    parsed = urlsplit(url) if isinstance(url, str) else None
                    if not parsed or parsed.scheme != "https" or parsed.netloc != "www.google.com" or not parsed.path.startswith("/travel/flights") or "api_key" in url.lower():
                        url = None
                    result["candidates"].append({
                        "source": "SerpApi / Google Flights", "verified": False,
                        "url": url, "observed_at": moment.isoformat(),
                        "search": {k: searches[index][k] for k in ("origin", "destination", "departure_date", "return_date", "adults", "cabin", "currency")},
                        "currency": "BRL", "price_basis": price_basis,
                        "quoted_price": str(price), "candidate_total_price": str(total),
                        "outbound": outbound_segments, "return": inbound_segments,
                        "review_required": list(LIMITATIONS),
                    })
            except Exception:
                # Never persist third-party exception bodies or params with the key.
                result["errors"].append("Falha na consulta da fonte; nenhum preço foi verificado para esta combinação.")
        result["budget_used_today"] = state["used"]
        result["budget_day_utc"] = day
        result["status"] = "candidates_need_review" if result["candidates"] else "no_verified_offers"
        if result["errors"] and not result["candidates"]:
            result["status"] = "source_error"
        if result["requests_used"] == 0:
            result["status"] = "quota_exhausted"
        result["summary"] = f"{result['requests_used']} consultas; {len(result['candidates'])} candidatos não verificados; 0 ofertas verificadas."
    except (ProviderError, OSError):
        result.update(status="source_error", summary="Não foi possível validar ou persistir o estado da fonte; nenhuma consulta adicional foi autorizada.")
    return result
