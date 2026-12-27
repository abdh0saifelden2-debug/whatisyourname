"""R380: hundred-and-forty-fifth contract -- `mx_bmv`'s two response parsers: the company
hit mapping and the document extraction with its URL prefixing and `<b>` stripping.

The two docstrings state their jobs:

    _parse_company_hit: "Parse a single ElasticSearch hit into a company dict."
    _extract_documents: "Extract filing documents from BMV search response. Returns a list
    of document dicts with title, tag, URL, and company."

Measured and pinned:

* `_parse_company_hit` maps the Spanish field names to the canonical ones and **supplies
  the two fixed values** (`exchange: "BMV"` as the default when `bolsa_cotiza` is absent,
  `country: "MX"`, `market_id: "mx_bmv"`), and **every missing field falls back to an empty
  string** (`{}` -> all twelve keys with `ticker ""`, `exchange "BMV"`, `country "MX"`,
  `market_id "mx_bmv"`);
* `_extract_documents` **prefixes a relative URL with `_BMV_BASE_URL`**
  (`"/docs/x.pdf"` -> **https://www.bmv.com.mx/docs/x.pdf**) and leaves an absolute URL
  alone;
* it **strips the `<b>`/`</b>` markup from the title** (`"<b>Reporte</b>"` -> `Reporte`);
* the **tag is `tag_en` when that KEY is present** (even empty) **and `tag_es` only when the
  key is absent** -- `.get("tag_en", src.get("tag_es", ""))` looks like a fallback but is
  not one: measured `tag_en=""` -> **`""`** while an absent `tag_en` with `tag_es="ES"` ->
  **`"ES"`**;
* **a missing or non-dict panel yields `[]`** (measured: `{}` and a list-valued panel).

**The discriminating case is the relative-URL prefix.** A body that returned the raw
`url_documento` still returns a document dict with every key and would produce an **unusable
relative link** for every BMV filing whose URL is not absolute. The clause pins the prefix.

NOT pinned here: `_bmv_search` and the XBRL ZIP fetchers (`_get_xbrl_index`,
`_extract_xbrl_json`, `_fetch_bmv_xbrl_financials`).
"""

from __future__ import annotations

from operator1.clients.mx_bmv import _BMV_BASE_URL, _extract_documents, _parse_company_hit
from operator1.contracts import Contract, ContractViolation

_COMPANY_KEYS = {
    "ticker",
    "name",
    "series",
    "instrument",
    "market",
    "status",
    "exchange",
    "country",
    "id_empresa",
    "id_emision",
    "market_id",
    "description",
}


def _ensures_company(args, _kwargs, result) -> bool:
    src = args[0]
    if not isinstance(result, dict):
        return False
    if set(result) != _COMPANY_KEYS:
        return False
    # THE RULE: the three constants and the empty-string defaults
    return (
        result["exchange"] == src.get("bolsa_cotiza", "BMV")
        and result["country"] == "MX"
        and result["market_id"] == "mx_bmv"
        and result["ticker"] == src.get("cve_emisora", "")
        and result["name"] == src.get("razon_social", "")
    )


def _ensures_documents(args, _kwargs, result) -> bool:
    response = args[0]
    if not isinstance(result, list):
        return False
    panel = response.get("response", {}).get("busquedaPanel", {})
    if not isinstance(panel, dict):
        return result == []
    for doc in result:
        if not isinstance(doc, dict):
            return False
        url = doc.get("url", "")
        # THE RULE: a relative URL is prefixed with the BMV base
        if url and not url.startswith("http"):
            return False
        # THE RULE: the title carries no <b> markup after extraction
        if "<b>" in doc.get("title", "") or "</b>" in doc.get("title", ""):
            return False
    return True


_COMPANY_HITS = (
    ({"cve_emisora": "AMXB", "razon_social": "America Movil"},),
    ({},),
    ({"cve_emisora": "X", "bolsa_cotiza": "BMV-ALT"},),
    ({"descripcion": "desc", "id_empresa": "9"},),
)


def _panel(src: dict) -> dict:
    return {
        "response": {
            "busquedaPanel": {
                "busquedaGeneral": {
                    "instrumentosEmisoras": {
                        "instrumentos": {
                            "coincidenciaParcialInstrumentos": {
                                "documentos": {"hits": [{"_source": src}]}
                            }
                        }
                    }
                }
            }
        }
    }


def _hit(url: str, tag_en: str | None = None, title: str = "<b>Reporte</b>") -> dict:
    src = {
        "descripccion_documento": title,
        "cve_empresa": "AMXB",
        "id_documento": "1",
        "fecha_publicacion": "2024-01-01",
        "documento_binario": {"url_documento": url},
        "tag_es": "ES",
    }
    if tag_en is not None:
        src["tag_en"] = tag_en
    return _panel(src)


_DOCUMENT_CASES = (
    (_hit("/docs/x.pdf"),),
    (_hit("https://x/y.pdf", tag_en="EN"),),
    (_hit("/docs/x.pdf", tag_en=""),),
    (_hit("", tag_en="E"),),
    ({},),
    ({"response": {"busquedaPanel": []}},),
)

COMPANY_CONTRACT = Contract(
    name="_parse_company_hit", requires=None, ensures=_ensures_company, cases=_COMPANY_HITS
)
DOCUMENTS_CONTRACT = Contract(
    name="_extract_documents", requires=None, ensures=_ensures_documents, cases=_DOCUMENT_CASES
)


def test_the_two_contracts_hold():
    assert COMPANY_CONTRACT.check(_parse_company_hit) == len(_COMPANY_HITS)
    assert DOCUMENTS_CONTRACT.check(_extract_documents) == len(_DOCUMENT_CASES)


def test_the_company_hit_maps_the_spanish_fields_and_the_constants():
    got = _parse_company_hit({"cve_emisora": "AMXB", "razon_social": "America Movil"})
    assert got["ticker"] == "AMXB"
    assert got["name"] == "America Movil"
    assert got["exchange"] == "BMV"
    assert got["country"] == "MX"
    assert got["market_id"] == "mx_bmv"
    assert set(got) == _COMPANY_KEYS
    assert _parse_company_hit({})["ticker"] == ""
    assert _parse_company_hit({"bolsa_cotiza": "BMV-ALT"})["exchange"] == "BMV-ALT"


def test_a_relative_document_url_is_prefixed_with_the_bmv_base():
    """The discriminating rule: a bare `/docs/x.pdf` must become an absolute link."""
    out = _extract_documents(_hit("/docs/x.pdf"))
    assert len(out) == 1
    assert out[0]["url"] == f"{_BMV_BASE_URL}/docs/x.pdf", out[0]["url"]
    assert out[0]["url"].startswith("https://")
    absolute = _extract_documents(_hit("https://x/y.pdf", tag_en="EN"))
    assert absolute[0]["url"] == "https://x/y.pdf"


def test_the_title_markup_is_stripped():
    out = _extract_documents(_hit("/docs/x.pdf"))
    assert out[0]["title"] == "Reporte", out[0]["title"]


def test_the_tag_en_presence_wins_over_tag_es():
    out = _extract_documents(_hit("/docs/x.pdf", tag_en=""))
    assert out[0]["tag"] == "", "an empty tag_en should win (the default is key-ABSENT only)"
    out2 = _extract_documents(_hit("/docs/x.pdf", tag_en="EN"))
    assert out2[0]["tag"] == "EN"
    # the key ABSENT -> the Spanish tag is used (the only real "fallback" this is)
    absent = _extract_documents(_hit("/docs/x.pdf", tag_en=None))
    assert absent[0]["tag"] == "ES", absent[0]["tag"]


def test_a_missing_or_malformed_panel_yields_an_empty_list():
    assert _extract_documents({}) == []
    assert _extract_documents({"response": {"busquedaPanel": []}}) == []


def test_the_contract_refuses_a_body_that_returns_the_raw_relative_url():
    def unprefixed(response: dict) -> list[dict]:
        """The pre-contract shortcut: no base-URL prefixing."""
        real = _extract_documents(response)
        out = []
        for doc in real:
            copy = dict(doc)
            if copy.get("url", "").startswith(_BMV_BASE_URL):
                copy["url"] = copy["url"][len(_BMV_BASE_URL) :]
            out.append(copy)
        return out

    response = _hit("/docs/x.pdf")
    assert unprefixed(response)[0]["url"] == "/docs/x.pdf"
    try:
        DOCUMENTS_CONTRACT.check(unprefixed)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the unprefixed body.
        pass
    else:
        raise AssertionError("the clause accepted a relative URL with no prefix")
    assert not _ensures_documents((response,), {}, unprefixed(response)), (
        "the clause accepted a relative document URL"
    )
