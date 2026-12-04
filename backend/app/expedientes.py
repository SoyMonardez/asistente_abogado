"""Expedientes: documentos, notas y agenda. Todo en la base privada y siempre filtrado por estudio."""
import hashlib
from datetime import date

from sqlalchemy import delete, func, select, text

from .busqueda import a_fts
from .cola import borrar_trabajos
from .db import Base
from . import whatsapp
from .extraccion import ArchivoInvalido, Extraido, dividir, extraer
from .modelos_privados import (ArchivoExpediente, BloqueExpediente, Conversacion, DocumentoExpediente, Expediente,
                               Grabacion, Nota, Trabajo, Turno, Vencimiento)

ESTADOS = {"abierto", "archivado"}
TIPOS_AGENDA = {"vencimiento", "audiencia", "recordatorio"}


class Expedientes:
    def __init__(self, base: Base):
        self.base = base

    # --- expedientes ---
    def crear(self, estudio_id: str, *, caratula: str, numero: str | None = None, fuero: str | None = None,
              jurisdiccion: str = "san_juan") -> Expediente:
        with self.base.escritura() as s:
            e = Expediente(estudio_id=estudio_id, caratula=caratula.strip(), numero=numero, fuero=fuero,
                           jurisdiccion=jurisdiccion)
            s.add(e)
            s.flush()
            return e

    def listar(self, estudio_id: str) -> list[Expediente]:
        with self.base.lectura() as s:
            return list(s.scalars(select(Expediente).where(Expediente.estudio_id == estudio_id)
                                  .order_by(Expediente.estado, Expediente.creado_en.desc())))

    def obtener(self, estudio_id: str, expediente_id: str) -> Expediente | None:
        with self.base.lectura() as s:
            return s.scalar(select(Expediente).where(Expediente.id == expediente_id,
                                                     Expediente.estudio_id == estudio_id))

    def cambiar_estado(self, estudio_id: str, expediente_id: str, estado: str) -> bool:
        if estado not in ESTADOS:
            raise ValueError("Estado desconocido")
        with self.base.escritura() as s:
            e = s.scalar(select(Expediente).where(Expediente.id == expediente_id, Expediente.estudio_id == estudio_id))
            if e is None:
                return False
            e.estado = estado
            return True

    def renombrar(self, estudio_id: str, expediente_id: str, caratula: str) -> bool:
        with self.base.escritura() as s:
            e = s.scalar(select(Expediente).where(Expediente.id == expediente_id, Expediente.estudio_id == estudio_id))
            if e is None:
                return False
            e.caratula = caratula.strip()[:400]
            return True

    def eliminar(self, estudio_id: str, expediente_id: str) -> bool:
        """El proyecto con todo lo suyo: archivos, pasajes, grabaciones, notas, agenda, chats e investigaciones.
        No se puede deshacer. Los movimientos de gasto quedan: son la contabilidad."""
        with self.base.escritura() as s:
            e = s.scalar(select(Expediente).where(Expediente.id == expediente_id, Expediente.estudio_id == estudio_id))
            if e is None:
                return False
            docs = list(s.scalars(select(DocumentoExpediente.id).where(DocumentoExpediente.expediente_id == e.id)))
            grabs = list(s.scalars(select(Grabacion.id).where(Grabacion.expediente_id == e.id)))
            convs = list(s.scalars(select(Conversacion.id).where(Conversacion.expediente_id == e.id)))
            claves = {f"lectura-{d}" for d in docs} | {f"transcripcion-{g}" for g in grabs}
            trabajos = [t.id for t in s.scalars(select(Trabajo).where(Trabajo.estudio_id == estudio_id))
                        if t.datos.get("expediente_id") == e.id or t.clave_idempotencia in claves
                        or (t.tipo == "nombrar" and t.datos.get("id") in {e.id, *convs})]
            s.execute(delete(Turno).where(Turno.conversacion_id.in_(convs)))
            borrar_trabajos(s, trabajos)
            s.execute(delete(Conversacion).where(Conversacion.id.in_(convs)))
            s.execute(delete(Grabacion).where(Grabacion.expediente_id == e.id))
            s.execute(delete(BloqueExpediente).where(BloqueExpediente.documento_id.in_(docs)))
            s.execute(delete(ArchivoExpediente).where(ArchivoExpediente.documento_id.in_(docs)))
            s.execute(delete(DocumentoExpediente).where(DocumentoExpediente.expediente_id == e.id))
            s.execute(delete(Nota).where(Nota.expediente_id == e.id))
            s.execute(delete(Vencimiento).where(Vencimiento.expediente_id == e.id))
            s.delete(e)
            return True

    def detalle(self, estudio_id: str, expediente_id: str) -> dict | None:
        e = self.obtener(estudio_id, expediente_id)
        if e is None:
            return None
        with self.base.lectura() as s:
            docs = s.execute(select(DocumentoExpediente, func.count(BloqueExpediente.id))
                             .outerjoin(BloqueExpediente, BloqueExpediente.documento_id == DocumentoExpediente.id)
                             .where(DocumentoExpediente.expediente_id == e.id).group_by(DocumentoExpediente.id)
                             .order_by(DocumentoExpediente.creado_en)).all()
            notas = s.scalars(select(Nota).where(Nota.expediente_id == e.id).order_by(Nota.creada_en.desc())).all()
            agenda = s.scalars(select(Vencimiento).where(Vencimiento.expediente_id == e.id)
                               .order_by(Vencimiento.hecho, Vencimiento.fecha)).all()
        return {"expediente": e,
                "documentos": [{"id": d.id, "nombre": d.nombre, "origen": d.origen, "formato": d.formato,
                                "avisos": d.avisos, "creado_en": d.creado_en, "bloques": n,
                                "deriva_de": d.deriva_de} for d, n in docs],
                "notas": list(notas), "agenda": list(agenda)}

    # --- documentos ---
    def agregar_documento(self, estudio_id: str, expediente_id: str, nombre: str, contenido: bytes, *,
                          origen: str = "archivo") -> tuple[str, bool] | None:
        """Texto, HTML o PDF con texto. Devuelve (documento_id, es_nuevo), o None si el expediente no es del estudio."""
        if self.obtener(estudio_id, expediente_id) is None:
            return None
        repetido = self._ya_cargado(expediente_id, contenido)
        if repetido:
            return repetido, False
        e = extraer(contenido)
        return self._guardar(expediente_id, nombre, origen, e.formato, contenido, e.texto, e.avisos,
                             [(r.inicio, r.fin, r.pagina, None, None) for r in dividir(e)])

    def agregar_texto(self, estudio_id: str, expediente_id: str, nombre: str, texto: str, *, origen: str,
                      formato: str = "txt", deriva_de: str | None = None, avisos: list[str] | None = None,
                      contenido: bytes | None = None) -> tuple[str, bool] | None:
        """Texto ya obtenido (de un Word, una lectura con IA o una transcripción). Si es un chat, va mensaje por mensaje."""
        if self.obtener(estudio_id, expediente_id) is None:
            return None
        crudo = contenido if contenido is not None else texto.encode("utf-8")
        repetido = self._ya_cargado(expediente_id, crudo)
        if repetido:
            return repetido, False
        if whatsapp.es_chat(texto):
            return self._guardar_chat(expediente_id, nombre, origen, whatsapp.leer(texto), crudo, deriva_de, avisos)
        if len(texto.strip()) < 40:
            raise ArchivoInvalido("No se encontró texto suficiente")
        e = Extraido(formato, texto.replace("\r\n", "\n"), avisos=avisos or [])
        return self._guardar(expediente_id, nombre, origen, formato, crudo, e.texto, e.avisos,
                             [(r.inicio, r.fin, r.pagina, None, None) for r in dividir(e)], deriva_de)

    def agregar_chat(self, estudio_id: str, expediente_id: str, nombre: str, texto: str,
                     crudo: bytes) -> tuple[str, bool] | None:
        if self.obtener(estudio_id, expediente_id) is None:
            return None
        repetido = self._ya_cargado(expediente_id, crudo)
        if repetido:
            return repetido, False
        return self._guardar_chat(expediente_id, nombre, "whatsapp", whatsapp.leer(texto), crudo)

    def agregar_sin_texto(self, estudio_id: str, expediente_id: str, nombre: str, contenido: bytes, formato: str, *,
                          deriva_de: str | None = None) -> tuple[str, bool] | None:
        """Fotos y escaneos: se guardan tal cual. Para citarlos hay que leerlos con IA (queda otro documento)."""
        if self.obtener(estudio_id, expediente_id) is None:
            return None
        repetido = self._ya_cargado(expediente_id, contenido)
        if repetido:
            return repetido, False
        return self._guardar(expediente_id, nombre, "archivo", formato, contenido, "", [], [], deriva_de)

    def _ya_cargado(self, expediente_id: str, contenido: bytes) -> str | None:
        with self.base.lectura() as s:
            return self._repetido(s, expediente_id, hashlib.sha256(contenido).hexdigest())

    def _guardar_chat(self, expediente_id: str, nombre: str, origen: str, mensajes: list, crudo: bytes,
                      deriva_de: str | None = None, avisos: list[str] | None = None) -> tuple[str, bool]:
        """Un mensaje, un pasaje: así se cita exactamente quién dijo qué y cuándo."""
        lineas, recortes, pos = [], [], 0
        for m in mensajes:
            linea = whatsapp.linea(m)
            recortes.append((pos, pos + len(linea), None, m.fecha, m.autor))
            lineas.append(linea)
            pos += len(linea) + 1
        avisos = list(avisos or [])
        if mensajes:
            autores = sorted({m.autor for m in mensajes if m.autor})
            avisos.insert(0, f"{len(mensajes)} mensajes entre {mensajes[0].fecha:%d/%m/%Y} y "
                             f"{mensajes[-1].fecha:%d/%m/%Y} · {', '.join(autores)}")
        return self._guardar(expediente_id, nombre, origen, "whatsapp", crudo, "\n".join(lineas) + "\n", avisos,
                             recortes, deriva_de)

    def _guardar(self, expediente_id: str, nombre: str, origen: str, formato: str, contenido: bytes, texto: str,
                 avisos: list[str], recortes: list[tuple], deriva_de: str | None = None) -> tuple[str, bool]:
        huella = hashlib.sha256(contenido).hexdigest()
        with self.base.escritura() as s:
            # Otro pedido pudo cargarlo mientras se procesaba.
            repetido = self._repetido(s, expediente_id, huella)
            if repetido:
                return repetido, False
            d = DocumentoExpediente(expediente_id=expediente_id, nombre=nombre.strip()[:200] or "Documento",
                                    origen=origen, formato=formato, hash=huella, texto=texto, avisos=avisos,
                                    deriva_de=deriva_de)
            s.add(d)
            s.flush()
            s.add(ArchivoExpediente(documento_id=d.id, contenido=contenido))
            s.add_all(BloqueExpediente(documento_id=d.id, orden=i, pagina=pagina, inicio=a, fin=z, texto=texto[a:z],
                                       fecha=fecha, autor=autor)
                      for i, (a, z, pagina, fecha, autor) in enumerate(recortes))
            return d.id, True

    @staticmethod
    def _repetido(s, expediente_id: str, huella: str) -> str | None:
        return s.scalar(select(DocumentoExpediente.id).where(DocumentoExpediente.expediente_id == expediente_id,
                                                             DocumentoExpediente.hash == huella))

    def _documento(self, s, estudio_id: str, documento_id: str) -> DocumentoExpediente | None:
        return s.scalar(select(DocumentoExpediente).join(Expediente).where(
            DocumentoExpediente.id == documento_id, Expediente.estudio_id == estudio_id))

    def archivo(self, estudio_id: str, documento_id: str) -> tuple[DocumentoExpediente, bytes] | None:
        with self.base.lectura() as s:
            d = self._documento(s, estudio_id, documento_id)
            return (d, s.get(ArchivoExpediente, d.id).contenido) if d else None

    def buscar(self, estudio_id: str, expediente_id: str, consulta: str, limite: int = 8) -> list[dict]:
        fts = a_fts(consulta)
        if fts is None:
            return []
        sql = text("""
            SELECT b.id, d.nombre, b.pagina, b.texto
            FROM bloques_fts_expediente JOIN bloques_expediente b ON b.id = bloques_fts_expediente.rowid
            JOIN documentos_expediente d ON d.id = b.documento_id JOIN expedientes e ON e.id = d.expediente_id
            WHERE bloques_fts_expediente MATCH :q AND e.id = :exp AND e.estudio_id = :est
            ORDER BY bm25(bloques_fts_expediente) LIMIT :n""")
        with self.base.lectura() as s:
            return [{"bloque_id": i, "documento": n, "pagina": p, "texto": t} for i, n, p, t in
                    s.execute(sql, {"q": fts, "exp": expediente_id, "est": estudio_id, "n": min(limite, 50)})]

    def bloque(self, estudio_id: str, bloque_id: int, expediente_id: str | None = None) -> dict | None:
        """Un pasaje del expediente con su documento. Con expediente_id, solo si es de ese expediente."""
        c = self.contexto(estudio_id, bloque_id, expediente_id, 0)
        return c and {"bloque": c["bloques"][0], "documento": c["documento"], "expediente": c["expediente"]}

    def contexto(self, estudio_id: str, bloque_id: int, expediente_id: str | None = None,
                 vecinos: int = 0) -> dict | None:
        """El pasaje y los que lo rodean en el mismo documento (en un chat, los mensajes de alrededor)."""
        with self.base.lectura() as s:
            fila = s.execute(select(BloqueExpediente, DocumentoExpediente, Expediente)
                             .join(DocumentoExpediente, DocumentoExpediente.id == BloqueExpediente.documento_id)
                             .join(Expediente, Expediente.id == DocumentoExpediente.expediente_id)
                             .where(BloqueExpediente.id == bloque_id, Expediente.estudio_id == estudio_id)).first()
            if fila is None or (expediente_id and fila[2].id != expediente_id):
                return None
            b, d, e = fila
            bloques = s.scalars(select(BloqueExpediente).where(
                BloqueExpediente.documento_id == d.id, BloqueExpediente.orden.between(b.orden - vecinos, b.orden + vecinos))
                .order_by(BloqueExpediente.orden)).all() if vecinos else [b]
        # El pasaje pedido va primero; después el resto, en orden.
        return {"bloques": [b, *(x for x in bloques if x.id != b.id)], "documento": d, "expediente": e}

    def pasajes(self, estudio_id: str, expediente_id: str) -> list[dict]:
        """Todos los pasajes del expediente, en orden: para el análisis completo del caso."""
        with self.base.lectura() as s:
            filas = s.execute(select(BloqueExpediente, DocumentoExpediente.nombre)
                              .join(DocumentoExpediente, DocumentoExpediente.id == BloqueExpediente.documento_id)
                              .join(Expediente, Expediente.id == DocumentoExpediente.expediente_id)
                              .where(Expediente.id == expediente_id, Expediente.estudio_id == estudio_id)
                              .order_by(DocumentoExpediente.creado_en, BloqueExpediente.orden)).all()
        return [{"id": b.id, "documento": n, "fecha": b.fecha, "autor": b.autor, "texto": b.texto} for b, n in filas]

    def mensajes(self, estudio_id: str, documento_id: str, *, buscar: str = "", autor: str = "", desde: int = 0,
                 limite: int = 300) -> dict | None:
        """Para leer un chat en pantalla: mensajes con fecha y autor, filtros y quién participa."""
        with self.base.lectura() as s:
            d = self._documento(s, estudio_id, documento_id)
            if d is None:
                return None
            base = select(BloqueExpediente).where(BloqueExpediente.documento_id == d.id)
            participantes = s.execute(select(BloqueExpediente.autor, func.count()).where(
                BloqueExpediente.documento_id == d.id).group_by(BloqueExpediente.autor)).all()
            if autor:
                base = base.where(BloqueExpediente.autor == autor)
            if buscar.strip():
                base = base.where(BloqueExpediente.texto.ilike(f"%{buscar.strip()}%"))
            total = s.scalar(select(func.count()).select_from(base.subquery()))
            filas = s.scalars(base.order_by(BloqueExpediente.orden).offset(desde).limit(min(limite, 1000))).all()
        return {"documento": {"id": d.id, "nombre": d.nombre, "formato": d.formato, "avisos": d.avisos},
                "participantes": sorted(({"autor": a, "mensajes": n} for a, n in participantes if a),
                                        key=lambda p: -p["mensajes"]),
                "total": total,
                "mensajes": [{"id": b.id, "fecha": b.fecha, "autor": b.autor, "texto": b.texto} for b in filas]}

    # --- notas y agenda ---
    def agregar_nota(self, estudio_id: str, expediente_id: str, usuario_id: str, texto: str) -> Nota | None:
        if self.obtener(estudio_id, expediente_id) is None:
            return None
        with self.base.escritura() as s:
            n = Nota(expediente_id=expediente_id, usuario_id=usuario_id, texto=texto.strip())
            s.add(n)
            s.flush()
            return n

    def agregar_vencimiento(self, estudio_id: str, *, titulo: str, fecha: date, tipo: str = "vencimiento",
                            expediente_id: str | None = None) -> Vencimiento | None:
        if tipo not in TIPOS_AGENDA:
            raise ValueError("Tipo desconocido")
        if expediente_id and self.obtener(estudio_id, expediente_id) is None:
            return None
        with self.base.escritura() as s:
            v = Vencimiento(estudio_id=estudio_id, expediente_id=expediente_id, titulo=titulo.strip(), fecha=fecha,
                            tipo=tipo)
            s.add(v)
            s.flush()
            return v

    def marcar(self, estudio_id: str, vencimiento_id: str, hecho: bool) -> bool:
        with self.base.escritura() as s:
            v = s.scalar(select(Vencimiento).where(Vencimiento.id == vencimiento_id,
                                                   Vencimiento.estudio_id == estudio_id))
            if v is None:
                return False
            v.hecho = hecho
            return True

    def agenda(self, estudio_id: str, *, desde: date | None = None, hasta: date | None = None,
               incluir_hechos: bool = False) -> list[tuple[Vencimiento, str | None]]:
        """(vencimiento, carátula del expediente), por fecha."""
        q = (select(Vencimiento, Expediente.caratula).outerjoin(Expediente, Expediente.id == Vencimiento.expediente_id)
             .where(Vencimiento.estudio_id == estudio_id).order_by(Vencimiento.fecha))
        if desde:
            q = q.where(Vencimiento.fecha >= desde)
        if hasta:
            q = q.where(Vencimiento.fecha <= hasta)
        if not incluir_hechos:
            q = q.where(Vencimiento.hecho.is_(False))
        with self.base.lectura() as s:
            return [tuple(f) for f in s.execute(q)]
