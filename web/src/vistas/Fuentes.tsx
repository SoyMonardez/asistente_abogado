import { useEffect, useState, type FormEvent } from "react";
import { BookOpen, ChevronDown, ExternalLink, LibraryBig, Search, ShieldCheck } from "lucide-react";

import { Encabezado, Vacio } from "@/components/pagina";
import { cn } from "@/lib/utils";
import { api, fecha, JURISDICCIONES, type ResultadoBusqueda } from "../api";
import { useApp } from "../App";

type FuenteCargada = {
  id: string; tipo: "norma" | "fallo" | "doctrina"; titulo: string; numero: string | null; jurisdiccion: string;
  oficial: boolean; derogada: boolean; url: string | null; infoleg: boolean; texto_al: string | null;
  consultada_en: string; pasajes: number; primer_bloque: number | null;
};
type Biblioteca = { fuentes: FuenteCargada[]; infoleg_al: string | null };

const VACIO = { tipo: "norma", titulo: "", jurisdiccion: "san_juan", url: "", numero: "", fecha: "", texto_al: "", tribunal: "", caratula: "" };
const TIPOS: Record<string, string> = { norma: "Norma", fallo: "Fallo", doctrina: "Doctrina" };

export default function Fuentes() {
  const { verFuente } = useApp();
  const [biblioteca, setBiblioteca] = useState<Biblioteca | null>(null);
  const [texto, setTexto] = useState("");
  const [resultados, setResultados] = useState<ResultadoBusqueda[] | null>(null);
  const [filtro, setFiltro] = useState("");
  const [cargarAbierto, setCargarAbierto] = useState(false);
  const [f, setF] = useState(VACIO);
  const [archivo, setArchivo] = useState<File | null>(null);
  const [error, setError] = useState("");
  const [aviso, setAviso] = useState("");
  const [cargando, setCargando] = useState(false);

  const traer = () => api.get<Biblioteca>("/api/fuentes").then(setBiblioteca, (e) => setError(e.message));
  useEffect(() => { void traer(); }, []);

  const buscar = async (e: FormEvent) => {
    e.preventDefault();
    setError("");
    api.post<ResultadoBusqueda[]>("/api/fuentes/buscar", { texto }).then(setResultados, (err) => setError(err.message));
  };
  const cargar = async (e: FormEvent) => {
    e.preventDefault();
    if (!archivo) return;
    setError("");
    setAviso("");
    setCargando(true);
    const datos = new FormData();
    datos.append("archivo", archivo);
    for (const [k, v] of Object.entries(f)) if (v) datos.append(k, v);
    try {
      const r = await api.post<{ nueva: boolean; oficial: boolean }>("/api/fuentes", datos);
      setAviso(`${r.nueva ? "Fuente cargada" : "Esa copia ya estaba cargada"} · ${r.oficial ? "reconocida como oficial" : "no oficial (el enlace no es de un sitio reconocido)"}.`);
      setF(VACIO);
      setArchivo(null);
      void traer();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setCargando(false);
    }
  };
  const campo = (k: keyof typeof VACIO) => ({ value: f[k], onChange: (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value }) });

  const q = filtro.trim().toLowerCase();
  const visibles = (biblioteca?.fuentes ?? []).filter((x) => !q || [x.titulo, x.numero].some((t) => t?.toLowerCase().includes(q)));
  const grupos = new Map<string, FuenteCargada[]>();
  for (const x of visibles) {
    const g = `${JURISDICCIONES[x.jurisdiccion] ?? x.jurisdiccion} · ${TIPOS[x.tipo]}s`;
    grupos.set(g, [...(grupos.get(g) ?? []), x]);
  }

  return (
    <>
      <Encabezado rotulo="Biblioteca" titulo="Fuentes"
                  descripcion="Lo que el asistente lee para responder. Solo puede citar textos que estén acá, palabra por palabra: si una ley no está, la busca en InfoLEG y la trae de argentina.gob.ar cuando la necesita." />
      {error && <p className="error">{error}</p>}

      <div className="mb-6 grid gap-3 sm:grid-cols-3">
        <Dato icono={LibraryBig} valor={biblioteca ? String(biblioteca.fuentes.length) : "…"} texto="textos cargados" />
        <Dato icono={BookOpen} valor={biblioteca ? biblioteca.fuentes.reduce((s, x) => s + x.pasajes, 0).toLocaleString("es-AR") : "…"}
              texto="artículos y pasajes para citar" />
        <Dato icono={ShieldCheck} valor={biblioteca ? String(biblioteca.fuentes.filter((x) => x.oficial).length) : "…"}
              texto={`de sitios oficiales${biblioteca?.infoleg_al ? ` · catálogo InfoLEG al ${fecha(biblioteca.infoleg_al)}` : ""}`} />
      </div>

      <section className="mb-6 rounded-2xl border border-border bg-card p-5">
        <h2 className="mb-1 mt-0 font-sans text-[15px] font-semibold">Buscar dentro de la biblioteca</h2>
        <p className="mb-3 mt-0 text-sm text-muted-foreground">La misma búsqueda que usa el asistente. Tocá un resultado para leer el artículo completo.</p>
        <form className="flex gap-2" onSubmit={buscar}>
          <input minLength={2} required value={texto} onChange={(e) => setTexto(e.target.value)}
                 placeholder="Por ejemplo: indemnización por despido" aria-label="Buscar en la biblioteca" />
          <button><Search className="size-4" aria-hidden="true" />Buscar</button>
        </form>
        {resultados && (
          resultados.length === 0 ? <p className="vacio">Sin resultados en lo cargado.</p> : (
            <ul className="lista mt-3">
              {resultados.map((r) => (
                <li key={r.bloque_id}>
                  <button className="texto" style={{ textAlign: "left" }} onClick={() => verFuente(r.bloque_id)}>
                    <span className="titulo">{r.titulo}{r.articulo ? `, art. ${r.articulo}` : ""}</span>
                  </button>
                  <p className="suave chico" style={{ margin: ".2rem 0 0" }}>{r.texto.slice(0, 260)}{r.texto.length > 260 ? "…" : ""}</p>
                </li>
              ))}
            </ul>
          )
        )}
      </section>

      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <h2 className="m-0 font-sans text-[15px] font-semibold">Qué tiene cargado</h2>
        <input value={filtro} onChange={(e) => setFiltro(e.target.value)} placeholder="Filtrar por nombre o número"
               aria-label="Filtrar fuentes" className="max-w-xs py-1.5 text-sm" />
      </div>
      {biblioteca === null ? <p className="suave">Cargando…</p> : visibles.length === 0 ? (
        <Vacio icono={LibraryBig} titulo={q ? "Nada coincide" : "La biblioteca está vacía"} texto={q ? "Probá con otro nombre o número." : "Cargá una norma abajo."} />
      ) : [...grupos].map(([g, items]) => (
        <section key={g} className="mb-5">
          <h3 className="mb-2 mt-0 font-sans text-xs font-semibold uppercase tracking-[0.12em] text-muted-foreground">{g} · {items.length}</h3>
          <ul className="m-0 grid list-none gap-2 p-0 md:grid-cols-2">
            {items.map((x) => (
              <li key={x.id} className="flex items-start gap-3 rounded-xl border border-border bg-card px-3.5 py-3">
                <span className="min-w-0 flex-1">
                  <button type="button" data-slot="fuente" disabled={!x.primer_bloque} onClick={() => x.primer_bloque && verFuente(x.primer_bloque)}
                          className="block w-full truncate text-left text-[15px] font-medium text-foreground hover:text-accent-pro disabled:hover:text-foreground"
                          title={x.titulo}>
                    {x.titulo}
                  </button>
                  <span className="mt-1 flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
                    {x.numero && <span>N.º {x.numero}</span>}
                    <span>{x.pasajes.toLocaleString("es-AR")} {x.pasajes === 1 ? "pasaje" : "pasajes"}</span>
                    {x.texto_al && <span>· texto al {fecha(x.texto_al)}</span>}
                    {x.oficial ? <span className="insignia ok">Oficial</span> : <span className="insignia">No oficial</span>}
                    {x.derogada && <span className="insignia mal">Derogada</span>}
                  </span>
                </span>
                {x.url && (
                  <a href={x.url} target="_blank" rel="noreferrer noopener" title="Abrir en el sitio oficial" aria-label="Abrir en el sitio oficial"
                     className="mt-0.5 text-muted-foreground hover:text-foreground"><ExternalLink className="size-4" /></a>
                )}
              </li>
            ))}
          </ul>
        </section>
      ))}

      <section className="mt-8 rounded-2xl border border-border bg-card">
        <button type="button" data-slot="desplegar" onClick={() => setCargarAbierto((v) => !v)} aria-expanded={cargarAbierto}
                className="flex w-full items-center justify-between gap-3 px-5 py-4 text-left">
          <span>
            <span className="block font-sans text-[15px] font-semibold text-foreground">Cargar una norma, un fallo o doctrina a mano</span>
            <span className="mt-0.5 block text-sm text-muted-foreground">Solo hace falta para lo que no está en InfoLEG: fallos, doctrina o normas provinciales.</span>
          </span>
          <ChevronDown className={cn("size-4 shrink-0 text-muted-foreground transition-transform", cargarAbierto && "rotate-180")} />
        </button>
        {cargarAbierto && (
          <form className="apilado border-t border-border px-5 pb-5 pt-4" onSubmit={cargar}>
            <p className="suave chico" style={{ marginTop: 0 }}>
              Descargá el texto del sitio oficial y subilo acá. “Texto al” es la fecha hasta la que está actualizado el texto
              (no la de descarga): sin ese dato la vigencia no se puede verificar. Lo oficial lo decide el enlace, no quien carga.
            </p>
            <div className="dos">
              <label>Tipo
                <select {...campo("tipo")}>
                  <option value="norma">Norma</option><option value="fallo">Fallo</option><option value="doctrina">Doctrina</option>
                </select>
              </label>
              <label>Jurisdicción
                <select {...campo("jurisdiccion")}>
                  {Object.entries(JURISDICCIONES).map(([k, n]) => <option key={k} value={k}>{n}</option>)}
                </select>
              </label>
            </div>
            <label>Título<input required minLength={3} maxLength={400} {...campo("titulo")} /></label>
            <label>Enlace al sitio oficial<input type="url" maxLength={800} {...campo("url")} placeholder="https://servicios.infoleg.gob.ar/…" /></label>
            <div className="dos">
              <label>Número<input maxLength={40} {...campo("numero")} /></label>
              <label>Texto al<input type="date" {...campo("texto_al")} /></label>
            </div>
            {f.tipo === "fallo" && (
              <>
                <div className="dos">
                  <label>Tribunal<input required maxLength={200} {...campo("tribunal")} /></label>
                  <label>Fecha del fallo<input type="date" required {...campo("fecha")} /></label>
                </div>
                <label>Carátula<input required maxLength={400} {...campo("caratula")} /></label>
                <p className="suave chico">Después de cargarlo, indicá en cada pasaje si es la decisión, una disidencia o el argumento de una parte.</p>
              </>
            )}
            <label>Archivo (PDF con texto, HTML o texto)
              <input type="file" required accept=".pdf,.txt,.html,.htm" onChange={(e) => setArchivo(e.target.files?.[0] ?? null)} />
            </label>
            {aviso && <div className="ok" role="status">{aviso}</div>}
            <div><button disabled={cargando || !archivo}>{cargando ? "Cargando…" : "Cargar fuente"}</button></div>
          </form>
        )}
      </section>
    </>
  );
}

function Dato({ icono: Icono, valor, texto }: { icono: React.ElementType; valor: string; texto: string }) {
  return (
    <div className="flex items-center gap-3 rounded-2xl border border-border bg-card px-4 py-3.5">
      <span className="grid size-9 shrink-0 place-items-center rounded-lg border border-border bg-muted text-accent-pro"><Icono className="size-4" /></span>
      <span className="min-w-0">
        <span className="block font-serif text-xl font-semibold leading-tight">{valor}</span>
        <span className="block text-xs leading-snug text-muted-foreground">{texto}</span>
      </span>
    </div>
  );
}
