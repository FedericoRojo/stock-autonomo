/**
 * agrupar.ts — de 50 renglones leídos a 48 decisiones.
 *
 * Una factura puede traer el mismo artículo en dos renglones: el emisor lo
 * cargó en dos tandas, o dos veces por error. Los dos renglones son reales y se
 * guardan tal cual —`renglon_factura` es lo que decía el papel—, pero **son un
 * solo producto**, y por lo tanto una sola decisión.
 *
 * Mostrarlos como dos filas separadas sería invitar al error que este módulo
 * existe para evitar: mandar el mismo código a dos productos distintos. El
 * alias es `(proveedor, codigo) → un producto`, así que el segundo pisaría al
 * primero y el stock quedaría partido entre dos entidades con el mismo nombre.
 * El server lo rechaza (400), pero para cuando eso pasa el usuario ya decidió
 * dos veces algo que era una sola cosa.
 *
 * Qué se agrupa
 * -------------
 * Filas que comparten `codigo` no vacío. Las filas sin código nunca se agrupan:
 * no hay con qué afirmar que dos descripciones parecidas son el mismo artículo,
 * y esa es una decisión del usuario, no de esta función.
 *
 * Se agrupa en TODA la factura, no por hoja. Para cuando el `doc` llega acá,
 * `nucleo/fusion.py` ya concatenó las hojas y no queda registro de cuál vino de
 * dónde: "misma hoja" no es una pregunta que el `doc` pueda contestar.
 *
 * Los números del grupo
 * ---------------------
 * `cantidad` es la suma y `precio` el mayor de los dos — la regla es para
 * MOSTRAR, no para guardar. Lo que se escribe en la base es cada fila con sus
 * propios números, así que acá no hay que elegir entre que cierre la línea o que
 * cierre la factura: las dos cosas siguen siendo ciertas río abajo.
 */

import type {
  Atributos,
  Candidato,
  CandidatosRenglon,
  ItemFactura,
  RenglonConfirmado,
} from "@/tipos";

export interface Grupo {
  /** Las filas de `doc.items` que cubre. Una sola en el caso normal. */
  filas: number[];
  codigo: string | null;
  descripcion: string | null;
  /** La suma de las filas del grupo. */
  cantidad: number | null;
  /** El mayor de los precios del grupo. */
  precio: number | null;
  /** La suma de los importes. Sólo para mostrar. */
  importe: number | null;
  via_alias: boolean;
  /** La propuesta del LLM para la primera fila; misma regla que `candidatos`. */
  atributos: Atributos | null;
  /** El factor del alias, o `null`. Mismo código, mismo alias: es el de todas. */
  factor: number | null;
  /** Lo que sugiere el contenido de la primera fila, como `atributos`. */
  factor_sugerido: number | null;
  candidatos: Candidato[];
  /** Los items originales, en el orden de `filas`. Es lo que se manda al confirmar. */
  items: ItemFactura[];
}

/**
 * Lo que el usuario decidió para un grupo. Una sola de las tres, que es lo que
 * `POST .../confirmar` exige por fila.
 *
 * Vive acá y no en la pantalla porque es la otra mitad de lo mismo: un grupo es
 * una decisión, y expandir un grupo es repetir su decisión en cada fila.
 *
 * `atributos` no significa lo mismo en las dos: en `producto` son los que el
 * producto ya tiene (sólo para mostrar; no viajan al server), en `nuevo` son
 * los que el usuario dejó en el formulario y con los que se va a crear.
 */
export type Decision =
  | { tipo: "producto"; producto_id: number; nombre: string; atributos: Atributos | null }
  | { tipo: "nuevo"; nombre: string; atributos: Atributos | null }
  | { tipo: "descartar" };

/** La clave estable de un grupo, para indexar las decisiones. */
export function claveDe(grupo: Grupo): string {
  return grupo.codigo ? `cod:${grupo.codigo}` : `fila:${grupo.filas[0]}`;
}

function suma(valores: (number | null)[]): number | null {
  const hay = valores.filter((v): v is number => v !== null);
  return hay.length ? hay.reduce((a, b) => a + b, 0) : null;
}

function maximo(valores: (number | null)[]): number | null {
  const hay = valores.filter((v): v is number => v !== null);
  return hay.length ? Math.max(...hay) : null;
}

/**
 * Los renglones de `GET /candidatos` + los items del `doc` → los grupos.
 *
 * El orden de salida es el de la primera aparición de cada código, así que la
 * tabla sigue leyéndose de arriba a abajo como la factura.
 *
 * Los candidatos son los de la primera fila del grupo. Al compartir código,
 * `buscar()` devuelve lo mismo para todas: si resolvió por alias es idéntico
 * por construcción, y si no, la consulta de texto puede diferir en algún
 * caracter sin que cambie a qué producto apunta.
 */
export function agrupar(
  renglones: CandidatosRenglon[],
  items: ItemFactura[],
): Grupo[] {
  const grupos: Grupo[] = [];
  const porCodigo = new Map<string, Grupo>();

  for (const r of renglones) {
    const item = items[r.fila];
    const codigo = r.codigo || null;
    const yaEsta = codigo ? porCodigo.get(codigo) : undefined;

    if (yaEsta) {
      yaEsta.filas.push(r.fila);
      yaEsta.items.push(item);
      yaEsta.cantidad = suma(yaEsta.items.map((i) => i.cantidad));
      yaEsta.precio = maximo(yaEsta.items.map((i) => i.precio_unitario));
      yaEsta.importe = suma(yaEsta.items.map((i) => i.importe));
      continue;
    }

    const grupo: Grupo = {
      filas: [r.fila],
      codigo,
      descripcion: r.descripcion,
      cantidad: item?.cantidad ?? null,
      precio: item?.precio_unitario ?? null,
      importe: item?.importe ?? null,
      via_alias: r.via_alias,
      atributos: r.atributos,
      factor: r.factor,
      factor_sugerido: r.factor_sugerido,
      candidatos: r.candidatos,
      items: [item],
    };
    grupos.push(grupo);
    if (codigo) porCodigo.set(codigo, grupo);
  }

  return grupos;
}

/**
 * El camino de vuelta: los grupos decididos → una entrada por fila.
 *
 * `POST .../confirmar` pide todas las filas de `doc.items`, una vez cada una, o
 * contesta 400. Un grupo de dos filas produce dos entradas con la MISMA
 * decisión — que es lo que hace que las dos terminen en un solo producto— y con
 * el `item` original de cada fila, sin los números fusionados: en la base cada
 * renglón queda como estaba impreso en el papel, y lo único que comparten es a
 * qué producto van.
 *
 * El factor también es del grupo y va igual en cada fila: el server exige que
 * las filas de un mismo código coincidan, porque el alias guarda uno solo.
 * Cada fila suma su propia `cantidad × factor`.
 *
 * Los grupos sin decidir no aportan filas, así que el resultado queda corto y
 * el server lo rechaza. Es a propósito: quien llama comprueba que no falte
 * ninguna antes de mandar. Lo mismo un grupo que suma stock con un factor
 * inválido (`null`): no se completa con 1 en silencio.
 */
export function aRenglones(
  grupos: Grupo[],
  decisiones: Map<string, Decision>,
  factores: Map<string, number | null>,
): RenglonConfirmado[] {
  const renglones: RenglonConfirmado[] = [];
  for (const grupo of grupos) {
    const d = decisiones.get(claveDe(grupo));
    if (!d) continue;

    // Lo que va igual en todas las filas del grupo: a dónde, y con qué factor.
    let destino: Omit<RenglonConfirmado, "fila" | "item">;
    if (d.tipo === "descartar") {
      destino = { descartar: true };
    } else {
      const factor = factores.get(claveDe(grupo));
      if (factor == null) continue; // inválido: el grupo no está decidido
      destino =
        d.tipo === "producto"
          ? { factor, producto_id: d.producto_id }
          : {
              factor,
              nuevo: d.atributos
                ? { nombre: d.nombre, atributos: d.atributos }
                : { nombre: d.nombre },
            };
    }

    grupo.filas.forEach((fila, i) =>
      renglones.push({ fila, item: grupo.items[i], ...destino }),
    );
  }
  return renglones.sort((a, b) => a.fila - b.fila);
}

/**
 * El factor con el que arranca cada grupo: el del alias si hay, si no 1.
 *
 * La sugerencia del contenido NO entra acá: se ofrece en la pantalla y la
 * aplica un toque. Arrancar con ella multiplicaría los cuadernos `X 48 HJS`.
 */
export function factoresIniciales(grupos: Grupo[]): Map<string, number | null> {
  return new Map(grupos.map((g) => [claveDe(g), g.factor ?? 1]));
}
