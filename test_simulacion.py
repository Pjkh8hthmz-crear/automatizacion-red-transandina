"""Prueba basica: el modo simulado debe terminar sin excepciones."""
import subprocess
import sys


def test_simulacion_no_se_detiene():
    """Un nodo con timeout no debe detener el script (codigo de salida 0)."""
    result = subprocess.run([sys.executable, "respaldo_auditoria.py", "--simulate"],
                            capture_output=True, text=True)
    assert result.returncode == 0
    assert "nodo-centro" in result.stdout and "FALLO_CONEXION" in result.stdout
