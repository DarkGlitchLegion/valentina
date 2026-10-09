"""Install selected command-line web security tools from system repositories."""

import platform
import shutil
import subprocess


TOOL_PACKAGES = {
    # CLI tools only; graphical testing applications are intentionally excluded.
    "Arch": [
        "nmap", "findomain", "nikto", "gobuster", "ffuf", "nuclei", "sqlmap",
        "testssl.sh", "mitmproxy", "httpie", "jq", "gitleaks", "trivy",
    ],
    "Debian": [
        "nmap", "nikto", "gobuster", "ffuf", "sqlmap", "testssl.sh",
        "mitmproxy", "httpie", "jq", "tcpdump",
    ],
    "Fedora": [
        "nmap", "nikto", "gobuster", "ffuf", "sqlmap", "testssl",
        "mitmproxy", "httpie", "jq", "tcpdump",
    ],
}


def _linux_family():
    try:
        with open("/etc/os-release", encoding="utf-8") as release_file:
            values = dict(
                line.rstrip().split("=", 1)
                for line in release_file
                if "=" in line
            )
        ids = {values.get("ID", "").strip('"')}
        ids.update(values.get("ID_LIKE", "").strip('"').split())
    except OSError:
        ids = set()

    if ids & {"arch", "manjaro", "endeavouros"}:
        return "Arch"
    if ids & {"debian", "ubuntu", "linuxmint", "pop"}:
        return "Debian"
    if ids & {"fedora", "rhel", "centos"}:
        return "Fedora"
    return None


def install_pentest_tools():
    """Install the curated packages using the detected OS package manager."""
    system = platform.system()

    if system == "Darwin" and shutil.which("brew"):
        packages = [
            "nmap", "findomain", "nikto", "gobuster", "ffuf", "sqlmap",
            "testssl", "mitmproxy", "httpie", "jq", "gitleaks", "trivy",
        ]
        command = ["brew", "install", *packages]
    elif system == "Linux":
        family = _linux_family()
        if family not in TOOL_PACKAGES:
            print("Unsupported Linux distribution. Install the listed tools with your distro's package manager.")
            return

        packages = TOOL_PACKAGES[family]
        if family == "Arch":
            manager = shutil.which("pacman")
            command = None
            if manager:
                installable = []
                already_installed = []
                unavailable = []
                for package in packages:
                    if subprocess.run([manager, "-Q", package], capture_output=True).returncode == 0:
                        already_installed.append(package)
                    elif subprocess.run([manager, "-Si", package], capture_output=True).returncode == 0:
                        installable.append(package)
                    else:
                        unavailable.append(package)

                if already_installed:
                    print("Already installed: " + ", ".join(already_installed))
                if unavailable:
                    print("Unavailable in the official Arch repositories (skipped): " + ", ".join(unavailable))
                packages = installable
                if not packages:
                    print("No packages need installation.")
                    return
                command = ["sudo", manager, "-S", "--needed", *packages]
        elif family == "Debian":
            manager = shutil.which("apt-get")
            command = ["sudo", manager, "install", "-y", *packages] if manager else None
        else:
            manager = shutil.which("dnf")
            command = ["sudo", manager, "install", "-y", *packages] if manager else None

        if command is None:
            print("Could not find the expected system package manager.")
            return
    else:
        print("Automatic installation is supported on Arch, Debian/Ubuntu, Fedora, and macOS with Homebrew.")
        return

    print("Installing selected command-line security tools:")
    print(", ".join(packages))
    print("Use these tools only on systems you own or have explicit permission to assess.")
    subprocess.run(command, check=True)
