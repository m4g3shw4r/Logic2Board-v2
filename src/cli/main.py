"""
Logic2Board Command-Line Interface.
"""
import argparse
import dataclasses
import json
import logging
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
os.environ["TRANSFORMERS_VERBOSITY"] = "error"


# Silence HTTPX/transformers warnings to stderr
import warnings

from src.core.transactions import path_policy
from src.kicad.cli import export_schematic_netlist, run_pcb_drc, run_schematic_erc
from src.kicad.reader import read_file
from src.knowledge.search import list_books, search
from src.routing.freerouting import FreeroutingOptions, discover_freerouting_jar
from src.routing.specctra import roundtrip_routing
from src.routing.trace_geometry import (
    analyze_differential_pairs as analyze_diff_pairs_engine,
)
from src.routing.trace_geometry import (
    analyze_net_lengths as analyze_net_lengths_engine,
)
from src.sourcing.aggregator import PartAggregator
from src.sourcing.aggregator import fetch_and_convert_part as fetch_convert_engine
from src.sourcing.types import PartSearchQuery
from src.verification.geometry import validate_outline as validate_outline_engine
from src.verification.reconcile import reconcile as reconcile_engine

warnings.filterwarnings("ignore")
logging.getLogger("httpx").setLevel(logging.ERROR)

def _make_json_serializable(obj: Any) -> Any:
    if obj is None or isinstance(obj, (int, float, str, bool)):
        return obj
    if isinstance(obj, Path):
        return str(obj)
    if hasattr(obj, "model_dump"):
        return obj.model_dump(mode="json")
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {k: _make_json_serializable(v) for k, v in dataclasses.asdict(obj).items()}
    if isinstance(obj, dict):
        return {str(k): _make_json_serializable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [_make_json_serializable(item) for item in obj]
    return str(obj)

def _print_json(data: Any):
    print(json.dumps(_make_json_serializable(data)))


def cmd_lookup(args):
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: Database not found at {args.db}", file=sys.stderr)
        sys.exit(1)
    
    hits = search(query=args.query, db_path=db_path, limit=args.limit, min_score=args.min_score)
    if args.json:
        _print_json(hits)
        return

    for i, h in enumerate(hits, 1):
        score = getattr(h, "score", 0.0)
        book = getattr(h, "book_title", "Unknown")
        page = getattr(h, "page_number", "?")
        text = getattr(h, "text", "")
        if not getattr(args, "full", False) and len(text) > 200:
            text = text[:197] + "..."
        print(f"[{i}] {book}, p.{page} (score={score:.3f})")
        print(f"    {text.strip()}\n")

def cmd_books(args):
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"Error: Database not found at {args.db}", file=sys.stderr)
        sys.exit(1)
        
    books = list_books(db_path=db_path)
    
    if args.json:
        _print_json(books)
        return
        
    print(f"{'Title':<40} | {'Author':<20} | {'Pages':<5} | {'Chunks':<6} | {'Ingested Date'}")
    print("-" * 100)
    for b in books:
        title = (getattr(b, "title", None) or "")[:39]
        author = (getattr(b, "author", None) or "")[:19]
        pages = str(getattr(b, "total_pages", None) or "")
        chunks = str(getattr(b, "total_chunks", None) or "")
        date = getattr(b, "ingested_at", None) or ""
        print(f"{title:<40} | {author:<20} | {pages:<5} | {chunks:<6} | {date}")

def cmd_source(args):
    aggregator = PartAggregator()
    keywords = args.keywords
    is_mpn = " " not in keywords and any(c.isdigit() for c in keywords)
    
    if is_mpn and not args.provider:
        candidates = aggregator.find_part_by_mpn(keywords)
        candidates = [c for c in candidates if c.stock >= args.min_stock]
        candidates = candidates[:args.limit]
        
        if args.json:
            _print_json(candidates)
            return
            
        providers = {}
        for c in candidates:
            providers.setdefault(c.provider, []).append(c)
            
        for prov, parts in providers.items():
            print(f"--- Provider: {prov.upper()} ---")
            for c in parts:
                prefix = "* " if getattr(c, "is_jlcpcb_basic", False) else "  "
                price_breaks = getattr(c, "price_breaks", [])
                price_str = f"from ${price_breaks[0].unit_price_usd:.3f}" if price_breaks else "-"
                pack = getattr(c, "package_code", None) or "-"
                print(f"{prefix}{c.mpn:<20} | Stock: {c.stock:<8} | Pkg: {pack:<12} | {price_str}")
        return

    query = PartSearchQuery(
        keywords=keywords,
        max_results=args.limit,
        min_stock=args.min_stock,
    )
    results = aggregator.search_all(query)
    
    out_dict = {}
    for name, r in results.items():
        if args.provider and name.lower() != args.provider.lower():
            continue
        out_dict[name] = _make_json_serializable(r)
        
    if args.json:
        _print_json(out_dict)
        return
        
    for name, r in results.items():
        if args.provider and name.lower() != args.provider.lower():
            continue
        print(f"--- Provider: {name.upper()} ---")
        for c in getattr(r, "results", []):
            prefix = "* " if getattr(c, "is_jlcpcb_basic", False) else "  "
            mpn = getattr(c, "mpn", "")
            stock = getattr(c, "stock", 0)
            pack = getattr(c, "package_code", None) or "-"
            pb = getattr(c, "price_breaks", [])
            price_str = f"from ${pb[0].unit_price_usd:.3f}" if pb else "-"
            print(f"{prefix}{mpn:<20} | Stock: {stock:<8} | Pkg: {pack:<12} | {price_str}")
        print()

def cmd_convert(args):
    target_dir = path_policy(args.out, must_exist=False)
    target_dir.mkdir(parents=True, exist_ok=True)
    (target_dir / "symbols").mkdir(exist_ok=True)
    (target_dir / "footprints").mkdir(exist_ok=True)
    
    converted = fetch_convert_engine(lcsc_code=args.lcsc_code, output_dir=target_dir)
    
    if args.json:
        _print_json(converted)
        return
        
    print(f"Symbol: {getattr(converted, 'symbol_path', '')}")
    print(f"Footprint: {getattr(converted, 'footprint_path', '')}")
    warnings = getattr(converted, 'warnings', [])
    if warnings:
        print("Warnings:")
        for w in warnings:
            print(f" - {w}")

def cmd_drc(args):
    try:
        target_path = path_policy(args.pcb_path, must_exist=True)
    except FileNotFoundError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
        
    res = run_pcb_drc(target_path)
    violations = getattr(res, 'violations', [])
    has_errors = any(v.get('severity', 'warning') == 'error' for v in violations)
    
    if args.json:
        _print_json(res)
        sys.exit(1 if has_errors else 0)
        
    print(f"{len(violations)} violations")
    for v in violations:
        sev = v.get('severity', 'warning')
        desc = v.get('description', '') or v.get('message', '')
        vtype = v.get('type', '')
        print(f"[{sev.upper()}] {vtype}: {desc}")
        
    sys.exit(1 if has_errors else 0)

def cmd_erc(args):
    try:
        target_path = path_policy(args.sch_path, must_exist=True)
    except FileNotFoundError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
        
    res = run_schematic_erc(target_path)
    violations = getattr(res, 'violations', [])
    has_errors = any(v.get('severity', 'warning') == 'error' for v in violations)
    
    if args.json:
        _print_json(res)
        sys.exit(1 if has_errors else 0)
        
    print(f"{len(violations)} violations")
    for v in violations:
        sev = v.get('severity', 'warning')
        desc = v.get('description', '') or v.get('message', '')
        vtype = v.get('type', '')
        print(f"[{sev.upper()}] {vtype}: {desc}")
        
    sys.exit(1 if has_errors else 0)

def cmd_netlist(args):
    try:
        target_path = path_policy(args.sch_path, must_exist=True)
    except FileNotFoundError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
        
    out = export_schematic_netlist(target_path)
    if args.output:
        Path(args.output).write_text(out)
    else:
        print(out)

def cmd_reconcile(args):
    try:
        target_path = path_policy(args.circuit_path, must_exist=True)
    except FileNotFoundError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
        
    circuit = read_file(target_path)
    res = reconcile_engine(circuit)
    status = getattr(res, 'status', 'fail')
    
    if args.json:
        _print_json(res)
        sys.exit(1 if status == 'fail' else 0)
        
    print(f"status: {status}")
    findings = getattr(res, 'findings', [])
    for f in findings:
        print(f"- {f}")
        
    sys.exit(1 if status == 'fail' else 0)

def cmd_outline(args):
    try:
        target_path = path_policy(args.pcb_path, must_exist=True)
    except FileNotFoundError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
        
    circuit = read_file(target_path)
    res = validate_outline_engine(circuit)
    status = getattr(res, 'status', 'unknown')
    
    if args.json:
        _print_json(res)
        sys.exit(0)
        
    print(f"status: {status}")

def cmd_traces(args):
    try:
        target_path = path_policy(args.pcb_path, must_exist=True)
    except FileNotFoundError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
        
    res = analyze_net_lengths_engine(target_path)
    
    if args.json:
        _print_json(res)
        return
        
    tot = getattr(res, 'total_length_mm', 0.0)
    print(f"Total Length: {tot:.3f} mm")
    nets = getattr(res, 'nets', {})
    for net, info in nets.items():
        length = getattr(info, 'length_mm', 0.0)
        segs = getattr(info, 'segment_count', 0)
        vias = getattr(info, 'via_count', 0)
        print(f"Net: {net}")
        print(f"  Length: {length:.3f} mm, Segments: {segs}, Vias: {vias}")
        layer_len = getattr(info, 'layer_lengths', {})
        for layer, l_len in layer_len.items():
            print(f"    Layer {layer}: {l_len:.3f} mm")

def cmd_diff_pairs(args):
    try:
        target_path = path_policy(args.pcb_path, must_exist=True)
    except FileNotFoundError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
        
    tuple_pairs = [(args.pos, args.neg)]
    res = analyze_diff_pairs_engine(target_path, tuple_pairs, tolerance_mm=args.tolerance)
    
    if args.json:
        _print_json(res)
        return
        
    for r in res:
        pos_len = getattr(r, 'positive_length_mm', 0.0)
        neg_len = getattr(r, 'negative_length_mm', 0.0)
        skew = getattr(r, 'skew_mm', 0.0)
        match = getattr(r, 'match_status', False)
        print(f"Pair: {getattr(r, 'positive_net', '')} / {getattr(r, 'negative_net', '')}")
        print(f"  Pos Length: {pos_len:.3f} mm")
        print(f"  Neg Length: {neg_len:.3f} mm")
        print(f"  Skew: {skew:.3f} mm")
        print(f"  Match Status: {'PASS' if match else 'FAIL'}")

def cmd_autoroute(args):
    try:
        src_path = path_policy(args.pcb_path, must_exist=True)
    except FileNotFoundError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
        
    dst = args.output
    if not dst:
        dst = str(src_path.with_name(f"{src_path.stem}-routed{src_path.suffix}"))
    dst_path = path_policy(dst, must_exist=False)
    
    res = roundtrip_routing(
        pcb_path=src_path,
        output_path=dst_path,
        options=FreeroutingOptions(passes=args.passes, timeout_seconds=args.timeout),
    )
    
    # "Human output: success flag, tracks count, duration, DRC result"
    print(f"Success: {getattr(res, 'success', False)}")
    if getattr(res, 'routed_tracks', None) is not None:
        print(f"Routed Tracks: {res.routed_tracks}")
    if getattr(res, 'duration_seconds', None) is not None:
        print(f"Duration: {res.duration_seconds:.2f}s")
    
    drc = getattr(res, 'drc_result', None)
    if drc:
        v_count = len(getattr(drc, 'violations', []))
        print(f"DRC Result: {getattr(drc, 'outcome', 'unknown')} ({v_count} violations)")

def cmd_info(args):
    # KiCad version
    kicad_ver = "unknown"
    cli_bin = shutil.which("kicad-cli") or "/usr/bin/kicad-cli"
    if Path(cli_bin).exists():
        try:
            proc = subprocess.run([cli_bin, "--version"], capture_output=True, text=True, check=False)
            kicad_ver = proc.stdout.strip()
        except Exception:
            pass

    # Freerouting
    fr_available = False
    fr_path: str | None = None
    try:
        jar = discover_freerouting_jar()
        fr_available = True
        fr_path = str(jar)
    except Exception:
        pass

    # Sourcing providers
    try:
        aggregator = PartAggregator()
        configured_providers = list(aggregator.get_configured_providers().keys())
    except Exception:
        configured_providers = []

    # Knowledge base
    kb_stats: dict[str, Any] = {"books_count": 0, "chunks_count": 0, "database_path": "data/knowledge.db"}
    db_path = Path("data/knowledge.db")
    if db_path.exists():
        try:
            conn = sqlite3.connect(str(db_path))
            b_count = conn.execute("SELECT COUNT(*) FROM books").fetchone()[0]
            c_count = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
            conn.close()
            kb_stats["books_count"] = b_count
            kb_stats["chunks_count"] = c_count
        except Exception:
            pass

    info_dict = {
        "server_version": "0.1.0",
        "kicad_version": kicad_ver,
        "freerouting_available": fr_available,
        "freerouting_path": fr_path,
        "configured_providers": configured_providers,
        "knowledge_base": kb_stats,
    }
    
    if getattr(args, 'json', False):
        _print_json(info_dict)
        return
        
    print(f"Server Version: {info_dict['server_version']}")
    print(f"KiCad Version: {info_dict['kicad_version']}")
    print(f"Freerouting Available: {info_dict['freerouting_available']}")
    if info_dict['freerouting_path']:
        print(f"Freerouting Path: {info_dict['freerouting_path']}")
    print(f"Configured Providers: {', '.join(info_dict['configured_providers'])}")
    print("Knowledge Base:")
    print(f"  Books Count: {info_dict['knowledge_base']['books_count']}")
    print(f"  Chunks Count: {info_dict['knowledge_base']['chunks_count']}")
    print(f"  Database Path: {info_dict['knowledge_base']['database_path']}")

def cmd_read(args):
    try:
        target_path = path_policy(args.pcb_path, must_exist=True)
    except FileNotFoundError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
        
    circuit = read_file(target_path)
    
    if args.json:
        _print_json(circuit)
        return
        
    # "Human output: source format, board nets count, footprints count, tracks count, schematic symbols count"
    fmt = circuit.sources[0].format if getattr(circuit, 'sources', None) else "unknown"
    if fmt == "unknown":
        fmt = target_path.suffix.lstrip('.') or "unknown"
    print(f"Source Format: {fmt}")
    if hasattr(circuit, 'board') and circuit.board:
        b = circuit.board
        print(f"Board Nets: {len(getattr(b, 'nets', []))}")
        print(f"Footprints: {len(getattr(b, 'footprints', []))}")
        print(f"Tracks: {len(getattr(b, 'tracks', []))}")
    if hasattr(circuit, 'schematic') and circuit.schematic:
        s = circuit.schematic
        print(f"Schematic Symbols: {len(getattr(s, 'symbols', []))}")

def main():
    parser = argparse.ArgumentParser(description="Logic2Board CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    # lookup
    p_lookup = subparsers.add_parser("lookup", help="Search knowledge base")
    p_lookup.add_argument("query", help="Query string")
    p_lookup.add_argument("--limit", type=int, default=5, help="Result limit")
    p_lookup.add_argument("--min-score", type=float, default=0.4, help="Minimum score")
    p_lookup.add_argument("--db", default="data/knowledge.db", help="Database path")
    p_lookup.add_argument("--json", action="store_true", help="JSON output")
    p_lookup.add_argument("--full", action="store_true", help="Show full text")
    p_lookup.set_defaults(func=cmd_lookup)

    # books
    p_books = subparsers.add_parser("books", help="List knowledge base books")
    p_books.add_argument("--db", default="data/knowledge.db", help="Database path")
    p_books.add_argument("--json", action="store_true", help="JSON output")
    p_books.set_defaults(func=cmd_books)

    # source
    p_source = subparsers.add_parser("source", help="Search component distributors")
    p_source.add_argument("keywords", help="Search keywords or MPN")
    p_source.add_argument("--limit", type=int, default=10, help="Result limit per provider")
    p_source.add_argument("--min-stock", type=int, default=0, help="Minimum stock")
    p_source.add_argument("--provider", help="Filter by provider name")
    p_source.add_argument("--json", action="store_true", help="JSON output")
    p_source.set_defaults(func=cmd_source)

    # convert
    p_convert = subparsers.add_parser("convert", help="Convert EasyEDA part")
    p_convert.add_argument("lcsc_code", help="LCSC part number")
    p_convert.add_argument("--out", required=True, help="Output directory")
    p_convert.add_argument("--json", action="store_true", help="JSON output")
    p_convert.set_defaults(func=cmd_convert)

    # drc
    p_drc = subparsers.add_parser("drc", help="Run DRC")
    p_drc.add_argument("pcb_path", help="PCB file path")
    p_drc.add_argument("--json", action="store_true", help="JSON output")
    p_drc.set_defaults(func=cmd_drc)

    # erc
    p_erc = subparsers.add_parser("erc", help="Run ERC")
    p_erc.add_argument("sch_path", help="Schematic file path")
    p_erc.add_argument("--json", action="store_true", help="JSON output")
    p_erc.set_defaults(func=cmd_erc)

    # netlist
    p_netlist = subparsers.add_parser("netlist", help="Export netlist")
    p_netlist.add_argument("sch_path", help="Schematic file path")
    p_netlist.add_argument("--output", help="Output file path")
    p_netlist.set_defaults(func=cmd_netlist)

    # reconcile
    p_reconcile = subparsers.add_parser("reconcile", help="Reconcile schematic/layout")
    p_reconcile.add_argument("circuit_path", help="Circuit file path")
    p_reconcile.add_argument("--json", action="store_true", help="JSON output")
    p_reconcile.set_defaults(func=cmd_reconcile)

    # outline
    p_outline = subparsers.add_parser("outline", help="Validate outline")
    p_outline.add_argument("pcb_path", help="PCB file path")
    p_outline.add_argument("--json", action="store_true", help="JSON output")
    p_outline.set_defaults(func=cmd_outline)

    # traces
    p_traces = subparsers.add_parser("traces", help="Analyze trace lengths")
    p_traces.add_argument("pcb_path", help="PCB file path")
    p_traces.add_argument("--json", action="store_true", help="JSON output")
    p_traces.set_defaults(func=cmd_traces)

    # diff-pairs
    p_diff_pairs = subparsers.add_parser("diff-pairs", help="Analyze differential pairs")
    p_diff_pairs.add_argument("pcb_path", help="PCB file path")
    p_diff_pairs.add_argument("pos", help="Positive net name")
    p_diff_pairs.add_argument("neg", help="Negative net name")
    p_diff_pairs.add_argument("--tolerance", type=float, default=0.1, help="Tolerance (mm)")
    p_diff_pairs.add_argument("--json", action="store_true", help="JSON output")
    p_diff_pairs.set_defaults(func=cmd_diff_pairs)

    # autoroute
    p_autoroute = subparsers.add_parser("autoroute", help="Run Freerouting")
    p_autoroute.add_argument("pcb_path", help="PCB file path")
    p_autoroute.add_argument("-o", "--output", help="Output file path")
    p_autoroute.add_argument("--passes", type=int, default=10, help="Routing passes")
    p_autoroute.add_argument("--timeout", type=int, default=120, help="Timeout in seconds")
    p_autoroute.set_defaults(func=cmd_autoroute)

    # info
    p_info = subparsers.add_parser("info", help="Show system info")
    p_info.add_argument("--json", action="store_true", help="JSON output")
    p_info.set_defaults(func=cmd_info)

    # read
    p_read = subparsers.add_parser("read", help="Read KiCad file")
    p_read.add_argument("pcb_path", help="File path")
    p_read.add_argument("--json", action="store_true", help="JSON output")
    p_read.set_defaults(func=cmd_read)

    args = parser.parse_args()
    
    try:
        args.func(args)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)

if __name__ == "__main__":
    main()
