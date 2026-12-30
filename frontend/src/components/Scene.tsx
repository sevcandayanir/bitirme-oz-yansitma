import { useEffect, useId, useRef, useState, type ReactNode } from 'react'

// Logodaki iki dairenin manzaraya dönüşmüş hâli. Renkler günün saatine göre değişir (index.css).
// Tamamen süsleme olduğu için ekran okuyuculardan gizlenir.
type TimeOfDay = 'sabah' | 'gunduz' | 'aksam' | 'gece'

function timeOfDay(hour = new Date().getHours()): TimeOfDay {
  if (hour >= 6 && hour < 11) return 'sabah'
  if (hour >= 11 && hour < 17) return 'gunduz'
  if (hour >= 17 && hour < 21) return 'aksam'
  return 'gece'
}

// Yazının durduğu sol üst alan bilerek boş bırakılır.
const STARS = [
  [620, 130], [720, 160], [850, 120], [770, 90], [140, 540], [230, 505], [860, 400], [930, 470],
  [800, 370], [60, 590],
]

// Giriş animasyonu: daireler bu kadar uzaktan başlar, logodaki yerlerinde buluşur.
const APART = 340
const MEET_MS = 2300

const ease = (t: number) => (1 - Math.cos(Math.PI * t)) / 2

// shift: dairelerin yatay konumu; yazının yanında durması gereken geniş alanlarda sağa alınır.
// meeting: daireler iki yandan gelip buluşur (giriş yapınca bir kez oynar).
type Props = { shift?: number; meeting?: boolean; children?: ReactNode; className?: string }

export function Scene({ shift = 0, meeting = false, children, className = '' }: Props) {
  const [time] = useState(() => timeOfDay())
  const id = useId() // aynı sayfada iki manzara olabilir; tanımlar karışmasın
  const svgRef = useRef<SVGSVGElement>(null)
  const start = meeting ? APART : 0

  // Kesişim de dairelerle birlikte değiştiği için konumlar CSS yerine her karede yazılır.
  useEffect(() => {
    const svg = svgRef.current
    if (!meeting || !svg) return
    const all = (name: string) => svg.querySelectorAll(`[data-part="${name}"]`)
    const began = performance.now()
    let frame = 0
    const draw = (now: number) => {
      const t = Math.min(Math.max((now - began) / MEET_MS, 0), 1)
      const away = APART * (1 - ease(t))
      all('a').forEach((el) => el.setAttribute('transform', `translate(${-away} 0)`))
      all('b').forEach((el) => el.setAttribute('transform', `translate(${away} 0)`))
      all('light').forEach((el) => el.setAttribute('opacity', String(Math.max(0, t - 0.75) * 1.6)))
      if (t < 1) frame = requestAnimationFrame(draw)
    }
    frame = requestAnimationFrame(draw)
    return () => cancelAnimationFrame(frame)
  }, [meeting])
  const left = `translate(${-start} 0)`
  const right = `translate(${start} 0)`

  return (
    <div className={`scene ${className}`} data-time={time}>
      <svg ref={svgRef} viewBox="0 0 1000 1000" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
        <defs>
          <linearGradient id={`${id}sky`} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0.1" stopColor="var(--sky-top)" />
            <stop offset="0.7" stopColor="var(--sky-low)" />
          </linearGradient>
          <linearGradient id={`${id}water`} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="var(--sky-low)" />
            <stop offset="1" stopColor="var(--water)" />
          </linearGradient>
          <clipPath id={`${id}overlap`}>
            <circle data-part="a" transform={left} cx="435" cy="545" r="118" />
          </clipPath>
        </defs>

        <rect width="1000" height="1000" fill={`url(#${id}sky)`} />
        <g className="stars">
          {STARS.map(([x, y], i) => (
            <circle key={`${x}-${y}`} cx={x} cy={y} r={i % 3 ? 2.2 : 3.4} />
          ))}
        </g>

        <g transform={`translate(${shift} 0)`}>
          <circle data-part="a" transform={left} cx="435" cy="545" r="118" fill="var(--orb-a)" />
          <circle data-part="b" transform={right} cx="565" cy="545" r="118" fill="var(--orb-b)" />
          <g clipPath={`url(#${id}overlap)`}>
            <circle data-part="b" transform={right} cx="565" cy="545" r="118" fill="var(--orb-mix)" />
            {meeting && (
              <g data-part="light" opacity="0">
                <circle data-part="b" transform={right} cx="565" cy="545" r="118" fill="#fff" />
              </g>
            )}
          </g>
        </g>

        <path fill="var(--hill-far)" d="M0 640C120 575 230 570 350 625S580 690 700 630s200-55 300-15v110H0Z" />
        <path fill="var(--hill-mid)" d="M0 690c150-60 270-30 400 5s250 25 360-15 170-20 240 0v60H0Z" />
        <rect y="725" width="1000" height="275" fill={`url(#${id}water)`} />
        <g transform={`translate(${shift} 0)`} className="ripples">
          <path data-part="a" transform={left} d="M345 752h170M400 774h130M372 798h84" stroke="var(--orb-a)" />
          <path data-part="b" transform={right} d="M520 762h150M490 786h120M560 812h70" stroke="var(--orb-b)" />
        </g>
        <path fill="var(--hill-near)" d="M0 850c130-50 270-45 420 5s360 60 580-15v160H0Z" />
        <path fill="var(--hill-front)" d="M0 930c220-55 420-10 600 15s300 0 400-30v85H0Z" />
        <g className="reeds" stroke="var(--hill-front)">
          <path d="M92 925c2-60-6-100-22-138M108 922c0-70 8-110 26-150M124 920c4-44 16-70 36-92" />
          <path d="M868 935c0-56 8-92 24-126M884 934c4-40 18-66 38-84M852 936c-2-40-10-66-24-88" />
        </g>
      </svg>
      <div className="scene-content">{children}</div>
    </div>
  )
}
