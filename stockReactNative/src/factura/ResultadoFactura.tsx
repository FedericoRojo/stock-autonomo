import { useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { colores, comunes } from "@/estilos";
import {
  COLUMNAS_ITEM,
  type ItemFactura,
  type RespuestaFactura,
  type TotalesFactura,
} from "@/tipos";

/**
 * ResultadoFactura — lo que el pipeline leyó.
 *
 * Muestra los nueve campos del item aunque la mayoría venga en `null`: esta
 * pantalla existe para ver si el contrato alcanza, y un campo vacío es
 * información (el modelo no encontró ese dato) que se perdería si los campos
 * se escondieran solos.
 *
 * En la web era una tabla de nueve columnas; en un teléfono eso no entra, así
 * que cada renglón es una tarjeta: la descripción arriba, que es lo que se lee
 * primero, y los otros ocho campos en una grilla de dos columnas. Los números
 * van tal cual los devolvió el modelo, sin formato: formatearlos escondería
 * justo lo que se quiere verificar.
 */

/** `null` se dibuja como una raya. Un `null` y un `""` no son lo mismo. */
function celda(valor: string | number | boolean | null): string {
  if (valor === null || valor === "") return "—";
  if (typeof valor === "boolean") return valor ? "sí" : "no";
  return String(valor);
}

/** Todos los campos menos la descripción, que va de título de la tarjeta. */
const CAMPOS_GRILLA = COLUMNAS_ITEM.filter((c) => c.campo !== "descripcion");

export function ResultadoFactura({ resp }: { resp: RespuestaFactura }) {
  const { doc } = resp;

  return (
    <View style={styles.contenedor}>
      <View style={styles.encabezado}>
        <Text style={comunes.titulo}>{resp.proveedor.nombre}</Text>
        <View style={styles.filaId}>
          {/* Seleccionable a propósito: es lo que se pega en el atajo de dev
              para volver a abrir esta misma factura sin pagar otra extracción. */}
          <Text selectable style={styles.id}>
            {resp.id}
          </Text>
          <Estado estado={resp.estado} />
        </View>
        <Text style={comunes.ayuda}>
          {resp.hojas} {resp.hojas === 1 ? "hoja" : "hojas"} ·{" "}
          {doc.items.length} {doc.items.length === 1 ? "renglón" : "renglones"}
        </Text>
      </View>

      {resp.avisos.length > 0 && (
        <View style={styles.avisos}>
          {resp.avisos.map((aviso, i) => (
            <Text key={i}>• {aviso}</Text>
          ))}
        </View>
      )}

      {doc.items.length === 0 ? (
        // Un 200 con `items` vacío es una respuesta válida: el modelo no pudo
        // leer la tabla. Decirlo, en vez de dibujar una lista vacía que parece
        // un bug de la app.
        <Text style={comunes.ayuda}>
          El pipeline no extrajo ningún renglón de esta factura. Si hay avisos,
          ahí está el motivo.
        </Text>
      ) : (
        doc.items.map((item, fila) => (
          // La fila es el índice en `doc.items`, que es exactamente lo que pide
          // `POST /facturas/{id}/confirmar`.
          <TarjetaRenglon key={fila} fila={fila} item={item} />
        ))
      )}

      <Totales totales={doc.totales} />
      <JsonCrudo resp={resp} />
    </View>
  );
}

function Estado({ estado }: { estado: RespuestaFactura["estado"] }) {
  const confirmada = estado === "confirmada";
  return (
    <Text style={[styles.estado, confirmada ? styles.estadoOk : styles.estadoListo]}>
      {estado}
    </Text>
  );
}

function TarjetaRenglon({ fila, item }: { fila: number; item: ItemFactura }) {
  return (
    <View style={styles.tarjeta}>
      <View style={styles.cabezaTarjeta}>
        <Text style={styles.fila}>#{fila}</Text>
        <Text style={styles.descripcion}>{celda(item.descripcion)}</Text>
      </View>
      <View style={styles.grilla}>
        {CAMPOS_GRILLA.map((c) => (
          <Dato key={c.campo} titulo={c.titulo} valor={celda(item[c.campo])} />
        ))}
      </View>
    </View>
  );
}

/** Un par título/valor, media fila de ancho. */
function Dato({ titulo, valor }: { titulo: string; valor: string }) {
  return (
    <View style={styles.dato}>
      <Text style={styles.tituloDato}>{titulo}</Text>
      <Text selectable>{valor}</Text>
    </View>
  );
}

const FILAS_TOTALES: { campo: keyof TotalesFactura; titulo: string }[] = [
  { campo: "neto", titulo: "neto" },
  { campo: "descuento", titulo: "descuento" },
  { campo: "iva", titulo: "iva" },
  { campo: "percepciones", titulo: "percepciones" },
  { campo: "total", titulo: "total" },
  { campo: "iva_incluido", titulo: "iva incluido" },
];

function Totales({ totales }: { totales: TotalesFactura }) {
  return (
    <View style={styles.tarjeta}>
      <Text style={styles.subtitulo}>Totales</Text>
      <View style={styles.grilla}>
        {FILAS_TOTALES.map((f) => (
          <Dato key={f.campo} titulo={f.titulo} valor={celda(totales[f.campo])} />
        ))}
      </View>
    </View>
  );
}

/** El `<details>` de la web: la respuesta entera, plegada por defecto. */
function JsonCrudo({ resp }: { resp: RespuestaFactura }) {
  const [abierto, setAbierto] = useState(false);
  return (
    <View>
      <Pressable accessibilityRole="button" onPress={() => setAbierto(!abierto)}>
        <Text style={styles.plegable}>
          {abierto ? "▾" : "▸"} JSON crudo
        </Text>
      </Pressable>
      {abierto && (
        <Text selectable style={styles.json}>
          {JSON.stringify(resp, null, 2)}
        </Text>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  contenedor: {
    gap: 12,
  },
  encabezado: {
    gap: 4,
  },
  filaId: {
    flexDirection: "row",
    alignItems: "center",
    flexWrap: "wrap",
    gap: 8,
  },
  id: {
    fontFamily: "monospace",
    fontSize: 15,
  },
  estado: {
    paddingHorizontal: 8,
    paddingVertical: 2,
    borderRadius: 10,
    fontSize: 12,
    fontWeight: "bold",
    overflow: "hidden",
  },
  estadoListo: {
    backgroundColor: colores.elegido,
    color: colores.principal,
  },
  estadoOk: {
    backgroundColor: colores.fondoOk,
    color: colores.ok,
  },
  avisos: {
    gap: 4,
    padding: 12,
    borderRadius: 6,
    borderWidth: 1,
    borderColor: colores.bordeAviso,
    backgroundColor: colores.fondoAviso,
  },
  tarjeta: {
    gap: 8,
    padding: 12,
    borderRadius: 6,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colores.borde,
    backgroundColor: colores.tarjeta,
  },
  cabezaTarjeta: {
    flexDirection: "row",
    gap: 8,
  },
  fila: {
    color: colores.ayuda,
    fontFamily: "monospace",
  },
  descripcion: {
    flex: 1,
    fontWeight: "bold",
  },
  subtitulo: {
    fontWeight: "bold",
  },
  grilla: {
    flexDirection: "row",
    flexWrap: "wrap",
    rowGap: 6,
  },
  dato: {
    width: "50%",
    paddingRight: 8,
  },
  tituloDato: {
    fontSize: 12,
    color: colores.ayuda,
  },
  plegable: {
    color: colores.principal,
    paddingVertical: 8,
  },
  json: {
    fontFamily: "monospace",
    fontSize: 11,
  },
});
