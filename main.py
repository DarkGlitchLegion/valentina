import sys
import argparse
from src.core.configuration import create_configuration
from src.view.dashboard import Dashboard




def parse_args(argv=None):
    parser = argparse.ArgumentParser()
    args = list(argv if argv is not None else sys.argv[1:])

    if not args:
        return argparse.Namespace(action=None)

    action = args.pop(0)
    aliases = {
        "-setup": "setup",
        "-cli": "cli",
    }

    if action not in aliases:
        parser.error(f"Unknown action: {action}")

    resolve_action = aliases[action]
    command_parser = argparse.ArgumentParser(prog=f"main.py {action}")

    if resolve_action == "setup":
        pass
    elif resolve_action == "cli":
        pass
    return argparse.Namespace(action=resolve_action)



def main():
    try:
        args = parse_args()
        
        if args.action == "setup":
            create_configuration()
        elif args.action == "cli":
            app = Dashboard()
            app.run()
        else:
            print("No action specified. Try using -setup or -cli")
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    main()
