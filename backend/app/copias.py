"""Copias de seguridad de las dos bases. Quedan cifradas con la misma clave: sin el .env no sirven de nada,
así que la clave se guarda aparte (nunca junto a las copias)."""
import shutil
from datetime import datetime
from pathlib import Path

from sqlcipher3 import dbapi2 as sqlcipher

BASES = ("publica", "privada")


def _abrir(ruta: Path, clave_hex: str):
    con = sqlcipher.connect(str(ruta))
    con.execute(f"PRAGMA key = \"x'{clave_hex}'\"")
    return con


def hacer(carpeta_datos: Path, destino: Path, clave_hex: str, conservar: int = 14) -> Path:
    """Copia consistente aunque la aplicación esté funcionando (sqlcipher_export lee una instantánea)."""
    carpeta = destino / datetime.now().strftime("%Y%m%d-%H%M%S")
    carpeta.mkdir(parents=True, mode=0o700)
    for nombre in BASES:
        con = _abrir(carpeta_datos / f"{nombre}.db", clave_hex)
        try:
            con.execute(f"ATTACH DATABASE ? AS copia KEY \"x'{clave_hex}'\"", (str(carpeta / f"{nombre}.db"),))
            con.execute("SELECT sqlcipher_export('copia')")
            con.execute("DETACH DATABASE copia")
        finally:
            con.close()
    problemas = verificar(carpeta, clave_hex)
    if problemas:
        raise RuntimeError("La copia no pasó la verificación: " + "; ".join(problemas))
    # Se borran las más viejas, nunca la recién hecha.
    for vieja in sorted(p for p in destino.iterdir() if p.is_dir())[:-max(conservar, 1)]:
        shutil.rmtree(vieja)
    return carpeta


def verificar(carpeta: Path, clave_hex: str) -> list[str]:
    """Lista vacía si las dos bases se abren con la clave y están íntegras."""
    problemas = []
    for nombre in BASES:
        ruta = carpeta / f"{nombre}.db"
        if not ruta.exists():
            problemas.append(f"falta {nombre}.db")
            continue
        try:
            con = _abrir(ruta, clave_hex)
            try:
                integridad = con.execute("PRAGMA integrity_check").fetchone()[0]
                tablas = con.execute("SELECT count(*) FROM sqlite_master WHERE type = 'table'").fetchone()[0]
            finally:
                con.close()
        except sqlcipher.DatabaseError:
            problemas.append(f"{nombre}.db no se abre con esta clave")
            continue
        if integridad != "ok" or tablas == 0:
            problemas.append(f"{nombre}.db está dañada")
    return problemas


def restaurar(carpeta: Path, carpeta_datos: Path, clave_hex: str) -> Path:
    """Con la aplicación detenida. Lo actual no se borra: queda aparte por si hay que volver atrás."""
    problemas = verificar(carpeta, clave_hex)
    if problemas:
        raise RuntimeError("No se restauró: " + "; ".join(problemas))
    aparte = carpeta_datos / f"antes-de-restaurar-{datetime.now():%Y%m%d-%H%M%S}"
    aparte.mkdir(mode=0o700)
    for nombre in BASES:
        for sufijo in ("", "-wal", "-shm"):
            actual = carpeta_datos / f"{nombre}.db{sufijo}"
            if actual.exists():
                actual.rename(aparte / actual.name)
        shutil.copy2(carpeta / f"{nombre}.db", carpeta_datos / f"{nombre}.db")
    return aparte
