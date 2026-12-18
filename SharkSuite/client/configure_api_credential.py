
from pathlib import Path
import keyring

SERVICE_NAME = "SharkApp-Inventory-API"
USERNAME = "inventory-client"

ENV_FILE = Path(__file__).resolve().parent.parent / "server" / ".env"

if not ENV_FILE.exists():
    raise FileNotFoundError("Arquivo .env não encontrado.")

api_key = None

for line in ENV_FILE.read_text(encoding="utf-8-sig").splitlines():
    if line.strip().startswith("API_KEY="):
        api_key = line.split("=", 1)[1].strip()
        break

if api_key and len(api_key) >= 2:
    if api_key[0] == api_key[-1] and api_key[0] in ("'", '"'):
        api_key = api_key[1:-1]

if not api_key or len(api_key) < 32:
    raise ValueError("Chave API ausente ou incompleta.")

if any(ord(c) < 32 or ord(c) == 127 for c in api_key):
    raise ValueError("A chave contém caracteres inválidos.")

keyring.set_password(
    SERVICE_NAME,
    USERNAME,
    api_key
)

saved_key = keyring.get_password(
    SERVICE_NAME,
    USERNAME
)

if saved_key != api_key:
    raise RuntimeError("Falha ao validar a credencial.")

print("Credencial cadastrada e validada!")
print("Tamanho:", len(saved_key))
print("Caracteres de controle: nenhum")

