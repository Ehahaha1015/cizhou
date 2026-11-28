"""Save the provider key without echo or shell history."""
import getpass
import os
from pathlib import Path
import re
import sys
import tempfile
import warnings

path = Path(sys.argv[1])
warnings.simplefilter("error", getpass.GetPassWarning)
try:
    key = getpass.getpass("粘贴 DeepSeek API Key（输入不回显）：").strip()
except (EOFError, getpass.GetPassWarning):
    sys.exit("请在交互式终端运行配置。")
if not re.fullmatch(r"[A-Za-z0-9_-]{8,256}", key):
    sys.exit("API Key 格式无效，原有配置未更改。")

with tempfile.NamedTemporaryFile(
    dir=path.parent, mode="w", encoding="ascii", delete=False
) as output:
    temporary = Path(output.name)
    output.write(key + "\n")
try:
    os.replace(temporary, path)
finally:
    temporary.unlink(missing_ok=True)
print("DeepSeek API Key 已保存。运行中的服务会在下次翻译时读取。")
