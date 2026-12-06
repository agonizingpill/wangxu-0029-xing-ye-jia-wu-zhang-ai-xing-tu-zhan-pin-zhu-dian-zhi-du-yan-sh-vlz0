"""Pick the single bead point worth inspecting before opening, once per shift.

A bead shared by several route cards often drags every one of them a little,
while another bead may ruin a single route. Both effects are priced with the
original scoring method: replace the abnormal contact of one bead with the
median reading of the eligible blind readings on the same card of the current
version, then rescore the trace. Stored evaluations stay untouched; cards
without eligible blind readings offer no control and are never used as a basis.
"""
from statistics import median

from psycopg.types.json import Jsonb

from core.errors import DomainError
from domain.calibration import snapshot
from domain.exhibits import exhibit, latest
from domain.tactile_model import measure

ORDER_FIELDS = (
    "id, exhibit_code, version, shift_date, marker_code, total_reduction, "
    "worst_route_reduction, routes_helped, rationale, claimed_by, claimed_at"
)


def deviation_ratio(report):
    """How far a scored trace sits beyond the acceptance boundary (<=1 passes)."""
    limit_error, limit_radius = report["limits"]
    return max(report["error"] / limit_error, report["radius"] / limit_radius)


def typical_reading(readings):
    """Median contact of the eligible blind readings at one bead position."""
    return {
        "dwell_ms": median(row["dwell_ms"] for row in readings),
        "drift_mm": median(row["drift_mm"] for row in readings),
        "retries": median(row["retries"] for row in readings),
    }


def repaired_ratio(contacts, index, replacement, samples):
    """Rescore one trace with a single contact swapped, using the original method."""
    repaired = [dict(contact) for contact in contacts]
    repaired[index] = {**repaired[index], **replacement}
    return deviation_ratio(measure(repaired, samples))


def rounded(value):
    return round(float(value), 6)


def choose(cards, samples):
    """Rank candidate beads and describe the best repair, or None if none helps.

    Each card entry carries ordered marker codes plus control (eligible blind)
    and abnormal (complete, blindfolded, outside reference) traces. A bead is
    ranked by the summed reduction over every route it serves, then by its
    worst single-route reduction, so a shared bead counts on every route while
    the single worst deviation cannot be overlooked.
    """
    candidates = {}
    for card in cards:
        if not card["control"] or not card["abnormal"]:
            continue
        for index, marker in enumerate(card["markers"]):
            replacement = typical_reading([trace["contacts"][index] for trace in card["control"]])
            gains = []
            for trace in card["abnormal"]:
                before = deviation_ratio(trace["report"])
                after = repaired_ratio(trace["contacts"], index, replacement, samples)
                gains.append({
                    "trace_id": trace["trace_id"],
                    "original_ratio": rounded(before),
                    "repaired_ratio": rounded(after),
                    "reduction": rounded(before - after),
                })
            route = {
                "card_code": card["code"],
                "control_trace_ids": [trace["trace_id"] for trace in card["control"]],
                "replacement": {key: rounded(value) for key, value in replacement.items()},
                "route_reduction": max(gain["reduction"] for gain in gains),
                "gains": gains,
            }
            entry = candidates.setdefault(marker, {"routes": []})
            entry["routes"].append(route)
    if not candidates:
        return None
    ranked = []
    for marker, entry in candidates.items():
        reductions = [route["route_reduction"] for route in entry["routes"]]
        ranked.append({
            "marker_code": marker,
            "total_reduction": rounded(sum(reductions)),
            "worst_route_reduction": rounded(max(reductions)),
            "routes_helped": sum(1 for value in reductions if value > 0),
            "routes": entry["routes"],
        })
    ranked.sort(key=lambda row: (-row["total_reduction"], -row["worst_route_reduction"], row["marker_code"]))
    best = ranked[0]
    if best["total_reduction"] <= 0:
        return None
    evidence = sorted({
        trace_id
        for route in best["routes"]
        for trace_id in route["control_trace_ids"] + [gain["trace_id"] for gain in route["gains"]]
    })
    return {
        "marker": best["marker_code"],
        "total": best["total_reduction"],
        "worst": best["worst_route_reduction"],
        "routes_helped": best["routes_helped"],
        "rationale": {
            "method": "replace one bead contact with the median of the same card's eligible "
                      "blind readings and rescore with the stored reference model",
            "selected": {
                "marker_code": best["marker_code"],
                "total_reduction": best["total_reduction"],
                "worst_route_reduction": best["worst_route_reduction"],
                "routes_helped": best["routes_helped"],
                "evidence_trace_ids": evidence,
                "routes": best["routes"],
            },
            "candidates": [
                {key: row[key] for key in ("marker_code", "total_reduction", "worst_route_reduction", "routes_helped")}
                for row in ranked
            ],
        },
    }


def load_board(conn, code, version):
    """Group the current version's scored traces into control and abnormal sets."""
    cards = conn.execute(
        "SELECT c.code, array_agg(s.marker_code ORDER BY s.step) AS markers "
        "FROM route_cards c JOIN route_card_steps s "
        "ON (s.exhibit_code,s.version,s.card_code)=(c.exhibit_code,c.version,c.code) "
        "WHERE c.exhibit_code=%s AND c.version=%s GROUP BY c.code ORDER BY c.code", (code, version),
    ).fetchall()
    traces = conn.execute(
        "SELECT t.id, t.card_code, s.report FROM reader_traces t "
        "JOIN trace_evaluations s ON s.trace_id=t.id "
        "WHERE t.exhibit_code=%s AND t.version=%s ORDER BY t.id", (code, version),
    ).fetchall()
    contacts = {}
    for row in conn.execute(
        "SELECT c.trace_id, c.marker_code, c.dwell_ms, c.drift_mm, c.retries "
        "FROM trace_contacts c JOIN reader_traces t ON t.id=c.trace_id "
        "WHERE t.exhibit_code=%s AND t.version=%s ORDER BY c.trace_id, c.step", (code, version),
    ):
        contacts.setdefault(row["trace_id"], []).append(
            {key: row[key] for key in ("marker_code", "dwell_ms", "drift_mm", "retries")}
        )
    board = []
    for card in cards:
        control, abnormal = [], []
        for trace in (row for row in traces if row["card_code"] == card["code"]):
            report = trace["report"]
            if not (report["complete_route"] and report["blindfolded"]):
                continue
            readings = contacts.get(trace["id"], [])
            if len(readings) != len(card["markers"]):
                continue
            entry = {"trace_id": trace["id"], "contacts": readings, "report": report}
            (control if report["within_reference"] else abnormal).append(entry)
        board.append({"code": card["code"], "markers": card["markers"], "control": control, "abnormal": abnormal})
    return board


def claim(conn, code, actor):
    """Return this shift's order for the exhibit, planning it on first claim.

    The exhibit row is locked so simultaneous claims serialize; the unique
    (exhibit, shift date) constraint guarantees a second claimant can only ever
    receive the order the first one stored. Traces scored after that moment
    wait for the next shift's selection.
    """
    exhibit(conn, code, lock=True)
    found = conn.execute(
        f"SELECT {ORDER_FIELDS} FROM maintenance_orders WHERE exhibit_code=%s AND shift_date=CURRENT_DATE",
        (code,),
    ).fetchone()
    if found:
        return found, False
    version = latest(conn, code)
    if version < 1:
        raise DomainError(409, "Exhibit has no plate version to inspect")
    samples, digest = snapshot(conn)
    board = load_board(conn, code, version)
    if not board:
        raise DomainError(409, "The exhibit needs reference cards before maintenance planning")
    plan = choose(board, samples)
    if plan is None:
        raise DomainError(409, "No bead replacement is expected to lower any route deviation")
    plan["rationale"]["training_digest"] = digest
    row = conn.execute(
        "INSERT INTO maintenance_orders "
        "(exhibit_code,version,shift_date,marker_code,total_reduction,worst_route_reduction,"
        "routes_helped,rationale,claimed_by) "
        "VALUES (%s,%s,CURRENT_DATE,%s,%s,%s,%s,%s,%s) "
        "ON CONFLICT (exhibit_code,shift_date) DO NOTHING RETURNING " + ORDER_FIELDS,
        (code, version, plan["marker"], plan["total"], plan["worst"], plan["routes_helped"],
         Jsonb(plan["rationale"]), actor),
    ).fetchone()
    if row is None:
        row = conn.execute(
            f"SELECT {ORDER_FIELDS} FROM maintenance_orders WHERE exhibit_code=%s AND shift_date=CURRENT_DATE",
            (code,),
        ).fetchone()
    return row, True


def order_for_shift(conn, code, shift_date=None):
    if shift_date is None:
        row = conn.execute(
            f"SELECT {ORDER_FIELDS} FROM maintenance_orders WHERE exhibit_code=%s AND shift_date=CURRENT_DATE",
            (code,),
        ).fetchone()
    else:
        row = conn.execute(
            f"SELECT {ORDER_FIELDS} FROM maintenance_orders WHERE exhibit_code=%s AND shift_date=%s",
            (code, shift_date),
        ).fetchone()
    if row is None:
        raise DomainError(404, "No maintenance order for this exhibit and shift")
    return row
