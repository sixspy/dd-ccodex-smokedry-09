"""并发双请求：同时对 R-2401 的 R2C1 送出「整杆回退」与「影子隔离」。

两种处置只准落一笔。用法：

    python3 pick_sm_f09_mis.py

脚本自带临时库和 TestClient，可直接跑；也可从测试里 import pick_both。
"""

import argparse
import json
import os
import tempfile
import threading

MIS_PATH = "/api/smoke/choices/mis-hang"
CHOICES = ("整杆回退", "影子隔离")


def pick_both(client, headers, run_code="R-2401", rod_no="R2C1", timeout=20.0):
    """两路同时打同一根杆，返回 {choice: {"status_code": ..., "body": ...}}。"""
    barrier = threading.Barrier(len(CHOICES))
    results = {}
    errors = {}

    def send(choice):
        try:
            barrier.wait(timeout=timeout)
            response = client.post(
                MIS_PATH,
                json={"run_code": run_code, "choice": choice, "rod_no": rod_no},
                headers=headers,
            )
            try:
                body = response.json()
            except ValueError:
                body = {"detail": response.text}
            results[choice] = {"status_code": response.status_code, "body": body}
        except Exception as exc:  # noqa: BLE001 - 把线程里的异常带回主线程
            errors[choice] = repr(exc)

    threads = [threading.Thread(target=send, args=(choice,)) for choice in CHOICES]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout)
    if errors:
        raise RuntimeError(f"并发请求失败：{errors}")
    missing = set(CHOICES) - set(results)
    if missing:
        raise RuntimeError(f"并发请求没有全部返回：{sorted(missing)}")
    return results


def _ledger(run_code="R-2401", rod_no="R2C1"):
    from backend.smokehouse.db import connect

    conn = connect()
    try:
        hangs = conn.execute(
            "SELECT blank_lot, origin_room FROM rod_hangs WHERE run_code = ? AND rod_no = ?",
            (run_code, rod_no),
        ).fetchall()
        shadows = conn.execute(
            "SELECT blank_lot, reason FROM shadow_isolates WHERE run_code = ? AND rod_no = ?",
            (run_code, rod_no),
        ).fetchall()
        choice = conn.execute(
            "SELECT choice FROM mis_hang_decisions WHERE run_code = ?", (run_code,)
        ).fetchone()
        choice = None if choice is None else choice["choice"]
    finally:
        conn.close()
    return {
        "rod_hangs": [dict(row) for row in hangs],
        "shadow_isolates": [dict(row) for row in shadows],
        "recorded_choice": choice,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="", help="复用已有库；缺省用临时空库")
    args = parser.parse_args()

    if args.db:
        os.environ["SMOKE_DB"] = args.db
    else:
        os.environ["SMOKE_DB"] = os.path.join(tempfile.mkdtemp(prefix="sm_f09_"), "kiln.sqlite")

    from fastapi.testclient import TestClient

    from backend.smokehouse.app import create_app

    with TestClient(create_app()) as client:
        login = client.post(
            "/api/smoke/session/enter",
            json={"username": "smoke01", "password": "smoke01"},
        )
        login.raise_for_status()
        headers = {"Authorization": f"Bearer {login.json()['token']}"}

        print("夹具：R-2401 / R2C1 / 坯-C 来源 XH-2 挂载 DH-1")
        results = pick_both(client, headers)
        for choice, result in results.items():
            body = result["body"]
            print(
                f"  {choice}: HTTP {result['status_code']} "
                f"wrote={body.get('wrote')} text={body.get('observation', {}).get('text')}"
            )
        applied = [choice for choice, item in results.items() if item["body"].get("wrote")]
        print(f"落库路径：{applied or '无'}（应当恰好一条）")
        print("落库后账：")
        print(json.dumps(_ledger(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
