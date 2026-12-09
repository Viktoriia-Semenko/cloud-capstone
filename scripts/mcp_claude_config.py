import argparse
import json
import sys
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--create", action="store_true")
parser.add_argument("--delete", action="store_true")
args = parser.parse_args()
scopes = ["EXISTS", "READ"]

if args.create:
    scopes.append("CREATE")
if args.delete:
    scopes.append("DELETE")
    
print(json.dumps({"mcpServers": {"cloud-capstone": {
    "command": sys.executable,
    "args": ["-m", "capstone_mcp.server"],
    "env": {
        "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
        "CAPSTONE_MCP_URL": "http://127.0.0.1:8080",
        "CAPSTONE_MCP_TABLES": "m4_mcp_demo",
        "CAPSTONE_MCP_SCOPES": ",".join(scopes),
    },
}}}, indent=2))
