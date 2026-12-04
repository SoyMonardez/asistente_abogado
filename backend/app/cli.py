"""Comandos de administración: python -m app.cli <comando>"""
import argparse
import getpass
import os
import secrets
import sys
from datetime import date
from pathlib import Path

from sqlalchemy import select

from . import infoleg
from .auth import Acceso
from .config import RAIZ, obtener_config
from .corpus import Corpus, DatosFuente
from .db import Bases
from .fuentes import Sitios
from .migraciones import migrar
from .modelos_privados import Estudio
from .presupuesto import Presupuesto
from .router_modelos import Router


def preparar(_):
    """Crea .env con una clave de cifrado nueva. Nunca pisa uno existente ni muestra la clave."""
    ejemplo = (RAIZ / ".env.example").read_text("utf-8")
    texto = ejemplo.replace("ASISTENTE_CLAVE_DB=\n", f"ASISTENTE_CLAVE_DB={secrets.token_hex(32)}\n")
    try:
        fd = os.open(RAIZ / ".env", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        sys.exit("Ya existe .env: no se tocó.")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(texto)
    print("Se creó .env. Guardá una copia segura: sin esa clave no se pueden abrir las bases.")


def _bases() -> Bases:
    c = obtener_config()
    b = Bases(c.carpeta, c.clave_db.get_secret_value())
    migrar(b)
    return b


def cmd_migrar(_):
    _bases()
    print("Bases al día.")


def crear_usuario(a):
    b, c = _bases(), obtener_config()
    clave = getpass.getpass("Contraseña (12 caracteres o más): ")
    if clave != getpass.getpass("Repetila: "):
        sys.exit("No coinciden.")
    with b.privada.lectura() as s:
        estudios = s.scalars(select(Estudio.id)).all()
    try:
        u = Acceso(b.privada).crear_usuario(usuario=a.usuario, nombre=a.nombre, rol=a.rol, clave=clave,
                                            estudio_id=estudios[0] if estudios else None)
    except ValueError as e:
        sys.exit(str(e))
    Presupuesto(b.privada, Router(c.config_dir / "modelos.yaml")).crear_bolsas(u.estudio_id)
    print(f"Listo: ya podés entrar como {u.usuario}.")


def importar_infoleg(a):
    n, m = infoleg.importar(_bases().publica, a.fichas, a.modificadas, a.datos_al)
    print(f"{n} fichas y {m} modificaciones. Datos al {a.datos_al:%d/%m/%Y}.")


def cargar_biblioteca(a):
    """Leyes de base: nacionales desde argentina.gob.ar y códigos de San Juan desde su Digesto oficial."""
    import yaml
    from datetime import datetime, timezone

    from .normativa import ErrorNormativa, Normativa, descargar

    c, b = obtener_config(), _bases()
    lista = yaml.safe_load((c.config_dir / "biblioteca.yaml").read_text("utf-8"))
    corpus = Corpus(b.publica)
    normativa = Normativa(b.publica, corpus)
    sitios = Sitios(c.config_dir / "fuentes.yaml")
    fallas = 0
    for n in lista.get("nacional") or []:
        try:
            _, nueva = normativa.traer(int(n["infoleg_id"]))
            print(f"{'Cargada' if nueva else 'Ya estaba'}: {n['nombre']}", flush=True)
        except ErrorNormativa as e:
            fallas += 1
            print(f"No se pudo: {n['nombre']} ({e})", flush=True)
    for n in lista.get("san_juan") or []:
        sitio = sitios.de(n["url"])
        try:
            if sitio is None:
                raise ErrorNormativa("el sitio no está en fuentes.yaml")
            contenido = descargar(normativa.cliente, n["url"], dominios=(sitio.dominio,), maximo=15 * 1024 * 1024)
            _, nueva = corpus.agregar(DatosFuente("norma", n["titulo"], "san_juan", numero=n.get("numero"),
                                                  oficial=True, url=n["url"]),
                                      contenido, metodo="descarga", consultada_en=datetime.now(timezone.utc))
            print(f"{'Cargada' if nueva else 'Ya estaba'}: {n['titulo']}", flush=True)
        except (ErrorNormativa, ValueError) as e:
            fallas += 1
            print(f"No se pudo: {n['titulo']} ({e})", flush=True)
    if fallas:
        sys.exit(f"Terminó con {fallas} norma(s) sin cargar.")


def agregar_fuente(a):
    sitio = Sitios(obtener_config().config_dir / "fuentes.yaml").de(a.url)
    datos = DatosFuente(a.tipo, a.titulo, a.jurisdiccion, numero=a.numero, url=a.url,
                        oficial=sitio is not None and a.tipo != "doctrina", infoleg_id=a.infoleg_id)
    try:
        version, nueva = Corpus(_bases().publica).agregar(datos, a.archivo.read_bytes(), texto_al=a.texto_al)
    except ValueError as e:
        sys.exit(str(e))
    print(f"{'Cargada' if nueva else 'Ya estaba'}: {version} ({'oficial' if datos.oficial else 'no oficial'})")


def copia(a):
    from . import copias

    c = obtener_config()
    _bases()  # deja las bases al día antes de copiarlas
    destino = a.destino or c.copias
    carpeta = copias.hacer(c.carpeta, destino, c.clave_db.get_secret_value(), a.conservar)
    print(f"Copia verificada en {carpeta}. Recordá: sin la clave del .env no se puede abrir.")


def verificar_copia(a):
    from . import copias

    problemas = copias.verificar(a.carpeta, obtener_config().clave_db.get_secret_value())
    if problemas:
        sys.exit("Copia con problemas: " + "; ".join(problemas))
    print("Copia en buen estado.")


def restaurar(a):
    from . import copias

    if not a.confirmar:
        sys.exit("Detené la aplicación y el trabajador, y repetí con --confirmar.")
    c = obtener_config()
    try:
        aparte = copias.restaurar(a.carpeta, c.carpeta, c.clave_db.get_secret_value())
    except RuntimeError as e:
        sys.exit(str(e))
    print(f"Restaurada. Las bases anteriores quedaron en {aparte}.")


def evaluar(a):
    from . import evaluacion
    from .busqueda import BuscadorFTS5
    from .expedientes import Expedientes
    from .ia import ErrorIA, crear_ia
    from .investigacion import Investigador
    from .modelos_privados import Usuario

    c, b = obtener_config(), _bases()
    router = Router(c.config_dir / "modelos.yaml")
    if a.probar_apagada:
        # Solo en memoria y solo para esta corrida: modelos.yaml no cambia.
        f = router.catalogo.funciones[a.modo]
        router.catalogo.funciones[a.modo] = f.model_copy(update={"habilitado": True})
    with b.privada.lectura() as s:
        u = s.scalar(select(Usuario).where(Usuario.usuario == a.usuario.strip().lower()))
    if u is None or u.rol != "admin":
        sys.exit("La evaluación se corre con una cuenta admin: gasta de la bolsa interna, no de la de la abogada.")
    try:
        ia = crear_ia(c.modo_ia, router, c.clave("anthropic_api_key"))
    except ErrorIA as e:
        sys.exit(str(e))
    from .normativa import Normativa, habilitada

    corpus = Corpus(b.publica)
    normativa = Normativa(b.publica, corpus) if not ia.simulado and habilitada(c.config_dir) else None
    inv = Investigador(corpus=corpus, buscador=BuscadorFTS5(b.publica), router=router,
                       presupuesto=Presupuesto(b.privada, router), ia=ia, expedientes=Expedientes(b.privada),
                       normativa=normativa)
    filas = evaluacion.evaluar(inv, b.privada, u, evaluacion.cargar(a.archivo), a.modo)
    print(f"Informe: {evaluacion.informe(filas, c.carpeta / 'evaluaciones', ia.simulado)}")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="python -m app.cli")
    sub = p.add_subparsers(required=True)
    sub.add_parser("preparar", help="crea .env con una clave nueva").set_defaults(f=preparar)
    sub.add_parser("migrar", help="crea o actualiza las bases").set_defaults(f=cmd_migrar)
    u = sub.add_parser("crear-usuario")
    u.add_argument("usuario", help="nombre para entrar, sin espacios (por ejemplo: andrea)")
    u.add_argument("nombre")
    u.add_argument("rol", choices=["abogada", "admin"])
    u.set_defaults(f=crear_usuario)
    i = sub.add_parser("importar-infoleg")
    i.add_argument("fichas", type=Path)
    i.add_argument("modificadas", type=Path)
    i.add_argument("--datos-al", type=date.fromisoformat, required=True, help="fecha de los datos, AAAA-MM-DD")
    i.set_defaults(f=importar_infoleg)
    sub.add_parser("cargar-biblioteca", help="baja las leyes de config/biblioteca.yaml de los sitios oficiales"
                   ).set_defaults(f=cargar_biblioteca)
    g = sub.add_parser("agregar-fuente", help="carga una norma o doctrina (los fallos, desde la aplicación)")
    g.add_argument("archivo", type=Path)
    g.add_argument("titulo")
    g.add_argument("jurisdiccion")
    g.add_argument("--tipo", choices=["norma", "doctrina"], default="norma")
    g.add_argument("--numero")
    g.add_argument("--url")
    g.add_argument("--texto-al", type=date.fromisoformat, help="fecha hasta la que está actualizado el texto")
    g.add_argument("--infoleg-id", type=int)
    g.set_defaults(f=agregar_fuente)
    k = sub.add_parser("copia", help="copia cifrada y verificada de las dos bases")
    k.add_argument("--destino", type=Path, help="carpeta de copias (por defecto ASISTENTE_COPIAS)")
    k.add_argument("--conservar", type=int, default=14, help="cuántas copias guardar")
    k.set_defaults(f=copia)
    v = sub.add_parser("verificar-copia", help="comprueba que una copia se abre y está íntegra")
    v.add_argument("carpeta", type=Path)
    v.set_defaults(f=verificar_copia)
    r = sub.add_parser("restaurar", help="vuelve a una copia (con la aplicación detenida)")
    r.add_argument("carpeta", type=Path)
    r.add_argument("--confirmar", action="store_true")
    r.set_defaults(f=restaurar)
    e = sub.add_parser("evaluar", help="corre casos de prueba y arma un informe para calificar")
    e.add_argument("archivo", type=Path)
    e.add_argument("--modo", choices=["investigar", "investigar_profundo", "investigar_intermedio"], default="investigar")
    e.add_argument("--usuario", required=True, help="cuenta admin que paga la evaluación (bolsa interna)")
    e.add_argument("--probar-apagada", action="store_true", help="permite evaluar una función apagada, como Sonnet")
    e.set_defaults(f=evaluar)
    a = p.parse_args(argv)
    a.f(a)


if __name__ == "__main__":
    main()
