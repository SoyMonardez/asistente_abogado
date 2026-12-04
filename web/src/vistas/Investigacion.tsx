import type * as React from "react";
import { useEffect, useRef, useState } from "react";
import { api, type AfirmacionDetalle, type Evento, type Trabajo } from "../api";
import { useApp } from "../App";
import Respuesta, { Escuchar } from "../componentes/Respuesta";
import { MencionFuente } from "@/components/mencion-fuente";
import { Encabezado } from "@/components/pagina";
import { cn } from "@/lib/utils";
import { AnimatePresence, motion } from "motion/react";
import {
  BookOpenCheck, BrainCircuit, Circle, Download, FileSearch, Layers, ListChecks, PencilLine, ScanText, Search, ShieldCheck,
  Sparkles, Timer,
} from "lucide-react";

const ICONOS_EVENTO: Record<string, React.ElementType> = {
  encolado: Timer, pensando: BrainCircuit, buscando: Search, leyendo: BookOpenCheck, trayendo: Download, resumiendo: Layers,
  leyendo_archivo: ScanText, validando: ListChecks, verificando: ShieldCheck, presentando: Sparkles, completado: FileSearch,
  corrigiendo: PencilLine,
};

const MOTIVOS: Record<string, string> = {
  principal: "la consulta", excepciones: "excepciones", derogaciones: "derogaciones", transitorias: "normas transitorias",
  competencia: "competencia", posicion_contraria: "posturas contrarias", expediente: "el expediente", normas: "normas en InfoLEG",
};
const ESTADOS: Record<string, string> = { aprobada: "Aprobada", rechazada: "Descartada", no_verificada: "Sin verificar" };
const FALLAS: Record<string, string> = {
  cita_alterada: "La cita no es copia exacta del texto", fuente_no_leida: "Cita algo que no leyó",
  fuente_inexistente: "Cita una fuente que no existe", sin_citas: "No tiene fuente",
  numero_sin_respaldo: "Menciona una cifra que no está en lo citado", articulo_sin_respaldo: "Menciona un artículo que no está en lo citado",
  ley_sin_respaldo: "Menciona una ley que no está en lo citado", fecha_sin_respaldo: "Menciona una fecha que no está en lo citado",
  medida_sin_respaldo: "Cambia la unidad (días, años, %…) de lo citado", excepcion_omitida: "Omite una salvedad del artículo",
  negacion_omitida: "Omite una negación o prohibición", norma_derogada: "Usa una norma derogada sin decirlo",
  jurisdiccion_equivocada: "La fuente es de otra jurisdicción", documento_privado: "Usa el expediente para sustentar derecho",
  fuente_inadecuada: "El tipo de fuente no corresponde", sin_fuente_oficial: "Falta una fuente oficial",
  fallo_sin_documento: "Alude a un fallo que no está citado", disidencia_como_decision: "Presenta una disidencia como decisión",
  argumento_como_decision: "Presenta el argumento de una parte como decisión", rol_sin_clasificar: "El pasaje del fallo no está clasificado",
  fallo_incompleto: "Al fallo le falta tribunal, fecha o carátula", cita_muy_corta: "La cita es demasiado corta",
};

export function textoEvento(e: Evento): string {
  const d = e.datos as Record<string, string | number>;
  switch (e.tipo) {
    case "encolado": return "En cola";
    case "pensando": return `Analizando (paso ${d.vuelta})`;
    case "buscando": return `Buscó ${MOTIVOS[d.motivo] ?? d.motivo}: ${d.encontrados} resultado${d.encontrados === 1 ? "" : "s"}`;
    case "trayendo": return `Trayendo de argentina.gob.ar: ${d.norma ?? "texto oficial"}`;
    case "leyendo": return `Leyó ${d.titulo}${d.articulo ? `, art. ${d.articulo}` : ""}`;
    case "corrigiendo": return `Corrigiendo ${d.afirmaciones === 1 ? "una afirmación que no pasó" : `${d.afirmaciones} afirmaciones que no pasaron`} los controles`;
    case "validando": return `Controlando ${d.afirmaciones} afirmaciones`;
    case "verificando": return `Verificación independiente de ${d.afirmaciones}`;
    case "resumiendo": return `Repasando el expediente (parte ${d.parte} de ${d.de})`;
    case "leyendo_archivo": return `Leyendo ${d.nombre}`;
    case "presentando": return "Armando la respuesta";
    case "completado": return "Lista";
    case "fallido": return "Falló";
    case "cancelado": return "Cancelada";
    default: return e.tipo;
  }
}

export default function Investigacion({ id }: { id: string }) {
  const { verFuente, yo } = useApp();
  const [t, setT] = useState<Trabajo | null>(null);
  const [eventos, setEventos] = useState<Evento[]>([]);
  const [error, setError] = useState("");
  const ultimo = useRef(0);

  useEffect(() => {
    let vivo = true;
    let espera: ReturnType<typeof setTimeout>;
    const consultar = async () => {
      try {
        const r = await api.get<Trabajo>(`/api/trabajos/${id}?desde=${ultimo.current}`);
        if (!vivo) return;
        if (r.eventos.length) {
          ultimo.current = r.eventos[r.eventos.length - 1].id;
          setEventos((v) => [...v, ...r.eventos]);
        }
        setT(r);
        if (r.estado === "pendiente" || r.estado === "en_curso") espera = setTimeout(consultar, 1200);
      } catch (e) {
        if (vivo) setError((e as Error).message);
      }
    };
    consultar();
    return () => { vivo = false; clearTimeout(espera); };
  }, [id]);

  const cancelar = () => api.post(`/api/trabajos/${id}/cancelar`).catch((e) => setError(e.message));

  if (!t) return error ? <p className="error">{error}</p> : <p className="suave"><span className="girando" /> Cargando…</p>;
  const r = t.resultado;
  const pregunta = t.pregunta ?? "";
  const enMarcha = t.estado === "pendiente" || t.estado === "en_curso";

  return (
    <>
      <Encabezado volver={{ texto: "Volver" }} rotulo={r?.modo === "analizar" ? "Análisis del caso" : "Investigación"}
                  titulo={pregunta || (r?.modo === "analizar" ? "Análisis del caso" : "Investigación")} />
      {error && <p className="error" role="alert">{error}</p>}

      {enMarcha && (
        <div className="tarjeta">
          <div className="fila entre">
            <strong className="inline-flex items-center gap-2"><span className="girando" /> Investigando…</strong>
            <button className="secundario" onClick={cancelar}>Cancelar</button>
          </div>
          <ol aria-live="polite" className="relative m-0 mt-4 list-none p-0 pl-1">
            <AnimatePresence initial={false}>
              {eventos.map((e, i) => {
                const Icono = ICONOS_EVENTO[e.tipo] ?? Circle;
                const ultimo = i === eventos.length - 1;
                return (
                  <motion.li key={e.id} initial={{ opacity: 0, x: -6 }} animate={{ opacity: 1, x: 0 }}
                             className="relative flex gap-3 pb-3 last:pb-0">
                    {!ultimo && <span aria-hidden="true" className="absolute left-[13px] top-7 h-[calc(100%-1.25rem)] w-px bg-border" />}
                    <span className={cn("relative grid size-7 shrink-0 place-items-center rounded-full border",
                                        ultimo ? "border-accent-pro/50 bg-accent-pro/10 text-accent-pro" : "border-border bg-muted text-muted-foreground")}>
                      <Icono className="size-3.5" aria-hidden="true" />
                    </span>
                    <span className={cn("pt-1 text-sm", ultimo ? "text-foreground" : "text-muted-foreground")}>{textoEvento(e)}</span>
                  </motion.li>
                );
              })}
            </AnimatePresence>
          </ol>
        </div>
      )}
      {t.estado === "fallido" && <div className="error">{t.error}</div>}
      {t.estado === "cancelado" && <div className="tarjeta suave">Se canceló esta investigación.</div>}

      {r && (
        <>
          {r.simulado && (
            <p className="error">
              Respuesta simulada: copia pasajes literales para probar el sistema. No es una interpretación jurídica.
            </p>
          )}
          <div className="tarjeta">
            <div className="fila entre" style={{ marginBottom: ".4rem" }}>
              <h2 style={{ margin: 0 }}>{r.modo === "analizar" ? "Análisis por secciones" : "Respuesta"}</h2>
              <Escuchar trabajoId={id} />
            </div>
            <Respuesta r={r} aviso={false} />
            <p className="suave chico" style={{ marginTop: "1rem" }}>
              Cada afirmación pasó controles automáticos y una verificación independiente. Igual revisá las fuentes antes de usarla.
            </p>
          </div>

          <div className="tarjeta">
            <details>
              <summary>Control de cada afirmación ({r.afirmaciones.length})</summary>
              {r.afirmaciones.length === 0 && <p className="vacio">El investigador no propuso afirmaciones.</p>}
              {r.afirmaciones.map((a) => <Control key={a.id} a={a} verFuente={verFuente} />)}
            </details>
            <details>
              <summary>Búsquedas realizadas</summary>
              <ul className="chico">
                {Object.entries(r.busquedas).map(([m, n]) => <li key={m}>{MOTIVOS[m] ?? m}: {n}</li>)}
              </ul>
              <p className="suave chico">Pasajes leídos: {r.leidos.length}.</p>
            </details>
            {yo.rol === "admin" && r.plantilla && r.modo !== "analizar" && <p className="suave chico">El orden lo armó el sistema (el presentador no respetó las reglas o no hacía falta).</p>}
          </div>
        </>
      )}
    </>
  );
}

function Control({ a, verFuente }: { a: AfirmacionDetalle; verFuente: (id: number, cita?: string) => void }) {
  return (
    <div className="control">
      <div className="fila entre">
        <span className="chico suave">{a.etiqueta} · {a.tipo}</span>
        <span className={`insignia ${a.estado}`}>{ESTADOS[a.estado]}</span>
      </div>
      <p style={{ margin: ".3rem 0" }}>{a.texto}</p>
      <div className="fila">
        {a.citas.map((c, i) => (
          <MencionFuente key={i} bloqueId={c.bloque_id} cita={c.texto} onAbrir={() => verFuente(c.bloque_id, c.texto)} />
        ))}
      </div>
      {a.fallas.length > 0 && <ul>{a.fallas.map((f, i) => <li key={i}>{FALLAS[f.codigo] ?? f.codigo}{f.detalle ? `: ${f.detalle}` : ""}</li>)}</ul>}
      {a.veredicto && <p className="chico suave" style={{ margin: ".3rem 0 0" }}>Verificador: {a.veredicto.replace("_", " ")}. {a.motivo}</p>}
    </div>
  );
}
