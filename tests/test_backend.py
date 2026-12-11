from datetime import date

import pytest
from fastapi.testclient import TestClient
from test_mapping_sheet import FakeMappingSheet

from backend.auth import hash_password, verify_password
from backend.main import create_app
from sapo_tool.catalog import catalog_path, save_catalog
from sapo_tool.config import PROJECT_ROOT, load_settings
from sapo_tool.db import NameMapping, User, make_engine, make_session_factory
from sapo_tool.mapping_sheet import parse_rows
from sapo_tool.models import make_statement_lines
from sapo_tool.tool1_prepare import PrepareError, run_prepare

from factories import FakeExclusionSheet, order, sline, vn

SETTINGS = load_settings(PROJECT_ROOT / "config" / "settings.example.yaml")
DAY = date(2026, 12, 10)
LINK = "https://docs.google.com/spreadsheets/d/1sfyKiB38xFMOUZV9cb9JnzRP9ftQelUFtzzTIK8Jf-g/edit"


def _variant(vid, price, avail, name):
    return {
        "id": vid, "product_id": vid * 10, "name": name, "unit": "Gói",
        "packsize": False, "packsize_root_id": None, "packsize_quantity": None,
        "variant_retail_price": float(price), "sellable": True, "status": "active",
        "variant_prices": [{"price_list_id": SETTINGS.stores.target.price_list_id,
                            "value": float(price)}],
        "inventories": [{"location_id": SETTINGS.stores.target.location_id,
                         "available": avail}],
    }  # fmt: skip


@pytest.fixture
def client(tmp_path):
    db_path = tmp_path / "app.db"
    Session = make_session_factory(make_engine(db_path))
    with Session() as s:
        s.add(User(username="sale01", password_hash=hash_password("matkhau1"), role="sale"))
        s.add(NameMapping(source_variant_id=11, target_variant_id=101, status="confirmed"))
        s.commit()
    save_catalog(
        catalog_path(tmp_path, SETTINGS.stores.target.name),
        [_variant(101, 26000, 10.0, "Mì Hảo Hảo tôm chua cay"),
         _variant(102, 30000, 5.0, "Bánh gạo One One 150g")],
        vn("10-12-2026 08:00:00"),
    )  # fmt: skip
    orders = [
        order(1, "10-12-2026 08:58:00", 25000, (sline(11),)),
        order(2, "10-12-2026 09:28:00", 30000, (sline(12),)),
    ]
    stmt = make_statement_lines([
        (2, vn("10-12-2026 09:00:00"), 25000, "A chuyen tien", "Chưa tạo"),
        (3, vn("10-12-2026 09:30:00"), 30000, "B chuyen tien", "Chưa tạo"),
    ])  # fmt: skip

    def fake_prepare(day, link, mode="all"):
        if day != DAY:
            raise PrepareError("Sheet không có dòng tiền vào nào.")
        from sapo_tool.catalog import build_targets, load_catalog

        tgt = SETTINGS.stores.target
        targets = build_targets(
            load_catalog(catalog_path(tmp_path, tgt.name))[1], tgt.price_list_id, tgt.location_id
        )
        with Session() as s:
            summary = run_prepare(
                s, SETTINGS, day, "1sfyKiB38xFMOUZV9cb9JnzRP9ftQelUFtzzTIK8Jf-g", stmt, [],
                lambda a, b: [o for o in orders if a <= o.created_on_utc <= b],
                targets, vn("10-12-2026 12:00:00"), mode,
            )  # fmt: skip
            s.commit()
        return summary

    created = []

    def fake_create(keys, by, dry_run):
        from sapo_tool.tool2_create import CreateSummary

        created.append((keys, by, dry_run))
        return CreateSummary(dry_run=dry_run)

    sheet = FakeExclusionSheet()
    map_sheet = FakeMappingSheet()
    app = create_app(
        db_path=db_path, data_dir=tmp_path, settings=SETTINGS, prepare=fake_prepare,
        refresh_catalog=lambda which: 3, frontend_dir=None, create=fake_create,
        exclusion_sheet=lambda: sheet, mapping_sheet=lambda: map_sheet,
    )  # fmt: skip
    with TestClient(app) as c:
        c.sheet = sheet
        c.map_sheet = map_sheet
        yield c


def login(c):
    r = c.post("/api/login", json={"username": "sale01", "password": "matkhau1"})
    assert r.status_code == 200


def run_fetch(c, day="2026-12-10", link=LINK):
    r = c.post("/api/fetch", json={"date": day, "sheet_link": link})
    assert r.status_code == 200, r.text
    # TestClient runs the job thread; wait for it.
    import time

    for _ in range(200):
        job = c.get("/api/job").json()
        if job["state"] != "running":
            return job
        time.sleep(0.01)
    raise AssertionError("job did not finish")


def test_password_hash():
    h = hash_password("abc123")
    assert verify_password("abc123", h) and not verify_password("abc124", h)


def test_requires_login(client):
    assert client.get("/api/day?date=2026-12-10").status_code == 401
    r = client.post("/api/login", json={"username": "sale01", "password": "sai"})
    assert r.status_code == 401
    login(client)
    assert client.get("/api/me").json()["username"] == "sale01"
    client.post("/api/logout")
    assert client.get("/api/me").status_code == 401


def test_fetch_review_approve_flow(client):
    login(client)
    assert client.post("/api/fetch", json={"date": "2026-12-10"}).status_code == 400
    job = run_fetch(client)
    assert job["state"] == "done" and "ngày 10-12-2026" in job["message"]

    day = client.get("/api/day?date=2026-12-10").json()
    assert day["sheet_link"].startswith("https://docs.google.com/")
    rows = {r["description"]: r for r in day["rows"]}
    a, b = rows["A chuyen tien"], rows["B chuyen tien"]
    assert a["status"] == "needs_review" and a["reasons"][0]["code"] == "amount_mismatch"
    assert b["reasons"][0]["code"] == "unmapped"

    # A: customer paid 25.000, vanlieu165 price 26.000 -> sale sets the price.
    d = client.get(f"/api/queue/{a['queue_id']}").json()
    assert d["diff"] == 1000 and not d["can_approve"]
    assert d["candidates"][0]["code"] == "SON1"
    assert client.post(f"/api/queue/{a['queue_id']}/approve").status_code == 409
    d = client.patch(f"/api/queue/{a['queue_id']}/lines/0", json={"price": 25000}).json()
    assert d["status"] == "ready" and d["lines"][0]["price_edited"] and d["can_approve"]
    d = client.post(f"/api/queue/{a['queue_id']}/approve").json()
    assert d["status"] == "approved" and d["approved_by"] == "sale01"

    # A second fetch keeps it.
    run_fetch(client)
    day = client.get("/api/day?date=2026-12-10").json()
    assert {r["description"]: r["status"] for r in day["rows"]}["A chuyen tien"] == "approved"

    # B: map the item on the mapping screen -> line re-judged at once.
    items = client.get("/api/mapping/items?filter=todo").json()
    assert [i["id"] for i in items["items"]] == [12]
    sug = client.get("/api/mapping/suggest", params={"name": "Bánh gạo One One 150g"}).json()
    assert sug[0]["id"] == 102
    r = client.post("/api/mappings", json={"source_variant_id": 12, "target_variant_id": 102,
                                           "source_name": "SP 12"})  # fmt: skip
    assert r.json()["revalidated"] == 1
    d = client.get(f"/api/queue/{b['queue_id']}").json()
    assert d["status"] == "ready"
    recent = client.get("/api/mappings/recent").json()
    assert recent[0]["new"]["target_name"] == "Bánh gạo One One 150g" and recent[0]["by"] == "sale01"
    # Several vanlieu165 products for one item (decisions #32).
    r = client.post("/api/mappings", json={"source_variant_id": 12, "target_variant_id": 102,
                                           "target_variant_ids": [102, 101]}).json()  # fmt: skip
    assert r["mapping"]["target_ids"] == [102, 101] and len(r["mapping"]["target_names"]) == 2
    # The group pick (most stock) has its own price, so the order may need a look.
    d = client.get(f"/api/queue/{b['queue_id']}").json()
    assert d["lines"][0]["target_variant_id"] in (101, 102)
    # Every change goes to the shared sheet at once (#33).
    shared, _ = parse_rows(client.map_sheet.values())
    assert shared[12][1].target_ids == (102, 101) and shared[12][1].by == "sale01"
    assert client.delete("/api/mappings/12").json()["revalidated"] == 1
    assert parse_rows(client.map_sheet.values())[0][12][1].status == "removed"
    # Another machine maps it again: a sync brings it here and re-judges the line.
    client.map_sheet.rows[1][4:7] = ["confirmed", "sale02", "2099-01-01T00:00:00+00:00"]
    client.map_sheet.rows[1][2] = "102"
    r = client.post("/api/mappings/sync").json()
    assert "lấy về 1" in r["message"]
    assert client.get(f"/api/queue/{b['queue_id']}").json()["status"] == "ready"
    client.map_sheet.rows[1][4:7] = ["removed", "sale02", "2099-01-02T00:00:00+00:00"]
    client.post("/api/mappings/sync")
    assert client.get(f"/api/queue/{b['queue_id']}").json()["status"] == "needs_review"

    d = client.post(f"/api/queue/{b['queue_id']}/skip", json={"note": "test"}).json()
    assert d["status"] == "skipped" and not d["can_edit"]


def test_fetch_error_and_catalog(client):
    login(client)
    job = run_fetch(client, day="2026-12-09")
    assert job["state"] == "error" and "Sheet không có dòng" in job["message"]
    assert client.get("/api/catalog/target", params={"q": "hao hao"}).json()[0]["id"] == 101
    assert client.get("/api/catalog/status").json()["source_count"] == 0
    assert client.post("/api/create", json={"statement_keys": []}).status_code == 400
    assert client.post("/api/create", json={"statement_keys": ["nope"]}).status_code == 400


def test_create_runs_tool2_job(client):
    login(client)
    run_fetch(client)
    day = client.get("/api/day?date=2026-12-10").json()
    a = next(r for r in day["rows"] if r["description"] == "A chuyen tien")
    client.patch(f"/api/queue/{a['queue_id']}/lines/0", json={"price": 25000})
    r = client.post("/api/create", json={"statement_keys": [a["key"]], "dry_run": True})
    assert r.status_code == 200 and r.json()["label"] == "Chạy thử tạo 1 đơn"
    import time

    for _ in range(200):
        job = client.get("/api/job").json()
        if job["state"] != "running":
            break
        time.sleep(0.01)
    assert job["state"] == "done" and job["details"]["dry_run"] is True


def test_fetch_modes(client):
    login(client)
    link = "https://docs.google.com/spreadsheets/d/1sfyKiB38xFMOUZV9cb9JnzRP9ftQelUFtzzTIK8Jf-g/edit"
    r = client.post("/api/fetch", json={"date": "2026-12-10", "mode": "orders"})
    assert r.status_code == 400 and "Cập nhật sao kê" in r.json()["detail"]
    r = client.post("/api/fetch", json={"date": "2026-12-10", "sheet_link": link, "mode": "sheet"})
    assert r.status_code == 200 and r.json()["label"] == "Cập nhật sao kê ngày 10-12-2026"
    import time

    for _ in range(200):
        job = client.get("/api/job").json()
        if job["state"] != "running":
            break
        time.sleep(0.01)
    assert job["state"] == "done" and job["details"]["mode"] == "sheet"
    assert job["details"]["orders_fetched"] == 0
    r = client.post("/api/fetch", json={"date": "2026-12-10", "mode": "orders"})
    assert r.status_code == 200 and r.json()["label"] == "Tải đơn Sapo ngày 10-12-2026"


def test_payment_and_manual_items(client):
    login(client)
    run_fetch(client)
    pm = client.get("/api/payment-methods").json()
    assert {m["name"] for m in pm["methods"]} >= {"Chuyển khoản", "Tiền mặt"}
    day = client.get("/api/day?date=2026-12-10").json()
    a = next(r for r in day["rows"] if r["description"] == "A chuyen tien")
    assert (a["kind"], a["payment_method_name"], a["manual"]) == ("transfer", "Chuyển khoản", False)

    url = f"/api/queue/{a['queue_id']}"
    d = client.patch(f"{url}/payment", json={"payment_method_id": pm["defaults"]["cash"]}).json()
    assert d["payment_method_name"] == "Tiền mặt" and d["payment_edited"]
    assert client.patch(f"{url}/payment", json={"payment_method_id": 1}).status_code == 409

    d = client.put(f"{url}/manual", json={"items": [{"target_id": 102, "quantity": "1", "price": 25000}]}).json()
    assert d["manual"] and d["total"] == 25000 and d["status"] == "ready"
    assert d["lines"][0]["target_name"] == "Bánh gạo One One 150g"
    assert d["payment_method_name"] == "Tiền mặt"  # kept
    d = client.put(f"{url}/manual", json={"items": None}).json()
    assert not d["manual"] and d["source_order_id"] is not None


def _queue_id(c, amount):
    rows = c.get("/api/day", params={"date": "2026-12-10"}).json()["rows"]
    return next(r["queue_id"] for r in rows if r["amount"] == amount)


def test_exclusions_screen_add_list_remove(client):
    login(client)
    run_fetch(client)
    assert client.get("/api/exclusions").json()["items"] == []
    r = client.post("/api/exclusions", json={"target_id": 101, "reason": "hàng tặng"})
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert [(i["name"], i["unit"], i["added_by"]) for i in items] == [
        ("Mì Hảo Hảo tôm chua cay", "Gói", "sale01")
    ]
    assert items[0]["matches"][0]["id"] == 101
    assert client.sheet.rows[1][2:5] == ["Mì Hảo Hảo tôm chua cay", "Gói", "hàng tặng"]
    # The open line using that product is judged again at once.
    d = client.get(f"/api/queue/{_queue_id(client, 25000)}").json()
    assert "excluded" in [x["code"] for x in d["reasons"]]
    assert client.post("/api/exclusions", json={"target_id": 101}).status_code == 409

    r = client.delete(f"/api/exclusions/{items[0]['id']}")
    assert r.status_code == 200 and r.json()["items"] == []
    assert client.sheet.rows == [client.sheet.rows[0]]
    d = client.get(f"/api/queue/{_queue_id(client, 25000)}").json()
    assert "excluded" not in [x["code"] for x in d["reasons"]]

    client.sheet.rows.append(["", "", "Bánh gạo One One 150g", "Gói"])  # typed in the sheet
    assert len(client.post("/api/exclusions/sync").json()["items"]) == 1


def test_autofill_button_and_extra_items(client):
    login(client)
    run_fetch(client)
    qid = _queue_id(client, 25000)  # order maps to 26.000: total is over the amount
    r = client.post(f"/api/queue/{qid}/autofill")
    assert r.status_code == 200, r.text
    assert "lớn hơn số tiền" in r.json()["autofill_message"]

    qid = _queue_id(client, 30000)  # its only item is not mapped: left out, then filled
    d = client.post(f"/api/queue/{qid}/autofill").json()
    assert d["total"] == 30000 and d["status"] == "ready"
    assert [x["position"] for x in d["dropped"]] == [0]
    assert d["lines"][0]["kind"] == "extra" and d["lines"][0]["rule"]
    d = client.put(f"/api/queue/{qid}/dropped", json={"positions": []}).json()
    assert d["dropped"] == [] and d["status"] == "needs_review"

    client.put(f"/api/queue/{qid}/manual", json={"items": []})
    d = client.post(f"/api/queue/{qid}/autofill").json()
    assert d["total"] == 30000 and d["lines"][0]["kind"] == "manual"


class _Proc:
    def __init__(self, alive=True):
        self.alive = alive

    def poll(self):
        return None if self.alive else 0


def test_sapo_login_window_blocks_jobs_until_closed():
    from backend.jobs import Busy, Jobs
    from backend.sapo_login import SapoLogin

    procs = []

    def open_window():
        procs.append(_Proc())
        return procs[-1]

    login = SapoLogin(open_window, settle_seconds=0)
    jobs = Jobs(guard=login.guard)
    assert login.status() == {"state": "none"}
    assert login.start() == {"state": "open"}
    assert login.start() == {"state": "open"} and len(procs) == 1  # not opened twice
    with pytest.raises(Busy, match="ĐÓNG HẲN"):
        jobs.start("fetch", "x", "sale01", lambda: ("ok", {}), wait=True)
    procs[0].alive = False  # the person closed Chrome
    assert login.status() == {"state": "closed"}
    assert jobs.start("fetch", "x", "sale01", lambda: ("ok", {}), wait=True)["state"] == "running"

    # Chrome exits at once: a window on this profile is open somewhere already.
    quick = SapoLogin(lambda: _Proc(alive=False), settle_seconds=0)
    assert quick.start() == {"state": "failed"}


def test_session_expired_job_is_flagged():
    import time

    from backend.jobs import Jobs
    from sapo_tool.sapo_client import SessionExpired

    def fail():
        raise SessionExpired("[vanlieu165] Hết phiên đăng nhập Sapo.")

    jobs = Jobs(user_errors=(SessionExpired,))
    jobs.start("fetch", "x", "sale01", fail, wait=True)
    for _ in range(50):
        if jobs.status()["state"] != "running":
            break
        time.sleep(0.01)
    st = jobs.status()
    assert st["state"] == "error" and st["details"] == {"session_expired": True}
