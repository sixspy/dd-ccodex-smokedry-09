"""错挂生坯在整杆回退和影子隔离里择一。

夹具（smokedry-09）：房次 R-2401 挂在 DH-1，杆 R2C1 却挂着来源房 XH-2 的坯-C。
两条路只在当日选定一次：甲=整杆回退把这根杆上的挂载整笔撤掉；乙=把错挂坯原子升正
进影子匣并离开正式杆。选定记进互斥牌 mis_hang_decisions，改口和并发第二笔一律不落库。
"""

import sqlite3

from backend.smokehouse.clock import now_text
from backend.smokehouse.db import one
from backend.smokehouse.lookup import require_rod
from backend.smokehouse.pending import applied, pack
from backend.smokehouse.shadow import mismatches, wet_on_mismatches
from backend.smokehouse.vocab import CHOICE_MIS

CUT_NO = 9
TITLE = "错挂生坯须整杆回退或影子隔离择一"
PATH = "/api/smoke/choices/mis-hang"

JIA = "整杆回退"
YI = "影子隔离"


def _decided(conn, run_code: str) -> dict | None:
    row = one(
        conn,
        "SELECT choice, decided_at, operator FROM mis_hang_decisions WHERE run_code = ?",
        (run_code,),
    )
    return None if row is None else dict(row)


def _rollback_whole_rod(conn, run_code: str, rod_no: str) -> int:
    """甲：同事务把这根杆上所有挂载整笔撤掉，杆归零。"""
    cursor = conn.execute(
        "DELETE FROM rod_hangs WHERE run_code = ? AND rod_no = ?",
        (run_code, rod_no),
    )
    return int(cursor.rowcount)


def _isolate_mismatches(conn, run_code: str, room_code: str, rod_no: str) -> list[str]:
    """乙：错挂坯原子进影子匣，再离开正式杆；同房来源的挂载留在杆上。"""
    rows = conn.execute(
        """
        SELECT blank_lot, origin_room
        FROM rod_hangs
        WHERE run_code = ? AND rod_no = ? AND origin_room != ?
        ORDER BY blank_lot
        """,
        (run_code, rod_no, room_code),
    ).fetchall()
    lots = []
    for row in rows:
        conn.execute(
            """
            INSERT INTO shadow_isolates (run_code, rod_no, blank_lot, reason, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                run_code,
                rod_no,
                row["blank_lot"],
                f"错挂生坯来源{row['origin_room']}不符，影子隔离",
                now_text(),
            ),
        )
        lots.append(row["blank_lot"])
    deleted = conn.execute(
        """
        DELETE FROM rod_hangs
        WHERE run_code = ? AND rod_no = ? AND origin_room != ?
        """,
        (run_code, rod_no, room_code),
    ).rowcount
    if int(deleted) != len(lots):
        raise RuntimeError(f"影子隔离只撤了{deleted}笔，进匣{len(lots)}笔，杆没退干净")
    return lots


def choose_mis_hang(
    conn, run_code: str, choice: str, rod_no: str | None, *, operator: str
) -> dict:
    run, found = mismatches(conn, run_code)
    accepted = choice in CHOICE_MIS
    wet = wet_on_mismatches(conn, run_code)
    target = rod_no or (found[0]["rod_no"] if found else None)
    on_target = [item for item in found if item["rod_no"] == target]

    decided = _decided(conn, run_code)
    if not accepted:
        return pack(
            CUT_NO,
            TITLE,
            f"错挂只能在{'或'.join(CHOICE_MIS)}里择一，{choice}不是这两条",
            _observation(operator, choice, accepted, found, wet, run, target),
            {"choice": choice, "applied": False},
        )
    if decided is not None:
        text = (
            f"房次{run_code}今天已选定{decided['choice']}（{decided['decided_at']}），"
            f"{choice}不许改口，也不再落第二笔"
        )
        return pack(
            CUT_NO,
            TITLE,
            text,
            _observation(operator, choice, accepted, found, wet, run, target, decided=decided),
            {"choice": choice, "applied": False},
        )
    if not found:
        return pack(
            CUT_NO,
            TITLE,
            f"房次{run_code}没有来源不符的生坯，{choice}没有对象可写",
            _observation(operator, choice, accepted, found, wet, run, target),
            {"choice": choice, "applied": False},
        )
    if not on_target:
        return pack(
            CUT_NO,
            TITLE,
            f"杆{target}上没有错挂生坯，{choice}不落到这根杆上",
            _observation(operator, choice, accepted, found, wet, run, target),
            {"choice": choice, "applied": False},
        )

    require_rod(conn, run["room_code"], target)

    # 互斥牌是并发仲裁点：run_code 做主键，两笔同时 INSERT 只有一笔过。
    try:
        conn.execute(
            "INSERT INTO mis_hang_decisions (run_code, choice, decided_at, operator) VALUES (?, ?, ?, ?)",
            (run_code, choice, now_text(), operator),
        )
    except sqlite3.IntegrityError:
        return pack(
            CUT_NO,
            TITLE,
            f"房次{run_code}的错挂处置已被另一路先选定，{choice}不落库",
            _observation(operator, choice, accepted, found, wet, run, target),
            {"choice": choice, "applied": False},
        )

    lots = [item["blank_lot"] for item in on_target]
    if choice == JIA:
        cleared = _rollback_whole_rod(conn, run_code, target)
        if cleared <= 0:
            raise RuntimeError(f"整杆回退没有撤掉{target}上的挂载")
        text = f"房次{run_code}错挂{lots}，选择整杆回退，杆{target}整笔撤掉归零"
        payload = {"rod_no": target, "cleared": cleared, "isolated": []}
    else:
        isolated = _isolate_mismatches(conn, run_code, run["room_code"], target)
        if not isolated:
            raise RuntimeError(f"影子隔离没有把{target}上的错挂坯放进影子匣")
        text = f"房次{run_code}错挂{isolated}，选择影子隔离，已进影子匣并离开杆{target}"
        payload = {"rod_no": target, "cleared": len(isolated), "isolated": isolated}

    return applied(
        CUT_NO,
        TITLE,
        text,
        _observation(operator, choice, accepted, found, wet, run, target, decided={"choice": choice}),
        {"choice": choice, "applied": True, **payload},
    )


def _observation(
    operator, choice, accepted, found, wet, run, target, *, decided=None
) -> dict:
    return {
        "operator": operator,
        "choice": choice,
        "accepted_choice": accepted,
        "choices": list(CHOICE_MIS),
        "mismatches": found,
        "mismatch_wet_kg": wet,
        "hung_room": run["room_code"],
        "rod_no": target,
        "decided_choice": None if decided is None else decided["choice"],
    }
