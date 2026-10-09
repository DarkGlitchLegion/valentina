import sys
import argparse
from src.core.configuration import create_configuration
from src.tools.installer import install_pentest_tools




def parse_args(argv=None):
    parser = argparse.ArgumentParser()
    args = list(argv if argv is not None else sys.argv[1:])

    if not args:
        return argparse.Namespace(action=None)

    action = args.pop(0)
    aliases = {
        "-setup": "setup",
        "-cli": "cli",
        "-install": "install",
    }

    if action not in aliases:
        parser.error(f"Unknown action: {action}")

    resolve_action = aliases[action]
    if resolve_action == "install":
        if args != ["tools"]:
            parser.error("Usage: python main.py -install tools")
    elif args:
        parser.error(f"Unexpected arguments for {action}: {' '.join(args)}")
    return argparse.Namespace(action=resolve_action)



def main():
    try:
        args = parse_args()

        if args.action == "setup":
            create_configuration()
        elif args.action == "cli":
            from src.view.dashboard import Dashboard

            app = Dashboard()
            app.run()
        elif args.action == "install":
            install_pentest_tools()
        else:
            print("No action specified. Try -setup, -cli, or -install tools")
    except Exception as e:

        print(f"Error: {e}")

if __name__ == "__main__":
    main()
