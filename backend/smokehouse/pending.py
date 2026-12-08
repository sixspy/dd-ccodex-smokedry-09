"""空桩统一回包。调用方看得出哪一刀、读到了什么、有没有落库。"""


def pack(cut: int, title: str, text: str, observation: dict, preview: dict | None = None) -> dict:
    body = {
        "status": "pending",
        "cut": cut,
        "title": title,
        "wrote": False,
        "observation": {"text": text, **observation},
    }
    if preview is not None:
        body["preview"] = preview
    return body


def applied(cut: int, title: str, text: str, observation: dict, preview: dict | None = None) -> dict:
    """落库回包。和空桩同一个形状，只把 status/wrote 改成正笔。"""
    body = {
        "status": "applied",
        "cut": cut,
        "title": title,
        "wrote": True,
        "observation": {"text": text, **observation},
    }
    if preview is not None:
        body["preview"] = preview
    return body
