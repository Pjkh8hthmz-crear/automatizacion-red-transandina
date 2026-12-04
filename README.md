# Automatizacion de red - Telecom Transandina

Script en Python que respalda y registra la running-config de nodos via SSH (Netmiko).

## Uso rapido
```
pip install -r requirements.txt
python respaldo_auditoria.py --simulate
```
## Credenciales
Se leen de variables de entorno (`NET_USER`, `NET_PASS`). Ver `.env.example`.
No subir nunca `.env`, respaldos ni logs al repositorio.

## Buenas practicas
- Docstring en cada funcion y comentarios `#` donde aclaran decisiones.
- Excepciones especificas y traceback registrado en el log JSON.
- Ramas protegidas, revision por Pull Request y CI (flake8 + pytest).
- Secret scanning y push protection activados en GitHub.
