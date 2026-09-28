import { createContext, useContext, useState, type ReactNode } from "react";

import type { HojaSubida } from "@/api";
import type {
  CandidatosFactura,
  Proveedor,
  RespuestaFactura,
  ResumenConfirmacion,
} from "@/tipos";

/**
 * contexto.tsx — la factura en curso.
 *
 * En la web todo esto eran `useState` de `App`, y cada fase lo recibía por
 * props. Acá cada fase es una pantalla separada que expo-router monta por su
 * cuenta, así que no hay un padre común a mano: el estado sube a un Context y
 * cada pantalla lo lee con `useFactura()`.
 *
 * Sigue siendo UNA factura a la vez, como en la web. El Context vive mientras
 * vive la app: salir del flujo no borra nada (volver a entrar recupera las
 * hojas), y lo que empieza una factura nueva es `reiniciar()`, explícito.
 */

interface FacturaEnCurso {
  proveedor: Proveedor | null;
  setProveedor: (p: Proveedor | null) => void;
  hojas: HojaSubida[];
  setHojas: (hojas: HojaSubida[]) => void;
  resultado: RespuestaFactura | null;
  setResultado: (r: RespuestaFactura | null) => void;
  candidatos: CandidatosFactura | null;
  setCandidatos: (c: CandidatosFactura | null) => void;
  resumen: ResumenConfirmacion | null;
  setResumen: (r: ResumenConfirmacion | null) => void;
  /** Vuelve todo a cero, para empezar otra factura. */
  reiniciar: () => void;
}

const Contexto = createContext<FacturaEnCurso | null>(null);

export function FacturaProvider({ children }: { children: ReactNode }) {
  const [proveedor, setProveedor] = useState<Proveedor | null>(null);
  const [hojas, setHojas] = useState<HojaSubida[]>([]);
  const [resultado, setResultado] = useState<RespuestaFactura | null>(null);
  const [candidatos, setCandidatos] = useState<CandidatosFactura | null>(null);
  const [resumen, setResumen] = useState<ResumenConfirmacion | null>(null);

  function reiniciar() {
    setProveedor(null);
    setHojas([]);
    setResultado(null);
    setCandidatos(null);
    setResumen(null);
  }

  return (
    <Contexto.Provider
      value={{
        proveedor,
        setProveedor,
        hojas,
        setHojas,
        resultado,
        setResultado,
        candidatos,
        setCandidatos,
        resumen,
        setResumen,
        reiniciar,
      }}
    >
      {children}
    </Contexto.Provider>
  );
}

/** La factura en curso. Sólo funciona debajo de `FacturaProvider`. */
export function useFactura(): FacturaEnCurso {
  const valor = useContext(Contexto);
  if (!valor) {
    throw new Error("useFactura() se usó fuera de <FacturaProvider>.");
  }
  return valor;
}
