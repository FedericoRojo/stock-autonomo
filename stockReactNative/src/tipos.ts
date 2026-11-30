/**
 * tipos.ts — el contrato HTTP del lado del cliente.
 *
 * Es una traducción a mano de `stock/app/esquemas.py`, y no hay nada que la
 * verifique: si allá se agrega un campo, acá no pasa nada y el campo nuevo
 * simplemente no se muestra. El server sí tiene esa verificación contra
 * `nucleo/esquema.py`, así que la fuente de verdad sigue siendo una; esto es
 * un espejo, y como tal se actualiza a mano.
 *
 * Los campos del `doc` van `| null` y no `?:`. No es lo mismo: el server manda
 * SIEMPRE las nueve claves de un item, con `null` adentro cuando la factura no
 * traía el dato. Declararlos opcionales invitaría a escribir `if (item.codigo)`
 * pensando en "vino o no vino la clave", que no es la pregunta.
 */

export interface Proveedor {
  id: number;
  nombre: string;
  /** El nombre normalizado. Es lo que decide si dos nombres son el mismo proveedor. */
  clave: string;
}

/** Una línea de la tabla de productos. Todo puede faltar. */
export interface ItemFactura {
  codigo: string | null;
  descripcion: string | null;
  cantidad: number | null;
  unidad: string | null;
  precio_unitario: number | null;
  descuento_pct: number | null;
  importe: number | null;
  codigo_barras: string | null;
  codigo_proveedor: string | null;
}

/** El recuadro de totales. No es un producto: es un verificador. */
export interface TotalesFactura {
  neto: number | null;
  descuento: number | null;
  iva: number | null;
  percepciones: number | null;
  total: number | null;
  /** `true` si los precios unitarios ya incluyen IVA (B o C), `false` si no (A). */
  iva_incluido: boolean | null;
}

export interface DocumentoFactura {
  items: ItemFactura[];
  totales: TotalesFactura;
}

/** Lo que devuelven tanto `POST /facturas` como `GET /facturas/{id}`. */
export interface RespuestaFactura {
  /** El handle de la subida. Con esto se vuelve a pedir la factura, gratis. */
  id: string;
  estado: "listo" | "confirmada";
  proveedor: Proveedor;
  /** Cuántas imágenes se procesaron. Una llamada al modelo por hoja. */
  hojas: number;
  doc: DocumentoFactura;
  /**
   * Lo que el pipeline tiene para decir sobre esta lectura. NO son errores: una
   * factura leída a medias vuelve 200, con el `doc` parcial y el aviso que
   * explica qué le falta.
   */
  avisos: string[];
}

/**
 * Las unidades de `contenido`. Espejo de `UNIDADES_VALIDAS` en
 * `stock/app/facturas/enriquecer.py`: el server rechaza (422) cualquier otra.
 */
export const UNIDADES_CONTENIDO = ["ml", "cc", "g", "kg", "l", "m", "hojas", "u"] as const;
export type UnidadContenido = (typeof UNIDADES_CONTENIDO)[number];

/** Cuánto trae el envase: 50 m, 250 g, 100 hojas, 12 u. No es un tamaño. */
export interface Contenido {
  valor: number;
  unidad: UnidadContenido;
}

/**
 * Qué es un producto, más allá de su nombre. Viaja en dos sentidos que no hay
 * que confundir: en `CandidatosRenglon` es lo que el LLM PROPUSO para el
 * renglón; en `Candidato` es lo que el producto YA TIENE.
 */
export interface Atributos {
  tipo: string | null;
  marca: string | null;
  color: string | null;
  contenido: Contenido | null;
}

/**
 * Un producto que la búsqueda propuso, con las señales que lo pusieron ahí.
 *
 * Las señales se publican y no sólo el orden porque son lo que la tabla
 * `busqueda` guarda para medir después qué disparó cada match. `null` en una
 * señal es "no se pudo opinar" (sin números de un lado, o resuelto por alias
 * sin mirar el texto), que no es lo mismo que 0.
 */
export interface Candidato {
  producto_id: number;
  nombre: string;
  /** Los del producto: con estos se queda el renglón si lo elegís. `null` si no tiene. */
  atributos: Atributos | null;
  /** Similitud de trigramas, [0, 1]. */
  trgm: number | null;
  /** Full-text, relativo al mejor candidato de ESTA búsqueda. */
  fts: number | null;
  jaccard_num: number | null;
  score: number | null;
  /** Arranca en 1, no en 0 (`app/catalogo/buscar.py`). */
  rank: number;
  /** Por qué puertas entró: alias, trgm, fts. */
  via: string[];
}

export interface CandidatosRenglon {
  /** Índice en `doc.items`. Es lo que `POST .../confirmar` pide de vuelta. */
  fila: number;
  descripcion: string | null;
  codigo: string | null;
  /** Resuelto por `(proveedor, codigo)` exacto: el único candidato es la respuesta. */
  via_alias: boolean;
  /** Lo que el LLM propuso para este renglón. `null` si el enriquecimiento falló. */
  atributos: Atributos | null;
  /**
   * El factor aprendido: el del alias, cuando `via_alias`. Es el que se usa si
   * el usuario no lo cambia. `null` sin alias.
   */
  factor: number | null;
  /**
   * Lo que sugiere el contenido (`X 100 UND` → 100), para OFRECERLO sin
   * aplicarlo: `X 48 HJS` también sugiere 48, y un cuaderno se vende entero.
   * Viene aunque haya alias; mostrarlo o no lo decide la pantalla.
   */
  factor_sugerido: number | null;
  candidatos: Candidato[];
}

export interface CandidatosFactura {
  id: string;
  proveedor: Proveedor;
  renglones: CandidatosRenglon[];
}

/**
 * Una fila decidida. Exactamente una de `producto_id` / `nuevo` / `descartar`,
 * o el server contesta 400.
 */
export interface RenglonConfirmado {
  fila: number;
  item: ItemFactura;
  /**
   * Cuántas unidades de stock trae una unidad facturada: entra
   * `cantidad × factor`. Entero ≥ 1; sin él, 1. Se ignora si se descarta.
   */
  factor?: number;
  producto_id?: number;
  /** Los atributos van sólo con `nuevo`: un producto existente se queda con los suyos. */
  nuevo?: { nombre: string; atributos?: Atributos };
  descartar?: boolean;
}

export interface ResumenConfirmacion {
  id: string;
  estado: "confirmada";
  renglones: number;
  /** Productos CREADOS, no renglones marcados como nuevos. */
  nuevos: number;
  descartados: number;
  via_alias: number;
  en_top_k: number;
}

/** La respuesta de `POST /chat/mensaje`: lo que contestó β a un mensaje. */
export interface RespuestaChat {
  /** El texto de β, por plantilla. Una lista viene numerada, con saltos de línea. */
  texto: string;
  /** β no tiene pedidos abiertos. No cierra el chat: si se sigue escribiendo, empieza otro pedido. */
  termina: boolean;
  /** Lo que tardó β de punta a punta en el server (LLM, embeddings y búsqueda). */
  latencia_s: number;
  llamadas_llm: number;
  /** Para buscarla después con `simular.py --ver --origen chat`. */
  conversacion_id: number;
}

/** El orden de las nueve columnas, y cómo se titula cada una en la tabla. */
export const COLUMNAS_ITEM: { campo: keyof ItemFactura; titulo: string }[] = [
  { campo: "codigo", titulo: "código" },
  { campo: "descripcion", titulo: "descripción" },
  { campo: "cantidad", titulo: "cant." },
  { campo: "unidad", titulo: "un." },
  { campo: "precio_unitario", titulo: "p. unit." },
  { campo: "descuento_pct", titulo: "desc. %" },
  { campo: "importe", titulo: "importe" },
  { campo: "codigo_barras", titulo: "cód. barras" },
  { campo: "codigo_proveedor", titulo: "cód. prov." },
];
