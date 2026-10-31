import { useState } from "react";
import { Image, Pressable, StyleSheet, Text, View } from "react-native";

import { Boton } from "@/componentes/Boton";
import { colores, comunes } from "@/estilos";
import { capturarHojas, type Hoja, type Origen } from "@/factura/captura";

/**
 * ListaHojas — las hojas de la factura, en orden.
 *
 * El orden importa y es lo único que esta pantalla decide de verdad: el server
 * guarda las imágenes como `_hoja1`, `_hoja2`, y la fusión toma el recuadro de
 * totales de la última hoja que traiga uno. Por eso se agrega de a una y se
 * numera a la vista, y se puede reordenar con ↑ ↓.
 */

/** El mismo tope que `TOPE_BYTES` en `stock/app/base/entorno.py`. */
const TOPE_BYTES = 15 * 1024 * 1024;

/**
 * Por qué el server rechazaría esta hoja, o `null`.
 *
 * Duplica las validaciones de `stock/app/facturas/subidas.py`, y la duplicación vale la
 * pena: del otro lado el rechazo llega después de haber subido los bytes, y en
 * el caso de una factura de varias hojas, después de haber esperado. El peso
 * puede venir vacío (no todos los orígenes lo informan); en ese caso decide el
 * server.
 */
function motivoDeRechazo(hoja: Hoja): string | null {
  if (hoja.bytes === 0) return "llegó vacía";
  if (hoja.bytes !== null && hoja.bytes > TOPE_BYTES)
    return `pesa ${(hoja.bytes / 1e6).toFixed(1)} MB y el tope es 15 MB`;
  if (!hoja.tipo.startsWith("image/"))
    return `es '${hoja.tipo}' y se esperaba una imagen`;
  return null;
}

export function ListaHojas({
  hojas,
  onCambiar,
  deshabilitado = false,
}: {
  hojas: Hoja[];
  onCambiar: (hojas: Hoja[]) => void;
  deshabilitado?: boolean;
}) {
  const [rechazo, setRechazo] = useState<string | null>(null);

  async function agregar(origen: Origen) {
    setRechazo(null);
    let nuevas: Hoja[];
    try {
      nuevas = await capturarHojas(origen);
    } catch (e) {
      setRechazo((e as Error).message);
      return;
    }

    const aceptadas: Hoja[] = [];
    const rechazadas: string[] = [];
    for (const hoja of nuevas) {
      const motivo = motivoDeRechazo(hoja);
      if (motivo) rechazadas.push(`${hoja.nombre}: ${motivo}`);
      else aceptadas.push(hoja);
    }

    if (rechazadas.length) setRechazo(rechazadas.join(" · "));
    if (aceptadas.length) onCambiar([...hojas, ...aceptadas]);
  }

  /** Mueve la hoja `i` un lugar en `paso`. El orden es el dato, así que se edita acá. */
  function mover(i: number, paso: -1 | 1) {
    const destino = i + paso;
    if (destino < 0 || destino >= hojas.length) return;
    const copia = [...hojas];
    [copia[i], copia[destino]] = [copia[destino], copia[i]];
    onCambiar(copia);
  }

  function quitar(i: number) {
    onCambiar(hojas.filter((_, n) => n !== i));
  }

  return (
    <View style={styles.contenedor}>
      <Text style={comunes.ayuda}>
        Agregá las hojas <Text style={styles.negrita}>en orden</Text>: primero
        la 1, después la 2, y así. El número es el número de hoja que va a
        recibir el server.
      </Text>

      {hojas.length === 0 ? (
        <Text style={comunes.ayuda}>Todavía no agregaste ninguna hoja.</Text>
      ) : (
        hojas.map((hoja, i) => (
          // El índice como key es correcto acá y sólo acá: reordenar SIGNIFICA
          // cambiar de posición, y es la posición lo que se está mostrando.
          <View key={i} style={styles.fila}>
            <Text style={styles.numero}>{i + 1}</Text>
            <Image source={{ uri: hoja.uri }} style={styles.miniatura} />
            <View style={styles.datos}>
              <Text numberOfLines={1}>{hoja.nombre}</Text>
              {hoja.bytes !== null && (
                <Text style={comunes.ayuda}>
                  {(hoja.bytes / 1e6).toFixed(1)} MB
                </Text>
              )}
            </View>
            <Control
              texto="↑"
              etiqueta="Subir"
              deshabilitado={deshabilitado || i === 0}
              onPress={() => mover(i, -1)}
            />
            <Control
              texto="↓"
              etiqueta="Bajar"
              deshabilitado={deshabilitado || i === hojas.length - 1}
              onPress={() => mover(i, 1)}
            />
            <Control
              texto="✕"
              etiqueta="Quitar"
              deshabilitado={deshabilitado}
              onPress={() => quitar(i)}
            />
          </View>
        ))
      )}

      <View style={styles.botones}>
        <View style={styles.boton}>
          <Boton
            titulo="Sacar foto"
            secundario
            deshabilitado={deshabilitado}
            onPress={() => agregar("camara")}
          />
        </View>
        <View style={styles.boton}>
          <Boton
            titulo="De la galería"
            secundario
            deshabilitado={deshabilitado}
            onPress={() => agregar("galeria")}
          />
        </View>
      </View>

      {rechazo && <Text style={comunes.error}>No se agregó — {rechazo}</Text>}
    </View>
  );
}

/** Un botoncito cuadrado de la fila (↑ ↓ ✕), con área de toque de dedo. */
function Control({
  texto,
  etiqueta,
  deshabilitado,
  onPress,
}: {
  texto: string;
  etiqueta: string;
  deshabilitado: boolean;
  onPress: () => void;
}) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={etiqueta}
      accessibilityState={{ disabled: deshabilitado }}
      disabled={deshabilitado}
      onPress={onPress}
      hitSlop={4}
      style={({ pressed }) => [styles.control, pressed && styles.apretado]}
    >
      <Text style={[styles.textoControl, deshabilitado && styles.controlOff]}>
        {texto}
      </Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  contenedor: {
    gap: 8,
  },
  negrita: {
    fontWeight: "bold",
  },
  fila: {
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
    paddingVertical: 6,
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderBottomColor: colores.borde,
  },
  numero: {
    width: 20,
    fontSize: 18,
    fontWeight: "bold",
    textAlign: "center",
  },
  miniatura: {
    width: 48,
    height: 64,
    borderRadius: 4,
    backgroundColor: colores.borde,
  },
  datos: {
    flex: 1,
  },
  control: {
    width: 36,
    height: 36,
    alignItems: "center",
    justifyContent: "center",
    borderRadius: 4,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colores.borde,
  },
  apretado: {
    backgroundColor: colores.elegido,
  },
  textoControl: {
    fontSize: 18,
    color: colores.principal,
  },
  controlOff: {
    color: colores.borde,
  },
  botones: {
    flexDirection: "row",
    gap: 8,
  },
  boton: {
    flex: 1,
  },
});
