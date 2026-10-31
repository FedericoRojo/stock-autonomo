import { useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { CampoTexto } from "@/componentes/teclado";
import { colores, comunes } from "@/estilos";

/**
 * FactorStock — cuánto entra al stock por este renglón.
 *
 * Una sola cifra: "Entra al stock: 300". El factor es cuántas unidades de
 * stock trae una unidad facturada (`FOLIO X 100 UND` × 3, vendido suelto,
 * son 300), y casi siempre es 1, así que casi siempre no se ve.
 *
 * La sugerencia del contenido (`factor_sugerido`) se OFRECE con un chip y no
 * se aplica sola: `CUADERNO X 48 HJS` también sugiere 48, y un cuaderno se
 * vende entero. El chip sólo aparece sin alias: con alias, el factor ya lo
 * decidió alguien en una factura anterior, y ése es el que viene.
 *
 * El estado del campo es texto, como en `FormAtributos`: "" o "1," no son un
 * factor todavía. Hacia afuera sale un entero ≥ 1, o `null` si lo tipeado no
 * lo es — y con `null` el renglón no cuenta como decidido.
 */

/** Sólo dígitos, y al menos 1: el factor es entero y el server rechaza el resto. */
function aFactor(texto: string): number | null {
  const t = texto.trim();
  if (!/^\d+$/.test(t)) return null;
  const n = Number(t);
  return n >= 1 ? n : null;
}

function num(v: number | null): string {
  return v === null ? "—" : String(v);
}

export function FactorStock({
  cantidad,
  factor,
  factorAlias,
  sugerido,
  onCambio,
}: {
  /** La cantidad del grupo, tal como está en la factura. */
  cantidad: number | null;
  /** El factor actual; `null` si lo tipeado no es válido. */
  factor: number | null;
  /** El que trajo el alias, o `null` si no hay alias. */
  factorAlias: number | null;
  /** El que sugiere el contenido, o `null`. */
  sugerido: number | null;
  onCambio: (f: number | null) => void;
}) {
  // Si llega inválido (se cerró y se volvió a abrir el renglón), el campo
  // arranca abierto: el aviso de abajo necesita dónde corregirse.
  const [editando, setEditando] = useState(factor === null);
  const [texto, setTexto] = useState(factor === null ? "" : String(factor));

  const total =
    cantidad === null || factor === null ? null : cantidad * factor;
  const mostrarChip =
    sugerido !== null && factorAlias === null && factor === 1 && !editando;

  function fijar(f: number) {
    setTexto(String(f));
    onCambio(f);
  }

  return (
    <View style={styles.contenedor}>
      <Text>
        Entra al stock: <Text style={styles.total}>{num(total)}</Text>
        {factor !== null && factor > 1 && (
          <Text style={comunes.ayuda}>
            {"  "}({num(cantidad)} × {factor})
          </Text>
        )}
      </Text>

      {factorAlias !== null && factorAlias > 1 && factor === factorAlias && (
        <Text style={comunes.ayuda}>
          ×{factorAlias}: lo que se decidió para este código en una factura
          anterior.
        </Text>
      )}

      <View style={styles.fila}>
        {mostrarChip && (
          <Pressable
            accessibilityRole="button"
            onPress={() => fijar(sugerido)}
            style={styles.chip}
          >
            <Text style={styles.textoChip}>¿Se vende suelto? ×{sugerido}</Text>
          </Pressable>
        )}
        {/* Deshacer el chip sin abrir el campo. */}
        {!editando && factorAlias === null && factor !== null && factor > 1 && (
          <Pressable accessibilityRole="button" onPress={() => fijar(1)}>
            <Text style={styles.enlace}>se vende como viene (×1)</Text>
          </Pressable>
        )}
        <Pressable
          accessibilityRole="button"
          onPress={() => setEditando(!editando)}
        >
          <Text style={styles.enlace}>
            {editando ? "listo" : "cambiar factor"}
          </Text>
        </Pressable>
      </View>

      {editando && (
        <View style={styles.campo}>
          <Text style={comunes.ayuda}>
            Unidades de stock por cada una facturada. 1 = se vende como viene.
          </Text>
          <CampoTexto
            value={texto}
            keyboardType="number-pad"
            onChangeText={(v) => {
              setTexto(v);
              onCambio(aFactor(v));
            }}
          />
        </View>
      )}

      {factor === null && (
        <Text style={styles.aviso}>
          El factor tiene que ser un número entero, 1 o más. Así como está, este
          renglón no cuenta como decidido.
        </Text>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  contenedor: {
    gap: 6,
  },
  total: {
    fontWeight: "bold",
  },
  fila: {
    flexDirection: "row",
    flexWrap: "wrap",
    alignItems: "center",
    gap: 12,
  },
  chip: {
    paddingHorizontal: 10,
    paddingVertical: 6,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: colores.bordeAviso,
    backgroundColor: colores.fondoAviso,
  },
  textoChip: {
    color: colores.textoAviso,
  },
  enlace: {
    color: colores.principal,
  },
  campo: {
    gap: 4,
  },
  aviso: {
    color: colores.textoAviso,
  },
});
