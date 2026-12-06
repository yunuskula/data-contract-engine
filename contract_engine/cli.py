"""CLI interface. Successful checks and incompatibility reports are JSON."""

import argparse
import json
import os
import sys
from dataclasses import asdict

from .compat import compare
from .migration import checked_projection
from .schema import ContractError, compile_schema
from .stream import load_document, migrate_file, process


def parser():
    root = argparse.ArgumentParser(prog="contract-engine")
    sub = root.add_subparsers(dest="command", required=True)
    diff = sub.add_parser("diff", help="check directional contract compatibility")
    diff.add_argument("old")
    diff.add_argument("new")
    diff.add_argument("--mode", choices=["backward", "forward", "full"], default="full")
    valid = sub.add_parser("validate", help="validate every JSON Lines record")
    valid.add_argument("schema")
    valid.add_argument("records")
    for action in ("plan", "migrate"):
        cmd = sub.add_parser(
            action,
            help="prove a projection"
            if action == "plan"
            else "prove and atomically publish a migration",
        )
        for arg in ("old", "new", "plan"):
            cmd.add_argument(arg)
        if action == "migrate":
            cmd.add_argument("records")
            cmd.add_argument("output")
    return root


def execute(args):
    if args.command == "validate":
        schema = compile_schema(load_document(args.schema))
        with open(args.records, "rb") as records:
            return {"rows": process(schema, records)}, 0
    old = compile_schema(load_document(args.old))
    new = compile_schema(load_document(args.new))
    if args.command == "diff":
        reports = {}
        for name, writer, reader in [("backward", old, new), ("forward", new, old)]:
            if args.mode in (name, "full"):
                error = compare(writer, reader)
                reports[name] = {
                    "compatible": error is None,
                    "conflict": asdict(error) if error else None,
                }
        return reports, int(any(not item["compatible"] for item in reports.values()))
    projection = checked_projection(old, new, load_document(args.plan))
    if args.command == "plan":
        return {"safe": True}, 0
    if os.path.exists(args.output) and any(
        os.path.samefile(args.output, p) for p in (args.old, args.new, args.plan)
    ):
        raise ContractError("output aliases a contract or plan")
    count = migrate_file(old, new, projection, args.records, args.output)
    return {"rows": count}, 0


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        result, status = execute(args)
    except (ValueError, RecursionError, OSError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return status


if __name__ == "__main__":
    sys.exit(main())
