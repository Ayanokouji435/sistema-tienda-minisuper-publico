interface Opcion {
  valor: string | number
  texto: string
}

export function Opciones({ lista }: { lista: Opcion[] }) {
  return lista.map(({ valor, texto }) => <option key={valor} value={valor}>{texto}</option>)
}
