from pathlib import Path
from xml.etree import ElementTree

import pymupdf
import pytest
from app.domain import XML_COLUMNS, PageText
from app.extraction.fssp import extract_fssp, extract_fssp_pdf
from defusedxml.common import DefusedXmlException

CORPUS = Path(__file__).parents[2] / "data/raw/courts_anonymized/fssp"


def xml(body):
    return f'<f:OIp xmlns:f="http://www.fssprus.ru/namespace/order/2017/2">{body}</f:OIp>'.encode()


def test_namespace_prefix_and_nested_record_do_not_change_current_production():
    data = xml(
        "<f:DocType>O_IP_ACT_RETURN</f:DocType><f:IpNo>current</f:IpNo>"
        "<f:History><f:IpNo>old</f:IpNo><f:IdDebtSum>999</f:IdDebtSum></f:History>"
        "<f:IdDebtSum>10.50</f:IdDebtSum>"
    )
    result = extract_fssp(data, "renamed.xml")
    assert result.fields["IpNo"].value == "current"
    assert result.fields["IdDebtSum"].value == 10.5
    assert result.fields["IpNo"].evidence.locator == "/OIp/IpNo"
    assert result.fields["DbtrName"].status == "missing"
    assert list(result.fields) == XML_COLUMNS


def test_duplicate_top_level_value_is_reported():
    result = extract_fssp(xml("<f:IpNo>1</f:IpNo><f:IpNo>2</f:IpNo>"), "x.xml")
    assert result.fields["IpNo"].status == "uncertain"
    assert any(issue.code == "duplicate_xml_field" for issue in result.issues)


def test_foreign_namespace_does_not_override_field():
    result = extract_fssp(
        xml('<x:IpNo xmlns:x="urn:untrusted">foreign</x:IpNo><f:IpNo>real</f:IpNo>'), "x.xml"
    )
    assert result.fields["IpNo"].value == "real"


def test_external_entities_are_forbidden():
    malicious = b'<!DOCTYPE OIp [<!ENTITY e SYSTEM "file:///etc/passwd">]><OIp><IpNo>&e;</IpNo></OIp>'
    with pytest.raises(DefusedXmlException):
        extract_fssp(malicious, "unsafe.xml")


def test_unknown_xml_is_not_silently_accepted():
    with pytest.raises(ValueError):
        extract_fssp(b"<other><IdDebtSum>15</IdDebtSum></other>", "x.xml")


def test_invalid_period_not_invented_and_multiple_claims_marked():
    path = next(CORPUS.rglob("fssp_013.xml"))
    result = extract_fssp(path.read_bytes(), "arbitrary.xml")
    assert result.fields["date_start"].value is None
    assert result.fields["date_end"].value == "2027-04-13"
    assert result.fields["rub_deb"].status == "uncertain"
    assert any(issue.code == "invalid_date" for issue in result.issues)


def test_total_is_not_assigned_to_unspecified_principal():
    path = next(CORPUS.rglob("fssp_014.xml"))
    result = extract_fssp(path.read_bytes(), "arbitrary.xml")
    assert result.fields["IdDebtSum"].value == 38735.12
    assert result.fields["rub_deb"].value is None
    assert result.fields["rub_poshlina"].value == 0.0


def test_all_21_xml_keep_exact_direct_source_values():
    paths = list(CORPUS.rglob("*.xml"))
    assert len(paths) == 21
    for path in paths:
        result = extract_fssp(path.read_bytes(), "document.xml")
        source = ElementTree.fromstring(path.read_bytes())
        for key in (
            "DocType",
            "DebtorType",
            "DocDate",
            "IpNo",
            "DbtrName",
            "DbtrAdr",
            "IdDocNo",
            "IdDocDate",
            "IdDeloNo",
            "IdDeloDate",
        ):
            expected = source.find(f"{{*}}{key}").text.strip()
            assert result.fields[key].value == expected, (path.name, key)
            assert result.fields[key].evidence.quote == expected
        assert result.document_type == "fssp"
        assert result.table == "xml"


def test_all_21_pdf_work_without_paired_xml():
    paths = list(CORPUS.rglob("*.pdf"))
    assert len(paths) == 21
    for path in paths:
        with pymupdf.open(path) as pdf:
            pages = [PageText(number=i + 1, text=page.get_text(sort=True)) for i, page in enumerate(pdf)]
        result = extract_fssp_pdf(pages, "unrelated-name.pdf")
        assert result.fields["DocType"].value, path.name
        assert result.fields["IpNo"].value, path.name
        assert result.fields["DbtrName"].value, path.name
        assert result.fields["IdDocNo"].value, path.name
        assert result.fields["IdDocDate"].value, path.name
        assert result.fields["IdDebtSum"].value is not None, path.name
        if path.stem == "fssp_009":
            assert result.fields["IdDebtSum"].value == 28597.4
            assert any(issue.code == "amount_mismatch" for issue in result.issues)


def test_short_debt_description_does_not_invent_missing_components():
    result = extract_fssp(
        xml("<f:IdDebtSum>500</f:IdDebtSum><f:IdDebtText>Задолженность за тепло</f:IdDebtText>"), "x.xml"
    )
    assert all(
        result.fields[key].value is None
        for key in ("rub_deb", "rub_peni", "rub_poshlina", "rub_post", "date_start", "date_end")
    )
