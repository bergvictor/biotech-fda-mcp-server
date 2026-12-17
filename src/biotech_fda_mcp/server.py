from __future__ import annotations

import functools
import json
import re
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from biotech_fda_mcp import __version__

POLITE_EMAIL = "victor.berg@vimplement.com"
USER_AGENT = f"biotech-fda-mcp-server {POLITE_EMAIL}"

CT_URL = "https://clinicaltrials.gov/api/v2/studies"
FDA_SHORTAGES_URL = "https://api.fda.gov/drug/shortages.json"
FDA_SHORTAGES_PORTAL = "https://dps.fda.gov/drugshortages"
FDA_MODES = {
    "510k": ("https://api.fda.gov/device/510k.json", "decision_date:desc"),
    "device_recalls": ("https://api.fda.gov/device/enforcement.json", "report_date:desc"),
    "drug_recalls": ("https://api.fda.gov/drug/enforcement.json", "report_date:desc"),
}
OPENALEX_URL = "https://api.openalex.org/works"

MAX_LIMIT = 50
MAX_CT_FILTER_PAGES = 5
MAX_ABSTRACT_CHARS = 800

_WS_RE = re.compile(r"\s+")
_SEP_RE = re.compile(r"[\s-]+")
_MDY_RE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")
_YMD_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})$")
_ISO2_RE = re.compile(r"^[A-Z]{2}$")

CT_STATUSES = frozenset({
    "ACTIVE_NOT_RECRUITING",
    "COMPLETED",
    "ENROLLING_BY_INVITATION",
    "NOT_YET_RECRUITING",
    "RECRUITING",
    "SUSPENDED",
    "TERMINATED",
    "WITHDRAWN",
    "AVAILABLE",
    "NO_LONGER_AVAILABLE",
    "TEMPORARILY_NOT_AVAILABLE",
    "APPROVED_FOR_MARKETING",
    "WITHHELD",
    "UNKNOWN",
})

CT_PHASE_ALIASES = {
    "EARLY_PHASE1": "EARLY_PHASE1",
    "EARLY_PHASE_1": "EARLY_PHASE1",
    "EARLY_1": "EARLY_PHASE1",
    "0": "EARLY_PHASE1",
    "PHASE1": "PHASE1",
    "PHASE_1": "PHASE1",
    "1": "PHASE1",
    "PHASE2": "PHASE2",
    "PHASE_2": "PHASE2",
    "2": "PHASE2",
    "PHASE3": "PHASE3",
    "PHASE_3": "PHASE3",
    "3": "PHASE3",
    "PHASE4": "PHASE4",
    "PHASE_4": "PHASE4",
    "4": "PHASE4",
    "NA": "NA",
    "N/A": "NA",
}

FDA_SHORTAGE_STATUSES = {
    "all": None,
    "current": "Current",
    "resolved": "Resolved",
    "to be discontinued": "To Be Discontinued",
    "discontinued": "Discontinued",
}

FDA_RECALL_CLASSES = {
    "1": "Class I",
    "i": "Class I",
    "class i": "Class I",
    "class 1": "Class I",
    "2": "Class II",
    "ii": "Class II",
    "class ii": "Class II",
    "class 2": "Class II",
    "3": "Class III",
    "iii": "Class III",
    "class iii": "Class III",
    "class 3": "Class III",
}

READ_ONLY = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=True,
)

mcp = MCPServer("biotech-fda-mcp-server", version=__version__)


def _json(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def _clamp(value: int, low: int = 1, high: int = MAX_LIMIT) -> int:
    return max(low, min(high, value))


def _clean(val: Any, max_len: int | None = None) -> str | None:
    if val is None:
        return None
    text = _WS_RE.sub(" ", str(val)).strip()
    if not text:
        return None
    return text[:max_len] if max_len else text


def _split_csv(raw: str) -> list[str]:
    return list(dict.fromkeys(part.strip() for part in raw.split(",") if part.strip()))


def _dedupe(values: list[Any], limit: int | None = None) -> list[str]:
    out = list(dict.fromkeys(s for v in values if (s := _clean(v))))
    return out[:limit] if limit else out


def _as_list(val: Any) -> list[Any]:
    if val is None:
        return []
    return val if isinstance(val, list) else [val]


def _escape_lucene(term: str) -> str:
    return _clean(term.replace("\\", " ").replace('"', " ")) or ""


def _format_fda_date(val: Any) -> str | None:
    s = _clean(val)
    if not s:
        return None
    if m := _MDY_RE.match(s):
        return f"{int(m.group(3)):04d}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"
    if m := _YMD_RE.match(s):
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return s


def _client(timeout: float = 25.0) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        timeout=timeout,
        follow_redirects=True,
    )


def _handle_http_errors(fn: Any) -> Any:
    @functools.wraps(fn)
    async def wrapper(*args: Any, **kwargs: Any) -> str:
        try:
            return await fn(*args, **kwargs)
        except httpx.HTTPStatusError as exc:
            return _json({"error": f"Upstream returned HTTP {exc.response.status_code}."})
        except httpx.RequestError as exc:
            return _json({"error": f"Network request failed: {type(exc).__name__}."})
        except ValueError:
            return _json({"error": "Upstream returned an invalid JSON response."})

    return wrapper


async def _fetch_openfda(client: httpx.AsyncClient, url: str, params: dict[str, Any]) -> dict[str, Any]:
    resp = await client.get(url, params=params)
    # OpenFDA returns HTTP 404 when a valid search matches zero records.
    if resp.status_code == 404:
        return {"results": [], "meta": {"results": {"total": 0}}}
    resp.raise_for_status()
    return resp.json()


def _collect_ct_contacts(contacts_mod: dict[str, Any]) -> tuple[dict[str, str | None], list[dict[str, str | None]]]:
    collected: list[dict[str, str | None]] = []
    seen: set[tuple[str, str]] = set()

    def add(contact: Any, source: str) -> None:
        if not isinstance(contact, dict):
            return
        name = _clean(contact.get("name"))
        email_raw = _clean(contact.get("email"))
        email = email_raw.lower() if email_raw else None
        phone = _clean(contact.get("phone"))
        if not (name or email or phone):
            return
        key = (email or "", name or "")
        if key in seen:
            return
        seen.add(key)
        collected.append({
            "name": name,
            "role": _clean(contact.get("role")),
            "email": email,
            "phone": phone,
            "source": source,
        })

    for c in contacts_mod.get("centralContacts") or []:
        add(c, "central")
    for loc in contacts_mod.get("locations") or []:
        if isinstance(loc, dict):
            for c in loc.get("contacts") or []:
                add(c, "site")
        if len(collected) >= 15:
            break

    primary = (
        next((c for c in collected if c["source"] == "central" and c["email"]), None)
        or next((c for c in collected if c["email"]), None)
        or (collected[0] if collected else {})
    )
    return primary, collected[:10]


def _normalize_study(raw: dict[str, Any]) -> dict[str, Any]:
    ps = raw.get("protocolSection") or {}
    ident = ps.get("identificationModule") or {}
    status_mod = ps.get("statusModule") or {}
    sponsor_mod = ps.get("sponsorCollaboratorsModule") or {}
    cond_mod = ps.get("conditionsModule") or {}
    design_mod = ps.get("designModule") or {}
    arms_mod = ps.get("armsInterventionsModule") or {}
    contacts_mod = ps.get("contactsLocationsModule") or {}

    nct_id = _clean(ident.get("nctId")) or ""
    lead_sponsor = sponsor_mod.get("leadSponsor") or {}
    interventions = []
    for iv in arms_mod.get("interventions") or []:
        if not isinstance(iv, dict) or not (name := _clean(iv.get("name"))):
            continue
        itype = _clean(iv.get("type"))
        interventions.append(f"{itype}: {name}" if itype else name)

    officials = contacts_mod.get("overallOfficials") or []
    pi = next((o for o in officials if isinstance(o, dict) and _clean(o.get("name"))), None)
    resp_party = sponsor_mod.get("responsibleParty") or {}
    pi_name = _clean((pi.get("name") if pi else None) or resp_party.get("investigatorFullName"))
    pi_affil = _clean((pi.get("affiliation") if pi else None) or resp_party.get("investigatorAffiliation"))

    primary, contacts = _collect_ct_contacts(contacts_mod)
    raw_locations = [loc for loc in (contacts_mod.get("locations") or []) if isinstance(loc, dict)]
    locations: list[str] = []
    countries: list[str] = []
    for loc in raw_locations:
        ctry = _clean(loc.get("country"))
        if ctry and ctry not in countries:
            countries.append(ctry)
        parts = [p for p in (_clean(loc.get("city")), _clean(loc.get("state")), ctry) if p]
        label = ", ".join(parts)
        if label and label not in locations and len(locations) < 15:
            locations.append(label)

    return {
        "nct_id": nct_id,
        "title": _clean(ident.get("briefTitle")) or "",
        "sponsor": _clean(lead_sponsor.get("name")),
        "lead_sponsor_class": _clean(lead_sponsor.get("class")),
        "phases": _dedupe(design_mod.get("phases") or []),
        "status": _clean(status_mod.get("overallStatus")),
        "enrollment": (design_mod.get("enrollmentInfo") or {}).get("count"),
        "conditions": _dedupe(cond_mod.get("conditions") or [], limit=10),
        "interventions": interventions[:10],
        "principal_investigator": pi_name,
        "pi_affiliation": pi_affil,
        "contact_name": primary.get("name"),
        "contact_email": primary.get("email"),
        "contact_phone": primary.get("phone"),
        "contacts": contacts,
        "site_count": len(raw_locations),
        "locations": locations,
        "countries": countries[:15],
        "last_update_post_date": _clean((status_mod.get("lastUpdatePostDateStruct") or {}).get("date")),
        "url": f"https://clinicaltrials.gov/study/{nct_id}" if nct_id else None,
    }


@mcp.tool(annotations=READ_ONLY)
@_handle_http_errors
async def search_clinical_trials(
    condition: str = "",
    intervention: str = "",
    phase: str = "",
    status: str = "RECRUITING",
    industry_only: bool = False,
    limit: int = 10,
) -> str:
    """Search ClinicalTrials.gov API v2 studies with sponsor, phase, PI, and contact details."""
    cap = _clamp(limit)

    want_phases: set[str] = set()
    for raw_phase in _split_csv(phase):
        key = _SEP_RE.sub("_", raw_phase.upper())
        mapped = CT_PHASE_ALIASES.get(key)
        if not mapped:
            return _json({"error": f"Invalid phase: {raw_phase}. Expected EARLY_PHASE1, PHASE1, PHASE2, PHASE3, PHASE4, or NA."})
        want_phases.add(mapped)

    statuses: list[str] = []
    if status.strip() and status.strip().lower() != "all":
        for raw_status in _split_csv(status):
            norm = _SEP_RE.sub("_", raw_status.upper())
            if norm not in CT_STATUSES:
                return _json({"error": f"Invalid status: {raw_status}. Expected one of {sorted(CT_STATUSES)}."})
            statuses.append(norm)

    filtering = bool(want_phases or industry_only)
    page_size = min(100, max(50, cap * 4)) if filtering else cap
    max_pages = MAX_CT_FILTER_PAGES if filtering else 1

    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    page_token: str | None = None
    total_records: int | None = None

    async with _client() as client:
        for page in range(max_pages):
            if len(results) >= cap:
                break
            params: dict[str, Any] = {
                "pageSize": page_size,
                "sort": "LastUpdatePostDate:desc",
                "countTotal": "true" if page == 0 else "false",
            }
            if condition.strip():
                params["query.cond"] = condition.strip()
            if intervention.strip():
                params["query.intr"] = intervention.strip()
            if statuses:
                params["filter.overallStatus"] = ",".join(statuses)
            if page_token:
                params["pageToken"] = page_token

            resp = await client.get(CT_URL, params=params)
            resp.raise_for_status()
            payload = resp.json()
            if page == 0 and payload.get("totalCount") is not None:
                total_records = int(payload["totalCount"])

            studies = payload.get("studies") or []
            if not studies:
                break
            for raw in studies:
                row = _normalize_study(raw)
                nct = row["nct_id"]
                if not nct or nct in seen:
                    continue
                seen.add(nct)
                if industry_only and (row["lead_sponsor_class"] or "").upper() != "INDUSTRY":
                    continue
                if want_phases and not (want_phases & {p.upper() for p in row["phases"]}):
                    continue
                results.append(row)
                if len(results) >= cap:
                    break

            page_token = payload.get("nextPageToken")
            if not page_token:
                break

    return _json({
        "source": "ClinicalTrials.gov",
        "total_records": total_records if total_records is not None else len(results),
        "returned": len(results),
        "results": results,
    })


@mcp.tool(annotations=READ_ONLY)
@_handle_http_errors
async def search_fda_drug_shortages(
    query: str = "",
    status: str = "Current",
    limit: int = 10,
) -> str:
    """Search official OpenFDA drug shortage records (pass status='' for all statuses)."""
    cap = _clamp(limit)
    status_key = _WS_RE.sub(" ", status.strip().lower())
    if status_key == "":
        norm_status = None
    elif status_key in FDA_SHORTAGE_STATUSES:
        norm_status = FDA_SHORTAGE_STATUSES[status_key]
    else:
        return _json({"error": f"Invalid status: {status}. Expected Current, Resolved, To Be Discontinued, Discontinued, or empty."})

    clauses: list[str] = []
    if norm_status:
        clauses.append(f'status:"{norm_status}"')
    if q := _escape_lucene(query):
        clauses.append(
            f'(generic_name:"{q}" OR openfda.brand_name:"{q}" OR openfda.generic_name:"{q}" '
            f'OR openfda.substance_name:"{q}" OR company_name:"{q}" OR therapeutic_category:"{q}")'
        )

    params: dict[str, Any] = {"limit": cap, "sort": "update_date:desc"}
    if clauses:
        params["search"] = " AND ".join(clauses)

    async with _client() as client:
        payload = await _fetch_openfda(client, FDA_SHORTAGES_URL, params)

    results: list[dict[str, Any]] = []
    for raw in (payload.get("results") or [])[:cap]:
        openfda = raw.get("openfda") if isinstance(raw.get("openfda"), dict) else {}
        brand_names = _dedupe(_as_list(openfda.get("brand_name")))
        generic_names = _dedupe(_as_list(raw.get("generic_name")) + _as_list(openfda.get("generic_name")))
        manufacturers = _dedupe(_as_list(raw.get("company_name")) + _as_list(openfda.get("manufacturer_name")))
        ndcs = _dedupe(
            _as_list(raw.get("package_ndc"))
            + _as_list(openfda.get("package_ndc"))
            + _as_list(openfda.get("product_ndc")),
            limit=20,
        )
        link = _clean(raw.get("related_info_link"))
        results.append({
            "generic_name": generic_names[0] if generic_names else None,
            "brand_name": brand_names[0] if brand_names else None,
            "company": manufacturers[0] if manufacturers else None,
            "status": _clean(raw.get("status")),
            "availability": _clean(raw.get("availability")),
            "dosage_form": _clean(raw.get("dosage_form")),
            "presentation": _clean(raw.get("presentation")),
            "ndcs": ndcs,
            "initial_posting_date": _format_fda_date(raw.get("initial_posting_date")),
            "update_date": _format_fda_date(raw.get("update_date")),
            "reason": _clean(raw.get("shortage_reason")),
            "therapeutic_category": _dedupe(_as_list(raw.get("therapeutic_category"))),
            "contact_info": _clean(raw.get("contact_info")),
            "url": link if link and link.startswith(("http://", "https://")) else FDA_SHORTAGES_PORTAL,
        })

    total = ((payload.get("meta") or {}).get("results") or {}).get("total")
    return _json({
        "source": "OpenFDA Drug Shortages",
        "total_records": int(total) if total is not None else len(results),
        "returned": len(results),
        "results": results,
    })


def _normalize_510k(raw: dict[str, Any]) -> dict[str, Any]:
    k_num = _clean(raw.get("k_number")) or ""
    openfda = raw.get("openfda") if isinstance(raw.get("openfda"), dict) else {}
    return {
        "mode": "510k",
        "record_id": k_num,
        "k_number": k_num or None,
        "applicant": _clean(raw.get("applicant")),
        "contact": _clean(raw.get("contact")),
        "device_name": _clean(raw.get("device_name"), 400) or "",
        "product_code": _clean(raw.get("product_code")),
        "device_class": _clean(openfda.get("device_class")),
        "advisory_committee": _clean(raw.get("advisory_committee_description") or raw.get("advisory_committee")),
        "clearance_type": _clean(raw.get("clearance_type")),
        "decision": _clean(raw.get("decision_description") or raw.get("decision_code")),
        "decision_date": _format_fda_date(raw.get("decision_date")),
        "date_received": _format_fda_date(raw.get("date_received")),
        "state": _clean(raw.get("state")),
        "country": _clean(raw.get("country_code")),
        "url": f"https://www.accessdata.fda.gov/scripts/cdrh/cfdocs/cfpmn/pmn.cfm?ID={k_num}" if k_num else None,
    }


def _normalize_recall(mode: str, raw: dict[str, Any]) -> dict[str, Any]:
    recall_num = _clean(raw.get("recall_number"))
    event_id = _clean(raw.get("event_id"))
    return {
        "mode": mode,
        "record_id": recall_num or event_id or "",
        "recall_number": recall_num,
        "event_id": event_id,
        "recalling_firm": _clean(raw.get("recalling_firm")),
        "product_description": _clean(raw.get("product_description"), 500) or "",
        "classification": _clean(raw.get("classification")),
        "status": _clean(raw.get("status")),
        "report_date": _format_fda_date(raw.get("report_date")),
        "recall_initiation_date": _format_fda_date(raw.get("recall_initiation_date")),
        "reason_for_recall": _clean(raw.get("reason_for_recall"), 800),
        "product_quantity": _clean(raw.get("product_quantity"), 200),
        "distribution_pattern": _clean(raw.get("distribution_pattern"), 300),
        "state": _clean(raw.get("state")),
        "country": _clean(raw.get("country")),
        "url": f"https://www.accessdata.fda.gov/scripts/ires/?Event={event_id}" if event_id else None,
    }


@mcp.tool(annotations=READ_ONLY)
@_handle_http_errors
async def search_fda_devices_and_recalls(
    mode: str = "510k",
    query: str = "",
    recall_class: str = "",
    limit: int = 10,
) -> str:
    """Search OpenFDA 510(k) device clearances, device recalls, or drug recalls."""
    cap = _clamp(limit)
    norm_mode = mode.strip().lower() or "510k"
    if norm_mode not in FDA_MODES:
        return _json({"error": f"Invalid mode: {mode}. Expected one of {sorted(FDA_MODES)}."})

    norm_class: str | None = None
    if recall_class.strip():
        if norm_mode == "510k":
            return _json({"error": "recall_class is only supported for device_recalls and drug_recalls."})
        key = _WS_RE.sub(" ", recall_class.strip().lower())
        norm_class = FDA_RECALL_CLASSES.get(key)
        if not norm_class:
            return _json({"error": f"Invalid recall_class: {recall_class}. Expected Class I, Class II, or Class III."})

    clauses: list[str] = []
    if q := _escape_lucene(query):
        if norm_mode == "510k":
            clauses.append(
                f'(device_name:"{q}" OR applicant:"{q}" OR advisory_committee_description:"{q}" OR k_number:"{q}")'
            )
        else:
            clauses.append(f'(product_description:"{q}" OR recalling_firm:"{q}" OR reason_for_recall:"{q}")')
    if norm_class:
        clauses.append(f'classification:"{norm_class}"')

    url, sort_expr = FDA_MODES[norm_mode]
    params: dict[str, Any] = {"limit": cap, "sort": sort_expr}
    if clauses:
        params["search"] = " AND ".join(clauses)

    async with _client() as client:
        payload = await _fetch_openfda(client, url, params)

    normalizer = _normalize_510k if norm_mode == "510k" else (lambda r: _normalize_recall(norm_mode, r))
    results = [normalizer(raw) for raw in (payload.get("results") or [])[:cap] if isinstance(raw, dict)]
    total = ((payload.get("meta") or {}).get("results") or {}).get("total")
    return _json({
        "source": f"OpenFDA ({norm_mode})",
        "mode": norm_mode,
        "total_records": int(total) if total is not None else len(results),
        "returned": len(results),
        "results": results,
    })


def _short_oa_id(val: Any) -> str | None:
    s = (_clean(val) or "").rstrip("/")
    if not s:
        return None
    tail = s.rsplit("/", 1)[-1].strip()
    return tail.upper() if tail else None


def _reconstruct_abstract(inverted_index: Any, max_chars: int = MAX_ABSTRACT_CHARS) -> str | None:
    if not isinstance(inverted_index, dict) or not inverted_index:
        return None
    positioned = [
        (pos, token)
        for word, positions in inverted_index.items()
        if (token := _clean(word)) and isinstance(positions, list)
        for pos in positions
        if isinstance(pos, int) and pos >= 0
    ]
    if not positioned:
        return None
    positioned.sort(key=lambda pair: pair[0])
    text = " ".join(tok for _, tok in positioned)
    if len(text) <= max_chars:
        return text
    cut = text[: max_chars - 3]
    if " " in cut and len(word_cut := cut.rsplit(" ", 1)[0]) >= max_chars - 60:
        cut = word_cut
    return cut.rstrip(".,;:- ") + "..."


def _extract_oa_grants(work: dict[str, Any]) -> list[dict[str, str | None]]:
    grants: list[dict[str, str | None]] = []
    seen: set[tuple[str, str, str]] = set()
    covered_ids: set[str] = set()
    covered_names: set[str] = set()

    def add(funder: str | None, funder_id: str | None, award_id: str | None) -> None:
        if not (funder or funder_id or award_id):
            return
        key = (funder_id or "", award_id or "", (funder or "").lower())
        if key in seen:
            return
        seen.add(key)
        grants.append({"funder": funder, "funder_id": funder_id, "award_id": award_id})
        if funder_id:
            covered_ids.add(funder_id)
        if funder:
            covered_names.add(funder.lower())

    for award in work.get("awards") or []:
        if isinstance(award, dict):
            add(
                _clean(award.get("funder_display_name")),
                _short_oa_id(award.get("funder_id")),
                _clean(award.get("funder_award_id")),
            )
    for legacy in work.get("grants") or []:
        if isinstance(legacy, dict):
            add(
                _clean(legacy.get("funder_display_name")),
                _short_oa_id(legacy.get("funder")),
                _clean(legacy.get("award_id")),
            )
    for funder in work.get("funders") or []:
        if not isinstance(funder, dict):
            continue
        fid = _short_oa_id(funder.get("id"))
        fname = _clean(funder.get("display_name"))
        if (fid and fid in covered_ids) or (fname and fname.lower() in covered_names):
            continue
        add(fname, fid, None)

    return grants


def _normalize_work(raw: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(raw, dict) or not (work_id := _short_oa_id(raw.get("id"))):
        return None
    oa = raw.get("open_access") if isinstance(raw.get("open_access"), dict) else {}
    primary_loc = raw.get("primary_location") if isinstance(raw.get("primary_location"), dict) else {}
    best_oa = raw.get("best_oa_location") if isinstance(raw.get("best_oa_location"), dict) else {}
    primary_src = primary_loc.get("source") if isinstance(primary_loc.get("source"), dict) else {}
    best_src = best_oa.get("source") if isinstance(best_oa.get("source"), dict) else {}

    doi = _clean(raw.get("doi"))
    oa_pdf = _clean(best_oa.get("pdf_url")) or _clean(primary_loc.get("pdf_url")) or _clean(oa.get("oa_url"))
    url = (
        _clean(primary_loc.get("landing_page_url"))
        or _clean(best_oa.get("landing_page_url"))
        or doi
        or f"https://openalex.org/{work_id}"
    )

    grants = _extract_oa_grants(raw)
    corr_ids = {cid for x in (raw.get("corresponding_author_ids") or []) if (cid := _short_oa_id(x))}
    corresponding: list[dict[str, Any]] = []
    seen_corr: set[tuple[str | None, str | None]] = set()
    institutions: list[str] = []
    countries: list[str] = []

    for auth in raw.get("authorships") or []:
        if not isinstance(auth, dict):
            continue
        author = auth.get("author") if isinstance(auth.get("author"), dict) else {}
        aid = _short_oa_id(author.get("id"))
        name = _clean(author.get("display_name") or auth.get("raw_author_name"))
        orcid = _clean(author.get("orcid") or auth.get("raw_orcid"))
        is_corr = bool(auth.get("is_corresponding")) or (aid in corr_ids if aid else False)

        auth_insts: list[str] = []
        for inst in auth.get("institutions") or []:
            if not isinstance(inst, dict):
                continue
            if iname := _clean(inst.get("display_name")):
                auth_insts.append(iname)
                institutions.append(iname)
            if (icc := (_clean(inst.get("country_code")) or "").upper()) and _ISO2_RE.match(icc):
                countries.append(icc)
        for cc_raw in auth.get("countries") or []:
            if (cc := (_clean(cc_raw) or "").upper()) and _ISO2_RE.match(cc):
                countries.append(cc)

        if is_corr and (name or orcid) and (name, orcid) not in seen_corr:
            seen_corr.add((name, orcid))
            corresponding.append({"name": name, "orcid": orcid, "institutions": _dedupe(auth_insts)})

    return {
        "openalex_id": work_id,
        "doi": doi,
        "title": _clean(raw.get("title") or raw.get("display_name")) or "",
        "publication_date": _clean(raw.get("publication_date")),
        "cited_by_count": int(raw.get("cited_by_count") or 0),
        "is_open_access": bool(oa.get("is_oa")),
        "oa_pdf_url": oa_pdf,
        "journal": _clean(primary_src.get("display_name") or best_src.get("display_name") or primary_loc.get("raw_source_name")),
        "funders": _dedupe([g["funder"] for g in grants]),
        "award_ids": _dedupe([g["award_id"] for g in grants]),
        "grants": grants,
        "corresponding_authors": corresponding,
        "institutions": _dedupe(institutions, limit=15),
        "countries": _dedupe(countries),
        "abstract": _reconstruct_abstract(raw.get("abstract_inverted_index")),
        "url": url,
    }


@mcp.tool(annotations=READ_ONLY)
@_handle_http_errors
async def search_openalex_grants(
    query: str = "",
    country: str = "",
    grants_only: bool = True,
    open_access_only: bool = False,
    limit: int = 10,
) -> str:
    """Search OpenAlex works with grant/funder metadata, corresponding authors, and reconstructed abstracts."""
    cap = _clamp(limit)
    countries = [c.upper() for c in _split_csv(country)]
    if bad := [c for c in countries if not _ISO2_RE.match(c)]:
        return _json({"error": f"Invalid ISO-2 country code(s): {', '.join(bad)} (e.g. US, GB, NO)."})

    filters: list[str] = []
    if grants_only:
        # OpenAlex replaced deprecated has_grants:true with awards.id:!null.
        filters.append("awards.id:!null")
    if countries:
        filters.append(f"authorships.institutions.country_code:{'|'.join(countries)}")
    if open_access_only:
        filters.append("is_oa:true")

    q = query.strip()
    params: dict[str, Any] = {
        "mailto": POLITE_EMAIL,
        "per-page": cap,
        "page": 1,
        "sort": "relevance_score:desc" if q else "publication_date:desc",
    }
    if q:
        params["search"] = q
    if filters:
        params["filter"] = ",".join(filters)

    async with _client() as client:
        payload = await client.get(OPENALEX_URL, params=params)
        payload.raise_for_status()
        data = payload.json()

    results = [row for raw in (data.get("results") or [])[:cap] if (row := _normalize_work(raw))]
    total = (data.get("meta") or {}).get("count")
    return _json({
        "source": "OpenAlex",
        "total_records": int(total) if total is not None else len(results),
        "returned": len(results),
        "results": results,
    })


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
