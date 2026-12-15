import hashlib
from concurrent.futures import ThreadPoolExecutor

from app.config import Settings
from app.domain import ExtractionResult, PageText
from app.extraction.court import extract_court
from app.main import create_app
from app.participants import ParticipantService, Selection, extract_participants
from app.store import RevisionConflict
from fastapi import HTTPException
from fastapi.testclient import TestClient


def court():
    return extract_court(
        [
            PageText(
                number=1,
                text='ИСПОЛНИТЕЛЬНЫЙ ЛИСТ. Дело № 2-1/2026. Мировой судья Иванова А.Б. Гражданское дело по иску АО "Свет" к Сидорову Ивану Петровичу, Петрову Олегу Николаевичу о взыскании долга.',
            ),
            PageText(
                number=3,
                text='Взыскать солидарно с Сидорова Ивана Петровича, Петрова Олега Николаевича в пользу АО "Свет" задолженность 500 рублей.',
            ),
            PageText(
                number=5,
                text='Взыскатель: АО "Свет", ИНН 0011223344.\nСидоров Иван Петрович, 04.05.1975 г.р. Должник\nПрож.: г. Тест, ул. Северная, д. 12, кв. 7.\nМесто работы не установлено.\nПетров Олег Николаевич, дата рождения неразборчива.\nПрож.: г. Тест, ул. Южная, д. 9, кв. 2.\nМесто работы не установлено.\n',
            ),
        ],
        "court.pdf",
    )


def debtors(result):
    return [p for p in extract_participants(result)[0] if p["selectable"]]


def test_cards_roles_repetitions_source_offsets_and_no_borrowed_identifiers():
    result = court()
    before = result.model_dump()
    items, truncated = extract_participants(result)
    assert len(debtors(result)) == 2 and not truncated
    sid = next(p for p in items if p["fields"]["name"]["value"] == "Сидоров Иван Петрович")
    pet = next(p for p in items if p["fields"]["name"]["value"] == "Петров Олег Николаевич")
    assert sid["fields"]["birth_date"]["value"] == "1975-05-04"
    assert "inn" not in sid["fields"] and pet["fields"]["birth_date"]["value"] is None
    assert len(sid["mentions"]) == 3
    assert all("judge" not in p["roles"] for p in items if p["kind"] == "organization")
    assert any("judge" in p["roles"] and not p["selectable"] for p in items)
    for item in items:
        for f in item["fields"].values():
            s = f["evidence"]
            page = next(p for p in result.pages if p.number == s["page"])
            assert page.text[s["start"] : s["end"]] == s["quote"]
            assert hashlib.sha256(page.text.encode()).hexdigest() == s["page_text_sha256"]
    assert result.model_dump() == before


def test_same_name_different_dob_or_identifier_is_not_merged():
    result = court()
    result.pages = [
        PageText(
            number=1,
            text='Взыскать с Сидорова Ивана Петровича, 04.05.1975 года рождения, ИНН 001122334455 в пользу АО "Свет" 50 рублей.\nВзыскать с Сидорова Ивана Петровича, 04.05.1980 года рождения, ИНН 009988776655 в пользу АО "Свет" 60 рублей.',
        )
    ]
    found = debtors(result)
    assert len(found) == 2
    assert {p["fields"]["inn"]["value"] for p in found} == {"001122334455", "009988776655"}
    assert all(p["warnings"] for p in found)


def test_supplementary_ocr_and_unscoped_person_do_not_create_selectable_debtors():
    result = court()
    result.pages = [
        PageText(
            number=1,
            text='Упомянут Сидоров Иван Петрович.\n[Дополнительное OCR области]\nВзыскать с Петрова Олега Николаевича в пользу АО "Свет".',
        )
    ]
    items, _ = extract_participants(result)
    assert len(items) == 1 and not items[0]["selectable"]


def test_xml_subject_creditor_and_bailiff_have_scoped_identifiers_and_leading_zeros():
    result = ExtractionResult(
        document_type="fssp",
        table="xml",
        pages=[
            PageText(
                number=1,
                method="xml",
                text='DbtrName: Сидоров Иван Петрович\nDbtrInn: 001122334455\nIdDbtrSNILS: 00100200304\nidDbtrBorn: 1975-05-04\nDbtrAdr: г. Тест\nIdCrdrName: АО "Свет"\nIdCrdrInn: 0011223344\nFioSign: Петров Олег Николаевич\nSpi: Петров Олег Николаевич',
            )
        ],
    )
    items, _ = extract_participants(result)
    debtor = next(p for p in items if p["selectable"])
    assert debtor["fields"]["inn"]["value"] == "001122334455"
    assert debtor["fields"]["snils"]["value"] == "00100200304"
    assert debtor["fields"]["inn"]["evidence"]["locator"] == "/OIp/DbtrInn"
    assert len(items) == 3
    assert next(p for p in items if "bailiff" in p["roles"])["fields"].keys() == {"name"}


def setup(tmp_path, access=False):
    cfg = Settings(runtime_dir=tmp_path / "runtime", cache_dir=tmp_path / "cache", model_provider="local")
    if access:
        users = tmp_path / "users.toml"
        users.write_text(
            '[users.admin]\nrole="admin"\ntoken="'
            + ("a" * 24)
            + '"\n[users.lawyer]\nrole="lawyer"\ntoken="'
            + ("b" * 24)
            + '"\n[users.operator]\nrole="operator"\ntoken="'
            + ("c" * 24)
            + '"\n'
        )
        cfg.access_enabled, cfg.access_users_file = True, users
    app = create_app(cfg, run_worker=False)
    store = app.state.store
    path = tmp_path / "source.pdf"
    path.write_bytes(b"%PDF-test")
    doc_id, _ = store.add_document(
        "source.pdf", path, hashlib.sha256(path.read_bytes()).hexdigest(), store.create_batch()
    )
    result = court()
    # Prior debtor has identifiers which the second source card does not contain.
    for key, value in [("инн", "000011112222"), ("паспорт", "0000 000123"), ("снилс", "00100200304")]:
        result.fields[key].value, result.fields[key].status = value, "extracted"
    store.finish(doc_id, result)
    return app, cfg, doc_id


def choose(client, doc_id):
    data = client.get(f"/api/documents/{doc_id}/participants").json()
    participant = next(p for p in data["items"] if p["fields"]["name"]["value"] == "Петров Олег Николаевич")
    return {"revision": data["revision"], "participant_id": participant["id"]}


def test_preview_selection_clears_prior_person_and_preserves_original_money_and_export(tmp_path):
    app, cfg, doc_id = setup(tmp_path)
    store = app.state.store
    before = store.get(doc_id)
    with store.connect() as db:
        original = db.execute("SELECT original_result FROM documents WHERE id=?", (doc_id,)).fetchone()[0]
    with TestClient(app, base_url="http://127.0.0.1") as client:
        payload = choose(client, doc_id)
        preview = client.post(f"/api/documents/{doc_id}/participants/preview", json=payload)
        assert preview.status_code == 200 and store.get(doc_id) == before
        assert preview.json()["changes"]["инн"]["after"] is None
        assert client.put(f"/api/documents/{doc_id}/participants/selection", json=payload).status_code == 422
        assert (
            client.put(
                f"/api/documents/{doc_id}/participants/selection", json=payload | {"confirmed": True}
            ).status_code
            == 200
        )
        current = store.get(doc_id)
        assert (
            current["revision"] == before["revision"] + 1
            and not current["reviewed"]
            and current["status"] == "review"
        )
        with store.connect() as db:
            assert (
                db.execute("SELECT original_result FROM documents WHERE id=?", (doc_id,)).fetchone()[0]
                == original
            )
        f = current["result"]["fields"]
        assert f["фио"]["value"] == "Петров Олег Николаевич"
        assert f["улица"]["value"] == "Южная ул." and f["дом"]["value"] == "9" and f["кв"]["value"] == "2"
        assert all(f[k]["value"] is None for k in ("дата рождения", "инн", "паспорт", "снилс"))
        assert f["дз_осн"] == before["result"]["fields"]["дз_осн"]
        assert not any(i["code"] == "ambiguous_main_debtor" for i in current["result"]["issues"])
        assert current["audit"][0]["action"] == "participant_selected"
        assert client.get(f"/api/documents/{doc_id}/participants").json()["selection"]["current"]
        assert (
            client.put(
                f"/api/documents/{doc_id}/participants/selection", json=payload | {"confirmed": True}
            ).status_code
            == 409
        )
        assert len(store.get(doc_id)["audit"]) == len(current["audit"])
        assert client.get("/api/export?format=csv").status_code == 200
    restarted = create_app(cfg, run_worker=False)
    with TestClient(restarted, base_url="http://127.0.0.1") as client:
        assert client.get(f"/api/documents/{doc_id}/participants").json()["selection"]["current"]


def test_manual_fields_need_separate_consent_and_selection_becomes_stale_after_new_name_edit(tmp_path):
    app, _, doc_id = setup(tmp_path)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert (
            client.patch(
                f"/api/documents/{doc_id}", json={"revision": 0, "updates": {"инн": "000000000001"}}
            ).status_code
            == 200
        )
        payload = choose(client, doc_id)
        preview = client.post(f"/api/documents/{doc_id}/participants/preview", json=payload).json()
        assert "инн" in preview["corrected_fields"]
        assert (
            client.put(
                f"/api/documents/{doc_id}/participants/selection", json=payload | {"confirmed": True}
            ).status_code
            == 409
        )
        done = client.put(
            f"/api/documents/{doc_id}/participants/selection",
            json=payload | {"confirmed": True, "replace_corrected": True},
        )
        assert done.status_code == 200
        revision = done.json()["revision"]
        assert (
            client.patch(
                f"/api/documents/{doc_id}", json={"revision": revision, "updates": {"дз_осн": 600}}
            ).status_code
            == 200
        )
        assert client.get(f"/api/documents/{doc_id}/participants").json()["selection"]["current"]
        assert (
            client.patch(
                f"/api/documents/{doc_id}", json={"revision": revision + 1, "updates": {"фио": "Иное имя"}}
            ).status_code
            == 200
        )
        assert not client.get(f"/api/documents/{doc_id}/participants").json()["selection"]["current"]


def test_cannot_select_creditor_forged_participant_or_actor(tmp_path):
    app, _, doc_id = setup(tmp_path)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        data = client.get(f"/api/documents/{doc_id}/participants").json()
        creditor = next(p for p in data["items"] if "creditor" in p["roles"])
        for key in (creditor["id"], "0" * 32):
            assert (
                client.post(
                    f"/api/documents/{doc_id}/participants/preview",
                    json={"revision": 0, "participant_id": key},
                ).status_code
                == 422
            )
        payload = choose(client, doc_id)
        assert (
            client.put(
                f"/api/documents/{doc_id}/participants/selection",
                json=payload | {"confirmed": True, "actor": "forged"},
            ).status_code
            == 422
        )


def test_parallel_choices_have_one_winner_and_one_audit(tmp_path):
    app, _, doc_id = setup(tmp_path)
    service = ParticipantService(app.state.store)
    selected = next(p for p in service.listing(doc_id, "admin")["items"] if p["selectable"])
    payload = Selection(revision=0, participant_id=selected["id"], confirmed=True)

    def run(_):
        try:
            service.select(doc_id, payload, "actor")
            return "ok"
        except (RevisionConflict, HTTPException) as exc:
            return getattr(exc, "status_code", 409)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(run, range(2)), key=str) == sorted(["ok", 409], key=str)
    assert len(app.state.store.get(doc_id)["audit"]) == 1


def test_access_roles_preserve_correction_permissions(tmp_path):
    app, _, doc_id = setup(tmp_path, access=True)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        client.headers["Authorization"] = "Bearer " + ("b" * 24)
        data = client.get(f"/api/documents/{doc_id}/participants").json()
        assert data["can_select"] is False
        assert (
            client.put(
                f"/api/documents/{doc_id}/participants/selection",
                json={"revision": 0, "participant_id": "0" * 32, "confirmed": True},
            ).status_code
            == 403
        )
        client.headers["Authorization"] = "Bearer " + ("c" * 24)
        payload = choose(client, doc_id)
        assert (
            client.put(
                f"/api/documents/{doc_id}/participants/selection", json=payload | {"confirmed": True}
            ).status_code
            == 200
        )
        assert app.state.store.get(doc_id)["audit"][0]["payload"]["_participant"]["actor"] == "operator"


def test_xml_namespace_duplicates_and_nested_records_never_supply_other_party_ids(tmp_path):
    from app.extraction.fssp import extract_fssp

    cfg = Settings(runtime_dir=tmp_path / "runtime", cache_dir=tmp_path / "cache", model_provider="local")
    app = create_app(cfg, run_worker=False)
    raw = b'<OIp xmlns:x="urn:foreign"><DocType>O_IP_ACT_END_END</DocType><DbtrName>Test Company</DbtrName><DbtrInn>0011223344</DbtrInn><x:DbtrInn>9999999999</x:DbtrInn><Nested><DbtrInn>8888888888</DbtrInn></Nested><IdCrdrName>Creditor</IdCrdrName><IdCrdrInn>7777777777</IdCrdrInn></OIp>'
    path = tmp_path / "source.xml"
    path.write_bytes(raw)
    store = app.state.store
    doc_id, _ = store.add_document("source.xml", path, hashlib.sha256(raw).hexdigest(), store.create_batch())
    store.finish(doc_id, extract_fssp(raw, "source.xml"))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        data = client.get(f"/api/documents/{doc_id}/participants").json()
        debtor = next(p for p in data["items"] if p["selectable"])
        assert debtor["fields"]["inn"]["value"] == "0011223344"
        assert not any(
            p["fields"].get("inn", {}).get("value") in ("9999999999", "8888888888") for p in data["items"]
        )
        chosen = client.put(
            f"/api/documents/{doc_id}/participants/selection",
            json={"revision": 0, "participant_id": debtor["id"], "confirmed": True},
        )
        assert chosen.status_code == 200
        assert client.get(f"/api/documents/{doc_id}/participants").json()["selection"]["current"]
        path.write_bytes(b"<OIp/>")
        assert client.get(f"/api/documents/{doc_id}/participants").status_code == 409
