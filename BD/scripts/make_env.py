import os
from pathlib import Path
import secrets


def make_file(path):
    if path.exists():
        return
    with path.open("x", encoding="ascii") as f:
        for key in ["ADMIN_PASSWORD","APP_PASSWORD"]:
            f.write(key+"="+secrets.token_hex(24)+"\n")
        f.write("WEB_PORT=8000\n")
        if hasattr(os,"getuid") and os.getuid()!=0:
            f.write(f"TOOLS_USER={os.getuid()}:{os.getgid()}\n")
    path.chmod(0o600)


if __name__=="__main__":
    make_file(Path(__file__).resolve().parents[1]/".env")
    print("Docker Compose: .env готов")
