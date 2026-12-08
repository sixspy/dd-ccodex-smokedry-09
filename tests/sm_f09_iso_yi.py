"""错挂处置乙路径：影子隔离。

错挂坯要原子升正进影子匣，并离开正式杆；进了匣的坯不得再占热力格。
"""

from backend.smokehouse.db import connect

RUN = "R-2401"
ROD = "R2C1"
MIS_PATH = "/api/smoke/choices/mis-hang"


def _cell(client, headers, rod_no, run_code=RUN):
    body = client.get(f"/api/smoke/kiln-runs/{run_code}/hang-rods", headers=headers).json()
    return next(cell for cell in body["cells"] if cell["rod_no"] == rod_no)


def test_yi_shadow_isolation_leaves_formal_rod(authed):
    """影子隔离后，坯-C 进影子匣，R2C1 离开正式杆、热力格归空。"""
    client, headers = authed
    response = client.post(
        MIS_PATH,
        json={"run_code": RUN, "choice": "影子隔离", "rod_no": ROD},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["wrote"] is True, body
    assert body["status"] != "pending", body
    assert body["observation"]["choice"] == "影子隔离"
    assert body["observation"]["rod_no"] == ROD

    cell = _cell(client, headers, ROD)
    assert cell["occupied"] is False, "进匣的坯仍占着热力格"
    assert cell["wet_kg"] == 0
    assert cell["pieces"] == 0
    assert cell["heat"] == 6.0
    assert cell["mis_origin"] is False

    conn = connect()
    try:
        left = conn.execute(
            "SELECT COUNT(*) AS c FROM rod_hangs WHERE run_code = ? AND rod_no = ?",
            (RUN, ROD),
        ).fetchone()["c"]
        shadow = conn.execute(
            """
            SELECT run_code, rod_no, blank_lot, reason, created_at
            FROM shadow_isolates
            WHERE run_code = ? AND rod_no = ?
            """,
            (RUN, ROD),
        ).fetchone()
    finally:
        conn.close()
    assert left == 0, "错挂坯没有离开正式杆"
    assert shadow is not None, "错挂坯没有进影子匣"
    assert shadow["blank_lot"] == "坯-C"
    assert shadow["reason"]
    assert shadow["created_at"]

    listed = client.get(
        "/api/smoke/shadow-isolates", params={"run_code": RUN}, headers=headers
    ).json()
    assert [item["blank_lot"] for item in listed] == ["坯-C"]

    detail = client.get(f"/api/smoke/kiln-runs/{RUN}", headers=headers).json()
    assert detail["isolate_count"] == 1

    # 同杆旁路不跟着走。
    assert _cell(client, headers, "R1C1")["occupied"] is True


def test_yi_does_not_touch_same_room_hangs_elsewhere(authed):
    """影子隔离只动错挂那杆，正式区其他杆不受影响。"""
    client, headers = authed
    before = client.get(f"/api/smoke/kiln-runs/{RUN}/hang-rods", headers=headers).json()
    before_occupied = before["occupied_count"]

    response = client.post(
        MIS_PATH,
        json={"run_code": RUN, "choice": "影子隔离", "rod_no": ROD},
        headers=headers,
    ).json()
    assert response["wrote"] is True

    after = client.get(f"/api/smoke/kiln-runs/{RUN}/hang-rods", headers=headers).json()
    assert after["occupied_count"] == before_occupied - 1
    assert after["mis_origin_count"] == 0

    conn = connect()
    try:
        total = conn.execute(
            "SELECT COUNT(*) AS c FROM rod_hangs WHERE run_code = ?", (RUN,)
        ).fetchone()["c"]
    finally:
        conn.close()
    assert total == before["occupied_count"] - 1
