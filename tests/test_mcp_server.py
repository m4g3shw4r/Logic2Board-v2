"""Tests for Logic2Board MCP Server.

Validates:
- Tool registration (all 18 tools registered with descriptions and schemas)
- Tool execution (each tool callable, valid fixture paths return expected schema)
- Error handling (missing files return clear error strings, no stack trace)
- stdio transport (subprocess stdio JSON-RPC handshake, tools/list, and tools/call)
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from src.mcp_server.server import (
    analyze_differential_pairs,
    analyze_net_lengths,
    create_server,
    design_info,
    export_netlist,
    fetch_and_convert_part,
    find_part_by_mpn,
    list_books,
    read_kicad_file,
    reconcile_circuit,
    run_drc,
    run_erc,
    run_freerouting,
    search_components,
    search_knowledge_base,
    validate_outline,
)

EXPECTED_TOOLS = {
    "search_knowledge_base",
    "list_books",
    "search_components",
    "find_part_by_mpn",
    "fetch_and_convert_part",
    "read_kicad_file",
    "run_drc",
    "run_erc",
    "export_netlist",
    "reconcile_circuit",
    "validate_outline",
    "analyze_net_lengths",
    "analyze_differential_pairs",
    "run_freerouting",
    "acquire_component",
    "list_library_components",
    "get_library_component",
    "design_info",
}

SYNTHETIC_PCB = "tests/fixtures/kicad/synthetic/pair.kicad_pcb"
SYNTHETIC_SCH = "tests/fixtures/kicad/synthetic/symbol.kicad_sch"


# ==============================================================================
# 1. Tool Registration Tests
# ==============================================================================


@pytest.mark.asyncio
async def test_tool_registration() -> None:
    """Verify that every expected tool is registered with description and input schema."""
    app = create_server()
    tools = await app.list_tools()
    tool_names = {t.name for t in tools}

    assert tool_names == EXPECTED_TOOLS, f"Mismatch in registered tools: {tool_names ^ EXPECTED_TOOLS}"

    for t in tools:
        assert t.description, f"Tool {t.name} is missing a description"
        assert len(t.description.strip()) > 10, f"Tool {t.name} description is too brief"
        assert t.input_schema is not None, f"Tool {t.name} is missing input_schema"
        assert t.input_schema.get("type") == "object", f"Tool {t.name} schema type must be 'object'"


# ==============================================================================
# 2. Tool Execution Tests (Direct Async Invocation)
# ==============================================================================


@pytest.mark.asyncio
async def test_design_info_execution() -> None:
    """Verify design_info returns system info and dependencies."""
    res = await design_info()
    assert isinstance(res, dict)
    assert res.get("server_version") == "0.1.0"
    assert "kicad_version" in res
    assert "freerouting_available" in res
    assert "configured_providers" in res
    assert "knowledge_base" in res
    kb = res["knowledge_base"]
    assert "books_count" in kb
    assert "chunks_count" in kb


@pytest.mark.retrieval
@pytest.mark.asyncio
async def test_list_books_execution() -> None:
    """Verify list_books returns ingested literature list."""
    res = await list_books()
    assert isinstance(res, list)
    if res and "error" not in res[0]:
        first = res[0]
        assert "id" in first
        assert "path" in first


@pytest.mark.retrieval
@pytest.mark.asyncio
async def test_search_knowledge_base_execution() -> None:
    """Verify search_knowledge_base returns semantic citations."""
    res = await search_knowledge_base("decoupling capacitor", limit=2, min_score=0.1)
    assert isinstance(res, list)
    if res and "error" not in res[0]:
        first = res[0]
        assert "book_title" in first
        assert "score" in first
        assert "text" in first


@pytest.mark.asyncio
async def test_read_kicad_file_pcb() -> None:
    """Verify read_kicad_file parses PCB layout into IR dict."""
    res = await read_kicad_file(SYNTHETIC_PCB)
    assert isinstance(res, dict)
    assert "error" not in res
    assert "board" in res
    assert "footprints" in res["board"]
    assert "layers" in res["board"]


@pytest.mark.asyncio
async def test_read_kicad_file_sch() -> None:
    """Verify read_kicad_file parses schematic into IR dict."""
    res = await read_kicad_file(SYNTHETIC_SCH)
    assert isinstance(res, dict)
    assert "error" not in res
    assert "schematic" in res


@pytest.mark.native_kicad
@pytest.mark.asyncio
async def test_run_drc_execution() -> None:
    """Verify run_drc executes KiCad DRC and returns violation report."""
    res = await run_drc(SYNTHETIC_PCB)
    assert isinstance(res, dict)
    assert "error" not in res
    assert "outcome" in res
    assert "violations_count" in res
    assert isinstance(res["violations"], list)


@pytest.mark.native_kicad
@pytest.mark.asyncio
async def test_run_erc_execution() -> None:
    """Verify run_erc executes KiCad ERC and returns schematic rules report."""
    res = await run_erc(SYNTHETIC_SCH)
    assert isinstance(res, dict)
    assert "error" not in res
    assert "outcome" in res
    assert "violations_count" in res
    assert isinstance(res["violations"], list)


@pytest.mark.native_kicad
@pytest.mark.asyncio
async def test_export_netlist_execution() -> None:
    """Verify export_netlist extracts S-expression netlist text."""
    res = await export_netlist(SYNTHETIC_SCH)
    assert isinstance(res, str)
    assert not res.startswith("Error:")
    assert "(export" in res or "(design" in res


@pytest.mark.asyncio
async def test_reconcile_circuit_execution() -> None:
    """Verify reconcile_circuit checks design integrity."""
    res = await reconcile_circuit(SYNTHETIC_PCB)
    assert isinstance(res, dict)
    assert "error" not in res
    assert "status" in res
    assert "findings" in res


@pytest.mark.asyncio
async def test_validate_outline_execution() -> None:
    """Verify validate_outline checks Edge.Cuts topology."""
    res = await validate_outline(SYNTHETIC_PCB)
    assert isinstance(res, dict)
    assert "error" not in res
    assert res.get("status") == "closed"
    assert res.get("valid") is True


@pytest.mark.asyncio
async def test_analyze_net_lengths_execution() -> None:
    """Verify analyze_net_lengths calculates copper trace lengths."""
    res = await analyze_net_lengths(SYNTHETIC_PCB)
    assert isinstance(res, dict)
    assert "error" not in res
    assert "totalLengthMm" in res or "total_length_mm" in res
    assert "nets" in res


@pytest.mark.asyncio
async def test_analyze_differential_pairs_execution() -> None:
    """Verify analyze_differential_pairs calculates length matching."""
    res = await analyze_differential_pairs(SYNTHETIC_PCB, [["DP_P", "DP_N"]], tolerance_mm=0.2)
    assert isinstance(res, list)
    assert len(res) == 1
    assert "error" not in res[0]
    assert res[0].get("status") in ("matched", "warning", "fail")


@pytest.mark.network
@pytest.mark.asyncio
async def test_search_components_execution() -> None:
    """Verify search_components queries configured distributors."""
    res = await search_components("LM317", max_results=3)
    assert isinstance(res, dict)
    assert "error" not in res
    assert "errors" in res
    # At least LCSC is configured in local environment
    if "lcsc" in res:
        assert isinstance(res["lcsc"].get("results"), list)


@pytest.mark.network
@pytest.mark.asyncio
async def test_find_part_by_mpn_execution() -> None:
    """Verify find_part_by_mpn finds and sorts candidate components."""
    res = await find_part_by_mpn("LM317")
    assert isinstance(res, list)
    if res and "error" not in res[0]:
        assert "mpn" in res[0]
        assert "stock" in res[0]


@pytest.mark.network
@pytest.mark.asyncio
async def test_fetch_and_convert_part_execution(tmp_path: Path) -> None:
    """Verify fetch_and_convert_part converts EasyEDA part to KiCad files."""
    out_dir = str(tmp_path / "converted")
    res = await fetch_and_convert_part("C25804", out_dir)
    assert isinstance(res, dict)
    assert "error" not in res or res.get("error") is None
    assert res.get("lcsc_code") == "C25804"
    assert res.get("symbol_path") is not None
    assert res.get("footprint_path") is not None
    assert Path(res["symbol_path"]).exists()
    assert Path(res["footprint_path"]).exists()


@pytest.mark.native_kicad
@pytest.mark.slow
@pytest.mark.asyncio
async def test_run_freerouting_execution(tmp_path: Path) -> None:
    """Verify run_freerouting runs Specctra pipeline in isolated staging."""
    out_pcb = str(tmp_path / "freeroute_test.kicad_pcb")
    res = await run_freerouting(SYNTHETIC_PCB, out_pcb, passes=1, timeout_seconds=30)
    assert isinstance(res, dict)
    assert "error" not in res
    assert "outputPcb" in res or "output_pcb" in res
    assert Path(out_pcb).exists()


# ==============================================================================
# 3. Error Handling Tests
# ==============================================================================


@pytest.mark.asyncio
async def test_error_handling_missing_files() -> None:
    """Verify that calling file-based tools with missing paths returns a clear error string, not a traceback."""
    missing = "tests/fixtures/nonexistent_file_12345.kicad_pcb"
    missing_sch = "tests/fixtures/nonexistent_file_12345.kicad_sch"

    tools_to_test = [
        (read_kicad_file, {"path": missing}),
        (run_drc, {"pcb_path": missing}),
        (run_erc, {"schematic_path": missing_sch}),
        (reconcile_circuit, {"circuit_path": missing}),
        (validate_outline, {"pcb_path": missing}),
        (analyze_net_lengths, {"pcb_path": missing}),
        (analyze_differential_pairs, {"pcb_path": missing, "pairs": [["P", "N"]]}),
        (run_freerouting, {"pcb_path": missing, "output_path": "tests/fixtures/out.pcb"}),
    ]

    for tool_fn, kwargs in tools_to_test:
        res = await tool_fn(**kwargs)
        if isinstance(res, list):
            assert len(res) >= 1
            err_dict = res[0]
        else:
            err_dict = res

        assert isinstance(err_dict, dict), f"Tool {tool_fn.__name__} did not return dict/list"
        assert "error" in err_dict, f"Tool {tool_fn.__name__} missing 'error' key on nonexistent file"
        err_msg = err_dict["error"]
        assert "Traceback" not in err_msg, f"Tool {tool_fn.__name__} leaked python traceback: {err_msg}"
        assert ("not exist" in err_msg.lower() or "not found" in err_msg.lower()), (
            f"Tool {tool_fn.__name__} error does not mention missing file: {err_msg}"
        )

    # export_netlist returns str
    netlist_res = await export_netlist(missing_sch)
    assert isinstance(netlist_res, str)
    assert "Error:" in netlist_res
    assert "Traceback" not in netlist_res


@pytest.mark.asyncio
async def test_error_handling_path_confinement() -> None:
    """Verify that path traversal attempts are rejected cleanly."""
    traversal_path = "../../etc/passwd"
    res = await read_kicad_file(traversal_path)
    assert isinstance(res, dict)
    assert "error" in res
    assert "Traceback" not in res["error"]
    assert "rejected" in res["error"].lower() or "escapes" in res["error"].lower() or "traversal" in res["error"].lower()


# ==============================================================================
# 4. stdio Transport Protocol Tests
# ==============================================================================


@pytest.mark.asyncio
async def test_stdio_transport_handshake_and_dispatch() -> None:
    """Spawn server as subprocess over stdio transport.

    Validates:
    - MCP initialize handshake
    - tools/list discovery (all 15 tools present)
    - tools/call execution of design_info
    """
    server_params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "src.mcp_server.server"],
    )

    async with stdio_client(server_params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            init_res = await session.initialize()
            assert init_res.server_info.name == "logic2board-mcp"

            # tools/list
            tools_res = await session.list_tools()
            discovered_names = {t.name for t in tools_res.tools}
            assert EXPECTED_TOOLS.issubset(discovered_names)

            # tools/call design_info
            call_res = await session.call_tool("design_info", {})
            assert not call_res.is_error
            assert len(call_res.content) > 0
            text_payload = call_res.content[0].text
            assert "server_version" in text_payload
            assert "kicad_version" in text_payload


def test_stdio_raw_jsonrpc_protocol() -> None:
    """Test raw line-delimited JSON-RPC 2.0 communication over subprocess stdio."""
    proc = subprocess.Popen(
        [sys.executable, "-m", "src.mcp_server"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    try:
        def send_and_receive(payload: dict[str, Any]) -> dict[str, Any]:
            proc.stdin.write(json.dumps(payload) + "\n")
            proc.stdin.flush()
            line = proc.stdout.readline()
            return json.loads(line)

        # 1. initialize
        init_req = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "test-suite", "version": "1.0"},
            },
        }
        init_resp = send_and_receive(init_req)
        assert init_resp.get("id") == 1
        assert "result" in init_resp
        assert init_resp["result"].get("serverInfo", {}).get("name") == "logic2board-mcp"

        # 2. initialized notification
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        proc.stdin.flush()

        # 3. tools/list
        list_req = {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
        list_resp = send_and_receive(list_req)
        assert list_resp.get("id") == 2
        tools_list = list_resp["result"]["tools"]
        assert len(tools_list) == 18
        tool_names = {t["name"] for t in tools_list}
        assert tool_names == EXPECTED_TOOLS

        # 4. tools/call design_info
        call_req = {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "design_info", "arguments": {}},
        }
        call_resp = send_and_receive(call_req)
        assert call_resp.get("id") == 3
        content = call_resp["result"]["content"]
        assert len(content) > 0
        parsed_info = json.loads(content[0]["text"])
        assert parsed_info.get("server_version") == "0.1.0"
        assert "freerouting_available" in parsed_info

    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
