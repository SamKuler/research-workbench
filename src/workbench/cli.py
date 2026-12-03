from argparse import ArgumentParser

import uvicorn

from .auth import token_path
from .settings import data_directory


def main():
    parser = ArgumentParser(prog="workbench")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    commands.add_parser("token-path")
    options = parser.parse_args()
    if options.command == "token-path":
        print(token_path(data_directory()))
    else:
        uvicorn.run("workbench.app:app", host=options.host, port=options.port, access_log=False)
