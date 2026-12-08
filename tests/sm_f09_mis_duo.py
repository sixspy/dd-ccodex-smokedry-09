"""争用失败测：两路对同一根杆，一笔回退、一笔隔离，只准落一笔。"""

from backend.smokehouse.db import connect
from pick_sm_f09_mis import pick_both

RUN = "R-2401"
ROD = "R2C1"


def test_duo_two_dispositions_do_not_both_land(authed):
    client, headers = authed
    results = pick_both(client, headers, run_code=RUN, rod_no=ROD)

    assert set(results) == {"整杆回退", "影子隔离"}
    assert all(item["status_code"] == 200 for item in results.values())

    landed = [choice for choice, item in results.items() if item["body"]["wrote"] is True]
    assert len(landed) == 1, f"两笔都落库了：{landed}"

    refused = next(choice for choice in results if choice not in landed)
    refused_body = results[refused]["body"]
    assert refused_body["wrote"] is False
    assert refused_body["status"] != "applied"

    winner = landed[0]
    conn = connect()
    try:
        hangs = conn.execute(
            "SELECT COUNT(*) AS c FROM rod_hangs WHERE run_code = ? AND rod_no = ?",
            (RUN, ROD),
        ).fetchone()["c"]
        shadows = conn.execute(
            "SELECT COUNT(*) AS c FROM shadow_isolates WHERE run_code = ? AND rod_no = ?",
            (RUN, ROD),
        ).fetchone()["c"]
        recorded = conn.execute(
            "SELECT choice FROM mis_hang_decisions WHERE run_code = ?", (RUN,)
        ).fetchone()["choice"]
    finally:
        conn.close()

    assert hangs == 0, "正式杆上仍挂着错挂生坯"
    assert recorded == winner
    if winner == "整杆回退":
        assert shadows == 0, "整杆回退混写了影子匣"
    else:
        assert shadows == 1, "影子隔离没有进匣"
