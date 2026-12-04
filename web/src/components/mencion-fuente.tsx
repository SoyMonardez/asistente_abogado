/**
 * Cita en línea al estilo de la mención de Notion (adaptada de unlumen "notion-mention-link").
 * Diferencia importante con el original: la vista previa sale de nuestra propia API (la fuente o el pasaje
 * del expediente), nunca de un sitio externo. Así no se filtra nada a terceros y la política de seguridad
 * de la pantalla (todo del mismo origen) se mantiene.
 */
import * as React from "react";
import { BookOpenText, FileText, Gavel, Landmark, MessageCircle } from "lucide-react";

import { api, type PasajeExpediente, type PasajePublico } from "@/api";
import { HoverCard, HoverCardContent, HoverCardTrigger } from "@/components/ui/hover-card";
import { resaltar } from "@/componentes/PanelFuente";
import { cn } from "@/lib/utils";

type Tipo = "norma" | "fallo" | "doctrina" | "chat" | "documento";
type Meta = { tipo: Tipo; titulo: string; detalle: string; texto: string; oficial?: boolean; vigencia?: string };

const ICONOS: Record<Tipo, React.ElementType> = {
  norma: Landmark, fallo: Gavel, doctrina: BookOpenText, chat: MessageCircle, documento: FileText,
};
const NOMBRES: Record<Tipo, string> = {
  norma: "Norma", fallo: "Fallo", doctrina: "Doctrina", chat: "Mensaje de WhatsApp", documento: "Documento del expediente",
};

const cache = new Map<number, Promise<Meta>>();

const fechaCorta = (iso: string) =>
  new Date(`${iso}Z`).toLocaleString("es-AR", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "UTC" });

async function pedir(id: number): Promise<Meta> {
  if (id < 0) {
    const r = await api.get<PasajeExpediente & { pasaje: { fecha?: string | null; autor?: string | null } }>(`/api/expedientes/bloques/${-id}`);
    if (r.documento.formato === "whatsapp") {
      return {
        tipo: "chat", titulo: r.pasaje.autor ?? "Aviso de WhatsApp", detalle: r.pasaje.fecha ? fechaCorta(r.pasaje.fecha) : "",
        texto: r.pasaje.texto.replace(/^\[[^\]]+\]\s*[^:]+:\s*/, ""),
      };
    }
    return { tipo: "documento", titulo: r.documento.nombre, detalle: r.pasaje.pagina ? `pág. ${r.pasaje.pagina}` : "", texto: r.pasaje.texto };
  }
  const r = await api.get<PasajePublico>(`/api/fuentes/bloques/${id}`);
  const f = r.fuente;
  return {
    tipo: f.tipo === "fallo" ? "fallo" : f.tipo === "doctrina" ? "doctrina" : "norma",
    titulo: f.titulo,
    detalle: r.pasaje.articulo ? `art. ${r.pasaje.articulo}` : f.tribunal ?? "",
    texto: r.articulo.map((b) => b.texto).join("\n") || r.pasaje.texto,
    oficial: f.oficial,
    vigencia: r.vigencia.texto,
  };
}

function cargar(id: number): Promise<Meta> {
  if (!cache.has(id)) cache.set(id, pedir(id).catch((e) => { cache.delete(id); throw e; }));
  return cache.get(id)!;
}

export function MencionFuente({ bloqueId, cita, onAbrir, className }: {
  bloqueId: number; cita?: string; onAbrir: () => void; className?: string;
}) {
  const [meta, setMeta] = React.useState<Meta | null>(null);
  const [error, setError] = React.useState(false);
  React.useEffect(() => {
    let vivo = true;
    cargar(bloqueId).then((m) => vivo && setMeta(m), () => vivo && setError(true));
    return () => { vivo = false; };
  }, [bloqueId]);

  const Icono = meta ? ICONOS[meta.tipo] : bloqueId < 0 ? MessageCircle : Landmark;
  const mencion = (
    <button
      type="button"
      data-slot="mencion"
      onClick={onAbrir}
      className={cn(
        "mx-0.5 inline-flex max-w-full items-center gap-1 rounded-[5px] px-1 py-px align-baseline font-sans text-[13px] leading-5 text-foreground outline-none transition-colors duration-100",
        "hover:bg-muted focus-visible:bg-muted focus-visible:ring-2 focus-visible:ring-ring",
        className,
      )}
    >
      <Icono className="size-3.5 shrink-0 text-accent-pro" aria-hidden="true" />
      {meta ? (
        <>
          <span className="min-w-0 max-w-[16rem] truncate font-medium underline decoration-foreground/30 underline-offset-[3px]">{meta.titulo}</span>
          {meta.detalle && <span className="shrink-0 text-muted-foreground">{meta.detalle}</span>}
        </>
      ) : (
        <span className="h-3 w-24 animate-pulse rounded bg-muted" aria-label={error ? "Fuente no disponible" : "Cargando fuente"} />
      )}
    </button>
  );

  return (
    <HoverCard openDelay={180} closeDelay={120}>
      <HoverCardTrigger asChild>{mencion}</HoverCardTrigger>
      <HoverCardContent align="start" side="bottom" sideOffset={8}
                        className="w-[360px] max-w-[calc(100vw-2rem)] border-0 bg-transparent p-0 shadow-none">
        <div className="overflow-hidden rounded-xl border border-border bg-card text-left shadow-xl shadow-foreground/10">
          <div className="flex items-center gap-2 border-b border-border bg-muted/60 px-4 py-2 text-xs font-medium text-muted-foreground">
            <Icono className="size-3.5 text-accent-pro" aria-hidden="true" />
            <span>{meta ? NOMBRES[meta.tipo] : "Cargando…"}</span>
            {meta?.oficial !== undefined && (
              <span className={cn("ml-auto rounded-full px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide",
                                  meta.oficial ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300" : "bg-amber-500/15 text-amber-700 dark:text-amber-300")}>
                {meta.oficial ? "Oficial" : "No oficial"}
              </span>
            )}
          </div>
          {meta ? (
            <div className="flex flex-col gap-2 px-4 pb-4 pt-3">
              <strong className="font-serif text-[15px] font-semibold leading-snug">
                {meta.titulo}{meta.detalle && <span className="font-sans text-sm font-normal text-muted-foreground"> · {meta.detalle}</span>}
              </strong>
              <p className="line-clamp-6 whitespace-pre-line font-serif text-[14px] leading-relaxed text-foreground/85">
                {resaltar(meta.texto, meta.tipo === "chat" ? cita?.replace(/^\[[^\]]+\]\s*[^:]+:\s*/, "") : cita)}
              </p>
              {meta.vigencia && <p className="text-xs text-muted-foreground">{meta.vigencia}</p>}
              <p className="text-xs text-muted-foreground">Clic para ver la fuente completa.</p>
            </div>
          ) : (
            <div className="flex flex-col gap-2.5 p-4">
              <div className="h-4 w-3/4 animate-pulse rounded bg-muted" />
              <div className="h-3 w-full animate-pulse rounded bg-muted" />
              <div className="h-3 w-2/3 animate-pulse rounded bg-muted" />
            </div>
          )}
        </div>
      </HoverCardContent>
    </HoverCard>
  );
}
