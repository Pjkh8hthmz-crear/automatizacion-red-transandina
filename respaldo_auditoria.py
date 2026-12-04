"""Auditoria y respaldo de running-config via SSH (Netmiko).

Telecom Transandina - automatizacion de redes.

Credenciales: se leen SIEMPRE de variables de entorno (NET_USER, NET_PASS),
nunca del codigo. Uso:
    python respaldo_auditoria.py --simulate   # sin equipos reales
    python respaldo_auditoria.py              # modo real
"""
import os
import sys
import json
import time
import uuid
import hashlib
import logging
import traceback
from datetime import datetime, timezone

SIMULATE = "--simulate" in sys.argv

if SIMULATE:
    class NetmikoTimeoutException(Exception):
        """Simula el timeout de Netmiko (solo modo simulado)."""

    class NetmikoAuthenticationException(Exception):
        """Simula el fallo de autenticacion de Netmiko (solo modo simulado)."""
else:
    from netmiko import (ConnectHandler, NetmikoTimeoutException,
                         NetmikoAuthenticationException)

# --- Configuracion (valores no sensibles) ---
NODES = [
    {"name": "nodo-norte", "host": "10.20.1.1"},
    {"name": "nodo-centro", "host": "10.20.2.1"},
    {"name": "nodo-sur", "host": "10.20.3.1"},
]
MAX_RETRIES = int(os.environ.get("MAX_RETRIES", "3"))
BACKOFF_S = 0.1 if SIMULATE else 2
BACKUP_DIR = os.environ.get("BACKUP_DIR", "backups")
RUN_ID = uuid.uuid4().hex[:12]
SENSITIVE = {"password", "pass", "secret", "token"}


class JsonFormatter(logging.Formatter):
    """Formatea cada registro como una linea JSON con hora UTC."""

    def format(self, record):
        ts = datetime.fromtimestamp(record.created, timezone.utc)
        entry = {"ts": ts.isoformat(timespec="seconds"), "level": record.levelname,
                 "event": record.getMessage(), "run_id": RUN_ID}
        for key, value in getattr(record, "ctx", {}).items():
            entry[key] = "***" if key.lower() in SENSITIVE else value
        if record.exc_info:  # traceback completo para analisis de causa raiz
            entry["traceback"] = "".join(traceback.format_exception(*record.exc_info))
        return json.dumps(entry, ensure_ascii=False, default=str)


def setup_logger():
    """Crea el logger una sola vez (sin handlers duplicados)."""
    lg = logging.getLogger("transandina.audit")
    if not lg.handlers:
        lg.setLevel(logging.INFO)
        lg.propagate = False
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
        lg.addHandler(handler)
    return lg


logger = setup_logger()


def log(level, event, exc=False, **ctx):
    """Registra un evento; con exc=True adjunta el traceback."""
    logger.log(level, event, exc_info=exc, extra={"ctx": ctx})


def get_credentials():
    """Lee credenciales de variables de entorno; falla sin exponer valores."""
    if SIMULATE:
        return {"user": "simulado", "pass": "simulado"}
    user, password = os.environ.get("NET_USER"), os.environ.get("NET_PASS")
    if not user or not password:
        raise RuntimeError("Faltan variables de entorno NET_USER / NET_PASS")
    return {"user": user, "pass": password}


class FakeConn:
    """Conexion simulada con la misma interfaz minima que Netmiko."""

    def __init__(self, node):
        self.node = node

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def send_command(self, cmd, read_timeout=60):
        """Devuelve una configuracion de ejemplo."""
        return "\n".join(["hostname " + self.node["name"], "service password-encryption",
                          "ntp server 10.10.10.5", "logging host 10.10.10.50",
                          "line vty 0 4", " transport input ssh", "interface Loopback0",
                          " ip address " + self.node["host"] + " 255.255.255.255",
                          "router ospf 1", " network 10.20.0.0 0.0.255.255 area 0", "end"])


def open_connection(node, creds):
    """Abre la conexion SSH real o simulada."""
    if SIMULATE:
        if node["name"] == "nodo-centro":
            raise NetmikoTimeoutException("TCP connection timed out")
        return FakeConn(node)
    return ConnectHandler(device_type="cisco_ios", host=node["host"],
                          username=creds["user"], password=creds["pass"], conn_timeout=20)


def connect_with_retries(node, creds):
    """Conecta con reintentos y espera creciente; devuelve la sesion o None."""
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            conn = open_connection(node, creds)
            log(logging.INFO, "conexion_ok", node=node["name"], attempt=attempt)
            return conn
        except NetmikoTimeoutException:
            log(logging.WARNING, "timeout", exc=True, node=node["name"], attempt=attempt)
            time.sleep(BACKOFF_S * attempt)
        except NetmikoAuthenticationException:
            log(logging.ERROR, "auth_fallida", node=node["name"])
            return None
    log(logging.ERROR, "nodo_inalcanzable", node=node["name"], retries=MAX_RETRIES)
    return None


def save_backup(node, config):
    """Guarda el respaldo con hash SHA-256 y permisos 600; devuelve ruta y hash."""
    folder = os.path.join(BACKUP_DIR, node["name"])
    os.makedirs(folder, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = os.path.join(folder, f"{node['name']}_{stamp}.cfg")
    digest = hashlib.sha256((config + "\n").encode("utf-8")).hexdigest()
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(config + "\n")
    os.chmod(path, 0o600)
    with open(path + ".sha256", "w", encoding="utf-8") as fh:
        fh.write(f"{digest}  {os.path.basename(path)}\n")
    return path, digest


def process_node(node, creds):
    """Respalda un nodo; nunca propaga excepciones al exterior."""
    conn = connect_with_retries(node, creds)
    if conn is None:
        return {"node": node["name"], "status": "FALLO_CONEXION"}
    try:
        with conn:
            config = conn.send_command("show running-config", read_timeout=60)
        path, digest = save_backup(node, config)
        log(logging.INFO, "respaldo_guardado", node=node["name"], file=path, sha256=digest)
        return {"node": node["name"], "status": "OK"}
    except (OSError, ValueError):
        log(logging.ERROR, "error_durante_respaldo", exc=True, node=node["name"])
        return {"node": node["name"], "status": "FALLO_RESPALDO"}


def main():
    """Punto de entrada: respalda todos los nodos y resume el resultado."""
    log(logging.INFO, "inicio", modo="simulado" if SIMULATE else "real")
    creds = get_credentials()
    results = [process_node(n, creds) for n in NODES]
    ok = sum(r["status"] == "OK" for r in results)
    log(logging.INFO, "resumen", total=len(results), ok=ok, fallidos=len(results) - ok)
    for r in results:
        print(f"{r['node']:<12} -> {r['status']}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
