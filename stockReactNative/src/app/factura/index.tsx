import { router } from "expo-router";
import { useEffect, useState } from "react";
import { ActivityIndicator, ScrollView, StyleSheet, Text, View } from "react-native";

import { listarProveedores, urlServer } from "@/api";
import { Boton } from "@/componentes/Boton";
import { comunes } from "@/estilos";
import { useFactura } from "@/factura/contexto";
import { SelectorProveedor } from "@/factura/SelectorProveedor";
import type { Proveedor } from "@/tipos";

/**
 * factura/index.tsx — el primer paso: proveedor (y, en la etapa 3, las hojas).
 *
 * La lista de proveedores es de esta pantalla (se pide al montarla); el
 * proveedor ELEGIDO es de la factura, así que va al Context: la pantalla de
 * resultado lo lee de ahí.
 */
export default function NuevaFactura() {
  const { proveedor, setProveedor } = useFactura();

  const [proveedores, setProveedores] = useState<Proveedor[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [cargando, setCargando] = useState(true);
  /** Sube con cada "Reintentar"; el efecto depende de él y vuelve a pedir. */
  const [intento, setIntento] = useState(0);

  // El estado sólo cambia en los callbacks de la promesa, nunca en el cuerpo
  // del efecto: así lo pide el lint del React Compiler. `vigente` descarta la
  // respuesta de un pedido viejo si llega después de uno nuevo.
  useEffect(() => {
    let vigente = true;
    listarProveedores()
      .then((ps) => {
        if (!vigente) return;
        setProveedores(ps);
        setError(null);
      })
      .catch((e: Error) => {
        // Un server caído o una IP equivocada no dan un 500 sino un
        // "Network request failed" pelado, que es el "Failed to fetch" del
        // browser: por eso se muestra a qué server se intentó llegar.
        if (vigente) setError(e.message);
      })
      .finally(() => {
        if (vigente) setCargando(false);
      });
    return () => {
      vigente = false;
    };
  }, [intento]);

  function reintentar() {
    setCargando(true);
    setIntento((i) => i + 1);
  }

  return (
    <ScrollView contentContainerStyle={comunes.pantalla}>
      <Text style={comunes.titulo}>1 · Proveedor</Text>

      {cargando ? (
        <ActivityIndicator size="large" />
      ) : error ? (
        <View style={styles.cajaError}>
          <Text style={comunes.error}>
            No se pudieron traer los proveedores: {error}
          </Text>
          <Text style={comunes.ayuda}>
            Server: {servidorVisible()}. ¿Está levantado uvicorn con --host
            0.0.0.0 y abierto el puerto en el firewall?
          </Text>
          <Boton titulo="Reintentar" secundario onPress={reintentar} />
        </View>
      ) : (
        <SelectorProveedor
          proveedores={proveedores ?? []}
          elegido={proveedor?.id ?? null}
          onElegir={setProveedor}
        />
      )}

      {/* Provisorio (etapa 2): salta a la pantalla siguiente sin subir nada,
          para probar la navegación. En la etapa 3 pasa a ser "Procesar". */}
      <Boton
        titulo="Siguiente →"
        deshabilitado={proveedor === null}
        onPress={() => router.push("/factura/resultado")}
      />
    </ScrollView>
  );
}

/** La URL del server, o el motivo por el que no hay una. */
function servidorVisible(): string {
  try {
    return urlServer();
  } catch {
    return "(sin configurar)";
  }
}

const styles = StyleSheet.create({
  cajaError: {
    gap: 8,
  },
});
