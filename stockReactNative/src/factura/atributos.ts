/**
 * atributos.ts — mostrar y comparar tipo / marca / color / contenido.
 *
 * La comparación existe para un caso: el usuario eligió un producto existente
 * y el renglón dice otra cosa. `ROLLO PVC ... ORO` contra `... PLATA`, o
 * `X 250 GRS` contra `X 500 GRS`, son justo los pares que los trigramas no
 * separan, y un color o un contenido distinto dice que el candidato elegido
 * probablemente no es. No bloquea nada: es un aviso.
 */

import type { Atributos, Contenido } from "@/tipos";

export function textoContenido(c: Contenido | null): string | null {
  return c ? `${c.valor} ${c.unidad}` : null;
}

/** `cinta de regalo · PACKERS · 50 m`, o "" si no hay ninguno. */
export function textoAtributos(a: Atributos | null): string {
  if (!a) return "";
  return [a.tipo, a.marca, a.color, textoContenido(a.contenido)]
    .filter((v): v is string => !!v)
    .join(" · ");
}

function igual(x: string | null, y: string | null): boolean {
  const n = (v: string) => v.trim().toLowerCase().replace(/\s+/g, " ");
  return n(x ?? "") === n(y ?? "");
}

/**
 * Lo que dice el renglón contra lo que tiene el producto, campo por campo.
 *
 * Sólo cuenta como diferencia cuando los DOS lados tienen un valor: que el
 * producto no tenga color y el renglón sí no dice que sea otro producto. El
 * tipo no se compara: es texto libre y "cinta de regalo" contra "cinta para
 * regalo" daría falsas alarmas.
 */
export function diferencias(
  renglon: Atributos | null,
  producto: Atributos | null,
): string[] {
  if (!renglon || !producto) return [];
  const salida: string[] = [];
  for (const campo of ["marca", "color"] as const) {
    const r = renglon[campo];
    const p = producto[campo];
    if (r && p && !igual(r, p))
      salida.push(`${campo}: el renglón dice ${r}, el producto es ${p}`);
  }
  const rc = textoContenido(renglon.contenido);
  const pc = textoContenido(producto.contenido);
  if (rc && pc && rc !== pc)
    salida.push(`contenido: el renglón dice ${rc}, el producto es ${pc}`);
  return salida;
}
