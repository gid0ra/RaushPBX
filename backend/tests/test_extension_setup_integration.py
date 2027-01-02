"""The step-by-step form for a new extension: all or nothing, once, and only what one may do."""
# ruff: noqa: RUF001

import json
import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select, text

from rpbx.asterisk.ari import AriError
from rpbx.models import AuditLog, Extension, Phone, User

from .test_auth_integration import TEST_DATABASE_URL, login, upgrade
from .test_users_integration import _age_session, _db, _give, _role, two  # noqa: F401

pytestmark = pytest.mark.integration
MAC = "C0:74:AD:00:00:01"


@pytest.fixture(autouse=True)
def _no_extensions():
    """The fixture "two" empties only users and the audit log."""
    upgrade(TEST_DATABASE_URL)
    _db(lambda db: db.execute(text("TRUNCATE extensions, phones RESTART IDENTITY CASCADE")))


def body(**kw):
    return {"request_id": str(uuid.uuid4()), "number": "1000", "display_name": "Ali", **kw}


def setup(client, **kw):
    return client.post("/api/extensions/setup", json=body(**kw))


def grandstream(mac=MAC):
    return {"mac": mac, "vendor": "grandstream", "model": "GXP1625"}


def code(answer):
    return answer.status_code, answer.json()["error"]["code"]


def counts():
    async def work(db):
        rows = [await db.scalar(select(func.count()).select_from(t)) for t in (Extension, Phone)]
        new = await db.scalar(
            select(func.count()).select_from(User).where(User.username.not_in(["admin", "oper"]))
        )
        kinds = ("extension.create", "phone.create", "phone.update", "user.create")
        logged = await db.scalar(
            select(func.count()).select_from(AuditLog).where(AuditLog.action.in_(kinds))
        )
        return (*rows, new, logged)

    return _db(work)


def free(client):
    data = client.get("/api/extensions/free-number").json()
    assert (data["lowest"], data["highest"]) == (1000, 1999)
    return data["number"]


def sip_password(client, number="1000"):
    return client.get(f"/api/extensions/{number}/secret").json()["password"]


def test_extension_alone(two):  # noqa: F811
    one, _ = two
    made = setup(one, department=" Front  desk ", call_permission="mobile", voicemail=True)
    assert made.status_code == 201 and made.headers["cache-control"] == "no-store"
    data = made.json()
    assert data["phone"] is None and data["user"] is None and not data["repeated"]
    ext = data["extension"]
    assert ext["department"] == "Front desk" and ext["call_permission"] == "mobile"
    assert ext["voicemail"] and ext["enabled"] and ext["call_waiting"] == "default"
    password = sip_password(one)
    assert len(password) == 24 and password not in made.text
    assert one.get("/api/extensions/1000/voicemail-pin").status_code == 200
    assert counts() == (1, 0, 0, 1)


@pytest.mark.parametrize(
    ("vendor", "length"),
    [("grandstream", 24), ("yealink", 24), ("cisco-mpp", 24), ("cisco-79xx", 12), ("generic", 24)],
)
def test_with_a_new_phone(two, vendor, length):  # noqa: F811
    one, _ = two
    made = setup(one, new_phone={"mac": MAC, "vendor": vendor, "model": ""})
    assert made.status_code == 201, made.text
    assert made.json()["phone"] == "c074ad000001"
    (phone,) = one.get("/api/phones").json()
    assert phone["accounts"] == ["1000"] and phone["has_link"]
    # Older Cisco phones refuse long passwords.
    assert len(sip_password(one)) == length


def test_with_a_phone_of_the_list(two):  # noqa: F811
    one, _ = two
    for mac, vendor in ((MAC, "grandstream"), ("001EBE000003", "cisco-79xx")):
        assert one.post("/api/phones", json={"mac": mac, "vendor": vendor}).status_code == 201
    made = setup(one, listed_phone="00-1e-be-00-00-03")
    assert made.status_code == 201 and made.json()["phone"] == "001ebe000003"
    assert len(sip_password(one)) == 12
    phones = {p["mac"]: p["accounts"] for p in one.get("/api/phones").json()}
    assert phones == {"001ebe000003": ["1000"], "c074ad000001": []}
    # It has an extension now; a phone that is not there cannot get one.
    assert code(setup(one, number="1001", listed_phone="001ebe000003")) == (
        409,
        "phone.has_extension",
    )
    assert code(setup(one, number="1001", listed_phone="001ebe000009")) == (404, "phone.not_found")
    assert code(setup(one, number="1001", listed_phone=MAC, new_phone=grandstream())) == (
        422,
        "phone.only_one",
    )
    assert counts()[:2] == (1, 2)


def test_with_a_user(two, caplog):  # noqa: F811
    one, other = two
    with caplog.at_level(logging.DEBUG):
        made = setup(one, user={"username": " Ali ", "role": "operator"}, new_phone=grandstream())
    assert made.status_code == 201, made.text
    user = made.json()["user"]
    assert user["username"] == "ali"
    assert login(other, "ali", user["password"]).status_code == 200
    assert other.get("/api/auth/me").json()["must_change_password"]
    assert counts() == (1, 1, 1, 3)

    async def log(db):
        return [
            (a.action, a.target, a.details)
            for a in await db.scalars(select(AuditLog).order_by(AuditLog.id))
        ]

    secrets = (user["password"], sip_password(one))
    for secret in secrets:
        assert secret not in json.dumps(_db(log)) and secret not in caplog.text


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"number": "1005"}, (409, "extension.exists")),
        ({"number": "2000"}, (422, "extension.out_of_range")),
        ({"display_name": "a<b"}, (422, "extension.invalid_name")),
        ({"department": "a;b"}, (422, "extension.invalid_department")),
        ({"call_permission": "moon"}, (422, "extension.invalid_call_permission")),
        ({"new_phone": grandstream("C0:74:AD:00:00:05")}, (409, "phone.exists")),
        ({"new_phone": grandstream("12")}, (422, "phone.invalid_mac")),
        ({"new_phone": {**grandstream(), "vendor": "x"}}, (422, "phone.invalid_vendor")),
        ({"user": {"username": "oper", "role": "operator"}}, (409, "user.exists")),
        ({"user": {"username": "a b", "role": "operator"}}, (422, "user.invalid_username")),
        ({"user": {"username": "new", "role": "nobody"}}, (404, "role.not_found")),
    ],
)
def test_an_error_leaves_nothing(two, change, expected):  # noqa: F811
    one, _ = two
    taken = setup(one, number="1005", new_phone=grandstream("C0:74:AD:00:00:05"))
    assert taken.status_code == 201
    before = counts()
    good = {"new_phone": grandstream(), "user": {"username": "new", "role": "operator"}}
    assert code(setup(one, **{**good, **change})) == expected
    assert counts() == before
    # The form is corrected and sent again with the same id.
    assert setup(one, **good).status_code == 201


def test_the_same_request_makes_nothing_twice(two):  # noqa: F811
    one, other = two
    sent = body(new_phone=grandstream(), user={"username": "ali", "role": "operator"})
    with ThreadPoolExecutor(4) as pool:
        answers = list(pool.map(lambda _: one.post("/api/extensions/setup", json=sent), range(4)))
    assert sorted(a.status_code for a in answers) == [200, 200, 200, 201]
    for a in answers:
        data = a.json()
        assert data["extension"]["number"] == "1000" and data["phone"] == "c074ad000001"
        assert data["repeated"] == (a.status_code == 200)
        assert data["user"]["username"] == "ali"
        assert (data["user"]["password"] is None) == data["repeated"]
    assert counts() == (1, 1, 1, 3)
    # Another number in the form does not matter: what was made is shown.
    again = one.post("/api/extensions/setup", json={**sent, "number": "1001"})
    assert again.status_code == 200 and again.json()["extension"]["number"] == "1000"
    # The id belongs to who sent it.
    _role("r1", ["extensions.manage"])
    _give("oper", "r1")
    login(other, "oper")
    stranger = {**sent, "new_phone": None, "user": None}
    assert code(other.post("/api/extensions/setup", json=stranger)) == (409, "extension.exists")


def test_two_admins_at_once(two):  # noqa: F811
    one, other = two
    _give("oper", "admin")
    login(other, "oper")
    clients = [one, other] * 3
    with ThreadPoolExecutor(6) as pool:
        answers = list(pool.map(setup, clients))
    assert sorted(a.status_code for a in answers) == [201, 409, 409, 409, 409, 409]
    assert {code(a)[1] for a in answers if a.status_code == 409} == {"extension.exists"}
    assert free(one) == "1001"


def test_other_pages_at_the_same_time(two):  # noqa: F811
    """The pages for one extension and one phone do not wait for this form."""
    one, _ = two

    def work(i):
        if i % 2:
            return setup(one, new_phone=grandstream())
        return one.post("/api/extensions", json={"number": "1000", "display_name": "Other"})

    with ThreadPoolExecutor(6) as pool:
        answers = list(pool.map(work, range(6)))
    assert sorted(a.status_code for a in answers) == [201, 409, 409, 409, 409, 409]
    assert counts()[0] == 1


def test_each_part_needs_its_right(two):  # noqa: F811
    _, other = two
    _role("r1", ["extensions.manage"])
    _give("oper", "r1")
    login(other, "oper")
    forbidden = (403, "auth.forbidden")
    assert code(setup(other, new_phone=grandstream())) == forbidden
    assert code(setup(other, listed_phone=MAC)) == forbidden
    assert code(setup(other, user={"username": "ali", "role": "operator"})) == forbidden
    assert counts() == (0, 0, 0, 0)
    assert setup(other).status_code == 201
    # Nobody gives more than they have.
    _role("r1", ["extensions.manage", "users.manage"])
    assert code(setup(other, number="1001", user={"username": "ali", "role": "admin"})) == (
        403,
        "role.more_than_own",
    )
    _role("r1", ["extensions.view", "phones.manage", "users.manage"])
    assert code(setup(other, number="1001")) == forbidden
    assert code(other.get("/api/extensions/free-number")) == forbidden
    assert counts()[:3] == (1, 0, 0)


def test_a_user_needs_the_password_again(two):  # noqa: F811
    one, _ = two
    _age_session(601)
    sent = body(user={"username": "ali", "role": "operator"})
    assert code(one.post("/api/extensions/setup", json=sent)) == (403, "auth.confirm_password")
    assert counts() == (0, 0, 0, 0)
    assert setup(one, number="1001").status_code == 201  # without a user it does not


def test_free_number_and_departments(two):  # noqa: F811
    one, _ = two
    assert free(one) == "1000"
    for number, department in (("1000", "Sales"), ("1001", "sales "), ("1003", "فروش‌ها")):
        assert setup(one, number=number, department=department).status_code == 201
    assert free(one) == "1002"
    assert one.get("/api/extensions/departments").json() == ["Sales", "فروش‌ها"]
    # The simple pages keep one spelling too.
    made = one.post(
        "/api/extensions", json={"number": "1002", "display_name": "x", "department": "فروش ها"}
    )
    assert made.json()["department"] == "فروش‌ها"
    assert setup(one, number="1004").json()["extension"]["department"] == ""

    def numbers(**query):
        return [e["number"] for e in one.get("/api/extensions", params=query).json()["items"]]

    assert numbers(department="Sales") == ["1000", "1001"]
    assert numbers(department="") == ["1004"]
    assert numbers(search="sale") == ["1000", "1001"]
    assert numbers(search="1001", department="Sales") == ["1001"]
    assert len(numbers()) == 5

    def patch(number, department):
        answer = one.patch(f"/api/extensions/{number}", json={"department": department})
        return answer.json()["department"]

    assert patch("1001", "") == ""
    assert patch("1000", "SALES") == "SALES"  # the only one left may change its spelling
    assert patch("1001", "sales") == "SALES"


def test_active(two):  # noqa: F811
    one, _ = two
    setup(one)
    state = one.app.state
    assert one.get("/api/extensions/1000/active").json() == {"active": None}

    async def answer(number):
        if number == "1000":
            return True
        raise AriError("down")

    state.applier = SimpleNamespace(
        ari=SimpleNamespace(endpoint_configured=answer), request=lambda: None, stop=_nothing
    )
    assert one.get("/api/extensions/1000/active").json() == {"active": True}
    setup(one, number="1001")
    assert one.get("/api/extensions/1001/active").json() == {"active": None}
    assert code(one.get("/api/extensions/1002/active")) == (404, "extension.not_found")


async def _nothing():
    return None
