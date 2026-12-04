/** Panel flotante chico (menú o selector) anclado a un botón: se cierra con Escape o con un clic afuera. */
import { useEffect, useRef, useState, type ReactNode } from "react";
import { AnimatePresence, motion } from "motion/react";
import { cn } from "@/lib/utils";

export function Flotante({ boton, children, lado = "arriba", alinear = "inicio", className, abierto: controlado, alCambiar }: {
  boton: (p: { abierto: boolean; alternar: () => void }) => ReactNode;
  children: (cerrar: () => void) => ReactNode;
  lado?: "arriba" | "abajo";
  alinear?: "inicio" | "fin";
  className?: string;
  abierto?: boolean;
  alCambiar?: (abierto: boolean) => void;
}) {
  const [propio, setPropio] = useState(false);
  const abierto = controlado ?? propio;
  const cambiar = (v: boolean) => { setPropio(v); alCambiar?.(v); };
  const marco = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!abierto) return;
    const afuera = (e: PointerEvent) => { if (!marco.current?.contains(e.target as Node)) cambiar(false); };
    const tecla = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); cambiar(false); } };
    document.addEventListener("pointerdown", afuera);
    document.addEventListener("keydown", tecla, true);
    return () => {
      document.removeEventListener("pointerdown", afuera);
      document.removeEventListener("keydown", tecla, true);
    };
  }, [abierto]);
  return (
    <div ref={marco} className="relative">
      {boton({ abierto, alternar: () => cambiar(!abierto) })}
      <AnimatePresence>
        {abierto && (
          <motion.div role="dialog"
                      initial={{ opacity: 0, y: lado === "arriba" ? 6 : -6, scale: 0.98 }}
                      animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: lado === "arriba" ? 4 : -4, scale: 0.98 }}
                      transition={{ duration: 0.14, ease: "easeOut" }}
                      className={cn("absolute z-50 w-72 rounded-xl border border-border bg-popover p-1.5 text-popover-foreground",
                                    "shadow-[0_24px_60px_-20px_rgb(0_0_0/95%),0_0_0_1px_rgb(255_255_255/3%)_inset]",
                                    lado === "arriba" ? "bottom-full mb-2" : "top-full mt-2",
                                    alinear === "inicio" ? "left-0" : "right-0", className)}>
            {children(() => cambiar(false))}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

/** Opción de un panel flotante: ícono, título, descripción corta y una marca si está elegida. */
export function Opcion({ icono: Icono, titulo, texto, elegida, onClick, disabled, peligro }: {
  icono?: React.ElementType; titulo: ReactNode; texto?: ReactNode; elegida?: boolean; onClick: () => void;
  disabled?: boolean; peligro?: boolean;
}) {
  return (
    <button type="button" data-slot="opcion" onClick={onClick} disabled={disabled}
            className={cn("flex w-full items-start gap-2.5 rounded-lg px-2.5 py-2 text-left text-sm transition-colors",
                          "hover:bg-accent focus-visible:bg-accent focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-45",
                          peligro ? "text-red-300" : "text-foreground")}>
      {Icono && <Icono className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden="true" />}
      <span className="min-w-0 flex-1">
        <span className="block truncate font-medium">{titulo}</span>
        {texto && <span className="mt-0.5 block text-xs leading-snug text-muted-foreground">{texto}</span>}
      </span>
      {elegida && <svg viewBox="0 0 24 24" className="mt-0.5 size-4 shrink-0 text-accent-pro" fill="none" stroke="currentColor"
                       strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-label="Elegido"><path d="M20 6 9 17l-5-5" /></svg>}
    </button>
  );
}
