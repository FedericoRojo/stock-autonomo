import { useState } from "react";
import { Keyboard, Pressable, StyleSheet, Text, View } from "react-native";

import { CampoTexto } from "@/componentes/teclado";
import { colores, comunes } from "@/estilos";
import type { Decision, Grupo } from "@/factura/agrupar";
import { diferencias, textoAtributos } from "@/factura/atributos";
import { BuscadorProducto } from "@/factura/BuscadorProducto";
import { FactorStock } from "@/factura/FactorStock";
import { FormAtributos } from "@/factura/FormAtributos";
import type { Atributos, Candidato } from "@/tipos";

/**
 * RenglonConfirmar — una decisión.
 *
 * Es un grupo, no una fila: si la factura trae el mismo código dos veces, acá
 * se ve una sola vez, con la cantidad sumada, y lo que se decida vale para las
 * dos filas. Cuáles filas cubre se muestra, porque es información que el
 * usuario quiere ver antes de sumar stock por una cantidad que no leyó.
 *
 * Atributos: con "Producto nuevo" aparece el formulario, precargado con la
 * propuesta del LLM. Con un producto elegido se muestran los que ese producto
 * ya tiene —son con los que se queda— y, si el renglón dice otra marca, color
 * o contenido, un aviso: puede ser el producto equivocado.
 *
 * Cuánto entra al stock (`FactorStock`) se muestra sólo cuando el renglón va
 * a sumar: con un producto elegido o uno nuevo. Descartado no suma nada.
 */

function num(v: number | null): string {
  return v === null ? "—" : String(v);
}

/** Las señales que pusieron a este candidato donde está, compactas. */
function senales(c: Candidato): string {
  const partes: string[] = [];
  if (c.score !== null) partes.push(`score ${c.score.toFixed(3)}`);
  if (c.trgm !== null) partes.push(`trgm ${c.trgm.toFixed(2)}`);
  if (c.fts !== null) partes.push(`fts ${c.fts.toFixed(2)}`);
  if (c.jaccard_num !== null) partes.push(`num ${c.jaccard_num.toFixed(2)}`);
  if (c.via.length) partes.push(c.via.join("+"));
  return partes.join(" · ");
}

export function RenglonConfirmar({
  grupo,
  decision,
  onDecidir,
  factor,
  onFactor,
}: {
  grupo: Grupo;
  decision: Decision | undefined;
  onDecidir: (d: Decision | undefined) => void;
  /** El factor del grupo; `null` si lo tipeado no es válido. */
  factor: number | null;
  onFactor: (f: number | null) => void;
}) {
  const [verOriginales, setVerOriginales] = useState(false);
  const [buscando, setBuscando] = useState(false);
  const [nombreNuevo, setNombreNuevo] = useState(grupo.descripcion ?? "");
  // Vive acá y no en el formulario: si el usuario sale de "nuevo" y vuelve,
  // encuentra lo que había editado y no la propuesta original.
  const [atributosNuevo, setAtributosNuevo] = useState<Atributos | null>(
    grupo.atributos,
  );

  const fusionado = grupo.filas.length > 1;
  const elegido =
    decision?.tipo === "producto" ? decision.producto_id : undefined;
  const avisos =
    decision?.tipo === "producto"
      ? diferencias(grupo.atributos, decision.atributos)
      : [];

  function elegir(c: Candidato) {
    onDecidir({
      tipo: "producto",
      producto_id: c.producto_id,
      nombre: c.nombre,
      atributos: c.atributos,
    });
  }

  // Un producto elegido con el buscador no está en `grupo.candidatos`, así que
  // se muestra aparte: sin esto el usuario elige algo y la pantalla no cambia.
  const fueraDeLista =
    decision?.tipo === "producto" &&
    !grupo.candidatos.some((c) => c.producto_id === decision.producto_id)
      ? decision
      : null;

  return (
    <View style={[styles.tarjeta, decision && styles.decidida]}>
      {/* Lo que se leyó */}
      <View style={styles.cabeza}>
        <Text style={styles.codigo}>{grupo.codigo ?? "sin código"}</Text>
        <Text style={styles.descripcion}>{grupo.descripcion ?? "—"}</Text>
      </View>
      <Text style={comunes.ayuda}>
        {grupo.atributos
          ? textoAtributos(grupo.atributos) || "el modelo no encontró atributos"
          : "sin atributos propuestos"}
      </Text>
      <Text>
        cant <Text style={styles.negrita}>{num(grupo.cantidad)}</Text> · p. unit{" "}
        {num(grupo.precio)} · imp {num(grupo.importe)}
      </Text>

      {fusionado && (
        <View style={styles.fusion}>
          <Pressable onPress={() => setVerOriginales(!verOriginales)}>
            <Text style={styles.textoFusion}>
              ⇄ {grupo.filas.length} renglones fusionados (filas{" "}
              {grupo.filas.join(", ")}) {verOriginales ? "▾" : "▸"}
            </Text>
          </Pressable>
          {verOriginales &&
            grupo.items.map((it, i) => (
              <Text key={grupo.filas[i]} style={comunes.ayuda}>
                fila {grupo.filas[i]}: cant {num(it.cantidad)} · p. unit{" "}
                {num(it.precio_unitario)} · imp {num(it.importe)}
              </Text>
            ))}
        </View>
      )}

      {/* La decisión */}
      {grupo.via_alias && (
        <Text style={styles.alias}>
          Resuelto por alias: este proveedor ya usó este código antes.
        </Text>
      )}

      {grupo.candidatos.length === 0 && !fueraDeLista ? (
        <Text style={comunes.ayuda}>
          Sin candidatos. Buscá en el catálogo, creá el producto o descartá.
        </Text>
      ) : (
        <View accessibilityRole="radiogroup" style={styles.candidatos}>
          {grupo.candidatos.map((c) => {
            const esElegido = c.producto_id === elegido;
            return (
              <Pressable
                key={c.producto_id}
                accessibilityRole="radio"
                accessibilityState={{ checked: esElegido }}
                onPress={() => (esElegido ? onDecidir(undefined) : elegir(c))}
                style={[styles.candidato, esElegido && styles.candidatoElegido]}
              >
                <Text style={styles.marca}>{esElegido ? "●" : "○"}</Text>
                <View style={styles.flex}>
                  <Text>
                    <Text style={styles.rank}>{c.rank}. </Text>
                    {c.nombre}
                  </Text>
                  {c.atributos && (
                    <Text style={comunes.ayuda}>{textoAtributos(c.atributos)}</Text>
                  )}
                  <Text style={styles.senales}>{senales(c)}</Text>
                </View>
              </Pressable>
            );
          })}
          {fueraDeLista && (
            <Pressable
              accessibilityRole="radio"
              accessibilityState={{ checked: true }}
              onPress={() => onDecidir(undefined)}
              style={[styles.candidato, styles.candidatoElegido]}
            >
              <Text style={styles.marca}>●</Text>
              <View style={styles.flex}>
                <Text>
                  <Text style={styles.rank}>· </Text>
                  {fueraDeLista.nombre}
                </Text>
                {fueraDeLista.atributos && (
                  <Text style={comunes.ayuda}>
                    {textoAtributos(fueraDeLista.atributos)}
                  </Text>
                )}
                <Text style={styles.senales}>elegido a mano</Text>
              </View>
            </Pressable>
          )}
        </View>
      )}

      <View style={styles.acciones}>
        <Accion
          titulo="Producto nuevo"
          activa={decision?.tipo === "nuevo"}
          onPress={() =>
            decision?.tipo === "nuevo"
              ? onDecidir(undefined)
              : onDecidir({
                  tipo: "nuevo",
                  nombre: nombreNuevo,
                  atributos: atributosNuevo,
                })
          }
        />
        <Accion
          titulo="Buscar otro"
          activa={buscando}
          onPress={() => setBuscando(!buscando)}
        />
        <Accion
          titulo="Descartar"
          activa={decision?.tipo === "descartar"}
          onPress={() =>
            decision?.tipo === "descartar"
              ? onDecidir(undefined)
              : onDecidir({ tipo: "descartar" })
          }
        />
      </View>

      {buscando && (
        <BuscadorProducto
          onElegir={(c) => {
            elegir(c);
            setBuscando(false);
            Keyboard.dismiss();
          }}
        />
      )}

      {decision?.tipo === "nuevo" && (
        <View style={styles.nuevo}>
          <Text style={comunes.ayuda}>nombre del producto nuevo</Text>
          <CampoTexto
            value={nombreNuevo}
            onChangeText={(v) => {
              setNombreNuevo(v);
              onDecidir({ tipo: "nuevo", nombre: v, atributos: atributosNuevo });
            }}
          />
          {nombreNuevo.trim() === "" && (
            <Text style={styles.diferencia}>
              Falta el nombre: sin él, este renglón no cuenta como decidido.
            </Text>
          )}
          <FormAtributos
            inicial={atributosNuevo}
            hayPropuesta={grupo.atributos !== null}
            onCambio={(a) => {
              setAtributosNuevo(a);
              onDecidir({ tipo: "nuevo", nombre: nombreNuevo, atributos: a });
            }}
          />
        </View>
      )}

      {decision?.tipo === "producto" && (
        <Text style={comunes.ayuda}>
          Se queda con los atributos del producto:{" "}
          {textoAtributos(decision.atributos) || "no tiene"}
        </Text>
      )}
      {decision?.tipo === "descartar" && (
        <Text style={comunes.ayuda}>
          Se guarda el renglón, pero no suma stock a ningún producto.
        </Text>
      )}
      {(decision?.tipo === "producto" || decision?.tipo === "nuevo") && (
        <FactorStock
          cantidad={grupo.cantidad}
          factor={factor}
          factorAlias={grupo.factor}
          sugerido={grupo.factor_sugerido}
          onCambio={onFactor}
        />
      )}
      {avisos.map((a) => (
        <Text key={a} style={styles.diferencia}>
          ⚠ {a}
        </Text>
      ))}
    </View>
  );
}

/**
 * Un botón de acción del renglón. `activa` es "esto es lo que está elegido
 * (o abierto)": tocarlo de nuevo lo deshace.
 */
function Accion({
  titulo,
  activa,
  onPress,
}: {
  titulo: string;
  activa: boolean;
  onPress: () => void;
}) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ selected: activa }}
      onPress={onPress}
      style={[styles.accion, activa && styles.accionActiva]}
    >
      <Text style={[styles.textoAccion, activa && styles.textoAccionActiva]}>
        {titulo}
      </Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  tarjeta: {
    gap: 8,
    padding: 12,
    borderRadius: 6,
    borderWidth: 1,
    borderColor: colores.borde,
    backgroundColor: colores.tarjeta,
  },
  decidida: {
    borderColor: colores.ok,
  },
  cabeza: {
    flexDirection: "row",
    gap: 8,
  },
  codigo: {
    fontFamily: "monospace",
    color: colores.ayuda,
  },
  descripcion: {
    flex: 1,
    fontWeight: "bold",
  },
  negrita: {
    fontWeight: "bold",
  },
  fusion: {
    gap: 4,
  },
  textoFusion: {
    color: colores.principal,
  },
  alias: {
    color: colores.ok,
  },
  candidatos: {
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colores.borde,
    borderRadius: 6,
    overflow: "hidden",
    backgroundColor: "white",
  },
  candidato: {
    flexDirection: "row",
    gap: 10,
    padding: 10,
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderBottomColor: colores.borde,
  },
  candidatoElegido: {
    backgroundColor: colores.elegido,
  },
  marca: {
    color: colores.principal,
    fontSize: 16,
  },
  flex: {
    flex: 1,
  },
  rank: {
    color: colores.ayuda,
  },
  senales: {
    fontSize: 11,
    color: colores.ayuda,
    fontFamily: "monospace",
  },
  acciones: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 8,
  },
  nuevo: {
    gap: 6,
  },
  accion: {
    paddingHorizontal: 12,
    paddingVertical: 8,
    borderRadius: 6,
    borderWidth: 1,
    borderColor: colores.borde,
    backgroundColor: "white",
  },
  accionActiva: {
    borderColor: colores.principal,
    backgroundColor: colores.principal,
  },
  textoAccion: {
    color: colores.principal,
  },
  textoAccionActiva: {
    color: "white",
    fontWeight: "bold",
  },
  diferencia: {
    color: colores.textoAviso,
  },
});
