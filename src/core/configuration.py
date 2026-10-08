from pathlib import Path


def create_configuration():
    target_dir = Path.home() / ".valentina"
    subfolders = ["logs", "memories", "skills", "cache"]

    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        for folder in subfolders:
            target_path = target_dir / folder
            target_path.mkdir(parents=True, exist_ok=True)
            print("Created folder: ", target_path)
    except PermissionError as e:
        print("Error: You do not have permission to write a directory. ", e)
