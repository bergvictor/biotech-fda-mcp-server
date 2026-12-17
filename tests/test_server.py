from __future__ import annotations

import asyncio
import json
from typing import Any, Callable

import httpx
import pytest

from biotech_fda_mcp import server


def _patch_http(
    monkeypatch: pytest.MonkeyPatch,
    handler: Callable[[httpx.Request], httpx.Response],
) -> None:
    def fake_client(timeout: float = 25.0) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            headers={"User-Agent": server.USER_AGENT, "Accept": "application/json"},
            timeout=timeout,
        )

    monkeypatch.setattr(server, "_client", fake_client)


def test_clinical_trials_filtering_contacts_and_pagination(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, str]] = []
    seen_ua: list[str] = []

    def make_study(nct: str, sponsor_cls: str, phases: list[str], email: str | None = None) -> dict[str, Any]:
        return {
            "protocolSection": {
                "identificationModule": {"nctId": nct, "briefTitle": f"Trial {nct}"},
                "statusModule": {
                    "overallStatus": "RECRUITING",
                    "lastUpdatePostDateStruct": {"date": "2026-12-10"},
                },
                "sponsorCollaboratorsModule": {
                    "leadSponsor": {"name": f"Sponsor {nct}", "class": sponsor_cls},
                },
                "designModule": {"phases": phases, "enrollmentInfo": {"count": 120}},
                "conditionsModule": {"conditions": ["Melanoma"]},
                "armsInterventionsModule": {"interventions": [{"type": "DRUG", "name": "Compound X"}]},
                "contactsLocationsModule": {
                    "overallOfficials": [{"name": "Dr. Ada Lovelace", "affiliation": "Oslo Bio"}],
                    "centralContacts": [{"name": "Main Desk", "email": email, "phone": "+1-555-0100"}] if email else [],
                    "locations": [
                        {
                            "city": "Boston",
                            "state": "MA",
                            "country": "United States",
                            "contacts": [{"name": "Site Nurse", "email": "site@example.org", "phone": "+1-555-0199"}],
                        }
                    ],
                },
            }
        }

    def handler(req: httpx.Request) -> httpx.Response:
        seen_ua.append(req.headers["user-agent"])
        calls.append(dict(req.url.params))
        if "pageToken" not in req.url.params:
            return httpx.Response(
                200,
                json={
                    "totalCount": 3,
                    "nextPageToken": "tok-2",
                    "studies": [
                        make_study("NCT00000001", "OTHER", ["PHASE3"]),
                        make_study("NCT00000002", "INDUSTRY", ["PHASE1"]),
                    ],
                },
            )
        return httpx.Response(
            200,
            json={"studies": [make_study("NCT00000003", "INDUSTRY", ["PHASE2", "PHASE3"], "TRIALS@SPONSOR.COM")]},
        )

    _patch_http(monkeypatch, handler)

    res = json.loads(
        asyncio.run(
            server.search_clinical_trials(
                condition="melanoma",
                intervention="Compound X",
                phase="phase 3",
                status="recruiting",
                industry_only=True,
                limit=5,
            )
        )
    )
    assert len(calls) == 2
    assert calls[0]["query.cond"] == "melanoma"
    assert calls[0]["query.intr"] == "Compound X"
    assert calls[0]["filter.overallStatus"] == "RECRUITING"
    assert calls[1]["pageToken"] == "tok-2"
    assert all(ua == server.USER_AGENT for ua in seen_ua)
    assert res["total_records"] == 3
    assert res["returned"] == 1
    hit = res["results"][0]
    assert hit["nct_id"] == "NCT00000003"
    assert hit["lead_sponsor_class"] == "INDUSTRY"
    assert hit["interventions"] == ["DRUG: Compound X"]
    assert hit["principal_investigator"] == "Dr. Ada Lovelace"
    assert hit["contact_email"] == "trials@sponsor.com"
    assert hit["contact_phone"] == "+1-555-0100"
    assert len(hit["contacts"]) == 2
    assert hit["locations"] == ["Boston, MA, United States"]
    assert hit["url"] == "https://clinicaltrials.gov/study/NCT00000003"


def test_clinical_trials_all_status_and_limit_clamp(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, str]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(dict(req.url.params))
        return httpx.Response(200, json={"totalCount": 0, "studies": []})

    _patch_http(monkeypatch, handler)

    asyncio.run(server.search_clinical_trials(status="", limit=999))
    assert "filter.overallStatus" not in seen[0]
    assert seen[0]["pageSize"] == "50"

    asyncio.run(server.search_clinical_trials(status="all", limit=0))
    assert "filter.overallStatus" not in seen[1]
    assert seen[1]["pageSize"] == "1"


def test_fda_drug_shortages_and_404_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, str]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        params = dict(req.url.params)
        seen.append(params)
        if "missingdrug" in params.get("search", ""):
            return httpx.Response(404, json={"error": {"code": "NOT_FOUND"}})
        return httpx.Response(
            200,
            json={
                "meta": {"results": {"total": 12}},
                "results": [
                    {
                        "generic_name": "Cisplatin",
                        "company_name": "Acme Pharma",
                        "status": "Current",
                        "availability": "Limited",
                        "dosage_form": "Injection",
                        "package_ndc": "0001-0002-03",
                        "initial_posting_date": "01/05/2026",
                        "update_date": "12/10/2026",
                        "shortage_reason": "Demand increase",
                        "openfda": {
                            "brand_name": ["Platinol"],
                            "package_ndc": ["0001-0002-03", "0001-0002-04"],
                        },
                    }
                ],
            },
        )

    _patch_http(monkeypatch, handler)

    res = json.loads(asyncio.run(server.search_fda_drug_shortages(query='cisplatin "iv"', limit=5)))
    assert 'status:"Current"' in seen[0]["search"]
    assert 'generic_name:"cisplatin iv"' in seen[0]["search"]
    assert seen[0]["sort"] == "update_date:desc"
    assert res["total_records"] == 12
    hit = res["results"][0]
    assert hit["generic_name"] == "Cisplatin"
    assert hit["brand_name"] == "Platinol"
    assert hit["ndcs"] == ["0001-0002-03", "0001-0002-04"]
    assert hit["initial_posting_date"] == "2026-01-05"
    assert hit["update_date"] == "2026-12-10"
    assert hit["url"] == server.FDA_SHORTAGES_PORTAL

    empty = json.loads(asyncio.run(server.search_fda_drug_shortages(query="missingdrug", status="")))
    assert "status:" not in seen[1]["search"]
    assert empty["returned"] == 0
    assert empty["total_records"] == 0


def test_fda_devices_and_recalls_modes(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[str, dict[str, str]]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append((req.url.path, dict(req.url.params)))
        if req.url.path.endswith("/510k.json"):
            return httpx.Response(
                200,
                json={
                    "meta": {"results": {"total": 1}},
                    "results": [
                        {
                            "k_number": "K260123",
                            "applicant": "Nordic MedTech AS",
                            "device_name": "Pulse Monitor",
                            "decision_description": "Substantially Equivalent",
                            "decision_date": "20261201",
                            "date_received": "20260901",
                            "clearance_type": "Traditional",
                            "openfda": {"device_class": "2"},
                        }
                    ],
                },
            )
        return httpx.Response(
            200,
            json={
                "meta": {"results": {"total": 2}},
                "results": [
                    {
                        "recall_number": "Z-0100-2026",
                        "event_id": "95001",
                        "recalling_firm": "Example Corp",
                        "product_description": "Infusion Pump X",
                        "classification": "Class I",
                        "status": "Ongoing",
                        "report_date": "20261211",
                        "reason_for_recall": "Battery fault",
                    }
                ],
            },
        )

    _patch_http(monkeypatch, handler)

    r_510k = json.loads(asyncio.run(server.search_fda_devices_and_recalls(mode="510k", query="pump", limit=100)))
    assert seen[0][0] == "/device/510k.json"
    assert seen[0][1]["limit"] == "50"
    assert seen[0][1]["sort"] == "decision_date:desc"
    assert r_510k["results"][0]["k_number"] == "K260123"
    assert r_510k["results"][0]["decision_date"] == "2026-12-01"
    assert r_510k["results"][0]["device_class"] == "2"

    r_dev = json.loads(asyncio.run(server.search_fda_devices_and_recalls(mode="device_recalls", recall_class="I")))
    assert seen[1][0] == "/device/enforcement.json"
    assert seen[1][1]["search"] == 'classification:"Class I"'
    assert r_dev["results"][0]["recall_number"] == "Z-0100-2026"
    assert r_dev["results"][0]["classification"] == "Class I"

    r_drug = json.loads(asyncio.run(server.search_fda_devices_and_recalls(mode="drug_recalls", query="heparin", recall_class="class ii")))
    assert seen[2][0] == "/drug/enforcement.json"
    assert 'classification:"Class II"' in seen[2][1]["search"]
    assert r_drug["mode"] == "drug_recalls"


def test_openalex_grants_filter_and_abstract_reconstruction(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, str]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(dict(req.url.params))
        return httpx.Response(
            200,
            json={
                "meta": {"count": 99},
                "results": [
                    {
                        "id": "https://openalex.org/W1234567890",
                        "doi": "https://doi.org/10.1000/test",
                        "title": "CRISPR delivery in vivo",
                        "publication_date": "2026-11-20",
                        "cited_by_count": 14,
                        "open_access": {"is_oa": True, "oa_url": "https://example.org/paper.pdf"},
                        "best_oa_location": {"pdf_url": "https://example.org/best.pdf"},
                        "primary_location": {
                            "landing_page_url": "https://example.org/landing",
                            "source": {"display_name": "Nature Biotech"},
                        },
                        "awards": [
                            {
                                "funder_display_name": "National Institutes of Health",
                                "funder_id": "https://openalex.org/F100000002",
                                "funder_award_id": "R01GM123456",
                            }
                        ],
                        "funders": [
                            {"id": "https://openalex.org/F100000002", "display_name": "National Institutes of Health"},
                            {"id": "https://openalex.org/F200000001", "display_name": "Wellcome Trust"},
                        ],
                        "corresponding_author_ids": ["https://openalex.org/A99"],
                        "authorships": [
                            {
                                "author": {"id": "https://openalex.org/A99", "display_name": "Grace Hopper", "orcid": "https://orcid.org/0000-0001"},
                                "is_corresponding": False,
                                "institutions": [{"display_name": "University of Oslo", "country_code": "no"}],
                            }
                        ],
                        "abstract_inverted_index": {"Lipid": [0], "nanoparticles": [1], "deliver": [2, 5], "RNA": [3], "and": [4], "Cas9.": [6]},
                    }
                ],
            },
        )

    _patch_http(monkeypatch, handler)

    res = json.loads(
        asyncio.run(server.search_openalex_grants(query="CRISPR", country="no,us", grants_only=True, open_access_only=True, limit=5))
    )
    assert seen[0]["mailto"] == server.POLITE_EMAIL
    assert "awards.id:!null" in seen[0]["filter"]
    assert "has_grants" not in seen[0]["filter"]
    assert "authorships.institutions.country_code:NO|US" in seen[0]["filter"]
    assert "is_oa:true" in seen[0]["filter"]
    assert seen[0]["sort"] == "relevance_score:desc"

    hit = res["results"][0]
    assert hit["openalex_id"] == "W1234567890"
    assert hit["oa_pdf_url"] == "https://example.org/best.pdf"
    assert hit["funders"] == ["National Institutes of Health", "Wellcome Trust"]
    assert hit["award_ids"] == ["R01GM123456"]
    assert hit["corresponding_authors"] == [
        {"name": "Grace Hopper", "orcid": "https://orcid.org/0000-0001", "institutions": ["University of Oslo"]}
    ]
    assert hit["countries"] == ["NO"]
    assert hit["abstract"] == "Lipid nanoparticles deliver RNA and deliver Cas9."

    asyncio.run(server.search_openalex_grants(grants_only=False, limit=-5))
    assert "filter" not in seen[1]
    assert seen[1]["sort"] == "publication_date:desc"
    assert seen[1]["per-page"] == "1"


def test_abstract_truncation() -> None:
    inverted = {f"word{i}": [i] for i in range(40)}
    snippet = server._reconstruct_abstract(inverted, max_chars=80)
    assert snippet is not None
    assert len(snippet) <= 80
    assert snippet.endswith("...")
    assert server._reconstruct_abstract(None) is None


def test_validation_and_http_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    assert "error" in json.loads(asyncio.run(server.search_clinical_trials(phase="PHASE9")))
    assert "error" in json.loads(asyncio.run(server.search_clinical_trials(status="BOGUS")))
    assert "error" in json.loads(asyncio.run(server.search_fda_drug_shortages(status="Unknown")))
    assert "error" in json.loads(asyncio.run(server.search_fda_devices_and_recalls(mode="food_recalls")))
    assert "error" in json.loads(asyncio.run(server.search_fda_devices_and_recalls(mode="510k", recall_class="Class I")))
    assert "error" in json.loads(asyncio.run(server.search_fda_devices_and_recalls(mode="drug_recalls", recall_class="Class IV")))
    assert "error" in json.loads(asyncio.run(server.search_openalex_grants(country="USA")))

    _patch_http(monkeypatch, lambda req: httpx.Response(503))
    assert "HTTP 503" in json.loads(asyncio.run(server.search_openalex_grants()))["error"]

    def fail_net(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=req)

    _patch_http(monkeypatch, fail_net)
    assert "ConnectError" in json.loads(asyncio.run(server.search_clinical_trials()))["error"]

    _patch_http(monkeypatch, lambda req: httpx.Response(200, content=b"<html>oops</html>"))
    assert "invalid JSON" in json.loads(asyncio.run(server.search_fda_drug_shortages()))["error"]


def test_mcp_registers_four_read_only_tools() -> None:
    tools = asyncio.run(server.mcp.list_tools())
    assert {t.name for t in tools} == {
        "search_clinical_trials",
        "search_fda_drug_shortages",
        "search_fda_devices_and_recalls",
        "search_openalex_grants",
    }
    for tool in tools:
        assert tool.annotations is not None
        assert tool.annotations.read_only_hint is True
        assert tool.annotations.destructive_hint is False
        assert tool.annotations.idempotent_hint is True
        assert tool.annotations.open_world_hint is True
