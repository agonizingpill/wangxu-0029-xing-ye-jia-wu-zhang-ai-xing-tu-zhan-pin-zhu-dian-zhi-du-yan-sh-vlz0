"""Verify the shift maintenance order selection and claim behaviour."""
from copy import deepcopy
from random import Random

import pytest

from core.errors import DomainError
from domain.maintenance import choose, claim, deviation_ratio, order_for_shift, typical_reading
from domain.tactile_model import measure


def reference_samples():
    gen = Random(2907)
    return [
        {
            "code": f"TOUCH-REF-{index:02}",
            "median_dwell": gen.gauss(610, 60),
            "p90_drift": gen.gauss(2.2, .35),
            "mean_retries": gen.uniform(.12, .62),
            "dwell_range": gen.uniform(65, 160),
        }
        for index in range(1, 31)
    ]


SAMPLES = reference_samples()


def contact(marker, dwell, drift, retries):
    return {"marker_code": marker, "dwell_ms": dwell, "drift_mm": drift, "retries": retries}


DWELL_SPREAD = (-52, -21, 0, 23, 54)


def calm_contacts(markers, seed):
    gen = Random(seed)
    return [
        contact(
            marker,
            610 + DWELL_SPREAD[index % 5] + gen.uniform(-6, 6),
            min(max(gen.gauss(2.2, .2), 1.6), 2.8),
            1 if index % 4 == 0 else 0,
        )
        for index, marker in enumerate(markers)
    ]


def damaged_contacts(markers, index, seed, dwell, drift, retries):
    contacts = calm_contacts(markers, seed)
    contacts[index] = contact(markers[index], dwell, drift, retries)
    return contacts


def scored(trace_id, contacts):
    report = measure(contacts, SAMPLES)
    report.update({"complete_route": True, "blindfolded": True})
    return {"trace_id": trace_id, "contacts": contacts, "report": report}


def control_trace(trace_id, markers, seed):
    trace = scored(trace_id, calm_contacts(markers, seed))
    assert trace["report"]["within_reference"], "fixture control trace must pass the reference check"
    return trace


def abnormal_trace(trace_id, markers, index, seed, dwell, drift, retries):
    trace = scored(trace_id, damaged_contacts(markers, index, seed, dwell, drift, retries))
    assert not trace["report"]["within_reference"], "fixture abnormal trace must fail the reference check"
    return trace


def card(code, markers, control, abnormal):
    return {"code": code, "markers": markers, "control": control, "abnormal": abnormal}


def test_shared_bead_wins_on_total_while_worst_single_route_stays_visible():
    shared = (
        ["BEAD-S1", "BEAD-A2", "BEAD-A3", "BEAD-A4", "BEAD-A5"],
        ["BEAD-S1", "BEAD-B2", "BEAD-B3", "BEAD-B4", "BEAD-B5"],
    )
    card_a = card(
        "CARD-A", shared[0],
        [control_trace(11, shared[0], 1), control_trace(12, shared[0], 2)],
        [abnormal_trace(13, shared[0], 0, 3, dwell=2000, drift=12, retries=6)],
    )
    card_b = card(
        "CARD-B", shared[1],
        [control_trace(21, shared[1], 4), control_trace(22, shared[1], 5)],
        [abnormal_trace(23, shared[1], 0, 6, dwell=2000, drift=12, retries=6)],
    )
    solo_markers = ["BEAD-C1", "BEAD-SOLO", "BEAD-C3", "BEAD-C4", "BEAD-C5"]
    card_c = card(
        "CARD-C", solo_markers,
        [control_trace(31, solo_markers, 7), control_trace(32, solo_markers, 8)],
        [abnormal_trace(33, solo_markers, 1, 9, dwell=2800, drift=18, retries=9)],
    )
    plan = choose([card_a, card_b, card_c], SAMPLES)
    assert plan is not None
    by_marker = {row["marker_code"]: row for row in plan["rationale"]["candidates"]}
    assert by_marker["BEAD-SOLO"]["worst_route_reduction"] > by_marker["BEAD-S1"]["worst_route_reduction"]
    assert by_marker["BEAD-S1"]["total_reduction"] > by_marker["BEAD-SOLO"]["total_reduction"]
    assert plan["marker"] == "BEAD-S1"
    assert plan["routes_helped"] == 2
    selected = plan["rationale"]["selected"]
    assert selected["evidence_trace_ids"] == [11, 12, 13, 21, 22, 23]
    assert {route["card_code"] for route in selected["routes"]} == {"CARD-A", "CARD-B"}
    for route in selected["routes"]:
        assert len(route["control_trace_ids"]) == 2
        assert route["gains"][0]["reduction"] > 0
        assert route["gains"][0]["original_ratio"] > route["gains"][0]["repaired_ratio"]


def test_card_without_control_readings_is_not_a_basis():
    markers = ["BEAD-X1", "BEAD-X2", "BEAD-X3", "BEAD-X4", "BEAD-X5"]
    no_control = card(
        "CARD-NONE", markers, [],
        [abnormal_trace(41, markers, 0, 10, dwell=2500, drift=15, retries=8)],
    )
    assert choose([no_control], SAMPLES) is None
    good_markers = ["BEAD-Y1", "BEAD-Y2", "BEAD-Y3", "BEAD-Y4", "BEAD-Y5"]
    with_control = card(
        "CARD-OK", good_markers,
        [control_trace(51, good_markers, 11), control_trace(52, good_markers, 12)],
        [abnormal_trace(53, good_markers, 1, 13, dwell=2200, drift=14, retries=7)],
    )
    plan = choose([no_control, with_control], SAMPLES)
    assert plan is not None
    considered = {row["marker_code"] for row in plan["rationale"]["candidates"]}
    assert considered == set(good_markers)


def test_zero_gain_repair_produces_no_plan():
    markers = ["BEAD-Z1", "BEAD-Z2", "BEAD-Z3", "BEAD-Z4", "BEAD-Z5"]
    ruined = damaged_contacts(markers, 0, 14, dwell=2600, drift=16, retries=8)
    control = [
        {"trace_id": 61, "contacts": deepcopy(ruined), "report": measure(ruined, SAMPLES)},
        {"trace_id": 62, "contacts": deepcopy(ruined), "report": measure(ruined, SAMPLES)},
    ]
    abnormal = [{"trace_id": 63, "contacts": deepcopy(ruined), "report": measure(ruined, SAMPLES)}]
    for trace in control + abnormal:
        trace["report"].update({"complete_route": True, "blindfolded": True})
    plan = choose([card("CARD-FLAT", markers, control, abnormal)], SAMPLES)
    assert plan is None


def test_choose_keeps_original_reports_untouched():
    markers = ["BEAD-K1", "BEAD-K2", "BEAD-K3", "BEAD-K4", "BEAD-K5"]
    entry = card(
        "CARD-KEEP", markers,
        [control_trace(71, markers, 15), control_trace(72, markers, 16)],
        [abnormal_trace(73, markers, 2, 17, dwell=2400, drift=15, retries=8)],
    )
    snapshot_before = deepcopy(entry)
    plan = choose([entry], SAMPLES)
    assert plan is not None
    assert entry == snapshot_before


def test_typical_reading_uses_median():
    readings = [
        {"dwell_ms": 600, "drift_mm": 2.0, "retries": 0},
        {"dwell_ms": 640, "drift_mm": 2.4, "retries": 1},
        {"dwell_ms": 580, "drift_mm": 1.8, "retries": 0},
    ]
    assert typical_reading(readings) == {"dwell_ms": 600, "drift_mm": 2.0, "retries": 0}


def test_deviation_ratio_marks_boundary():
    assert deviation_ratio({"error": 0.5, "radius": 0.25, "limits": [1.0, 0.5]}) == 0.5
    assert deviation_ratio({"error": 2.0, "radius": 0.25, "limits": [1.0, 0.5]}) == 2.0


class FakeResult:
    def __init__(self, rows):
        self.rows = rows

    def __iter__(self):
        return iter(self.rows)

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


class FakeConn:
    def __init__(self, rules):
        self.rules = [(needle, list(results)) for needle, results in rules]
        self.calls = []

    def execute(self, sql, params=()):
        self.calls.append((sql, params))
        for needle, results in self.rules:
            if needle in sql:
                return FakeResult(results.pop(0) if results else [])
        raise AssertionError(f"unexpected query: {sql}")


def stored_order():
    return {
        "id": 7, "exhibit_code": "ORION-DEMO", "version": 1, "shift_date": "2026-12-06",
        "marker_code": "BEAD-S1", "total_reduction": 3.5, "worst_route_reduction": 2.0,
        "routes_helped": 2, "rationale": {}, "claimed_by": "operator", "claimed_at": "2026-12-06T08:00:00Z",
    }


def test_claim_returns_existing_order_without_replanning():
    conn = FakeConn([
        ("FROM tactile_exhibits", [[{"code": "ORION-DEMO", "title": "盘"}]]),
        ("FROM maintenance_orders", [[stored_order()]]),
    ])
    order, created = claim(conn, "ORION-DEMO", "operator")
    assert (order, created) == (stored_order(), False)
    assert len(conn.calls) == 2


def test_claim_race_loser_receives_the_stored_order():
    markers = ["BEAD-Y1", "BEAD-Y2", "BEAD-Y3", "BEAD-Y4", "BEAD-Y5"]
    control = [control_trace(51, markers, 11), control_trace(52, markers, 12)]
    abnormal = abnormal_trace(53, markers, 1, 13, dwell=2200, drift=14, retries=7)
    contacts = [
        dict(item, trace_id=trace["trace_id"])
        for trace in control + [abnormal] for item in trace["contacts"]
    ]
    conn = FakeConn([
        ("FROM tactile_exhibits", [[{"code": "ORION-DEMO", "title": "盘"}]]),
        ("FROM maintenance_orders", [[], [stored_order()]]),
        ("FROM exhibit_versions", [[{"version": 1}]]),
        ("FROM reference_trace_examples", [SAMPLES]),
        ("FROM route_cards", [[{"code": "CARD-OK", "markers": markers}]]),
        ("FROM reader_traces", [[
            {"id": trace["trace_id"], "card_code": "CARD-OK", "report": trace["report"]}
            for trace in control + [abnormal]
        ]]),
        ("FROM trace_contacts", [contacts]),
        ("INSERT INTO maintenance_orders", [[]]),
    ])
    order, created = claim(conn, "ORION-DEMO", "operator")
    assert created is True
    assert order == stored_order()
    insert = next(params for sql, params in conn.calls if "INSERT INTO maintenance_orders" in sql)
    assert insert[0] == "ORION-DEMO" and insert[1] == 1
    assert insert[2] == "BEAD-Y2"
    assert insert[3] > 0 and insert[4] > 0 and insert[5] == 1


def test_order_for_shift_raises_when_absent():
    conn = FakeConn([("FROM maintenance_orders", [[]])])
    with pytest.raises(DomainError) as failure:
        order_for_shift(conn, "ORION-DEMO")
    assert failure.value.status == 404


def test_order_for_shift_by_date_passes_parameter():
    conn = FakeConn([("FROM maintenance_orders", [[stored_order()]])])
    assert order_for_shift(conn, "ORION-DEMO", "2026-12-05") == stored_order()
    assert conn.calls[0][1] == ("ORION-DEMO", "2026-12-05")


def test_app_registers_maintenance_endpoints():
    from main import app
    routes = {(route.path, method) for route in app.routes for method in getattr(route, "methods", [])}
    assert ("/exhibits/{code}/maintenance-orders", "POST") in routes
    assert ("/exhibits/{code}/maintenance-orders/current", "GET") in routes
    assert ("/exhibits/{code}/maintenance-orders/{shift_date}", "GET") in routes
