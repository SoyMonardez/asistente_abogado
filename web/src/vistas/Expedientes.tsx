import { useEffect, useState, type FormEvent } from "react";
import { api, fecha, JURISDICCIONES, type Expediente } from "../api";
import { ir } from "../ruta";
import { AnimatePresence, motion } from "motion/react";
import { ArrowUpRight, BriefcaseBusiness, Plus, Search } from "lucide-react";
import { Encabezado, Vacio } from "@/components/pagina";
import { cn } from "@/lib/utils";

export default function Expedientes() {
  const [lista, setLista] = useState<Expediente[] | null>(null);
  const [nuevo, setNuevo] = useState({ caratula: "", numero: "", fuero: "", jurisdiccion: "san_juan" });
  const [error, setError] = useState("");
  const [abierto, setAbierto] = useState(false);
  const [filtro, setFiltro] = useState("");
  const [estado, setEstado] = useState<"" | "abierto" | "archivado">("abierto");

  useEffect(() => { api.get<Expediente[]>("/api/expedientes").then(setLista, (e) => setError(e.message)); }, []);

  const q = filtro.trim().toLowerCase();
  const visibles = (lista ?? []).filter((x) => (!estado || x.estado === estado)
    && (!q || [x.caratula, x.numero, x.fuero].some((t) => t?.toLowerCase().includes(q))));

  const crear = async (e: FormEvent) => {
    e.preventDefault();
    setError("");
    try {
      const x = await api.post<Expediente>("/api/expedientes", {
        ...(nuevo.caratula.trim() ? { caratula: nuevo.caratula.trim() } : {}), numero: nuevo.numero || null, fuero: nuevo.fuero || null, jurisdiccion: nuevo.jurisdiccion,
      });
      ir("expedientes", x.id);
    } catch (err) {
      setError((err as Error).message);
    }
  };

  return (
    <>
      <Encabezado rotulo="Clientes" titulo="Casos"
                  descripcion="Un caso por cliente: sus archivos, chats, notas y vencimientos juntos. Solo casos ficticios hasta completar la revisión de privacidad."
                  acciones={<button data-slot="nuevo" onClick={() => setAbierto((v) => !v)}
                                    className="inline-flex items-center gap-1.5 rounded-lg bg-primary px-3.5 py-2 text-sm font-medium text-primary-foreground hover:opacity-90">
                    <Plus className="size-4" aria-hidden="true" />Nuevo caso
                  </button>} />

      <AnimatePresence initial={false}>
        {abierto && (
          <motion.form key="nuevo" onSubmit={crear} className="mb-6 overflow-hidden"
                       initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }}
                       transition={{ type: "spring", stiffness: 380, damping: 34 }}>
            <div className="tarjeta apilado" style={{ marginBottom: 0 }}>
              <label>Nombre del cliente o carátula (si lo dejás vacío, la IA lo completa cuando subas archivos)<input minLength={3} maxLength={400} value={nuevo.caratula} autoFocus
                                    onChange={(e) => setNuevo({ ...nuevo, caratula: e.target.value })} placeholder="Juan Gómez, o Gómez c/ Empresa Ficticia s/ despido" /></label>
              <div className="grid gap-3 sm:grid-cols-3">
                <label>Número<input maxLength={60} value={nuevo.numero} onChange={(e) => setNuevo({ ...nuevo, numero: e.target.value })} /></label>
                <label>Fuero<input maxLength={60} value={nuevo.fuero} onChange={(e) => setNuevo({ ...nuevo, fuero: e.target.value })} placeholder="Laboral" /></label>
                <label>Jurisdicción
                  <select value={nuevo.jurisdiccion} onChange={(e) => setNuevo({ ...nuevo, jurisdiccion: e.target.value })}>
                    {Object.entries(JURISDICCIONES).map(([k, n]) => <option key={k} value={k}>{n}</option>)}
                  </select>
                </label>
              </div>
              {error && <div className="error" role="alert">{error}</div>}
              <div className="fila"><button>Crear caso</button><button type="button" className="secundario" onClick={() => setAbierto(false)}>Cancelar</button></div>
            </div>
          </motion.form>
        )}
      </AnimatePresence>

      <div className="mb-4 flex flex-wrap items-center gap-2">
        <label className="relative flex min-w-[14rem] flex-1 items-center">
          <Search className="pointer-events-none absolute left-3 size-4 text-muted-foreground" aria-hidden="true" />
          <input value={filtro} onChange={(e) => setFiltro(e.target.value)} placeholder="Buscar por cliente, número o fuero" aria-label="Buscar casos"
                 className="w-full rounded-lg border border-border bg-card py-2 pl-9 pr-3 text-sm" />
        </label>
        <div role="radiogroup" aria-label="Estado" className="inline-flex rounded-lg border border-border bg-card p-0.5 text-sm">
          {([["abierto", "Abiertos"], ["archivado", "Archivados"], ["", "Todos"]] as const).map(([valor, nombre]) => (
            <button key={nombre} type="button" data-slot="segmento" role="radio" aria-checked={estado === valor} onClick={() => setEstado(valor)}
                    className={cn("rounded-md px-3 py-1.5 transition-colors", estado === valor ? "bg-muted text-foreground" : "text-muted-foreground hover:text-foreground")}>
              {nombre}
            </button>
          ))}
        </div>
      </div>

      {lista === null ? <p className="suave">Cargando…</p> : visibles.length === 0 ? (
        <Vacio icono={BriefcaseBusiness} titulo={lista.length ? "Ningún caso coincide" : "Todavía no hay casos"}
               texto={lista.length ? "Probá con otra búsqueda o con otro estado." : "Creá uno por cliente, o elegí «Caso nuevo» desde el chat."} />
      ) : (
        <ul className="m-0 grid list-none gap-3 p-0 sm:grid-cols-2">
          {visibles.map((x, i) => (
            <motion.li key={x.id} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: Math.min(i, 10) * 0.03 }}>
              <a href={`#/expedientes/${x.id}`}
                 className="group flex h-full flex-col rounded-2xl border border-border bg-card p-4 text-foreground no-underline transition-colors hover:border-[#34343a] hover:bg-[#141416]">
                <div className="flex items-start gap-3">
                  <span className="grid size-9 shrink-0 place-items-center rounded-lg border border-border bg-muted text-accent-pro">
                    <BriefcaseBusiness className="size-4" aria-hidden="true" />
                  </span>
                  <span className="min-w-0 flex-1 font-serif text-[16px] font-semibold leading-snug">{x.caratula}</span>
                  <ArrowUpRight className="size-4 shrink-0 text-muted-foreground/40 transition-all group-hover:-translate-y-0.5 group-hover:translate-x-0.5 group-hover:text-foreground" aria-hidden="true" />
                </div>
                <div className="mt-3 flex flex-wrap gap-1.5">
                  {[x.numero && `Expte. ${x.numero}`, x.fuero, JURISDICCIONES[x.jurisdiccion] ?? x.jurisdiccion].filter(Boolean).map((t) => (
                    <span key={t as string} className="rounded-md border border-border px-2 py-0.5 text-xs text-muted-foreground">{t}</span>
                  ))}
                </div>
                <div className="mt-auto flex items-center justify-between pt-4 text-xs text-muted-foreground">
                  <span>Desde {fecha(x.creado_en)}</span>
                  {x.estado === "archivado" && <span className="insignia">Archivado</span>}
                </div>
              </a>
            </motion.li>
          ))}
        </ul>
      )}
    </>
  );
}
