/** Decorative contour lines, deliberately separate from financial charts. */
export function Horizon() {
  return <svg className="horizon" viewBox="0 0 420 120" fill="none" aria-hidden="true">
    <circle cx="273" cy="65" r="47" fill="var(--amber)" />
    <circle cx="273" cy="65" r="57" stroke="var(--amber)" strokeOpacity=".42" strokeDasharray="2 5" />
    <path d="M0 111 Q80 43 164 76 T296 76 T420 55V120H0Z" fill="var(--canvas)" />
    <g stroke="currentColor" strokeWidth=".95">
      {Array.from({length: 12}, (_, i) => (
        <path key={i} opacity={0.16 + i * 0.023}
          d={`M0 ${111+i} Q80 ${43+5*i} 164 ${76+2*i} T296 ${76+2*i} T420 ${55+4*i}`} />
      ))}
    </g>
    <path d="M0 120 C120 129 174 38 280 82 S365 109 420 96V120H0Z" fill="var(--canvas)" />
    <g stroke="var(--primary)" opacity=".55" strokeWidth="1">
      {Array.from({length: 9}, (_, i) => (
        <path key={i} d={`M0 120 C120 129 174 ${38+6*i} 280 ${82+3*i} S365 ${109+i} 420 ${96+2*i}`} />
      ))}
    </g>
  </svg>;
}
