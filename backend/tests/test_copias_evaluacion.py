"""Copias de seguridad cifradas y evaluación de precisión."""
import pytest
from sqlalchemy import select

from app import copias, evaluacion
from app.busqueda import BuscadorFTS5
from app.corpus import Corpus
from app.expedientes import Expedientes
from app.ia import IASimulada
from app.investigacion import Investigador
from app.modelos_privados import Expediente, Movimiento
from app.router_modelos import FuncionDeshabilitada
from tests.test_investigacion import fuentes  # noqa: F401

CLAVE_DB = "ab" * 32


def test_copia_restaurar_y_clave_equivocada(bases, tmp_path, abogada):
    Expedientes(bases.privada).crear(abogada.estudio_id, caratula="Antes de la copia")
    carpeta = copias.hacer(tmp_path, tmp_path / "copias", CLAVE_DB)
    assert copias.verificar(carpeta, CLAVE_DB) == []
    assert (carpeta / "privada.db").read_bytes()[:15] != b"SQLite format 3"  # sigue cifrada
    assert any("no se abre" in p for p in copias.verificar(carpeta, "cd" * 32))

    Expedientes(bases.privada).crear(abogada.estudio_id, caratula="Después de la copia")
    bases.publica.motor.dispose()
    bases.privada.motor.dispose()
    aparte = copias.restaurar(carpeta, tmp_path, CLAVE_DB)
    assert (aparte / "privada.db").exists()  # lo anterior no se borra
    with bases.privada.lectura() as s:
        assert [e.caratula for e in s.scalars(select(Expediente))] == ["Antes de la copia"]


def test_copias_viejas_se_rotan(bases, tmp_path):
    destino = tmp_path / "copias"
    for vieja in ("20200101-000000", "20200102-000000", "20200103-000000"):
        (destino / vieja).mkdir(parents=True)
    nueva = copias.hacer(tmp_path, destino, CLAVE_DB, conservar=2)
    assert sorted(p.name for p in destino.iterdir()) == ["20200103-000000", nueva.name]


def test_copia_incompleta_no_se_restaura(tmp_path):
    (tmp_path / "rota").mkdir()
    with pytest.raises(RuntimeError, match="falta"):
        copias.restaurar(tmp_path / "rota", tmp_path, CLAVE_DB)


def _investigador(bases, router, presupuesto):
    return Investigador(corpus=Corpus(bases.publica), buscador=BuscadorFTS5(bases.publica), router=router,
                        presupuesto=presupuesto, ia=IASimulada(), expedientes=Expedientes(bases.privada))


def test_evaluacion_con_informe(bases, router, presupuesto, admin, fuentes, tmp_path):  # noqa: F811
    casos = [evaluacion.Caso(id="plazo", consulta="¿Cuál es el plazo para reclamar la indemnización?",
                             debe_citar=["Ley de Prueba art 1", "Código Inexistente art 99"]),
             evaluacion.Caso(id="vacio", consulta="Una consulta sobre marcas registradas")]
    filas = evaluacion.evaluar(_investigador(bases, router, presupuesto), bases.privada, admin, casos, "investigar")
    assert filas[0]["estado"] == "completa" and filas[0]["aprobadas"] >= 1
    assert filas[0]["cobertura"] == {"Ley de Prueba art 1": True, "Código Inexistente art 99": False}
    ruta = evaluacion.informe(filas, tmp_path / "evaluaciones", simulado=True)
    texto = ruta.read_text("utf-8")
    assert "Respuestas simuladas" in texto and "Calificación de la abogada" in texto and "✘ Cita esperada" in texto
    assert ruta.with_suffix(".json").exists()
    with bases.privada.lectura() as s:  # la evaluación usa la bolsa interna
        assert {m.estado for m in s.scalars(select(Movimiento))} == {"liberado"}


def test_sonnet_sigue_apagado_salvo_para_evaluar(bases, router, presupuesto, admin, fuentes):  # noqa: F811
    inv = _investigador(bases, router, presupuesto)
    caso = [evaluacion.Caso(id="sonnet", consulta="¿Cuál es el plazo para reclamar la indemnización?")]
    with pytest.raises(FuncionDeshabilitada):
        evaluacion.evaluar(inv, bases.privada, admin, caso, "investigar_intermedio")
    f = router.catalogo.funciones["investigar_intermedio"]
    router.catalogo.funciones["investigar_intermedio"] = f.model_copy(update={"habilitado": True})
    assert evaluacion.evaluar(inv, bases.privada, admin, caso, "investigar_intermedio")[0]["estado"] == "completa"
