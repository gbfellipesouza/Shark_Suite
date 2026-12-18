
import atexit
import ctypes
import datetime
import hashlib
import hmac
import http.client
import ipaddress
import json
import os
import random
import re
import socket
import ssl
import subprocess
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

import keyring

API_BASE_URL = "http://127.0.0.1:3000"
SERVICE_NAME = "SharkApp-Inventory-API"
TIMEOUT = 30
PROVISION_TIMEOUT = 15
VALIDATE_TIMEOUT = 10
DIRECT_PROBE_TIMEOUT = 2.5
TEMP_IP_PROBE_TIMEOUT = 3.0
TEMP_IP_START_DEFAULT = 230
TEMP_IP_END_DEFAULT = 250
PENDING_DIR_NAME = "Pendentes"
PROVISIONING_FILENAME = "provisioning.json"
AUTH_ENVELOPE_FILENAME = "device.auth"
AUTH_ENVELOPE_MAGIC = b"SHKAUTH1"

_PBKDF2_ITERATIONS = 120000
_SALT_LEN = 16
_NONCE_LEN = 16
_MAC_LEN = 32

DEVICE_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{3,64}$")

AUTH_ERROR_CODES = {
    "CREDENTIAL_MISSING",
    "CREDENTIAL_INVALID",
    "CREDENTIAL_REVOKED",
    "CREDENTIAL_EXPIRED",
    "DEVICE_REVOKED",
    "DEVICE_DISABLED",
    "DEVICE_MISMATCH",
    "DEVICE_CREDENTIAL_REQUIRED",
    "EMPLOYEE_MISMATCH",
    "HD_HARDWARE_MISMATCH",
    "MASTER_KEY_DISABLED",
}

CONSUMED_OR_DEAD_CODE_ERRORS = {
    "PROVISIONING_CODE_USED",
    "PROVISIONING_CODE_EXPIRED",
    "PROVISIONING_CODE_REVOKED",
}

NON_RETRYABLE_AUTH_ERRORS = {
    "DEVICE_REVOKED",
    "DEVICE_DISABLED",
    "HD_HARDWARE_MISMATCH",
}

EMPLOYEES = [
    "Tecnico01",
    "Tecnico02",
    "Tecnico03",
]


class DuplicateIATRError(RuntimeError):
    """
    Indica que o IATR já está cadastrado
    e precisa de confirmação para continuar.
    """

    def __init__(self, iatr, message):
        self.iatr = iatr
        self.message = message
        super().__init__(message)


class AuthenticationError(RuntimeError):
    """Credencial ausente, inválida, expirada, desativada ou revogada."""

    def __init__(self, code, message, status_code=401):
        self.code = code
        self.message = message
        self.status_code = status_code
        super().__init__(message)


class ProvisioningError(RuntimeError):
    """Falha no processo de provisionamento do dispositivo."""

    def __init__(self, code, message, status_code=400):
        self.code = code
        self.message = message
        self.status_code = status_code
        super().__init__(message)


def _ensure_windows_keyring():
    """Garante backend Windows Credential Manager mesmo dentro do executável PyInstaller."""
    current = keyring.get_keyring()
    backend_name = f"{type(current).__module__}.{type(current).__name__}".lower()

    if "fail" in backend_name or "null" in backend_name or "windows" not in backend_name:
        try:
            from keyring.backends.Windows import WinVaultKeyring

            if WinVaultKeyring.viable:
                keyring.set_keyring(WinVaultKeyring())
        except Exception:
            pass


def validate_device_id(device_id):
    """Valida o identificador exclusivo do HD externo."""
    if not isinstance(device_id, str):
        raise ValueError("O identificador do dispositivo (device_id) é obrigatório.")

    cleaned = device_id.strip()

    if not DEVICE_ID_PATTERN.fullmatch(cleaned):
        raise ValueError(
            "O campo device_id deve ter entre 3 e 64 caracteres "
            "(somente letras, números, ponto, hífen ou underscore)."
        )

    return cleaned


def normalize_api_base_url(api_base_url):
    """Normaliza a URL base da API (suporta HTTP na LAN e HTTPS quando habilitado)."""
    if api_base_url is None:
        return API_BASE_URL

    if not isinstance(api_base_url, str) or not api_base_url.strip():
        return API_BASE_URL

    cleaned = api_base_url.strip().rstrip("/")

    if not (cleaned.startswith("http://") or cleaned.startswith("https://")):
        raise ValueError("A URL da API deve iniciar com http:// ou https://.")

    return cleaned


def get_local_machine_name():
    """Retorna o nome do computador atual para auditoria de credenciais."""
    name = (os.environ.get("COMPUTERNAME") or socket.gethostname() or "").strip()
    return name[:150] if name else None


def get_local_machine_fingerprint():
    """Gera um fingerprint SHA-256 não sensível do computador atual."""
    machine_guid = ""

    if os.name == "nt":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Cryptography",
                0,
                winreg.KEY_READ | getattr(winreg, "KEY_WOW64_64KEY", 0),
            ) as key:
                val, _ = winreg.QueryValueEx(key, "MachineGuid")
                machine_guid = str(val or "").strip()
        except Exception:
            machine_guid = ""

    host = (get_local_machine_name() or "unknown").upper()
    seed = f"{machine_guid}|{host}"

    return hashlib.sha256(seed.encode("utf-8")).hexdigest()


def _get_windows_volume_serial(drive_root):
    if os.name != "nt" or not drive_root:
        return None

    try:
        serial = ctypes.c_uint32(0)
        max_comp = ctypes.c_uint32(0)
        fs_flags = ctypes.c_uint32(0)

        ok = ctypes.windll.kernel32.GetVolumeInformationW(
            ctypes.c_wchar_p(drive_root),
            None,
            0,
            ctypes.byref(serial),
            ctypes.byref(max_comp),
            ctypes.byref(fs_flags),
            None,
            0,
        )

        if ok and serial.value:
            return f"{serial.value:08X}"

    except Exception:
        pass

    return None


def _get_wmi_disk_serial_hash(drive_letter):
    if os.name != "nt" or not drive_letter:
        return None

    co_init = False

    try:
        import gc
        import pythoncom
        import wmi

        pythoncom.CoInitialize()
        co_init = True

        client = wmi.WMI()
        result_hash = None

        try:
            for logical in client.Win32_LogicalDisk(DeviceID=drive_letter):
                for partition in logical.associators("Win32_LogicalDiskToPartition"):
                    for disk in partition.associators("Win32_DiskDriveToDiskPartition"):
                        raw_serial = str(
                            getattr(disk, "SerialNumber", "") or ""
                        ).strip()

                        if raw_serial and raw_serial.replace("0", ""):
                            result_hash = hashlib.sha256(
                                raw_serial.encode("utf-8")
                            ).hexdigest()
                            break

                    if result_hash:
                        break

                if result_hash:
                    break

        finally:
            client = None
            gc.collect()

        return result_hash

    except Exception:
        return None

    finally:
        if co_init:
            try:
                import pythoncom

                pythoncom.CoUninitialize()
            except Exception:
                pass


_VOLUME_SERIAL_LOCK = threading.Lock()
_VOLUME_SERIAL_CACHE = {}


def get_drive_volume_serial(base_path):
    """Retorna o serial do volume Windows com cache em memória (sem consultar WMI)."""
    if not base_path:
        return None

    try:
        resolved = str(Path(base_path).resolve())
        drive, _ = os.path.splitdrive(resolved)
        if not drive:
            return None

        key = drive.upper()
        with _VOLUME_SERIAL_LOCK:
            cached = _VOLUME_SERIAL_CACHE.get(key)
        if cached:
            return cached

        volume_serial = _get_windows_volume_serial(drive + "\\")
        if volume_serial:
            with _VOLUME_SERIAL_LOCK:
                _VOLUME_SERIAL_CACHE[key] = volume_serial
        return volume_serial
    except Exception:
        return None


def get_drive_hardware_identity(base_path):
    """
    Coleta identificadores físicos best-effort da unidade onde está o Shark.exe
    (usado na proteção anti-clonagem do HD externo).
    """
    if not base_path:
        return {"volume_serial": None, "disk_serial_hash": None}

    try:
        resolved = str(Path(base_path).resolve())
        drive, _ = os.path.splitdrive(resolved)

        if not drive:
            return {"volume_serial": None, "disk_serial_hash": None}

        drive_root = drive + "\\"
        volume_serial = _get_windows_volume_serial(drive_root)
        disk_serial_hash = _get_wmi_disk_serial_hash(drive)

        return {
            "volume_serial": volume_serial,
            "disk_serial_hash": disk_serial_hash,
        }

    except Exception:
        return {"volume_serial": None, "disk_serial_hash": None}


def _derive_envelope_keys(device_id, employee_name, salt):
    passphrase = f"SharkApp::HDAuth::v1::{device_id}::{employee_name}".encode("utf-8")

    dk = hashlib.pbkdf2_hmac(
        "sha256",
        passphrase,
        salt,
        _PBKDF2_ITERATIONS,
        dklen=64,
    )

    return dk[:32], dk[32:64]


def _xor_ctr_sha256(data, enc_key, nonce):
    out = bytearray(len(data))
    offset = 0
    counter = 0

    while offset < len(data):
        block = hashlib.sha256(
            enc_key + nonce + counter.to_bytes(4, "big")
        ).digest()

        chunk_len = min(32, len(data) - offset)

        for i in range(chunk_len):
            out[offset + i] = data[offset + i] ^ block[i]

        offset += chunk_len
        counter += 1

    return bytes(out)


def _compute_envelope_mac(mac_key, salt, nonce, ciphertext, device_id, employee_name):
    msg = (
        AUTH_ENVELOPE_MAGIC
        + salt
        + nonce
        + ciphertext
        + device_id.encode("utf-8")
        + b"\x00"
        + employee_name.encode("utf-8")
    )

    return hmac.new(mac_key, msg, hashlib.sha256).digest()


def seal_device_auth_envelope(device_id, employee_name, code):
    """Sela o código permanente do HD em um envelope binário autenticado vinculado a device_id e employee_name."""
    device_id = validate_device_id(device_id)

    if employee_name not in EMPLOYEES:
        raise ValueError("Funcionário inválido para selagem de device.auth.")

    if not isinstance(code, str) or not code.strip():
        raise ValueError("Código de autorização inválido para selagem.")

    salt = os.urandom(_SALT_LEN)
    nonce = os.urandom(_NONCE_LEN)

    enc_key, mac_key = _derive_envelope_keys(device_id, employee_name, salt)

    plaintext = json.dumps(
        {
            "v": 1,
            "device_id": device_id,
            "employee_name": employee_name,
            "code": code.strip(),
        },
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")

    ciphertext = _xor_ctr_sha256(plaintext, enc_key, nonce)

    mac = _compute_envelope_mac(
        mac_key, salt, nonce, ciphertext, device_id, employee_name
    )

    return AUTH_ENVELOPE_MAGIC + salt + nonce + ciphertext + mac


def unseal_device_auth_envelope(raw_bytes, device_id, employee_name):
    """Valida a integridade (HMAC) e extrai o código do arquivo device.auth."""
    device_id = validate_device_id(device_id)

    min_len = len(AUTH_ENVELOPE_MAGIC) + _SALT_LEN + _NONCE_LEN + _MAC_LEN + 2

    if not isinstance(raw_bytes, (bytes, bytearray)) or len(raw_bytes) < min_len:
        raise ProvisioningError(
            "INVALID_AUTH_ENVELOPE",
            "O arquivo de autorização do HD (device.auth) está corrompido ou incompleto.",
            status_code=400,
        )

    data = bytes(raw_bytes)

    if data[: len(AUTH_ENVELOPE_MAGIC)] != AUTH_ENVELOPE_MAGIC:
        raise ProvisioningError(
            "INVALID_AUTH_ENVELOPE",
            "O arquivo de autorização do HD (device.auth) está em formato inválido.",
            status_code=400,
        )

    salt_start = len(AUTH_ENVELOPE_MAGIC)
    nonce_start = salt_start + _SALT_LEN
    cipher_start = nonce_start + _NONCE_LEN
    mac_start = len(data) - _MAC_LEN

    salt = data[salt_start:nonce_start]
    nonce = data[nonce_start:cipher_start]
    ciphertext = data[cipher_start:mac_start]
    mac = data[mac_start:]

    enc_key, mac_key = _derive_envelope_keys(device_id, employee_name, salt)

    expected_mac = _compute_envelope_mac(
        mac_key, salt, nonce, ciphertext, device_id, employee_name
    )

    if not hmac.compare_digest(mac, expected_mac):
        raise ProvisioningError(
            "AUTH_ENVELOPE_MISMATCH",
            "O arquivo device.auth não pertence a este HD ou foi adulterado.",
            status_code=403,
        )

    try:
        plaintext = _xor_ctr_sha256(ciphertext, enc_key, nonce)
        payload = json.loads(plaintext.decode("utf-8"))

    except Exception as error:
        raise ProvisioningError(
            "INVALID_AUTH_ENVELOPE",
            "Não foi possível decodificar o arquivo de autorização do HD.",
            status_code=400,
        ) from error

    if (
        not isinstance(payload, dict)
        or payload.get("v") != 1
        or payload.get("device_id") != device_id
        or payload.get("employee_name") != employee_name
        or not isinstance(payload.get("code"), str)
        or not payload["code"].strip()
    ):
        raise ProvisioningError(
            "AUTH_ENVELOPE_MISMATCH",
            "Os dados de autorização de device.auth não correspondem a este HD.",
            status_code=403,
        )

    return payload["code"].strip()


def write_protected_auth_file(base_path, device_id, employee_name, code):
    """Grava o arquivo device.auth protegido e aplica atributo Oculto no Windows."""
    auth_path = Path(base_path) / AUTH_ENVELOPE_FILENAME
    envelope = seal_device_auth_envelope(device_id, employee_name, code)

    if auth_path.exists() and os.name == "nt":
        try:
            ctypes.windll.kernel32.SetFileAttributesW(str(auth_path), 0x80)
        except Exception:
            pass

    auth_path.write_bytes(envelope)

    if os.name == "nt":
        try:
            ctypes.windll.kernel32.SetFileAttributesW(str(auth_path), 0x02)
        except Exception:
            pass

    return auth_path


def read_protected_auth_code(base_path, device_id, employee_name):
    """Lê e valida device.auth se existir; retorna None se o arquivo não existir."""
    auth_path = Path(base_path) / AUTH_ENVELOPE_FILENAME

    if not auth_path.is_file():
        return None

    try:
        raw_bytes = auth_path.read_bytes()

    except OSError as error:
        raise ProvisioningError(
            "INVALID_AUTH_ENVELOPE",
            f"Não foi possível acessar o arquivo {AUTH_ENVELOPE_FILENAME}.",
            status_code=400,
        ) from error

    return unseal_device_auth_envelope(raw_bytes, device_id, employee_name)


def credential_username(device_id):
    """Nome da conta no Windows Credential Manager por HD externo."""
    return f"device:{validate_device_id(device_id)}"


def get_device_credential(device_id):
    """Recupera a credencial individual do dispositivo no Windows Credential Manager."""
    _ensure_windows_keyring()

    username = credential_username(device_id)
    token = keyring.get_password(SERVICE_NAME, username)

    if not token or not isinstance(token, str):
        return None

    cleaned = token.strip()

    return cleaned or None


def save_device_credential(device_id, token):
    """Armazena e valida a credencial individual no Windows Credential Manager."""
    if not isinstance(token, str) or len(token.strip()) < 16:
        raise ValueError("Credencial do dispositivo inválida para armazenamento.")

    cleaned_token = token.strip()

    if any(ord(c) < 32 or ord(c) == 127 for c in cleaned_token):
        raise ValueError("A credencial recebida contém caracteres inválidos.")

    _ensure_windows_keyring()

    username = credential_username(device_id)

    keyring.set_password(SERVICE_NAME, username, cleaned_token)
    saved = keyring.get_password(SERVICE_NAME, username)

    if saved != cleaned_token:
        raise RuntimeError(
            "Falha ao confirmar a gravação da credencial no Gerenciador de Credenciais do Windows."
        )


def delete_device_credential(device_id):
    """Remove uma credencial local inválida ou revogada do Windows Credential Manager."""
    _ensure_windows_keyring()

    username = credential_username(device_id)

    try:
        keyring.delete_password(SERVICE_NAME, username)

    except keyring.errors.PasswordDeleteError:
        pass


_TEMP_IP_LOCK = threading.RLock()
_ACTIVE_TEMP_ROUTES = {}


def _get_active_source_ip(url):
    hostname = urllib.parse.urlparse(str(url)).hostname
    if not hostname:
        return None
    with _TEMP_IP_LOCK:
        entry = _ACTIVE_TEMP_ROUTES.get(hostname)
        return entry["ip"] if entry else None


class _BoundHTTPHandler(urllib.request.HTTPHandler):
    """HTTPHandler vinculado a um IP de origem específico."""

    def __init__(self, source_ip):
        super().__init__()
        self._source_ip = source_ip

    def http_open(self, req):
        return self.do_open(
            http.client.HTTPConnection,
            req,
            source_address=(self._source_ip, 0),
        )


class _BoundHTTPSHandler(urllib.request.HTTPSHandler):
    """HTTPSHandler vinculado a um IP de origem específico."""

    def __init__(self, source_ip, context=None):
        super().__init__(context=context)
        self._source_ip = source_ip

    def https_open(self, req):
        return self.do_open(
            http.client.HTTPSConnection,
            req,
            context=self._context,
            source_address=(self._source_ip, 0),
        )


def _build_opener(url):
    source_ip = _get_active_source_ip(url)
    handlers = [urllib.request.ProxyHandler({})]

    if str(url).lower().startswith("https://"):
        ctx = ssl.create_default_context()
        if source_ip:
            handlers.append(_BoundHTTPSHandler(source_ip, context=ctx))
        else:
            handlers.append(urllib.request.HTTPSHandler(context=ctx))
    elif source_ip:
        handlers.append(_BoundHTTPHandler(source_ip))

    return urllib.request.build_opener(*handlers)


def _request_json(url, method="GET", headers=None, payload=None, timeout=TIMEOUT):
    """Executa requisição HTTP/HTTPS JSON retornando dict ou levantando HTTPError/RuntimeError."""
    req_headers = {"Accept": "application/json"}

    if headers:
        req_headers.update(headers)

    body = None

    if payload is not None:
        req_headers["Content-Type"] = "application/json"
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    request = urllib.request.Request(
        url,
        data=body,
        headers=req_headers,
        method=method,
    )

    opener = _build_opener(url)

    try:
        with opener.open(request, timeout=timeout) as response:
            response_body = response.read().decode("utf-8", errors="replace")

            try:
                result = json.loads(response_body)

            except json.JSONDecodeError as error:
                raise RuntimeError(
                    "A API respondeu, mas retornou um JSON inválido."
                ) from error

            if not isinstance(result, dict):
                raise RuntimeError(
                    "A API retornou uma resposta em formato inesperado."
                )

            return result

    except urllib.error.URLError as error:
        if isinstance(error, urllib.error.HTTPError):
            raise

        raise RuntimeError(
            f"Falha de conexão com a API: {error.reason}"
        ) from error

    except TimeoutError as error:
        raise RuntimeError(
            "Tempo limite excedido ao conectar com a API."
        ) from error


def _parse_http_error(error):
    error_body = error.read().decode("utf-8", errors="replace")

    try:
        error_data = json.loads(error_body)

        if not isinstance(error_data, dict):
            error_data = {}

    except json.JSONDecodeError:
        error_data = {}

    api_message = (
        error_data.get("erro")
        or error_data.get("mensagem")
        or str(error.reason)
    )

    return error_data, api_message


def validate_device_credential(
    device_id,
    employee_name,
    api_base_url=None,
    base_path=None,
    hd_volume_serial=None,
):
    """Valida se a credencial armazenada no Windows permanece ativa no servidor."""
    device_id = validate_device_id(device_id)

    if employee_name not in EMPLOYEES:
        raise ValueError("Funcionário inválido ou não cadastrado.")

    token = get_device_credential(device_id)

    if not token:
        raise AuthenticationError(
            "CREDENTIAL_MISSING",
            "Credencial do dispositivo não encontrada no Windows.",
            status_code=401,
        )

    vol_serial = hd_volume_serial

    if not vol_serial and base_path:
        vol_serial = get_drive_volume_serial(base_path)

    headers = {
        "x-api-key": token,
        "x-device-id": device_id,
    }

    if vol_serial:
        headers["x-hd-volume-serial"] = vol_serial

    base_url = normalize_api_base_url(api_base_url)
    url = f"{base_url}/api/devices/validate"

    try:
        result = _request_json(
            url,
            method="GET",
            headers=headers,
            timeout=VALIDATE_TIMEOUT,
        )

    except urllib.error.HTTPError as error:
        error_data, api_message = _parse_http_error(error)

        error_code = error_data.get("codigo") or (
            "CREDENTIAL_INVALID" if error.code in (401, 403) else f"HTTP_{error.code}"
        )

        if error.code in (401, 403) or error_code in AUTH_ERROR_CODES:
            raise AuthenticationError(
                error_code,
                api_message,
                status_code=error.code,
            ) from error

        raise RuntimeError(f"Erro HTTP {error.code}: {api_message}") from error

    server_employee = result.get("employee_name")

    if server_employee and server_employee != employee_name:
        raise AuthenticationError(
            "EMPLOYEE_MISMATCH",
            f'A credencial armazenada pertence a "{server_employee}", mas o HD está configurado como "{employee_name}".',
            status_code=403,
        )

    return result


def provision_device(
    device_id,
    employee_name,
    provisioning_code,
    machine_name=None,
    api_base_url=None,
    machine_fingerprint=None,
    hd_volume_serial=None,
    hd_disk_serial_hash=None,
    base_path=None,
):
    """
    Envia o código de autorização do HD ao servidor, recebe uma credencial
    individual para este computador e a armazena no Windows Credential Manager.
    """
    device_id = validate_device_id(device_id)

    if employee_name not in EMPLOYEES:
        raise ValueError("Funcionário inválido ou não cadastrado.")

    if not isinstance(provisioning_code, str) or not provisioning_code.strip():
        raise ProvisioningError(
            "INVALID_PROVISIONING_CODE",
            "Código de autorização do dispositivo ausente ou inválido.",
            status_code=400,
        )

    hw_id = (
        get_drive_hardware_identity(base_path)
        if base_path and (not hd_volume_serial or not hd_disk_serial_hash)
        else {}
    )

    vol_serial = hd_volume_serial or hw_id.get("volume_serial")
    disk_hash = hd_disk_serial_hash or hw_id.get("disk_serial_hash")
    fingerprint = machine_fingerprint or get_local_machine_fingerprint()

    base_url = normalize_api_base_url(api_base_url)
    url = f"{base_url}/api/devices/provision"

    machine = (machine_name or get_local_machine_name() or "").strip() or None

    payload = {
        "device_id": device_id,
        "employee_name": employee_name,
        "provisioning_code": provisioning_code.strip(),
        "machine_name": machine,
    }

    if fingerprint:
        payload["machine_fingerprint"] = fingerprint

    if vol_serial:
        payload["hd_volume_serial"] = vol_serial

    if disk_hash:
        payload["hd_disk_serial_hash"] = disk_hash

    try:
        result = _request_json(
            url,
            method="POST",
            payload=payload,
            timeout=PROVISION_TIMEOUT,
        )

    except urllib.error.HTTPError as error:
        error_data, api_message = _parse_http_error(error)
        error_code = error_data.get("codigo") or f"HTTP_{error.code}"

        raise ProvisioningError(
            error_code,
            api_message,
            status_code=error.code,
        ) from error

    device_token = result.get("device_token")

    if not isinstance(device_token, str) or len(device_token.strip()) < 16:
        raise ProvisioningError(
            "INVALID_SERVER_RESPONSE",
            "O servidor não retornou uma credencial individual válida.",
            status_code=500,
        )

    save_device_credential(device_id, device_token)

    return {
        "mensagem": result.get("mensagem", "Dispositivo provisionado com sucesso."),
        "device_id": result.get("device_id", device_id),
        "employee_name": result.get("employee_name", employee_name),
        "credential_id": result.get("credential_id"),
        "token_prefix": result.get("token_prefix"),
        "code_type": result.get("code_type", "permanent"),
        "hardware_bound": bool(result.get("hardware_bound")),
        "expires_at": result.get("expires_at"),
    }


def try_auto_provision_from_hd(
    base_path,
    device_id,
    employee_name,
    machine_name=None,
    api_base_url=None,
    machine_fingerprint=None,
    hd_volume_serial=None,
    hd_disk_serial_hash=None,
):
    """
    Realiza ativação automática usando o envelope protegido `device.auth` (código
    permanente reutilizável) ou `provisioning.json` (compatibilidade/migração).
    Nunca remove `device.auth`.
    """
    device_id = validate_device_id(device_id)
    base_dir = Path(base_path)

    # 1) Fluxo principal: envelope protegido device.auth
    auth_code = read_protected_auth_code(base_dir, device_id, employee_name)

    if auth_code:
        return provision_device(
            device_id=device_id,
            employee_name=employee_name,
            provisioning_code=auth_code,
            machine_name=machine_name,
            api_base_url=api_base_url,
            machine_fingerprint=machine_fingerprint,
            hd_volume_serial=hd_volume_serial,
            hd_disk_serial_hash=hd_disk_serial_hash,
            base_path=base_dir,
        )

    # 2) Fluxo alternativo / migração: provisioning.json
    prov_path = base_dir / PROVISIONING_FILENAME

    if not prov_path.is_file():
        return None

    try:
        raw_data = json.loads(prov_path.read_text(encoding="utf-8-sig"))

    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ProvisioningError(
            "INVALID_PROVISIONING_FILE",
            f"Não foi possível ler o arquivo {PROVISIONING_FILENAME}: {error}",
            status_code=400,
        ) from error

    if not isinstance(raw_data, dict):
        raise ProvisioningError(
            "INVALID_PROVISIONING_FILE",
            f"O arquivo {PROVISIONING_FILENAME} está em formato inválido.",
            status_code=400,
        )

    file_device_id = raw_data.get("device_id")

    if isinstance(file_device_id, str) and file_device_id.strip():
        if file_device_id.strip() != device_id:
            raise ProvisioningError(
                "PROVISIONING_FILE_MISMATCH",
                f"O arquivo {PROVISIONING_FILENAME} pertence a outro HD ({file_device_id.strip()}).",
                status_code=400,
            )

    file_employee = raw_data.get("employee_name")

    if isinstance(file_employee, str) and file_employee.strip():
        if file_employee.strip() != employee_name:
            raise ProvisioningError(
                "PROVISIONING_FILE_MISMATCH",
                f"O arquivo {PROVISIONING_FILENAME} pertence a outro funcionário ({file_employee.strip()}).",
                status_code=400,
            )

    code = raw_data.get("provisioning_code")

    if not isinstance(code, str) or not code.strip():
        raise ProvisioningError(
            "INVALID_PROVISIONING_FILE",
            f'O campo "provisioning_code" está ausente em {PROVISIONING_FILENAME}.',
            status_code=400,
        )

    try:
        result = provision_device(
            device_id=device_id,
            employee_name=employee_name,
            provisioning_code=code,
            machine_name=machine_name,
            api_base_url=api_base_url,
            machine_fingerprint=machine_fingerprint,
            hd_volume_serial=hd_volume_serial,
            hd_disk_serial_hash=hd_disk_serial_hash,
            base_path=base_dir,
        )

    except ProvisioningError as error:
        if error.code in CONSUMED_OR_DEAD_CODE_ERRORS:
            try:
                prov_path.unlink(missing_ok=True)
            except OSError:
                pass

        raise

    if result.get("code_type") == "permanent":
        write_protected_auth_file(base_dir, device_id, employee_name, code.strip())

    try:
        prov_path.unlink(missing_ok=True)
    except OSError:
        pass

    return result


def try_auto_provision_from_file(
    base_path,
    device_id,
    employee_name,
    machine_name=None,
    api_base_url=None,
):
    """Compatibilidade com chamadas anteriores: delega para try_auto_provision_from_hd."""
    return try_auto_provision_from_hd(
        base_path=base_path,
        device_id=device_id,
        employee_name=employee_name,
        machine_name=machine_name,
        api_base_url=api_base_url,
    )


def send_inventory(
    iatr,
    report_content,
    computer_name,
    client_name,
    employee_name,
    allow_clone=False,
    device_id=None,
    api_base_url=None,
    hd_volume_serial=None,
    base_path=None,
):
    # VALIDAR IATR
    iatr = str(iatr).strip()

    if not iatr.isdigit() or len(iatr) > 20:
        raise ValueError(
            "O IATR deve conter somente números, "
            "com no máximo 20 dígitos."
        )

    # VALIDAR RELATÓRIO
    if not isinstance(report_content, str) or not report_content.strip():
        raise ValueError(
            "O conteúdo do relatório está vazio ou inválido."
        )

    # VALIDAR COMPUTADOR
    if not computer_name or not str(computer_name).strip():
        raise ValueError("O nome do computador é obrigatório.")

    # VALIDAR CLIENTE
    if (
        not isinstance(client_name, str)
        or not client_name.strip()
        or len(client_name.strip()) > 150
    ):
        raise ValueError(
            "O nome do cliente é obrigatório "
            "e deve ter até 150 caracteres."
        )

    # VALIDAR FUNCIONÁRIO E DISPOSITIVO
    if employee_name not in EMPLOYEES:
        raise ValueError("Funcionário inválido ou não cadastrado.")

    device_id = validate_device_id(device_id)

    # VALIDAR CONFIRMAÇÃO DE CLONE
    if not isinstance(allow_clone, bool):
        raise ValueError("O parâmetro allow_clone deve ser True ou False.")

    # RECUPERAR CREDENCIAL INDIVIDUAL DO WINDOWS
    api_key = get_device_credential(device_id)

    if not api_key:
        raise AuthenticationError(
            "CREDENTIAL_MISSING",
            "Credencial do dispositivo não encontrada no Windows.",
            status_code=401,
        )

    # PREPARAR DADOS
    payload = {
        "report_content": report_content,
        "computer_name": str(computer_name).strip(),
        "client_name": client_name.strip(),
        "employee_name": employee_name,
        "allow_clone": allow_clone,
    }

    vol_serial = hd_volume_serial

    if not vol_serial and base_path:
        vol_serial = get_drive_volume_serial(base_path)

    headers = {
        "x-api-key": api_key,
        "x-device-id": device_id,
    }

    if vol_serial:
        headers["x-hd-volume-serial"] = vol_serial

    base_url = normalize_api_base_url(api_base_url)
    url = f"{base_url}/api/assets/{iatr}/inventories"

    # ENVIAR REQUISIÇÃO
    try:
        return _request_json(
            url,
            method="POST",
            headers=headers,
            payload=payload,
            timeout=TIMEOUT,
        )

    except urllib.error.HTTPError as error:
        error_data, api_message = _parse_http_error(error)

        if (
            error.code == 409
            and error_data.get("codigo") == "IATR_DUPLICADO"
        ):
            raise DuplicateIATRError(
                iatr=error_data.get("iatr", iatr),
                message=error_data.get(
                    "mensagem",
                    "Este IATR já está cadastrado.",
                ),
            ) from error

        error_code = error_data.get("codigo")

        if error.code == 401 or error_code in AUTH_ERROR_CODES:
            raise AuthenticationError(
                error_code or "CREDENTIAL_INVALID",
                api_message,
                status_code=error.code,
            ) from error

        raise RuntimeError(
            f"Erro HTTP {error.code}: {api_message}"
        ) from error


# ============================================================
# REPORT MANAGER API CLIENT
# Comunicação autenticada com o gerenciador central de relatórios.
# ============================================================

def _report_api_request(
    endpoint,
    method,
    device_id,
    api_base_url=None,
    base_path=None,
    params=None,
    payload=None,
):
    """Executa uma operação autenticada no gerenciador de relatórios."""

    import urllib.parse

    device_id = validate_device_id(device_id)
    api_key = get_device_credential(device_id)

    if not api_key:
        raise AuthenticationError(
            "CREDENTIAL_MISSING",
            "Credencial do dispositivo não encontrada no Windows.",
            status_code=401,
        )

    headers = {
        "x-api-key": api_key,
        "x-device-id": device_id,
    }

    if base_path:
        vol_serial = get_drive_volume_serial(base_path)

        if vol_serial:
            headers["x-hd-volume-serial"] = vol_serial

    base_url = normalize_api_base_url(api_base_url)
    url = f"{base_url}{endpoint}"

    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"

    try:
        return _request_json(
            url,
            method=method,
            headers=headers,
            payload=payload,
            timeout=TIMEOUT,
        )

    except urllib.error.HTTPError as error:
        error_data, api_message = _parse_http_error(error)

        # O reportManagerRoutes.js retorna a mensagem no campo "error".
        api_message = (
            error_data.get("error")
            or error_data.get("erro")
            or error_data.get("mensagem")
            or api_message
        )

        error_code = error_data.get("codigo")

        if (
            error.code == 401
            or error.code == 403
            or error_code in AUTH_ERROR_CODES
        ):
            raise AuthenticationError(
                error_code or "CREDENTIAL_INVALID",
                api_message,
                status_code=error.code,
            ) from error

        raise RuntimeError(
            f"Erro HTTP {error.code}: {api_message}"
        ) from error


def list_reports(
    device_id,
    root="normal",
    path="",
    api_base_url=None,
    base_path=None,
):
    """Lista pastas e arquivos TXT de uma raiz autorizada."""

    if root not in ("normal", "permanent"):
        raise ValueError("Raiz de relatórios inválida.")

    if not isinstance(path, str):
        raise ValueError("O caminho da pasta deve ser texto.")

    return _report_api_request(
        "/api/reports",
        method="GET",
        device_id=device_id,
        api_base_url=api_base_url,
        base_path=base_path,
        params={
            "root": root,
            "path": path,
        },
    )


def search_reports(
    device_id,
    query,
    root="all",
    scope="all",
    api_base_url=None,
    base_path=None,
):
    """Pesquisa relatórios por IATR, nome ou caminho nas raízes autorizadas."""

    if root not in ("all", "normal", "permanent"):
        raise ValueError("Raiz de relatórios inválida.")

    if scope not in ("all", "legado"):
        raise ValueError("Escopo de busca inválido.")

    if not isinstance(query, str) or not query.strip():
        return {"query": "", "total": 0, "items": []}

    return _report_api_request(
        "/api/reports/search",
        method="GET",
        device_id=device_id,
        api_base_url=api_base_url,
        base_path=base_path,
        params={
            "q": query.strip(),
            "root": root,
            "scope": scope,
        },
    )


def get_report_file(
    device_id,
    path,
    root="normal",
    api_base_url=None,
    base_path=None,
):
    """Obtém o conteúdo de um relatório TXT."""

    if root not in ("normal", "permanent"):
        raise ValueError("Raiz de relatórios inválida.")

    if not isinstance(path, str) or not path.strip():
        raise ValueError("Informe o caminho do relatório.")

    return _report_api_request(
        "/api/reports/file",
        method="GET",
        device_id=device_id,
        api_base_url=api_base_url,
        base_path=base_path,
        params={
            "root": root,
            "path": path,
        },
    )


def save_report_file(
    device_id,
    path,
    content,
    root="normal",
    api_base_url=None,
    base_path=None,
):
    """Salva o conteúdo de um relatório TXT no servidor."""

    if root not in ("normal", "permanent"):
        raise ValueError("Raiz de relatórios inválida.")

    if not isinstance(path, str) or not path.strip():
        raise ValueError("Informe o caminho do relatório.")

    if not isinstance(content, str):
        raise ValueError("O conteúdo do relatório deve ser texto.")

    return _report_api_request(
        "/api/reports/file",
        method="PUT",
        device_id=device_id,
        api_base_url=api_base_url,
        base_path=base_path,
        payload={
            "root": root,
            "path": path,
            "content": content,
        },
    )


def rename_report_file(
    device_id,
    source_path,
    new_name,
    root="normal",
    api_base_url=None,
    base_path=None,
):
    """Renomeia um arquivo ou pasta na mesma pasta do servidor."""

    if root not in ("normal", "permanent"):
        raise ValueError("Raiz de relatórios inválida.")

    if not isinstance(source_path, str) or not source_path.strip():
        raise ValueError("Informe o caminho do relatório.")

    if not isinstance(new_name, str) or not new_name.strip():
        raise ValueError("Informe o novo nome do relatório.")

    return _report_api_request(
        "/api/reports/rename",
        method="POST",
        device_id=device_id,
        api_base_url=api_base_url,
        base_path=base_path,
        payload={
            "root": root,
            "path": source_path,
            "newName": new_name,
        },
    )


def delete_report_file(
    device_id,
    path,
    root="normal",
    api_base_url=None,
    base_path=None,
):
    """Remove um relatório TXT do servidor."""

    if root not in ("normal", "permanent"):
        raise ValueError("Raiz de relatórios inválida.")

    if not isinstance(path, str) or not path.strip():
        raise ValueError("Informe o caminho do relatório.")

    return _report_api_request(
        "/api/reports/file",
        method="DELETE",
        device_id=device_id,
        api_base_url=api_base_url,
        base_path=base_path,
        payload={
            "root": root,
            "path": path,
        },
    )


def move_report_file(
    device_id,
    source_path,
    destination_path,
    source_root="normal",
    destination_root="normal",
    api_base_url=None,
    base_path=None,
):
    """Move um arquivo TXT ou uma pasta para uma pasta existente."""

    if source_root not in ("normal", "permanent"):
        raise ValueError("Raiz de origem inválida.")

    if destination_root not in ("normal", "permanent"):
        raise ValueError("Raiz de destino inválida.")

    if not isinstance(source_path, str) or not source_path.strip():
        raise ValueError("Informe o caminho de origem.")

    if not isinstance(destination_path, str):
        raise ValueError("A pasta de destino deve ser texto.")

    return _report_api_request(
        "/api/reports/move",
        method="POST",
        device_id=device_id,
        api_base_url=api_base_url,
        base_path=base_path,
        payload={
            "sourceRoot": source_root,
            "sourcePath": source_path,
            "destinationRoot": destination_root,
            "destinationPath": destination_path,
        },
    )


# ============================================================
# CONECTIVIDADE COM ROTA TEMPORÁRIA E FILA DE PENDENTES NO HD
# ============================================================


def parse_api_host_port(api_base_url):
    """Extrai (host, port) a partir da URL da API normalizada."""
    base_url = normalize_api_base_url(api_base_url)
    parsed = urllib.parse.urlparse(base_url)
    host = parsed.hostname
    if not host:
        raise ValueError("URL da API sem host válido.")
    if parsed.port is not None:
        port = parsed.port
    elif parsed.scheme.lower() == "https":
        port = 443
    else:
        port = 80
    return host, port


def is_network_runtime_error(exc):
    """Retorna True se a exceção indicar falha de rede ou tempo limite."""
    if not isinstance(exc, RuntimeError):
        return False
    if isinstance(exc, (AuthenticationError, ProvisioningError, DuplicateIATRError)):
        return False
    msg = str(exc)
    return msg.startswith("Falha de conex") or msg.startswith("Tempo limite")


def probe_tcp(host, port, timeout=DIRECT_PROBE_TIMEOUT, source_ip=None):
    """Testa conectividade TCP com o servidor, opcionalmente fixando o IP de origem."""
    src = (source_ip, 0) if source_ip else None
    try:
        with socket.create_connection((host, port), timeout=timeout, source_address=src):
            return True
    except OSError:
        return False


def _build_candidate_temp_ips(
    server_host,
    start_octet=TEMP_IP_START_DEFAULT,
    end_octet=TEMP_IP_END_DEFAULT,
):
    """Gera e embaralha IPs candidatos na mesma sub-rede /24 privada do servidor."""
    try:
        ip_obj = ipaddress.IPv4Address(str(server_host).strip())
    except ValueError:
        return []

    if not ip_obj.is_private or ip_obj.is_loopback:
        return []

    octets = str(ip_obj).split(".")
    prefix = ".".join(octets[:3])
    server_octet = int(octets[3])
    low = max(2, int(start_octet))
    high = min(254, int(end_octet))
    if low > high:
        return []

    candidates = [
        f"{prefix}.{octet}"
        for octet in range(low, high + 1)
        if octet != server_octet
    ]
    random.shuffle(candidates)
    return candidates


def _run_hidden_powershell(script, timeout=25):
    """Executa um script PowerShell sem abrir janela visível."""
    kwargs = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": timeout,
    }
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if creationflags:
        kwargs["creationflags"] = creationflags

    return subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            script,
        ],
        **kwargs,
    )


def _list_eligible_static_ethernet_adapters(subnet_prefix):
    """Lista adaptadores Ethernet físicos com DHCP desabilitado e fora da sub-rede alvo."""
    if os.name != "nt":
        return []

    ps_script = f"""
$prefix = '{subnet_prefix}'
$adapters = @(Get-NetAdapter -ErrorAction SilentlyContinue | Where-Object {{
    $_.Status -eq 'Up' -and
    $_.HardwareInterface -eq $true -and
    $_.MediaType -eq '802.3' -and
    $_.PhysicalMediaType -notmatch '802\\.11|Wireless|Bluetooth' -and
    $_.InterfaceDescription -notmatch 'Wi-Fi|Wireless|WLAN|Bluetooth|Virtual|Hyper-V|VMware|VirtualBox|VPN|TAP|Loopback'
}})
$eligible = @()
foreach ($a in $adapters) {{
    $idx = [int]$a.InterfaceIndex
    $ipIf = Get-NetIPInterface -InterfaceIndex $idx -AddressFamily IPv4 -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $ipIf -or $ipIf.Dhcp.ToString() -ne 'Disabled') {{ continue }}
    $ips = @(Get-NetIPAddress -InterfaceIndex $idx -AddressFamily IPv4 -ErrorAction SilentlyContinue | Select-Object -ExpandProperty IPAddress)
    if ($ips | Where-Object {{ $_ -like "$prefix*" }}) {{ continue }}
    $eligible += [PSCustomObject]@{{ if_index = $idx; if_name = [string]$a.Name }}
}}
ConvertTo-Json -InputObject @($eligible) -Compress
"""
    try:
        proc = _run_hidden_powershell(ps_script, timeout=15)
    except Exception:
        return []

    if proc.returncode != 0:
        return []

    raw = (proc.stdout or "").strip()
    if not raw:
        return []

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return []

    if isinstance(parsed, dict):
        parsed = [parsed]
    if not isinstance(parsed, list):
        return []

    result = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        idx = item.get("if_index")
        name = item.get("if_name")
        if isinstance(idx, int) and isinstance(name, str):
            result.append({"if_index": idx, "if_name": name})
    return result


def _remove_temp_ip(if_index, ip_address):
    """Remove o IP temporário do ActiveStore do Windows sem lançar exceções."""
    if os.name != "nt" or not ip_address:
        return

    ps_script = f"""
Remove-NetIPAddress -InterfaceIndex {int(if_index)} -IPAddress '{ip_address}' -PolicyStore ActiveStore -Confirm:$false -ErrorAction SilentlyContinue
$still = Get-NetIPAddress -InterfaceIndex {int(if_index)} -IPAddress '{ip_address}' -PolicyStore ActiveStore -ErrorAction SilentlyContinue
if ($still) {{
    netsh interface ipv4 delete address name={int(if_index)} address={ip_address} store=active | Out-Null
}}
"""
    try:
        _run_hidden_powershell(ps_script, timeout=15)
    except Exception:
        pass


def _acquire_temp_ip_on_static_ethernet(
    server_host,
    server_port,
    start_octet=TEMP_IP_START_DEFAULT,
    end_octet=TEMP_IP_END_DEFAULT,
):
    """
    Adiciona um IP temporário (PolicyStore ActiveStore, SkipAsSource=true) em
    uma placa Ethernet com IP manual de outra sub-rede e valida acesso ao servidor.
    """
    if os.name != "nt":
        return None

    candidates = _build_candidate_temp_ips(server_host, start_octet, end_octet)
    if not candidates:
        return None

    subnet_prefix = ".".join(str(server_host).split(".")[:3]) + "."
    adapters = _list_eligible_static_ethernet_adapters(subnet_prefix)
    if not adapters:
        return None

    sample_ips = candidates[:5]
    ps_candidates = ", ".join(f"'{ip}'" for ip in sample_ips)

    for adapter in adapters:
        idx = adapter["if_index"]
        if_name = adapter["if_name"]

        ps_script = f"""
$idx = {idx}
$candidates = @({ps_candidates})
foreach ($ip in $candidates) {{
    try {{
        New-NetIPAddress -InterfaceIndex $idx -IPAddress $ip -PrefixLength 24 -SkipAsSource $true -PolicyStore ActiveStore -ErrorAction Stop | Out-Null
    }} catch {{
        continue
    }}
    $state = ''
    for ($i = 0; $i -lt 16; $i++) {{
        Start-Sleep -Milliseconds 250
        $obj = Get-NetIPAddress -InterfaceIndex $idx -IPAddress $ip -PolicyStore ActiveStore -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($obj) {{
            $state = $obj.AddressState.ToString()
            if ($state -eq 'Preferred' -or $state -eq 'Duplicate') {{ break }}
        }}
    }}
    if ($state -eq 'Preferred') {{
        ConvertTo-Json -InputObject ([PSCustomObject]@{{ ok = $true; ip = $ip }}) -Compress
        exit 0
    }}
    Remove-NetIPAddress -InterfaceIndex $idx -IPAddress $ip -PolicyStore ActiveStore -Confirm:$false -ErrorAction SilentlyContinue
}}
ConvertTo-Json -InputObject ([PSCustomObject]@{{ ok = $false }}) -Compress
"""
        try:
            proc = _run_hidden_powershell(ps_script, timeout=30)
        except Exception:
            continue

        if proc.returncode != 0:
            continue

        raw = (proc.stdout or "").strip()
        try:
            res = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            res = {}

        if not isinstance(res, dict) or not res.get("ok"):
            continue

        chosen_ip = res.get("ip")
        if not chosen_ip:
            continue

        if probe_tcp(server_host, server_port, timeout=TEMP_IP_PROBE_TIMEOUT, source_ip=chosen_ip):
            return {"if_index": idx, "if_name": if_name, "ip": chosen_ip}

        _remove_temp_ip(idx, chosen_ip)

    return None


def _cleanup_all_temp_ips():
    """Garante remoção de quaisquer IPs temporários ativos ao encerrar o processo."""
    with _TEMP_IP_LOCK:
        entries = list(_ACTIVE_TEMP_ROUTES.values())
        _ACTIVE_TEMP_ROUTES.clear()
    for entry in entries:
        _remove_temp_ip(entry["if_index"], entry["ip"])


atexit.register(_cleanup_all_temp_ips)


class ApiConnectivitySession:
    """
    Gerenciador de contexto que garante conectividade com o servidor SHARK-API.
    Se a conexão direta falhar e houver placa Ethernet com IP estático em outra
    sub-rede, cria uma rota temporária em ActiveStore e remove ao encerrar.
    """

    def __init__(
        self,
        api_base_url,
        temp_ip_start=TEMP_IP_START_DEFAULT,
        temp_ip_end=TEMP_IP_END_DEFAULT,
        on_status=None,
    ):
        self.api_base_url = api_base_url
        self.temp_ip_start = temp_ip_start
        self.temp_ip_end = temp_ip_end
        self.on_status = on_status

        self.connected = False
        self.used_temp_ip = False
        self.source_ip = None
        self.if_name = None
        self.reason = None

        self._host = None
        self._owns_ref = False
        self._closed = False

    def enter(self):
        host, port = parse_api_host_port(self.api_base_url)
        self._host = host

        with _TEMP_IP_LOCK:
            existing = _ACTIVE_TEMP_ROUTES.get(host)
            if existing and probe_tcp(
                host, port, timeout=TEMP_IP_PROBE_TIMEOUT, source_ip=existing["ip"]
            ):
                existing["refs"] += 1
                self._owns_ref = True
                self.connected = True
                self.used_temp_ip = True
                self.source_ip = existing["ip"]
                self.if_name = existing["if_name"]
                return self

        if probe_tcp(host, port, timeout=DIRECT_PROBE_TIMEOUT):
            self.connected = True
            self.used_temp_ip = False
            self.source_ip = None
            return self

        if callable(self.on_status):
            try:
                self.on_status("Rede diferente detectada. Configurando rota temporaria...")
            except Exception:
                pass

        with _TEMP_IP_LOCK:
            existing = _ACTIVE_TEMP_ROUTES.get(host)
            if existing and probe_tcp(
                host, port, timeout=TEMP_IP_PROBE_TIMEOUT, source_ip=existing["ip"]
            ):
                existing["refs"] += 1
                self._owns_ref = True
                self.connected = True
                self.used_temp_ip = True
                self.source_ip = existing["ip"]
                self.if_name = existing["if_name"]
                return self

            acquired = _acquire_temp_ip_on_static_ethernet(
                host,
                port,
                start_octet=self.temp_ip_start,
                end_octet=self.temp_ip_end,
            )
            if acquired:
                _ACTIVE_TEMP_ROUTES[host] = {
                    "if_index": acquired["if_index"],
                    "if_name": acquired["if_name"],
                    "ip": acquired["ip"],
                    "refs": 1,
                }
                self._owns_ref = True
                self.connected = True
                self.used_temp_ip = True
                self.source_ip = acquired["ip"]
                self.if_name = acquired["if_name"]
                return self

        self.connected = False
        self.used_temp_ip = False
        self.source_ip = None
        self.reason = "Nao foi possivel alcancar o servidor SHARK-API."
        return self

    def close(self):
        if self._closed:
            return
        self._closed = True

        if not self._owns_ref or not self._host:
            return
        self._owns_ref = False

        to_remove = None
        with _TEMP_IP_LOCK:
            entry = _ACTIVE_TEMP_ROUTES.get(self._host)
            if entry:
                entry["refs"] -= 1
                if entry["refs"] <= 0:
                    _ACTIVE_TEMP_ROUTES.pop(self._host, None)
                    to_remove = (entry["if_index"], entry["ip"])

        if to_remove:
            _remove_temp_ip(*to_remove)

    def __enter__(self):
        return self.enter()

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False


def get_pending_dir(base_path):
    """Retorna o caminho da pasta de inventários pendentes no HD."""
    return Path(base_path) / PENDING_DIR_NAME


def save_pending_inventory(
    base_path,
    *,
    iatr,
    report_content,
    computer_name,
    client_name,
    employee_name,
    device_id,
    allow_clone=False,
):
    """Grava um inventário na fila offline (Pendentes/) de forma atômica."""
    pending_dir = get_pending_dir(base_path)
    pending_dir.mkdir(parents=True, exist_ok=True)

    now = datetime.datetime.now()
    timestamp = now.strftime("%Y%m%d-%H%M%S")
    safe_iatr = re.sub(r"[^0-9A-Za-z_-]", "_", str(iatr).strip()) or "0"
    filename = f"{timestamp}_{safe_iatr}_{uuid.uuid4().hex[:8]}.json"
    final_path = pending_dir / filename
    tmp_path = pending_dir / f".{filename}.tmp"

    record = {
        "version": 1,
        "queued_at": now.isoformat(timespec="seconds"),
        "iatr": str(iatr).strip(),
        "client_name": str(client_name).strip(),
        "employee_name": str(employee_name).strip(),
        "device_id": str(device_id).strip(),
        "computer_name": str(computer_name).strip(),
        "allow_clone": bool(allow_clone),
        "report_content": report_content,
    }

    tmp_path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp_path, final_path)
    return final_path


def list_pending_inventories(base_path):
    """Lista os arquivos JSON na fila Pendentes ordenados do mais antigo ao mais novo."""
    pending_dir = get_pending_dir(base_path)
    if not pending_dir.is_dir():
        return []
    files = [
        p for p in pending_dir.iterdir()
        if p.is_file() and p.suffix.lower() == ".json" and not p.name.startswith(".")
    ]
    files.sort(key=lambda p: p.name)
    return files


def load_pending_inventory(file_path):
    """Lê e valida um item da fila de inventários pendentes."""
    data = json.loads(Path(file_path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Arquivo de inventário pendente inválido (não é objeto JSON).")

    required = ("iatr", "report_content", "computer_name", "client_name", "employee_name")
    for field in required:
        val = data.get(field)
        if not isinstance(val, str) or not val.strip():
            raise ValueError(f"Campo obrigatório ausente no inventário pendente: {field}")

    return data


def remove_pending_inventory(file_path):
    """Remove um arquivo da fila de inventários pendentes."""
    Path(file_path).unlink(missing_ok=True)
