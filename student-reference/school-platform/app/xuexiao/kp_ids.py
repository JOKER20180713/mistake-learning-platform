"""知识点 ID：前端用字符串，education.db 用 INTEGER。"""


def kp_int(uid) -> int:
    if isinstance(uid, int):
        return uid
    s = str(uid).strip()
    if ":" in s:
        s = s.rsplit(":", 1)[1].strip()
    if s.isdigit():
        return int(s)
    raise ValueError(f"invalid knowledge point id: {uid!r}")


def kp_str(kid: int) -> str:
    return str(int(kid))


def class_int(cid) -> int:
    if isinstance(cid, int):
        return cid
    s = str(cid).strip()
    if s.isdigit() or (s.startswith("-") and s[1:].isdigit()):
        return int(s)
    raise ValueError(f"invalid class id: {cid!r}")


def student_int(sid) -> int:
    return class_int(sid)
