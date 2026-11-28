"""Configure the local classroom administrator using an atomic replacement."""
import getpass
import hashlib
import os
from pathlib import Path
import secrets
import sys
import tempfile

path = Path(sys.argv[1])
password = getpass.getpass("设置管理员口令（至少 10 个 UTF-8 字节）: ")
data = password.encode("utf-8")
if (
    not 10 <= len(data) <= 128
    or password.strip(" ") != password
    or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in password)
):
    sys.exit("口令长度或字符不符合要求。")
if password != getpass.getpass("再次输入: "):
    sys.exit("两次口令不一致。")
salt = secrets.token_bytes(16)
digest = hashlib.pbkdf2_hmac("sha256", data, salt, 600_000)
with tempfile.NamedTemporaryFile(
    dir=path.parent, mode="w", encoding="ascii", delete=False
) as output:
    temporary = Path(output.name)
    output.write(f"{salt.hex()}:{digest.hex()}\n")
try:
    os.replace(temporary, path)
finally:
    temporary.unlink(missing_ok=True)
print("管理员已配置。启动服务，或重启正在运行的服务以应用设置。")
