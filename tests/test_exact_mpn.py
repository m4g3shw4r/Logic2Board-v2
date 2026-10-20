"""Offline regressions for exact lookup and direct callers using synthetic offers."""

import importlib
import json
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from src.sourcing.aggregator import PartAggregator
from src.sourcing.base import SourcingError
from src.sourcing.types import PartCandidate, PartSearchQuery, PartSearchResult
from tests.test_sourcing_aggregator import MockProvider


def offer(**changes):
    """Build synthetic catalog data, without claiming manufacturer evidence."""
    fields = dict(provider="lcsc", provider_part_id="C123", mpn="LM358", manufacturer="Synthetic Maker",
                  package_code="SOIC-8", package_pin_count=8, stock=100, minimum_order_qty=5,
                  price_breaks=[dict(quantity=5, unit_price_usd=0.5), dict(quantity=50, unit_price_usd=0.3)],
                  datasheet_url="https://example.invalid/lm358.pdf", lifecycle_status="active",
                  parameters={"test": "synthetic"}, is_jlcpcb_basic=True, catalog_note="retained")
    return PartCandidate(**(fields | changes))


def aggregator_for(*rows):
    """Use only mocked providers, including their configuration boundary."""
    names = dict.fromkeys(row.provider for row in rows)
    return PartAggregator([MockProvider(name, candidates=[r for r in rows if r.provider == name]) for name in names])


@pytest.mark.parametrize("requested_mpn", [None, 42, b"LM358", [], "", " \t\r\n"])
def test_invalid_request_never_searches(requested_mpn):
    agg = PartAggregator([])
    agg.search_all = Mock(return_value={})
    with pytest.raises(ValueError, match="MPN.*non-empty string"):
        agg.find_part_by_mpn(requested_mpn)
    agg.search_all.assert_not_called()


@pytest.mark.parametrize(("requested_mpn", "candidate", "matches"), [
    (" LM358 ", "lm358", True), ("lm358", "  LM358\t", True),
    ("LM358", "NE555", False), ("LM358", "LM358A", False),
    ("LM358A", "LM358B", False), ("LM-358", "LM358", False),
    ("LM/358", "LM358", False), ("LM 358", "LM358", False),
    ("LM 358", "LM  358", False), ("LM358", "XLM358", False),
    ("LM358", "ＬＭ358", False), ("K358", "K358", False),
    ("SS358", "ß358", False), ("é358", "É358", False),
    ("µ358", "μ358", False), ("LM358", "", False),
])
def test_conservative_mpn_comparison(requested_mpn, candidate, matches):
    row = offer(mpn=candidate)
    results = aggregator_for(row).find_part_by_mpn(requested_mpn)
    assert results == ([row] if matches else [])
    if matches:
        assert results[0] is row
        assert results[0].mpn == candidate


def test_offers_keep_complete_metadata_and_stable_stock_order():
    rows = [offer(provider="a", provider_part_id="a-low", stock=10),
            offer(provider="a", provider_part_id="a-tie", stock=200, manufacturer="Other Maker"),
            offer(provider="b", provider_part_id="b-tie", stock=200, package_code="DIP-8"),
            offer(provider="b", provider_part_id="b-unknown", stock=100, manufacturer="", package_code="", package_pin_count=None,
                  minimum_order_qty=50, datasheet_url=None, lifecycle_status=None,
                  price_breaks=[dict(quantity=50, unit_price_usd=1.2)], is_jlcpcb_basic=None)]
    snapshots = [r.model_dump() for r in rows]
    results = aggregator_for(*rows).find_part_by_mpn("LM358")
    expected = [rows[1], rows[2], rows[3], rows[0]]
    assert [r.model_dump() for r in results] == [r.model_dump() for r in expected]
    assert all(actual is wanted for actual, wanted in zip(results, expected, strict=True))
    assert [r.model_dump() for r in rows] == snapshots


def test_compatible_supplier_offers_are_not_merged():
    rows = [offer(), offer(provider="mouser", provider_part_id="M123", stock=300,
                           minimum_order_qty=1, price_breaks=[dict(quantity=1, unit_price_usd=2.0)],
                           datasheet_url="https://example.invalid/other-offer.pdf")]
    assert aggregator_for(*rows).find_part_by_mpn("LM358") == rows[::-1]


def test_provider_failure_retains_diagnostics_and_keyword_search_stays_broad():
    exact, nearby = offer(), offer(mpn="LM358A", provider_part_id="C456")
    agg = aggregator_for(exact, nearby)
    agg.providers["broken"] = MockProvider("broken", error_to_raise=RuntimeError("synthetic outage"))
    assert agg.find_part_by_mpn("LM358") == [exact]
    assert agg.last_errors == {"broken": "synthetic outage"}
    broad = agg.search_all(PartSearchQuery(keywords="LM358"))
    assert broad["lcsc"].results == [exact, nearby]
    assert broad.errors == {"broken": "synthetic outage"}


@pytest.mark.parametrize("module", ["src.sourcing.aggregator", "src.sourcing"])
def test_public_lookup_contract(module, monkeypatch):
    aggregator_module = importlib.import_module("src.sourcing.aggregator")
    rows = [offer(), offer(provider="mouser", provider_part_id="M123"), offer(mpn="NE555")]
    getter = Mock(return_value=aggregator_for(*rows))
    monkeypatch.setattr(aggregator_module, "get_default_aggregator", getter)
    lookup = getattr(importlib.import_module(module), "find_part_by_mpn")
    assert lookup("lm358") == rows[:2]
    getter.reset_mock()
    with pytest.raises(ValueError, match="MPN.*non-empty string"):
        lookup(None)
    getter.assert_not_called()


def test_cli_exact_json_preserves_offers(monkeypatch, capsys):
    from src.cli import _legacy_main as cli
    rows = [offer(), offer(provider="mouser", provider_part_id="M123"), offer(mpn="NE555")]
    monkeypatch.setattr(cli, "PartAggregator", lambda: aggregator_for(*rows))
    cli.cmd_source(SimpleNamespace(keywords="LM358", provider=None, min_stock=0, limit=10, json=True))
    assert json.loads(capsys.readouterr().out) == [r.model_dump(mode="json") for r in rows[:2]]


def test_cli_invalid_input_uses_existing_error_exit(monkeypatch, capsys):
    import sys

    from src.cli import _legacy_main as cli
    agg = PartAggregator([])
    agg.search_all = Mock(return_value={})
    monkeypatch.setattr(cli, "PartAggregator", lambda: agg)
    monkeypatch.setattr(sys, "argv", ["l2b", "source", ""])
    with pytest.raises(SystemExit) as error:
        cli.main()
    assert error.value.code == 2
    assert "MPN must be a non-empty string" in capsys.readouterr().err
    agg.search_all.assert_not_called()


@pytest.mark.asyncio
async def test_mcp_exact_json_and_invalid_input(monkeypatch):
    server = importlib.import_module("src.mcp_server.server")
    rows = [offer(), offer(provider="mouser", provider_part_id="M123"), offer(mpn="NE555")]
    agg = aggregator_for(*rows)
    monkeypatch.setattr(server, "PartAggregator", lambda: agg)
    assert await server.find_part_by_mpn("LM358") == [r.model_dump(mode="json") for r in rows[:2]]
    agg.search_all = Mock(return_value={})
    assert await server.find_part_by_mpn(" ") == [{"error": "MPN must be a non-empty string"}]
    agg.search_all.assert_not_called()


@pytest.fixture
def bom_board(monkeypatch, tmp_path):
    from src.bom import generator
    footprint = SimpleNamespace(reference=SimpleNamespace(value="U1"), value=SimpleNamespace(value="opamp"),
                                library_id=SimpleNamespace(value="Package_SO:SOIC-8"))
    monkeypatch.setattr(generator, "read_file", lambda _: SimpleNamespace(board=SimpleNamespace(footprints=[footprint])))
    monkeypatch.setattr(generator, "get_footprint_properties", lambda _: {"U1": {"mpn": "LM358"}})
    return generator, tmp_path / "synthetic.kicad_pcb"


@pytest.mark.parametrize("strict", [False, True])
@pytest.mark.parametrize("returned", [[], [offer(mpn="LM358A")]])
def test_bom_explicit_mpn_remains_unresolved(bom_board, monkeypatch, strict, returned):
    generator, board = bom_board
    monkeypatch.setattr(generator, "find_part_by_mpn", lambda _: returned)
    fallback = Mock(return_value=offer(mpn="NE555"))
    monkeypatch.setattr(generator, "select_best_part", fallback)
    report = generator.generate_bom(board, strict=strict)
    assert report.missing == ["U1"]
    line = report.line_items[0]
    assert line.mpn == "LM358"
    assert line.provider is None and line.provider_part_id is None
    assert line.unit_price_usd is None and line.datasheet_url is None
    assert any("No exact MPN match for LM358" in n for n in line.notes)
    fallback.assert_not_called()


def test_bom_without_mpn_keeps_keyword_suggestion(bom_board, monkeypatch):
    generator, board = bom_board
    monkeypatch.setattr(generator, "get_footprint_properties", lambda _: {})
    monkeypatch.setattr(generator, "select_best_part", Mock(return_value=offer()))
    report = generator.generate_bom(board)
    assert report.line_items[0].mpn == "LM358"
    assert "MPN inferred" in report.line_items[0].notes[0]


@pytest.mark.parametrize("change", [dict(manufacturer="Other Maker"), dict(package_code="DIP-8"),
                                     dict(package_pin_count=9), dict(manufacturer=""), dict(package_code=""),
                                     dict(package_pin_count=None)])
def test_ambiguous_acquisition_stops_before_assets(change, monkeypatch, tmp_path):
    acquire = importlib.import_module("src.library.acquire")
    rows = [offer(), offer(provider="mouser", provider_part_id="M123", **change)]
    monkeypatch.setattr(acquire, "find_part_by_mpn", lambda _: rows)
    boundaries = ["_resolve_lcsc_code", "acquire_datasheet", "extract_datasheet_data", "generate_symbol", "generate_footprint"]
    spies = [Mock(side_effect=AssertionError(f"Forbidden boundary reached: {name}")) for name in boundaries]
    for name, spy in zip(boundaries, spies, strict=True):
        monkeypatch.setattr(acquire, name, spy)
    with pytest.raises(SourcingError, match="[Aa]mbiguous.*LM358"):
        acquire.acquire_component("LM358", tmp_path, force=True)
    for spy in spies:
        spy.assert_not_called()
    assert not list(tmp_path.rglob("*.pdf"))
    assert not list(tmp_path.rglob("*.kicad*"))


def test_compatible_acquisition_prefers_lcsc(monkeypatch, tmp_path):
    acquire = importlib.import_module("src.library.acquire")
    rows = [offer(provider="mouser", provider_part_id="M123", stock=1000), offer()]
    monkeypatch.setattr(acquire, "find_part_by_mpn", lambda _: rows)
    datasheet = Mock(return_value=None)
    monkeypatch.setattr(acquire, "acquire_datasheet", datasheet)
    monkeypatch.setattr(acquire, "generate_symbol", Mock(return_value=(None, "skeleton")))
    monkeypatch.setattr(acquire, "generate_footprint", Mock(return_value=(None, "skeleton")))
    monkeypatch.setattr("src.sourcing.easyeda.fetch_easyeda_component", Mock(side_effect=RuntimeError("synthetic unavailable")))
    entry = acquire.acquire_component(" lm358 ", tmp_path, force=True, no_easyeda=True)
    assert (entry.mpn, entry.manufacturer, entry.package, entry.lcsc_code) == ("LM358", "Synthetic Maker", "SOIC-8", "C123")
    assert datasheet.call_args.args[:3] == ("LM358", tmp_path, "C123")


@pytest.mark.parametrize("row", [offer(mpn="NE555"), offer(manufacturer="Other Maker"), offer(package_code="DIP-8"),
                                 offer(package_pin_count=None)])
def test_lcsc_resolution_cannot_change_selected_identity(row, monkeypatch):
    acquire = importlib.import_module("src.library.acquire")
    chosen = offer(provider="mouser", provider_part_id="M123")
    client = Mock()
    client.search.return_value = PartSearchResult(provider="lcsc", results=[row])
    monkeypatch.setattr(acquire, "LcscClient", lambda: client)
    if row.mpn == "NE555":
        assert acquire._resolve_lcsc_code("LM358", chosen) is None
    else:
        with pytest.raises(SourcingError, match="[Aa]mbiguous.*LM358"):
            acquire._resolve_lcsc_code("LM358", chosen)


@pytest.fixture
def datasheet_boundaries(monkeypatch):
    module = importlib.import_module("src.library.datasheet")
    lookup = Mock(return_value=[])
    lcsc = Mock()
    lcsc.get_part.return_value = None
    client = Mock()
    client.__enter__ = Mock(return_value=client)
    client.__exit__ = Mock(return_value=False)
    client.get.return_value = httpx.Response(200, content=b"%PDF-1.4 synthetic", request=httpx.Request("GET", "https://example.invalid/test"))
    http = Mock(return_value=client)
    monkeypatch.setattr(module, "find_part_by_mpn", lookup)
    monkeypatch.setattr(module, "LcscClient", lambda: lcsc)
    monkeypatch.setattr(module.httpx, "Client", http)
    return module, lookup, lcsc, http, client


@pytest.mark.parametrize("source", ["lookup", "supplier-code"])
def test_datasheet_rejects_wrong_mpn(source, datasheet_boundaries, tmp_path):
    module, lookup, lcsc, http, _ = datasheet_boundaries
    if source == "lookup":
        lookup.return_value = [offer(mpn="NE555")]
    else:
        lcsc.get_part.return_value = offer(mpn="NE555")
    assert module.acquire_datasheet("LM358", tmp_path, lcsc_code="C123") is None
    http.assert_not_called()
    assert not list(tmp_path.rglob("*.pdf"))


@pytest.mark.parametrize("source", ["lookup", "supplier-code"])
def test_datasheet_rejects_conflicting_identity(source, datasheet_boundaries, tmp_path):
    module, lookup, lcsc, http, _ = datasheet_boundaries
    lookup.return_value = [offer()]
    conflicting = offer(provider="mouser", provider_part_id="M123", manufacturer="Other Maker")
    if source == "lookup":
        lookup.return_value.append(conflicting)
    else:
        lcsc.get_part.return_value = conflicting
    assert module.acquire_datasheet("LM358", tmp_path, lcsc_code="C123") is None
    http.assert_not_called()


def test_datasheet_compatible_offers_keep_url_preference(datasheet_boundaries, tmp_path):
    module, lookup, lcsc, _, client = datasheet_boundaries
    lcsc.get_part.return_value = offer()
    lookup.return_value = [offer(provider="mouser", provider_part_id="M123", datasheet_url="https://example.invalid/second.pdf")]
    path = module.acquire_datasheet(" lm358 ", tmp_path, lcsc_code="C123")
    assert path is not None and path.read_bytes() == b"%PDF-1.4 synthetic"
    client.get.assert_called_once_with("https://example.invalid/lm358.pdf")


def test_existing_datasheet_preserved_without_lookup(datasheet_boundaries, tmp_path):
    module, lookup, lcsc, http, _ = datasheet_boundaries
    (tmp_path / "datasheets").mkdir()
    path = tmp_path / "datasheets/LM358.pdf"
    path.write_bytes(b"user supplied document, not verified")
    assert module.acquire_datasheet("LM358", tmp_path) == path
    assert path.read_bytes() == b"user supplied document, not verified"
    lookup.assert_not_called()
    lcsc.get_part.assert_not_called()
    http.assert_not_called()


def test_bom_conflicting_identities_remain_unresolved(bom_board, monkeypatch):
    generator, board = bom_board
    monkeypatch.setattr(generator, "find_part_by_mpn", lambda _: [offer(), offer(manufacturer="Other Maker")])
    fallback = Mock()
    monkeypatch.setattr(generator, "select_best_part", fallback)
    report = generator.generate_bom(board, strict=True)
    assert report.missing == ["U1"]
    assert report.line_items[0].mpn == "LM358"
    assert report.line_items[0].provider is None
    assert any("Ambiguous sourcing identity" in note for note in report.line_items[0].notes)
    fallback.assert_not_called()


def test_bom_ranks_compatible_exact_offers(bom_board, monkeypatch):
    generator, board = bom_board
    rows = [offer(provider="mouser", provider_part_id="M123", stock=2000, is_jlcpcb_basic=False), offer(mpn=" lm358 ")]
    monkeypatch.setattr(generator, "find_part_by_mpn", lambda _: rows)
    report = generator.generate_bom(board)
    assert report.missing == []
    assert report.line_items[0].provider_part_id == "C123"
    assert report.line_items[0].mpn == " lm358 "


@pytest.mark.parametrize("change", [dict(manufacturer=""), dict(package_code="")])
def test_single_incomplete_identity_cannot_be_acquired(change, monkeypatch, tmp_path):
    acquire = importlib.import_module("src.library.acquire")
    monkeypatch.setattr(acquire, "find_part_by_mpn", lambda _: [offer(**change)])
    download = Mock(side_effect=AssertionError("Incomplete identity reached downloader"))
    monkeypatch.setattr(acquire, "acquire_datasheet", download)
    with pytest.raises(SourcingError, match="Ambiguous sourcing identity"):
        acquire.acquire_component("LM358", tmp_path, force=True)
    download.assert_not_called()


def test_lcsc_resolution_accepts_compatible_exact_offer(monkeypatch):
    acquire = importlib.import_module("src.library.acquire")
    client = Mock()
    client.search.return_value = PartSearchResult(provider="lcsc", results=[offer(mpn=" lm358 ")])
    monkeypatch.setattr(acquire, "LcscClient", lambda: client)
    assert acquire._resolve_lcsc_code("LM358", offer(provider="mouser", provider_part_id="M123")) == "C123"


def test_lcsc_resolution_rejects_mismatched_selected_mpn(monkeypatch):
    acquire = importlib.import_module("src.library.acquire")
    factory = Mock(side_effect=AssertionError("Wrong MPN reached provider"))
    monkeypatch.setattr(acquire, "LcscClient", factory)
    assert acquire._resolve_lcsc_code("LM358", offer(mpn="NE555")) is None
    factory.assert_not_called()


def test_acquisition_requery_conflict_stops_asset_generation(datasheet_boundaries, monkeypatch, tmp_path):
    module, lookup, lcsc, http, _ = datasheet_boundaries
    acquire = importlib.import_module("src.library.acquire")
    chosen = offer()
    monkeypatch.setattr(acquire, "find_part_by_mpn", lambda _: [chosen])
    lookup.return_value = [offer(manufacturer="Other Maker")]
    lcsc.get_part.return_value = chosen
    symbol = Mock(side_effect=AssertionError("Ambiguous requery reached symbol generation"))
    footprint = Mock(side_effect=AssertionError("Ambiguous requery reached footprint generation"))
    monkeypatch.setattr(acquire, "generate_symbol", symbol)
    monkeypatch.setattr(acquire, "generate_footprint", footprint)
    with pytest.raises(SourcingError, match="Ambiguous sourcing identity"):
        acquire.acquire_component("LM358", tmp_path, force=True)
    symbol.assert_not_called()
    footprint.assert_not_called()
    http.assert_not_called()


def test_datasheet_requery_must_agree_with_selected_identity(datasheet_boundaries, tmp_path):
    module, lookup, _, http, _ = datasheet_boundaries
    lookup.return_value = [offer(manufacturer="Other Maker")]
    with pytest.raises(SourcingError, match="Ambiguous sourcing identity"):
        module.acquire_datasheet("LM358", tmp_path, expected_candidate=offer())
    http.assert_not_called()


def test_datasheet_wrong_selected_mpn_is_rejected(datasheet_boundaries, tmp_path):
    module, lookup, _, http, _ = datasheet_boundaries
    lookup.return_value = [offer()]
    with pytest.raises(SourcingError, match="Selected candidate MPN does not match LM358"):
        module.acquire_datasheet("LM358", tmp_path, expected_candidate=offer(mpn="NE555"))
    http.assert_not_called()


def test_cli_exact_text_exposes_identity(monkeypatch, capsys):
    from src.cli import _legacy_main as cli
    monkeypatch.setattr(cli, "PartAggregator", lambda: aggregator_for(offer()))
    cli.cmd_source(SimpleNamespace(keywords="LM358", provider=None, min_stock=0, limit=10, json=False))
    output = capsys.readouterr().out
    assert all(value in output for value in ["LM358", "Synthetic Maker", "C123", "SOIC-8", "Pins: 8"])


def test_cli_provider_keyword_search_stays_broad(monkeypatch, capsys):
    from src.cli import _legacy_main as cli
    rows = [offer(), offer(mpn="NE555")]
    monkeypatch.setattr(cli, "PartAggregator", lambda: aggregator_for(*rows))
    cli.cmd_source(SimpleNamespace(keywords="LM358", provider="lcsc", min_stock=0, limit=10, json=True))
    assert [r["mpn"] for r in json.loads(capsys.readouterr().out)["lcsc"]["results"]] == ["LM358", "NE555"]
