import { useCallback, useEffect, useState, type FormEvent } from "react";
import { motion } from "motion/react";
import { BriefcaseBusiness, CalendarCheck2, Check, Plus } from "lucide-react";

import { Encabezado, Vacio } from "@/components/pagina";
import { cn } from "@/lib/utils";
import { api, type EventoAgenda } from "../api";
import { useApp } from "../App";

export const TIPOS_AGENDA: Record<string, string> = { vencimiento: "Vencimiento", audiencia: "Audiencia", recordatorio: "Recordatorio" };

const hoy = () => new Date().toLocaleDateString("en-CA"); // AAAA-MM-DD en hora local
const enDias = (n: number) => { const d = new Date(); d.setDate(d.getDate() + n); return d.toLocaleDateString("en-CA"); };
const comoFecha = (iso: string) => new Date(`${iso}T12:00:00`);

/** Alta de un vencimiento, audiencia o recordatorio. Fuera de un caso, se puede elegir a qué cliente corresponde. */
export function NuevoEvento({ expedienteId, alCrear }: { expedienteId?: string; alCrear: () => void }) {
  const { casos } = useApp();
  const [titulo, setTitulo] = useState("");
  const [dia, setDia] = useState(hoy());
  const [tipo, setTipo] = useState("vencimiento");
  const [caso, setCaso] = useState("");
  const [error, setError] = useState("");
  const crear = async (e: FormEvent) => {
    e.preventDefault();
    setError("");
    try {
      await api.post("/api/agenda", { titulo, fecha: dia, tipo, expediente_id: expedienteId ?? (caso || null) });
      setTitulo("");
      alCrear();
    } catch (err) {
      setError((err as Error).message);
    }
  };
  return (
    <form className="grid gap-3" onSubmit={crear}>
      <input required minLength={3} maxLength={300} value={titulo} onChange={(e) => setTitulo(e.target.value)}
             placeholder="Qué vence o qué hay que hacer. Por ejemplo: contestar la demanda" aria-label="Qué vence o qué hay que hacer" />
      <div className={cn("grid gap-3", expedienteId ? "sm:grid-cols-2" : "sm:grid-cols-3")}>
        <input type="date" required value={dia} onChange={(e) => setDia(e.target.value)} aria-label="Fecha" />
        <select value={tipo} onChange={(e) => setTipo(e.target.value)} aria-label="Tipo">
          {Object.entries(TIPOS_AGENDA).map(([k, n]) => <option key={k} value={k}>{n}</option>)}
        </select>
        {!expedienteId && (
          <select value={caso} onChange={(e) => setCaso(e.target.value)} aria-label="Caso">
            <option value="">Sin caso (general)</option>
            {casos.map((c) => <option key={c.id} value={c.id}>{c.caratula}</option>)}
          </select>
        )}
      </div>
      {error && <div className="error">{error}</div>}
      <div><button disabled={titulo.trim().length < 3}><Plus className="size-4" aria-hidden="true" />Agregar a la agenda</button></div>
    </form>
  );
}

const GRUPOS = [
  { clave: "vencido", titulo: "Vencido, sin cumplir", color: "text-red-300" },
  { clave: "hoy", titulo: "Hoy", color: "text-amber-300" },
  { clave: "semana", titulo: "Próximos 7 días", color: "text-foreground" },
  { clave: "despues", titulo: "Más adelante", color: "text-foreground" },
  { clave: "cumplido", titulo: "Ya cumplido", color: "text-muted-foreground" },
] as const;

function grupo(v: EventoAgenda): (typeof GRUPOS)[number]["clave"] {
  if (v.hecho) return "cumplido";
  if (v.fecha < hoy()) return "vencido";
  if (v.fecha === hoy()) return "hoy";
  return v.fecha <= enDias(7) ? "semana" : "despues";
}

export default function Agenda() {
  const [lista, setLista] = useState<EventoAgenda[] | null>(null);
  const [todos, setTodos] = useState(false);
  const [error, setError] = useState("");
  const cargar = useCallback(() => api.get<EventoAgenda[]>(`/api/agenda?todos=${todos}`).then(setLista, (e) => setError(e.message)), [todos]);
  useEffect(() => { cargar(); }, [cargar]);
  const marcar = (id: string, hecho: boolean) => api.post(`/api/agenda/${id}/hecho`, { hecho }).then(cargar, (e) => setError(e.message));

  const porGrupo = new Map<string, EventoAgenda[]>();
  for (const v of lista ?? []) porGrupo.set(grupo(v), [...(porGrupo.get(grupo(v)) ?? []), v]);

  return (
    <>
      <Encabezado rotulo="Trabajo" titulo="Agenda"
                  descripcion="Lo que vence o hay que hacer: plazos, audiencias y recordatorios, con su caso. Cuando lo cumplís, tocá el círculo y sale de la lista. Los plazos los cargás vos: el sistema todavía no los calcula." />
      {error && <p className="error">{error}</p>}

      <section className="mb-6 rounded-2xl border border-border bg-card p-5">
        <h2 className="mb-3 mt-0 font-sans text-[15px] font-semibold">Agregar a la agenda</h2>
        <NuevoEvento alCrear={cargar} />
      </section>

      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <h2 className="m-0 font-sans text-[15px] font-semibold">{todos ? "Todo lo agendado" : "Pendiente"}</h2>
        <div role="radiogroup" aria-label="Qué mostrar" className="inline-flex rounded-lg border border-border bg-card p-0.5 text-sm">
          {([[false, "Pendiente"], [true, "Incluir lo cumplido"]] as const).map(([valor, nombre]) => (
            <button key={nombre} type="button" data-slot="segmento" role="radio" aria-checked={todos === valor} onClick={() => setTodos(valor)}
                    className={cn("rounded-md px-3 py-1.5 transition-colors", todos === valor ? "bg-muted text-foreground" : "text-muted-foreground hover:text-foreground")}>
              {nombre}
            </button>
          ))}
        </div>
      </div>

      {lista === null ? <p className="suave">Cargando…</p> : lista.length === 0 ? (
        <Vacio icono={CalendarCheck2} titulo={todos ? "La agenda está vacía" : "No tenés nada pendiente"}
               texto="Cargá arriba un vencimiento, una audiencia o un recordatorio." />
      ) : GRUPOS.filter((g) => porGrupo.has(g.clave)).map((g) => (
        <section key={g.clave} className="mb-5">
          <h3 className={cn("mb-2 mt-0 font-sans text-xs font-semibold uppercase tracking-[0.12em]", g.color)}>
            {g.titulo} · {porGrupo.get(g.clave)!.length}
          </h3>
          <ul className="m-0 grid list-none gap-2 p-0">
            {porGrupo.get(g.clave)!.map((v) => {
              const d = comoFecha(v.fecha);
              return (
                <motion.li key={v.id} layout initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }}
                           className={cn("flex items-center gap-3 rounded-xl border border-border bg-card px-3 py-2.5",
                                         g.clave === "vencido" && "border-red-500/25", v.hecho && "opacity-60")}>
                  <button type="button" data-slot="cumplir" onClick={() => marcar(v.id, !v.hecho)}
                          title={v.hecho ? "Volver a pendiente" : "Marcar como cumplido"} aria-label={v.hecho ? "Volver a pendiente" : "Marcar como cumplido"}
                          className={cn("grid size-6 shrink-0 place-items-center rounded-full border transition-colors",
                                        v.hecho ? "border-emerald-500/60 bg-emerald-500/20 text-emerald-300" : "border-foreground/30 text-transparent hover:border-emerald-400 hover:text-emerald-400")}>
                    <Check className="size-3.5" strokeWidth={3} />
                  </button>
                  <span className="grid w-11 shrink-0 text-center leading-none">
                    <span className="font-serif text-lg font-semibold">{d.getDate()}</span>
                    <span className="text-[11px] uppercase text-muted-foreground">{d.toLocaleDateString("es-AR", { month: "short" }).replace(".", "")}</span>
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className={cn("block truncate text-[15px] font-medium", v.hecho && "line-through")}>{v.titulo}</span>
                    <span className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
                      <span className="insignia">{TIPOS_AGENDA[v.tipo]}</span>
                      {v.caratula ? (
                        <a href={`#/expedientes/${v.expediente_id}`} className="inline-flex items-center gap-1 text-accent-pro no-underline hover:underline">
                          <BriefcaseBusiness className="size-3" aria-hidden="true" />{v.caratula}
                        </a>
                      ) : <span>General</span>}
                      <span>{d.toLocaleDateString("es-AR", { weekday: "long" })}</span>
                    </span>
                  </span>
                </motion.li>
              );
            })}
          </ul>
        </section>
      ))}
    </>
  );
}
