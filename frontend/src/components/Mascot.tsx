export default function Mascot({ size = 64, scanning = false }: { size?: number; scanning?: boolean }) {
  return (
    <svg
      viewBox="0 0 120 120"
      width={size}
      height={size}
      className={`mascot ${scanning ? 'scanning' : ''}`}
      role="img"
      aria-label="Detetive Varda"
    >
      {/* hat */}
      <path
        d="M28 46 Q60 16 92 46 L92 52 L28 52 Z"
        fill="#FCBF49"
        stroke="#0A0A0A"
        strokeWidth="6"
        strokeLinejoin="round"
      />
      <ellipse cx="60" cy="52" rx="42" ry="7" fill="#FCBF49" stroke="#0A0A0A" strokeWidth="5" />
      {/* face */}
      <circle cx="60" cy="76" r="27" fill="#FFFFFF" stroke="#0A0A0A" strokeWidth="6" />
      <circle cx="51" cy="74" r="3.2" fill="#0A0A0A" />
      <circle cx="67" cy="74" r="3.2" fill="#0A0A0A" />
      <path d="M54 84 Q59 88 66 84" fill="none" stroke="#0A0A0A" strokeWidth="3.5" strokeLinecap="round" />
      {/* magnifying glass */}
      <g className="lens">
        <circle cx="88" cy="76" r="15" fill="#E8F0FE" stroke="#0A0A0A" strokeWidth="6" />
        <line x1="99" y1="87" x2="112" y2="100" stroke="#0A0A0A" strokeWidth="7" strokeLinecap="round" />
      </g>
    </svg>
  )
}
