import shutil
import subprocess


SYSTEM_INFO_COMMANDS = {
    "cpu": (("lscpu",),),
    "memory": (("free", "-h"),),
    "os": (("uname", "-a"),),
    "storage": (("df", "-h"), ("lsblk", "-f")),
}


class AIExecutor:
    """Run a fixed, read-only system information command set."""

    @staticmethod
    def execute(section: str) -> str:
        commands = SYSTEM_INFO_COMMANDS.get(section)
        if commands is None:
            return "Error: Unsupported system information section."

        outputs = []
        for argv in commands:
            if not shutil.which(argv[0]):
                outputs.append(f"{argv[0]} is not installed.")
                continue
            try:
                result = subprocess.run(
                    argv,
                    shell=False,
                    capture_output=True,
                    text=True,
                    timeout=15,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                outputs.append(f"{argv[0]} timed out.")
                continue
            except OSError as error:
                outputs.append(f"Could not run {argv[0]}: {error}")
                continue

            output = result.stdout.strip()
            if result.returncode and result.stderr:
                outputs.append(f"{argv[0]} failed: {result.stderr.strip()}")
            elif output:
                outputs.append(output)
            else:
                outputs.append(f"{argv[0]} returned no output.")

        return "\n\n".join(outputs)
