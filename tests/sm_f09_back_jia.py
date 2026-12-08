"""错挂处置甲路径：整杆回退。

先复现夹具（R-2401、杆 R2C1、坯-C 来源 XH-2、挂载 DH-1），
再验证整杆整笔撤掉、该杆归零，并且当日选定后不许改口。
"""

from backend.smokehouse.db import connect

RUN = "R-2401"
ROD = "R2C1"
MIS_PATH = "/api/smoke/choices/mis-hang"


def _cell(client, headers, rod_no, run_code=RUN):
    body = client.get(f"/api/smoke/kiln-runs/{run_code}/hang-rods", headers=headers).json()
    return next(cell for cell in body["cells"] if cell["rod_no"] == rod_no)


def _insert_hang(conn, run_code, rod_no, lot, origin, wet_kg, pieces, hung_at):
    conn.execute(
        """
        INSERT INTO rod_hangs
          (run_code, rod_no, blank_lot, origin_room, species, wet_kg, pieces, hung_at)
        VALUES (?, ?, ?, ?, '腊肉', ?, ?, ?)
        """,
        (run_code, rod_no, lot, origin, wet_kg, pieces, hung_at),
    )
    conn.commit()


def test_fixture_r2c1_hangs_c_from_xh2_in_dh1(authed):
    """复现夹具：来源印西厢，杆却挂在东厢中层。"""
    client, headers = authed
    cell = _cell(client, headers, ROD)
    assert cell["occupied"] is True
    assert cell["row_name"] == "中层"
    assert cell["mis_origin"] is True
    assert cell["lots"] == ["坯-C"]
    assert cell["origin_rooms"] == ["XH-2"]

    conn = connect()
    try:
        hang = conn.execute(
            "SELECT run_code, rod_no, origin_room FROM rod_hangs WHERE blank_lot = '坯-C'"
        ).fetchone()
        run = conn.execute(
            "SELECT room_code FROM kiln_runs WHERE run_code = ?", (RUN,)
        ).fetchone()
    finally:
        conn.close()
    assert dict(hang) == {"run_code": RUN, "rod_no": ROD, "origin_room": "XH-2"}
    assert run["room_code"] == "DH-1"


def test_jia_whole_rod_rollback_is_one_atomic_move(authed):
    """整杆回退把这根杆上所有挂载整笔撤掉，该杆归零，不留半截。"""
    client, headers = authed
    conn = connect()
    try:
        # 同一根杆上再压一笔同房来源的挂载，验证撤的是「整杆」而不是只撤错挂那半截。
        _insert_hang(conn, RUN, ROD, "坯-C补", "DH-1", 6.0, 4, "2026-04-11T05:31:00")
    finally:
        conn.close()

    response = client.post(
        MIS_PATH,
        json={"run_code": RUN, "choice": "整杆回退", "rod_no": ROD},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["wrote"] is True, body
    assert body["status"] != "pending", body
    assert body["observation"]["choice"] == "整杆回退"
    assert body["observation"]["rod_no"] == ROD

    cell = _cell(client, headers, ROD)
    assert cell["occupied"] is False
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
        shadows = conn.execute(
            "SELECT COUNT(*) AS c FROM shadow_isolates WHERE run_code = ?", (RUN,)
        ).fetchone()["c"]
    finally:
        conn.close()
    assert left == 0, "整杆回退只撤了半截，杆上仍挂着生坯"
    assert shadows == 0, "整杆回退不得混写影子匣"

    # 别的杆不跟着动。
    assert _cell(client, headers, "R1C1")["occupied"] is True


def test_jia_choice_locks_for_the_run(authed):
    """当日错挂处置选定后不许改口，另一条路不得再落库。"""
    client, headers = authed
    conn = connect()
    try:
        _insert_hang(conn, RUN, "R3C3", "坯-Z", "XH-2", 5.0, 3, "2026-04-11T05:33:00")
    finally:
        conn.close()

    first = client.post(
        MIS_PATH,
        json={"run_code": RUN, "choice": "整杆回退", "rod_no": ROD},
        headers=headers,
    ).json()
    assert first["wrote"] is True, first

    second = client.post(
        MIS_PATH,
        json={"run_code": RUN, "choice": "影子隔离", "rod_no": "R3C3"},
        headers=headers,
    )
    assert second.status_code == 200, second.text
    body = second.json()
    assert body["wrote"] is False, body
    assert body["observation"]["choice"] == "影子隔离"

    conn = connect()
    try:
        still_hung = conn.execute(
            "SELECT COUNT(*) AS c FROM rod_hangs WHERE run_code = ? AND rod_no = 'R3C3'",
            (RUN,),
        ).fetchone()["c"]
        shadows = conn.execute(
            "SELECT COUNT(*) AS c FROM shadow_isolates WHERE run_code = ?", (RUN,)
        ).fetchone()["c"]
    finally:
        conn.close()
    assert still_hung == 1, "改口请求不该动正式杆"
    assert shadows == 0, "改口请求不该进影子匣"
