import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.app import bundles

parser = argparse.ArgumentParser()
parser.add_argument("command", choices=["download", "verify", "import"])
parser.add_argument("--model", choices=bundles.CATALOG, default="cosyvoice3")
parser.add_argument("--source", type=Path)
args = parser.parse_args()
if args.command == "download":
    bundles.download(args.model, lambda p: print(json.dumps(p), flush=True))
elif args.command == "verify":
    bundles.validate(args.model)
elif args.source:
    bundles.import_models(args.model, args.source, lambda p: print(json.dumps(p), flush=True))
else:
    parser.error("import requires --source")
