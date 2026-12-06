import argparse
import json

from core.database import SQLiteDatabase
from core.base import GroqAPIError
from services.knowledge import KnowledgeService
from services.pipeline import CTFPipeline, DEFAULT_STAGES


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Create authorized CTF challenge content with local RAG references."
    )
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("index", help="Index files in the configured local knowledge folder")

    ask_parser = commands.add_parser("ask", help="Run one CTF authoring workflow")
    ask_parser.add_argument("stage", choices=DEFAULT_STAGES)
    ask_parser.add_argument("--brief", required=True, help="CTF challenge request or brief")

    build_parser = commands.add_parser("build", help="Run all five authoring stages in sequence")
    build_parser.add_argument("--brief", required=True, help="Initial CTF challenge brief")

    history_parser = commands.add_parser("history", help="List saved challenge runs")
    history_parser.add_argument("--limit", type=int, default=20)

    show_parser = commands.add_parser("show", help="Show one saved challenge run")
    show_parser.add_argument("run_id", type=int)

    args = parser.parse_args()
    if args.command == "index":
        count = KnowledgeService().index()
        print(f"Indexed or updated {count} knowledge file(s).")
        return

    database = SQLiteDatabase.from_environment()
    if args.command == "history":
        for run in database.list_runs(args.limit):
            brief = " ".join(run["brief"].split())
            if len(brief) > 90:
                brief = brief[:87] + "..."
            print(
                f"{run['id']:>4}  {run['status']:<9}  {run['run_type']:<20}  "
                f"{run['created_at']}  {brief}"
            )
        return
    if args.command == "show":
        run = database.get_run(args.run_id)
        if run is None:
            parser.error(f"no saved run with id {args.run_id}")
        print(json.dumps(run, indent=2, ensure_ascii=False))
        return

    pipeline = CTFPipeline(database=database)
    try:
        if args.command == "ask":
            print(pipeline.run_stage(args.stage, args.brief))
            return

        for stage, output in pipeline.build_challenge(args.brief).items():
            print(f"\n## {stage.replace('_', ' ').title()}\n\n{output}")
    except GroqAPIError as exc:
        parser.exit(1, f"Groq API request failed: {exc}\n")


if __name__ == "__main__":
    main()
