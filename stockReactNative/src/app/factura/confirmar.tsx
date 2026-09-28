import { router } from "expo-router";
import { useEffect, useState } from "react";
import { ActivityIndicator, StyleSheet, Text, View } from "react-native";

import { candidatosFactura } from "@/api";
import { Boton } from "@/componentes/Boton";
import { comunes } from "@/estilos";
import { useFactura } from "@/factura/contexto";
import { PantallaConfirmar } from "@/factura/PantallaConfirmar";
import type { ResumenConfirmacion } from "@/tipos";

/**
 * factura/confirmar.tsx — pide los candidatos y abre la confirmación.
 *
 * `GET /candidatos` no escribe nada, así que pedirlo cada vez que se entra
 * es gratis; igual se guarda en el Context y sólo se vuelve a pedir si es de
 * otra factura.
 *
 * Confirmar navega con `replace`: esta pantalla sale del Stack y en su lugar
 * queda la del resumen, así que ningún "atrás" vuelve a una confirmación que
 * el server ya escribió (y que un segundo intento rechazaría con 409). Además
 * la factura del Context pasa a `confirmada`, para que el resultado, que es lo
 * que queda detrás, lo diga.
 */
export default function Confirmar() {
  const { resultado, setResultado, candidatos, setCandidatos, setResumen } =
    useFactura();
  const [error, setError] = useState<string | null>(null);
  /** Sube con cada "Reintentar"; el efecto depende de él y vuelve a pedir. */
  const [intento, setIntento] = useState(0);

  const listos = resultado !== null && candidatos?.id === resultado.id;

  useEffect(() => {
    if (!resultado || listos) return;
    let vigente = true;
    candidatosFactura(resultado.id)
      .then((c) => {
        if (vigente) setCandidatos(c);
      })
      .catch((e: Error) => {
        if (vigente) setError(e.message);
      });
    return () => {
      vigente = false;
    };
  }, [resultado, listos, intento, setCandidatos]);

  function reintentar() {
    setError(null);
    setIntento((i) => i + 1);
  }

  function listo(r: ResumenConfirmacion) {
    setResumen(r);
    if (resultado) setResultado({ ...resultado, estado: "confirmada" });
    router.replace("/factura/confirmada");
  }

  if (!resultado) {
    return (
      <View style={comunes.pantalla}>
        <Text style={comunes.ayuda}>No hay ninguna factura abierta.</Text>
      </View>
    );
  }

  if (error) {
    return (
      <View style={comunes.pantalla}>
        <Text style={comunes.error}>
          No se pudieron traer los candidatos: {error}
        </Text>
        <Boton titulo="Reintentar" secundario onPress={reintentar} />
      </View>
    );
  }

  if (!listos || !candidatos) {
    return (
      <View style={[comunes.pantalla, styles.centro]}>
        <ActivityIndicator size="large" />
        <Text style={comunes.ayuda}>Buscando candidatos…</Text>
      </View>
    );
  }

  return (
    <PantallaConfirmar factura={resultado} candidatos={candidatos} onListo={listo} />
  );
}

const styles = StyleSheet.create({
  centro: {
    alignItems: "center",
    justifyContent: "center",
  },
});
