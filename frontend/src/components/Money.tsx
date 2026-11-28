import { brl, brlCompact } from '../lib/format'

export default function Money({
  minor,
  className = '',
  compact = true,
}: {
  minor: number
  className?: string
  compact?: boolean
}) {
  return (
    <span
      title={brl(minor)}
      className={className}
      style={{ whiteSpace: 'nowrap', fontVariantNumeric: 'tabular-nums' }}
    >
      {compact ? brlCompact(minor) : brl(minor)}
    </span>
  )
}
