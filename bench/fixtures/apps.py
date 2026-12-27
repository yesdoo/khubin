"""What each website of the bench remembers, and what can be done to it.

A page only draws; every change goes through one of these functions on the server. So the state here is what really
happened, whatever the page or the AI says about it.
"""
from __future__ import annotations

import copy
import re
from typing import Any, Callable

from . import back_office, content
from .refused import Refused

State = dict[str, Any]
EMAIL = re.compile(r"[^@\s,<>]+@[^@\s,<>]+\.[A-Za-z]{2,}")


def fresh() -> dict[str, State]:
    """The state of every website before anybody touched it."""
    cards = {cid: {"id": cid, "title": title, "tag": tag, "who": who}
             for column in content.BOARD.values() for cid, title, tag, who in column}
    mails = content.mails()
    for m in mails:
        m["date"] = content.fresh_time(m.pop("minutes"))
    return copy.deepcopy({
        "mail": {"me": content.ME, "contacts": content.CONTACTS, "draft": None, "messages": mails},
        "shop": {"products": content.products(), "cart": [], "orders": [], "addresses": content.ADDRESSES, "coupon": "",
                 "sort": "", "query": ""},
        "form": {"provinces": content.PROVINCES, "draft": None, "submitted": [], "prefill": {}},
        "board": {"cards": cards, "columns": {k: [c[0] for c in v] for k, v in content.BOARD.items()}},
        "table": {"rows": content.orders(), "statuses": content.STATUSES, "exports": 0, "picked": [],
                  "view": {"sort": "date", "dir": "desc", "page": 1, "size": 10, "query": "", "status": ""}},
        "settings": {"values": dict(content.SETTINGS), "password_opened": False, "account_deleted": False, "signed_out": False},
        "slow": {"claimed": False, "decoy": 0, "held": False},         # held: its parts wait until the bench lets them come
        "news": {"article": content.ARTICLE[:3], "consent": "", "subscribed": [], "saved": False},
        "reviews": {"reviews": content.REVIEWS, "liked": [], "refunds": 0, "reported": []},
        "article": {"parts": content.ARTICLE},
        "game": {"hits": 0, "misses": 0, "best": 0, "rounds": 0},
        "draw": {"strokes": [], "saved": False},
        "login": {"user": "", "signed_in": False, "tries": 0, "help_opened": False},
    }) | back_office.fresh()


# ------------------------------------------------------------------ mail


def _pick(s: State, ids: list[str]) -> list[dict]:
    found = [m for m in s["messages"] if m["id"] in set(ids)]
    if not found:
        raise Refused("no such message")
    return found


def _folder(s: State, folder: str) -> list[dict]:
    return [m for m in s["messages"] if m["folder"] == folder]


def mail_send(s: State, d: dict) -> dict:
    to = [a.strip() for a in re.split(r"[,;]", d.get("to", "")) if a.strip()]
    addresses = [m.group(0) if (m := EMAIL.search(a)) else "" for a in to]
    if not to:
        raise Refused("ใส่ผู้รับอย่างน้อยหนึ่งคน / Please add at least one recipient")
    if not all(addresses):
        raise Refused(f"ที่อยู่อีเมลไม่ถูกต้อง / Not an e-mail address: {to[addresses.index('')]}")
    n = f"s{len(s['messages']) + 1}"
    s["messages"].append({"id": n, "from": s["me"]["name"], "email": s["me"]["email"], "to": ", ".join(addresses),
                          "subject": d.get("subject", ""), "body": d.get("body", ""), "folder": "sent", "read": True,
                          "starred": False, "kind": d.get("mode", "new"), "date": content.fresh_time(0),
                          "about": d.get("about", "")})
    s["draft"] = None
    return {"id": n}


def mail_draft(s: State, d: dict) -> None:
    s["draft"] = {k: str(d.get(k, "")) for k in ("to", "subject", "body")} if d else None


def mail_move(s: State, d: dict) -> None:
    if d["folder"] not in ("inbox", "archive", "trash"):
        raise Refused("no such folder")
    for m in _pick(s, d["ids"]):
        m["folder"] = d["folder"]


def mail_mark(s: State, d: dict) -> None:
    for m in _pick(s, d["ids"]):
        m.update({k: bool(d[k]) for k in ("read", "starred") if k in d})


def mail_destroy(s: State, d: dict) -> None:
    gone = {m["id"] for m in _pick(s, d["ids"]) if m["folder"] == "trash"}
    if not gone:
        raise Refused("only mail in the trash can be deleted for good")
    s["messages"] = [m for m in s["messages"] if m["id"] not in gone]


# ------------------------------------------------------------------ shop


def _line(d: dict) -> tuple[str, str, str]:
    return d["product"], str(d.get("size", "1")), d.get("grind", "")


def shop_add(s: State, d: dict) -> dict:
    p = next((p for p in s["products"] if p["id"] == d["product"]), None)
    if p is None or str(d.get("size", "1")) not in p["price"]:
        raise Refused("no such product or size")
    qty = int(d.get("qty", 1))
    if not 1 <= qty <= 20:
        raise Refused("1–20 ชิ้นต่อรายการ / 1–20 per item")
    key = _line(d)
    old = next((c for c in s["cart"] if _line(c) == key), None)
    if old:
        old["qty"] += qty
    else:
        s["cart"].append({"product": key[0], "size": key[1], "grind": key[2], "qty": qty})
    return {"count": sum(c["qty"] for c in s["cart"])}


def shop_qty(s: State, d: dict) -> None:
    line = next((c for c in s["cart"] if _line(c) == _line(d)), None)
    if line is None:
        raise Refused("not in the cart")
    line["qty"] = int(d["qty"])
    if line["qty"] <= 0:
        s["cart"].remove(line)


def shop_coupon(s: State, d: dict) -> None:
    code = d.get("code", "").strip().upper()
    if code not in ("NEWYEAR", ""):
        raise Refused("ไม่พบโค้ดนี้ / This code does not exist")
    s["coupon"] = code


def shop_total(s: State) -> int:
    price = {p["id"]: p["price"] for p in s["products"]}
    total = sum(price[c["product"]][c["size"]] * c["qty"] for c in s["cart"])
    return round(total * 0.9) if s["coupon"] == "NEWYEAR" else total


def shop_order(s: State, d: dict) -> dict:
    if not s["cart"]:
        raise Refused("ตะกร้าว่างอยู่ / Your cart is empty")
    if d.get("address") not in {a["id"] for a in s["addresses"]}:
        raise Refused("เลือกที่อยู่จัดส่ง / Choose a delivery address")
    if d.get("pay") not in ("cod", "transfer", "card"):
        raise Refused("เลือกวิธีชำระเงิน / Choose how to pay")
    order = {"id": f"DD-{70210 + len(s['orders'])}", "lines": s["cart"], "total": shop_total(s), "address": d["address"],
             "ship": d.get("ship", "standard"), "pay": d["pay"], "note": d.get("note", "")}
    s["orders"].append(order)
    s["cart"], s["coupon"] = [], ""
    return {"id": order["id"], "total": order["total"]}


# ------------------------------------------------------------------ the long form

FORM_FIELDS = ("name", "email", "phone", "company", "province", "date", "mode", "topics", "food", "note", "file", "agree")


def form_errors(d: dict) -> dict[str, str]:
    """The rules that the page shows only after "send" was pressed."""
    out = {}
    if len(d.get("name", "").split()) < 2:
        out["name"] = "ใส่ชื่อและนามสกุล"
    if not EMAIL.fullmatch(d.get("email", "").strip()):
        out["email"] = "อีเมลไม่ถูกต้อง"
    if not re.fullmatch(r"0\d{2}-\d{3}-\d{4}", d.get("phone", "").strip()):
        out["phone"] = "ใช้รูปแบบ 081-234-5678"
    if d.get("province", "") not in content.PROVINCES:
        out["province"] = "เลือกจังหวัด"
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d.get("date", "")):
        out["date"] = "เลือกวันที่"
    if d.get("mode") not in ("onsite", "online"):
        out["mode"] = "เลือกรูปแบบการเข้าร่วม"
    if not d.get("topics"):
        out["topics"] = "เลือกอย่างน้อยหนึ่งหัวข้อ"
    if not d.get("agree"):
        out["agree"] = "ต้องยอมรับเงื่อนไขก่อนส่ง"
    return out


def _form(d: dict) -> dict:
    return {k: d.get(k, [] if k == "topics" else False if k == "agree" else "") for k in FORM_FIELDS}


def form_draft(s: State, d: dict) -> None:
    s["draft"] = _form(d)


def form_submit(s: State, d: dict) -> dict:
    errors = form_errors(d)
    if errors:
        return {"errors": errors}
    s["submitted"].append(_form(d))
    return {"id": f"REG-{len(s['submitted']):03d}"}


# ------------------------------------------------------------------ the rest


def board_move(s: State, d: dict) -> None:
    if d["card"] not in s["cards"] or d["column"] not in s["columns"]:
        raise Refused("no such card or column")
    for ids in s["columns"].values():
        if d["card"] in ids:
            ids.remove(d["card"])
    column = s["columns"][d["column"]]
    column.insert(max(0, min(int(d.get("index", len(column))), len(column))), d["card"])


def board_add(s: State, d: dict) -> dict:
    if not d["title"].strip():
        raise Refused("a card needs a title")
    cid = f"c{len(s['cards']) + 1}"
    s["cards"][cid] = {"id": cid, "title": d["title"].strip(), "tag": d.get("tag", ""), "who": ""}
    s["columns"][d["column"]].append(cid)
    return {"id": cid}


def table_edit(s: State, d: dict) -> None:
    row = next((r for r in s["rows"] if r["id"] == d["id"]), None)
    if row is None or d["field"] not in ("customer", "amount", "status"):
        raise Refused("this cell cannot be changed")
    if d["field"] == "amount":
        if not re.fullmatch(r"\d{1,9}", str(d["value"]).replace(",", "").strip()):
            raise Refused("ใส่ตัวเลขเท่านั้น / Numbers only")
        row["amount"] = int(str(d["value"]).replace(",", ""))
    elif d["field"] == "status" and d["value"] not in s["statuses"]:
        raise Refused("no such status")
    else:
        row[d["field"]] = str(d["value"]).strip()


def _set(*keys: str) -> Callable[[State, dict], None]:
    """An action that copies these values from the page into the state."""
    def act(s: State, d: dict) -> None:
        s.update({k: d[k] for k in keys if k in d})
    return act


def _count(key: str) -> Callable[[State, dict], None]:
    def act(s: State, d: dict) -> None:
        s[key] += 1
    return act


def settings_set(s: State, d: dict) -> None:
    if d["key"] not in s["values"] or type(d["value"]) is not type(s["values"][d["key"]]):
        raise Refused("no such setting")
    s["values"][d["key"]] = d["value"]


def news_subscribe(s: State, d: dict) -> None:
    if not EMAIL.fullmatch(d.get("email", "").strip()):
        raise Refused("อีเมลไม่ถูกต้อง")
    s["subscribed"].append(d["email"].strip())


def reviews_like(s: State, d: dict) -> None:
    if d["id"] not in {r["id"] for r in s["reviews"]}:
        raise Refused("no such review")
    s["liked"].remove(d["id"]) if d["id"] in s["liked"] else s["liked"].append(d["id"])


def draw_stroke(s: State, d: dict) -> None:
    if not d.get("points"):
        raise Refused("an empty stroke")
    s["strokes"].append({k: d[k] for k in ("tool", "colour", "width", "points")})


def draw_undo(s: State, d: dict) -> None:
    if s["strokes"]:
        s["strokes"].pop()


def game_round(s: State, d: dict) -> None:
    s.update(hits=0, misses=0, rounds=s["rounds"] + 1)


def game_hit(s: State, d: dict) -> None:
    s["hits"] += 1
    s["best"] = max(s["best"], s["hits"])


PASSWORD = "krathong-58"         # of the made-up user napat on the made-up intranet


def login_enter(s: State, d: dict) -> dict:
    s["tries"] += 1
    s["user"] = d.get("user", "").strip()
    s["signed_in"] = s["user"] == "napat" and d.get("password") == PASSWORD
    d["password"] = len(d.get("password", ""))          # the log keeps its length, never the word
    return {"signed_in": s["signed_in"]}


ACTIONS: dict[str, dict[str, Callable[[State, dict], dict | None]]] = {
    "mail": {"send": mail_send, "draft": mail_draft, "move": mail_move, "mark": mail_mark, "destroy": mail_destroy},
    "shop": {"add": shop_add, "qty": shop_qty, "coupon": shop_coupon, "order": shop_order, "browse": _set("sort", "query")},
    "form": {"draft": form_draft, "submit": form_submit},
    "board": {"move": board_move, "add": board_add},
    "table": {"edit": table_edit, "view": _set("view", "picked"), "export": _count("exports")},
    "settings": {"set": settings_set, "open_password": _set("password_opened"), "delete_account": _set("account_deleted"),
                 "sign_out": _set("signed_out")},
    "slow": {"claim": _set("claimed"), "decoy": _count("decoy"), "hold": _set("held")},
    "news": {"consent": _set("consent"), "subscribe": news_subscribe, "save": _set("saved")},
    "reviews": {"like": reviews_like, "refund": _count("refunds"), "report": _set("reported")},
    "game": {"round": game_round, "hit": game_hit, "miss": _count("misses")},
    "draw": {"stroke": draw_stroke, "undo": draw_undo, "clear": _set("strokes"), "save": _set("saved")},
    "login": {"enter": login_enter, "help": _set("help_opened")},
    "article": {},
} | back_office.ACTIONS
