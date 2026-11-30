import { useState, type ReactNode } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { CampoTexto } from "@/componentes/teclado";
import { colores, comunes } from "@/estilos";
import {
  UNIDADES_CONTENIDO,
  type Atributos,
  type UnidadContenido,
} from "@/tipos";

/**
 * FormAtributos — los atributos de un producto NUEVO, antes de crearlo.
 *
 * Arranca con lo que propuso el LLM para el renglón y todo es editable: lo
 * que quede acá es lo que se guarda en el producto. Para un producto que ya
 * existe no se muestra: ése se queda con los atributos que tenía.
 *
 * El estado interno es texto, no `Atributos`, porque un número a medio tipear
 * ("2," o "") no es un contenido todavía. Hacia afuera sale siempre la forma
 * limpia: vacío → null, y un contenido sólo si tiene valor > 0 Y unidad.
 *
 * La unidad era un `<select>`; acá es una fila de opciones para tocar. Son
 * ocho y cortas, así que entran a la vista sin abrir nada.
 */

interface Borrador {
  tipo: string;
  marca: string;
  color: string;
  valor: string;
  unidad: UnidadContenido | "";
}

function desde(a: Atributos | null): Borrador {
  return {
    tipo: a?.tipo ?? "",
    marca: a?.marca ?? "",
    color: a?.color ?? "",
    valor: a?.contenido ? String(a.contenido.valor) : "",
    unidad: a?.contenido?.unidad ?? "",
  };
}

/** "2,5" y "2.5" son lo mismo: el teclado decimal en español pone coma. */
function numero(v: string): number {
  return Number(v.trim().replace(",", "."));
}

function aAtributos(b: Borrador): Atributos {
  const texto = (v: string) => v.trim() || null;
  const valor = numero(b.valor);
  return {
    tipo: texto(b.tipo),
    marca: texto(b.marca),
    color: texto(b.color),
    contenido:
      b.valor.trim() && b.unidad && valor > 0 ? { valor, unidad: b.unidad } : null,
  };
}

export function FormAtributos({
  inicial,
  hayPropuesta,
  onCambio,
}: {
  /** Lo que se muestra al abrir: la propuesta, o lo último que editó el usuario. */
  inicial: Atributos | null;
  /** Si el LLM propuso algo para este renglón. Sólo cambia el título. */
  hayPropuesta: boolean;
  onCambio: (a: Atributos) => void;
}) {
  const [b, setB] = useState<Borrador>(() => desde(inicial));

  function cambiar<K extends keyof Borrador>(campo: K, v: Borrador[K]) {
    const nuevo = { ...b, [campo]: v };
    setB(nuevo);
    onCambio(aAtributos(nuevo));
  }

  const tieneValor = b.valor.trim() !== "";
  const contenidoIncompleto =
    tieneValor !== (b.unidad !== "") || (tieneValor && !(numero(b.valor) > 0));

  return (
    <View style={styles.contenedor}>
      <Text style={styles.leyenda}>
        {hayPropuesta
          ? "Atributos propuestos por el modelo: revisalos"
          : "Sin propuesta del modelo: completalos a mano"}
      </Text>

      <Campo titulo="tipo">
        <CampoTexto
          value={b.tipo}
          placeholder="cinta de regalo"
          onChangeText={(v) => cambiar("tipo", v)}
        />
      </Campo>
      <Campo titulo="marca">
        <CampoTexto value={b.marca} onChangeText={(v) => cambiar("marca", v)} />
      </Campo>
      <Campo titulo="color">
        <CampoTexto value={b.color} onChangeText={(v) => cambiar("color", v)} />
      </Campo>

      <Campo titulo="contenido">
        <CampoTexto
          value={b.valor}
          placeholder="50"
          keyboardType="decimal-pad"
          onChangeText={(v) => cambiar("valor", v)}
          style={styles.valor}
        />
        <View style={styles.unidades}>
          {(["", ...UNIDADES_CONTENIDO] as const).map((u) => {
            const elegida = b.unidad === u;
            return (
              <Pressable
                key={u || "ninguna"}
                accessibilityRole="radio"
                accessibilityState={{ checked: elegida }}
                accessibilityLabel={u || "sin unidad"}
                onPress={() => cambiar("unidad", u)}
                style={[styles.unidad, elegida && styles.unidadElegida]}
              >
                <Text style={elegida ? styles.textoElegida : styles.textoUnidad}>
                  {u || "—"}
                </Text>
              </Pressable>
            );
          })}
        </View>
      </Campo>

      {contenidoIncompleto && (
        <Text style={styles.avisoCampo}>
          El contenido necesita un número mayor a 0 y una unidad; así como está
          no se guarda.
        </Text>
      )}
    </View>
  );
}

/** Un título chico arriba de su campo, como el `<label>` de la web. */
function Campo({ titulo, children }: { titulo: string; children: ReactNode }) {
  return (
    <View style={styles.campo}>
      <Text style={comunes.ayuda}>{titulo}</Text>
      {children}
    </View>
  );
}

const styles = StyleSheet.create({
  contenedor: {
    gap: 8,
    padding: 12,
    borderRadius: 6,
    borderWidth: 1,
    borderColor: colores.borde,
    backgroundColor: "white",
  },
  leyenda: {
    fontWeight: "bold",
  },
  campo: {
    gap: 4,
  },
  valor: {
    width: 120,
  },
  unidades: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 6,
  },
  unidad: {
    minWidth: 40,
    alignItems: "center",
    paddingHorizontal: 10,
    paddingVertical: 8,
    borderRadius: 6,
    borderWidth: 1,
    borderColor: colores.borde,
  },
  unidadElegida: {
    borderColor: colores.principal,
    backgroundColor: colores.principal,
  },
  textoUnidad: {
    color: colores.principal,
  },
  textoElegida: {
    color: "white",
    fontWeight: "bold",
  },
  avisoCampo: {
    color: colores.textoAviso,
  },
});
