const formatter = new Intl.NumberFormat('en', { maximumFractionDigits: 2, useGrouping: false })

export function minutes(value) {
  return Number.isFinite(value) ? formatter.format(value) : '—'
}
