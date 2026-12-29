export function Monto({ titulo, campo, cero = false }: { titulo: string; campo: string; cero?: boolean }) {
  return <label className="block">
    <span className="label">{titulo}</span>
    <input className="input" name={campo} type="number" min={cero ? '0' : '0.01'}
      step="0.01" max="9999999999.99" placeholder="0.00" required />
  </label>
}
