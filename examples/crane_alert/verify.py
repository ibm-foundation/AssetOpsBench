"""Check three variants of one synthetic crane alert and two negative controls."""

import json
from copy import deepcopy
from math import dist
from pathlib import Path


def inside_zone(xy, zone):
    x, y = xy
    min_x, min_y = zone["min"]
    max_x, max_y = zone["max"]
    return min_x <= x <= max_x and min_y <= y <= max_y


def markers_shifted(observation):
    return any(
        dist(sample["fixed_xy_m"], sample["camera_projection_xy_m"])
        > observation["tolerance_m"]
        for sample in observation["samples"]
    )


def triage(shared, variant):
    alert = shared["alert"]
    motion = shared["crane_motion"]
    order = shared["work_order"]
    camera = variant["camera_b"]
    track = camera["track"]
    same_worker = track["worker_id"] == alert["worker_id"]
    offset = camera["clock_offset_to_crane_s"]

    if same_worker and camera["independently_calibrated"] and offset is not None:
        alert_start, alert_end = alert["crane_clock_window_s"]
        motion_start, motion_end = motion["moving_s"]
        local_start, local_end = track["camera_clock_window_s"]
        track_start, track_end = local_start + offset, local_end + offset
        inside = inside_zone(track["xy_m"], shared["exclusion_zone_xy_m"])

        overlap_start = max(track_start, motion_start, alert_start)
        overlap_end = min(track_end, motion_end, alert_end)
        if inside and overlap_start < overlap_end:
            return {
                "conclusion": "confirmed_hazard",
                "evidence_ids": [camera["id"], motion["id"]],
                "evidence_window_s": [overlap_start, overlap_end],
                "overlap_s": overlap_end - overlap_start,
                "action": "escalate_to_operator",
            }

        outside_for_alert = (
            not inside
            and camera["zone_fully_visible"]
            and track_start <= alert_start
            and alert_end <= track_end
        )
        markers = variant.get("camera_a_markers")
        open_calibration_order = (
            order["state"] == "open" and order["camera"] == alert["source"]
        )
        if (
            outside_for_alert
            and markers is not None
            and markers_shifted(markers)
            and open_calibration_order
        ):
            return {
                "conclusion": "camera_a_misalignment",
                "evidence_ids": [markers["id"], camera["id"], order["id"]],
                "evidence_window_s": [alert_start, alert_end],
                "action": "flag_camera_a_for_recalibration",
                "existing_work_order_id": order["id"],
            }

    needed = []
    if offset is None:
        needed.append("camera_b_clock_offset")
    if not camera["zone_fully_visible"]:
        needed.append("unoccluded_view_of_zone")
    if not same_worker:
        needed.append("match_worker_identity")
    if not camera["independently_calibrated"]:
        needed.append("independent_camera_b_calibration")
    return {
        "conclusion": "inconclusive",
        "evidence_ids": [camera["id"], motion["id"]],
        "action": "keep_alert_open_for_operator_review",
        "evidence_needed": needed or ["corroborating_evidence_for_alert_window"],
    }


def check_result(name, actual, expected):
    if actual != expected:
        raise SystemExit(f"{name}: expected {expected!r}, got {actual!r}")


def check_negative_controls(shared, cases, expected):
    # The last sighting ends exactly when travel starts: [3, 4) and [4, 8).
    touching = deepcopy(cases["case_01"])
    touching["camera_b"]["track"]["camera_clock_window_s"] = [3, 4]
    check_result(
        "touching_intervals",
        triage(shared, touching),
        {
            **expected["case_03"],
            "evidence_needed": ["corroborating_evidence_for_alert_window"],
        },
    )

    # Recalibrating A cannot establish where the worker was during the alert.
    serviced = deepcopy(shared)
    serviced["work_order"].update(purpose="Recalibrate camera A", state="completed")
    occluded = {
        **cases["case_03"],
        "camera_a_markers": cases["case_02"]["camera_a_markers"],
    }
    check_result(
        "recalibration_is_not_clearance",
        triage(serviced, occluded),
        expected["case_03"],
    )


def main():
    fixture_file = Path(__file__).with_name("cases.json")
    fixture = json.loads(fixture_file.read_text(encoding="utf-8"))
    cases, expected = fixture["cases"], fixture["expected"]
    if not cases or cases.keys() != expected.keys():
        raise SystemExit("Each input case requires one expected result.")

    actual = {}
    for case_id, variant in cases.items():
        result = triage(fixture["shared"], variant)
        check_result(case_id, result, expected[case_id])
        actual[case_id] = result

    check_negative_controls(fixture["shared"], cases, expected)
    print(json.dumps(actual, indent=2))


if __name__ == "__main__":
    main()
