import { useEffect, useState } from "react";
import { Pressable, StyleSheet, Text, TextInput, View } from "react-native";

import { buscarProductos } from "@/api";
import { colores, comunes } from "@/estilos";
import { textoAtributos } from "@/factura/atributos";
import type { Candidato } from "@/tipos";

/**
 * BuscadorProducto — el cuadro de texto para cuando ningún candidato sirve.
 *
 * Es `GET /productos`, la misma `buscar()` de los candidatos pero sin proveedor
 * y por lo tanto sin alias. No se loguea: no es una propuesta del sistema para
 * un renglón, es alguien buscando.
 *
 * En la factura de prueba, 15 de los 50 renglones vienen sin ningún candidato,
 * así que esto no es un escape para el borde raro: es el camino de casi un
 * tercio de la factura.
 *
 * La respuesta se guarda junto con la consulta que la produjo. Así "buscando"
 * y "qué resultados mostrar" se deducen de comparar esa consulta con el texto
 * actual, en vez de ser estado que el efecto tenga que prender y apagar (el
 * lint del React Compiler no deja cambiar estado en el cuerpo de un efecto).
 */

interface Respuesta {
  consulta: string;
  resultados: Candidato[];
  error: string | null;
}

export function BuscadorProducto({
  onElegir,
}: {
  onElegir: (c: Candidato) => void;
}) {
  const [q, setQ] = useState("");
  const [respuesta, setRespuesta] = useState<Respuesta | null>(null);

  const texto = q.trim();
  const vigente = respuesta !== null && respuesta.consulta === texto;
  const buscando = texto !== "" && !vigente;
  const resultados = vigente ? respuesta.resultados : [];

  useEffect(() => {
    if (!texto) return;
    // Un debounce corto: el endpoint corre trigramas y full-text sobre el
    // catálogo entero y no hace falta pedirlo por cada tecla.
    const t = setTimeout(() => {
      buscarProductos(texto)
        .then((r) => setRespuesta({ consulta: texto, resultados: r, error: null }))
        .catch((e: Error) =>
          setRespuesta({ consulta: texto, resultados: [], error: e.message }),
        );
    }, 250);
    return () => clearTimeout(t);
  }, [texto]);

  return (
    <View style={styles.contenedor}>
      <TextInput
        value={q}
        onChangeText={setQ}
        autoFocus
        placeholder="Buscar en el catálogo…"
        autoCorrect={false}
        returnKeyType="search"
        style={styles.campo}
      />
      {buscando && <Text style={comunes.ayuda}>buscando…</Text>}
      {vigente && respuesta.error && (
        <Text style={comunes.error}>No se pudo buscar: {respuesta.error}</Text>
      )}
      {vigente && !respuesta.error && resultados.length === 0 && (
        <Text style={comunes.ayuda}>Sin resultados para “{texto}”.</Text>
      )}
      {resultados.length > 0 && (
        <View style={styles.resultados}>
          {resultados.map((c) => (
            <Pressable
              key={c.producto_id}
              accessibilityRole="button"
              onPress={() => onElegir(c)}
              style={({ pressed }) => [styles.resultado, pressed && styles.apretado]}
            >
              <View style={styles.flex}>
                <Text>{c.nombre}</Text>
                {c.atributos && (
                  <Text style={comunes.ayuda}>{textoAtributos(c.atributos)}</Text>
                )}
              </View>
              <Text style={styles.id}>#{c.producto_id}</Text>
            </Pressable>
          ))}
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  contenedor: {
    gap: 6,
  },
  campo: {
    borderWidth: 1,
    borderColor: colores.principal,
    borderRadius: 6,
    paddingHorizontal: 12,
    paddingVertical: 10,
    fontSize: 16,
    backgroundColor: "white",
  },
  resultados: {
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colores.borde,
    borderRadius: 6,
    overflow: "hidden",
    backgroundColor: "white",
  },
  resultado: {
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
    padding: 10,
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderBottomColor: colores.borde,
  },
  apretado: {
    backgroundColor: colores.elegido,
  },
  flex: {
    flex: 1,
  },
  id: {
    fontFamily: "monospace",
    color: colores.ayuda,
  },
});
