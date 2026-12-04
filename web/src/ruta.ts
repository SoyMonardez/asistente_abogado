import { useEffect, useState } from "react";

// Rutas con # : funcionan sin configurar el servidor y no mandan nada al servidor al navegar.
export function useRuta(): string[] {
  const leer = () => (location.hash.replace(/^#\/?/, "") || "investigar").split("/").map(decodeURIComponent);
  const [ruta, setRuta] = useState(leer);
  useEffect(() => {
    const cambio = () => setRuta(leer());
    addEventListener("hashchange", cambio);
    return () => removeEventListener("hashchange", cambio);
  }, []);
  return ruta;
}

export const ir = (...partes: string[]) => {
  location.hash = "/" + partes.map(encodeURIComponent).join("/");
};
