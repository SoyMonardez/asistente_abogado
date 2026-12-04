/** Piezas de página comunes: encabezado y estado vacío, al estilo de las plantillas de v0. */
import type * as React from "react";
import { ArrowLeft } from "lucide-react";

import { cn } from "@/lib/utils";

export function Encabezado({ volver, rotulo, titulo, descripcion, acciones, className }: {
  volver?: { href?: string; texto: string };
  rotulo?: React.ReactNode;
  titulo: React.ReactNode;
  descripcion?: React.ReactNode;
  acciones?: React.ReactNode;
  className?: string;
}) {
  return (
    <header className={cn("mb-7", className)}>
      {volver && (
        <a href={volver.href ?? "#"}
           onClick={(e) => { if (!volver.href && history.length > 1) { e.preventDefault(); history.back(); } }}
           className="mb-4 inline-flex items-center gap-1.5 text-sm text-muted-foreground no-underline transition-colors hover:text-foreground">
          <ArrowLeft className="size-3.5" aria-hidden="true" />{volver.texto}
        </a>
      )}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0">
          {rotulo && <p className="mb-1.5 text-xs font-medium uppercase tracking-[0.14em] text-accent-pro">{rotulo}</p>}
          <h1 className="m-0 font-serif text-[1.9rem] font-semibold leading-tight tracking-tight text-foreground">{titulo}</h1>
          {descripcion && <p className="mb-0 mt-2 max-w-2xl text-[15px] leading-relaxed text-muted-foreground">{descripcion}</p>}
        </div>
        {acciones && <div className="flex flex-wrap items-center gap-2">{acciones}</div>}
      </div>
    </header>
  );
}

export function Vacio({ icono: Icono, titulo, texto, children }: {
  icono: React.ElementType; titulo: string; texto?: string; children?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-border px-6 py-10 text-center">
      <span className="mb-3 grid size-10 place-items-center rounded-full border border-border bg-muted text-muted-foreground">
        <Icono className="size-4.5" aria-hidden="true" />
      </span>
      <p className="m-0 font-medium text-foreground">{titulo}</p>
      {texto && <p className="mb-0 mt-1 max-w-sm text-sm text-muted-foreground">{texto}</p>}
      {children && <div className="mt-4">{children}</div>}
    </div>
  );
}

/** Marco de sección dentro de una página: título chico, descripción y contenido. */
export function Seccion({ titulo, descripcion, acciones, children, className }: {
  titulo: React.ReactNode; descripcion?: React.ReactNode; acciones?: React.ReactNode; children: React.ReactNode; className?: string;
}) {
  return (
    <section className={cn("rounded-2xl border border-border bg-card p-5 shadow-[0_1px_0_rgb(255_255_255/3%)_inset]", className)}>
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="m-0 font-sans text-[15px] font-semibold text-foreground">{titulo}</h2>
          {descripcion && <p className="mb-0 mt-1 text-sm leading-relaxed text-muted-foreground">{descripcion}</p>}
        </div>
        {acciones}
      </div>
      {children}
    </section>
  );
}
