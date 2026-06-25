// Number / currency / date formatting helpers.

const intFmt = new Intl.NumberFormat('en-US')

export function fmtInt(n) {
  if (n === null || n === undefined || Number.isNaN(n)) return '—'
  return intFmt.format(Math.round(n))
}

// USD with 2–4 decimals: small amounts keep more precision.
export function fmtUSD(n) {
  if (n === null || n === undefined || Number.isNaN(n)) return '—'
  const abs = Math.abs(n)
  const decimals = abs > 0 && abs < 1 ? 4 : 2
  return `$${n.toLocaleString('en-US', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  })}`
}

export function fmtDate(iso) {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleString('en-US', {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

export function fmtDay(iso) {
  if (!iso) return '—'
  // iso here is usually a YYYY-MM-DD day string
  return iso
}
