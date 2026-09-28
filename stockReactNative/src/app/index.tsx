import { useEffect, useState } from "react";
import {
  ActivityIndicator,
  Pressable,
  StyleSheet,
  Text,
  View,
} from "react-native";

import { listarProveedores, urlServer } from "@/api";
import type { Proveedor } from "@/tipos";

/**
 * index.tsx — por ahora, la prueba de que el teléfono llega al server.
 *
 * Pide `GET /proveedores` y los lista. Es la etapa 1 del plan: la red se
 * resuelve sola, antes de que haya fotos o navegación que puedan confundir de
 * dónde viene un error.
 */
export default function Inicio() {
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
        // browser: por eso la pantalla muestra a qué server se intentó llegar.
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
    <View style={styles.contenedor}>
      <Text style={styles.titulo}>Proveedores</Text>
      <Text style={styles.ayuda}>server: {servidorVisible()}</Text>

      {cargando ? (
        <ActivityIndicator size="large" />
      ) : error ? (
        <View style={styles.cajaError}>
          <Text style={styles.error}>
            No se pudieron traer los proveedores: {error}
          </Text>
          <Text style={styles.ayuda}>
            ¿Está levantado uvicorn con --host 0.0.0.0 y abierto el puerto en
            el firewall?
          </Text>
          <Pressable style={styles.boton} onPress={reintentar}>
            <Text style={styles.textoBoton}>Reintentar</Text>
          </Pressable>
        </View>
      ) : proveedores && proveedores.length === 0 ? (
        <Text>No hay proveedores cargados.</Text>
      ) : (
        proveedores?.map((p) => (
          <Text key={p.id} style={styles.proveedor}>
            {p.nombre}
          </Text>
        ))
      )}
    </View>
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
  contenedor: {
    flex: 1,
    padding: 16,
    gap: 12,
  },
  titulo: {
    fontSize: 24,
    fontWeight: "bold",
  },
  ayuda: {
    color: "#666",
  },
  cajaError: {
    gap: 8,
  },
  error: {
    color: "#b00020",
  },
  proveedor: {
    fontSize: 18,
    paddingVertical: 8,
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderBottomColor: "#ccc",
  },
  boton: {
    alignSelf: "flex-start",
    backgroundColor: "#1f6feb",
    paddingHorizontal: 16,
    paddingVertical: 10,
    borderRadius: 6,
  },
  textoBoton: {
    color: "white",
    fontWeight: "bold",
  },
});
