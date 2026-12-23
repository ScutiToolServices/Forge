/** Empty when `text` is a number the server takes. */
export function numberError(text: string, min: number, max: number, whole = true): string {
  const value = Number(text)
  const valid = (whole ? /^\d+$/ : /^\d+(\.\d+)?$/).test(text.trim()) && value >= min && value <= max
  return valid ? '' : `Enter a ${whole ? 'whole ' : ''}number from ${min.toLocaleString()} to ${max.toLocaleString()}.`
}
