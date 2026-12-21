import argparse
import json
from dbslowgen.m4_collector.exporter import serve
from dbslowgen.api.http import serve_api
from dbslowgen.common.paths import layout
from dbslowgen.m0_orchestrator.orchestrator import Orchestrator
from dbslowgen.m0_orchestrator.scenario import load_env, load_mechanisms, load_scenario
from dbslowgen.pipeline import run_benchmark, run_offline

def cmd_doctor(args: argparse.Namespace) -> int:
    layout().ensure_runtime_dirs()
    mechanisms = load_mechanisms()
    print(json.dumps({"status": "ok", "mechanisms": sorted(mechanisms)}, ensure_ascii=False, indent=2))
    return 0

def cmd_plan(args: argparse.Namespace) -> int:
    scenario = load_scenario(args.scenario)
    env = load_env(str(scenario.get("env", "local_pg")))
    plan = Orchestrator(scenario, env, load_mechanisms()).plan()
    for sample in plan:
        print(json.dumps(sample.__dict__, ensure_ascii=False))
    return 0

def cmd_run(args: argparse.Namespace) -> int:
    if args.dry_run:
        summary = run_offline(args.scenario)
        print(json.dumps(summary.as_dict(), ensure_ascii=False, indent=2))
        return 0
    summary = run_benchmark(args.scenario)
    print(json.dumps(summary.as_dict(), ensure_ascii=False, indent=2))
    return 0

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="dbslowgen")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("doctor"); p.set_defaults(func=cmd_doctor)
    p = sub.add_parser("plan"); p.add_argument("--scenario", required=True); p.set_defaults(func=cmd_plan)
    p = sub.add_parser("run"); p.add_argument("--scenario", required=True); p.add_argument("--dry-run", action="store_true"); p.set_defaults(func=cmd_run)
    p = sub.add_parser("metrics-exporter"); p.add_argument("--host", default="0.0.0.0"); p.add_argument("--port", type=int, default=9100); p.set_defaults(func=lambda args: serve(args.host, args.port) or 0)
    p = sub.add_parser("api"); p.add_argument("--host", default="0.0.0.0"); p.add_argument("--port", type=int, default=8080); p.set_defaults(func=lambda args: serve_api(args.host, args.port) or 0)
    return parser

def main() -> int:
    args = build_parser().parse_args()
    return int(args.func(args))
