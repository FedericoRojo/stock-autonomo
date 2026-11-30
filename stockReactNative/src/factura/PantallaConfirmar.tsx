import { useState } from "react";
import { Alert, ScrollView, StyleSheet, Text } from "react-native";

import { confirmarFactura } from "@/api";
import { BarraInferior } from "@/componentes/BarraInferior";
import { Boton } from "@/componentes/Boton";
import { EvitarTeclado, SeguirFoco, useSeguirFoco } from "@/componentes/teclado";
import { colores, comunes } from "@/estilos";
import {
  agrupar,
  aRenglones,
  claveDe,
  factoresIniciales,
  type Decision,
  type Grupo,
} from "@/factura/agrupar";
import { RenglonConfirmar } from "@/factura/RenglonConfirmar";
import type {
  CandidatosFactura,
  RespuestaFactura,
  ResumenConfirmacion,
} from "@/tipos";

/**
 * PantallaConfirmar — de los renglones leídos a lo que se escribe en la base.
 *
 * Preselección: **sólo los grupos resueltos por alias**, donde el server dice
 * que el único candidato ES la respuesta. El resto queda sin decidir a
 * propósito. Preseleccionar además el top-1 sería una línea de código y haría
 * esto mucho más rápido de completar, pero mandaría al log decisiones que nadie
 * miró, y `en_top_k` —cuántos eligieron algo que estaba entre los candidatos
 * propuestos— dejaría de medir al sistema para medir a la preselección.
 *
 * El botón de confirmar está deshabilitado hasta que no falte ninguna: el
 * server exige todas las filas decididas o contesta 400, así que dejarlo
 * apretable sólo convertiría un aviso en pantalla en un viaje de ida y vuelta.
 *
 * Las decisiones son estado de esta pantalla, no del Context: volver al
 * resultado y entrar de nuevo arranca de cero, igual que en la web.
 *
 * El factor de cada grupo es un estado aparte y no parte de la `Decision`: no
 * depende de qué producto se eligió, así que cambiar de candidato no tiene por
 * qué perderlo. Arranca con el del alias, o 1 (`factoresIniciales`).
 */

/** Las decisiones iniciales: sólo lo que resolvió el alias. */
function preseleccion(grupos: Grupo[]): Map<string, Decision> {
  const inicial = new Map<string, Decision>();
  for (const g of grupos) {
    if (g.via_alias && g.candidatos.length > 0) {
      const c = g.candidatos[0];
      inicial.set(claveDe(g), {
        tipo: "producto",
        producto_id: c.producto_id,
        nombre: c.nombre,
        atributos: c.atributos,
      });
    }
  }
  return inicial;
}

export function PantallaConfirmar({
  factura,
  candidatos,
  onListo,
}: {
  factura: RespuestaFactura;
  candidatos: CandidatosFactura;
  onListo: (r: ResumenConfirmacion) => void;
}) {
  // `useState` con función: los grupos se calculan una vez, al montar. Los
  // datos de entrada no cambian mientras la pantalla está abierta.
  const [grupos] = useState(() => agrupar(candidatos.renglones, factura.doc.items));
  const [decisiones, setDecisiones] = useState(() => preseleccion(grupos));
  const [factores, setFactores] = useState(() => factoresIniciales(grupos));

  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // El buscador de cada renglón está en el medio de la lista: sin esto, el
  // teclado lo tapa (ver `componentes/teclado.tsx`).
  const { scroll, contenido, llevarAlFoco } = useSeguirFoco();

  function decidir(grupo: Grupo, d: Decision | undefined) {
    setDecisiones((previas) => {
      const copia = new Map(previas);
      if (d) copia.set(claveDe(grupo), d);
      else copia.delete(claveDe(grupo));
      return copia;
    });
  }

  function cambiarFactor(grupo: Grupo, f: number | null) {
    setFactores((previos) => new Map(previos).set(claveDe(grupo), f));
  }

  // Un producto nuevo sin nombre no cuenta como decidido: el server lo
  // rechazaría (el nombre tiene largo mínimo 1) con un 422 poco legible. Lo
  // mismo un renglón que suma stock con un factor inválido.
  const completas = grupos.filter((g) => {
    const d = decisiones.get(claveDe(g));
    if (!d) return false;
    if (d.tipo === "descartar") return true;
    if (d.tipo === "nuevo" && d.nombre.trim() === "") return false;
    return factores.get(claveDe(g)) != null;
  }).length;
  const faltan = grupos.length - completas;
  const fusionados = grupos.filter((g) => g.filas.length > 1);

  /**
   * Pregunta antes de escribir. En la web esto era un texto chico debajo del
   * botón; en el teléfono un toque de más es mucho más fácil, y lo que sigue
   * no tiene vuelta atrás.
   */
  function pedirConfirmacion() {
    Alert.alert(
      "¿Confirmar la factura?",
      "Escribe en la base: crea productos, suma stock y graba los aliases. " +
        "No hay cómo deshacerlo y una factura no se confirma dos veces.",
      [
        { text: "Cancelar", style: "cancel" },
        { text: "Confirmar", onPress: confirmar },
      ],
    );
  }

  async function confirmar() {
    setError(null);
    setEnviando(true);
    try {
      onListo(
        await confirmarFactura(factura.id, aRenglones(grupos, decisiones, factores)),
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setEnviando(false);
    }
  }

  // `keyboardShouldPersistTaps`: con el teclado abierto por el buscador, el
  // primer toque en un resultado tiene que elegirlo, no sólo cerrar el teclado.
  return (
    <EvitarTeclado>
      <ScrollView
        ref={scroll}
        innerViewRef={contenido}
        contentContainerStyle={comunes.pantallaScroll}
        keyboardShouldPersistTaps="handled"
      >
        <SeguirFoco llevarAlFoco={llevarAlFoco}>
          <Text style={comunes.ayuda}>
            {grupos.length} decisiones sobre {factura.doc.items.length} renglones
          </Text>

          {fusionados.length > 0 && (
            <Text style={styles.aviso}>
              {fusionados.length}{" "}
              {fusionados.length === 1 ? "artículo aparece" : "artículos aparecen"}{" "}
              más de una vez en esta factura y se decide
              {fusionados.length === 1 ? "" : "n"} una sola vez:{" "}
              {fusionados.map((g) => g.codigo).join(", ")}. Los renglones se guardan
              como se leyeron; lo que se unifica es a qué producto van.
            </Text>
          )}

          {error && <Text style={comunes.error}>{error}</Text>}

          {grupos.map((g) => (
            <RenglonConfirmar
              key={claveDe(g)}
              grupo={g}
              decision={decisiones.get(claveDe(g))}
              onDecidir={(d) => decidir(g, d)}
              factor={factores.get(claveDe(g)) ?? null}
              onFactor={(f) => cambiarFactor(g, f)}
            />
          ))}
        </SeguirFoco>
      </ScrollView>

      <BarraInferior>
        <Text style={styles.faltan}>
          {faltan === 0
            ? `Las ${grupos.length} decididas.`
            : `Faltan ${faltan} de ${grupos.length}.`}
        </Text>
        <Boton
          titulo={enviando ? "Escribiendo…" : "Confirmar factura"}
          deshabilitado={faltan > 0 || enviando}
          onPress={pedirConfirmacion}
        />
      </BarraInferior>
    </EvitarTeclado>
  );
}

const styles = StyleSheet.create({
  aviso: {
    padding: 12,
    borderRadius: 6,
    borderWidth: 1,
    borderColor: colores.bordeAviso,
    backgroundColor: colores.fondoAviso,
  },
  faltan: {
    textAlign: "center",
  },
});
