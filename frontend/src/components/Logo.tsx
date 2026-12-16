// BetweenUs marka işareti: iki kişinin düşüncelerinin kesiştiği alanı anlatan iki daire.
// Bilinçli olarak kalp vb. romantik simgeler kullanılmadı (etik kural: bağımlılık/romantik bağ yok).
type Props = { size?: number }

export function LogoMark({ size = 32 }: Props) {
  return (
    <svg width={size} height={size} viewBox="0 0 48 48" aria-hidden="true" className="logo-mark">
      <rect width="48" height="48" rx="14" fill="#fbe4ec" />
      <circle cx="19" cy="24" r="10" fill="#c2557a" fillOpacity="0.9" />
      <circle cx="29" cy="24" r="10" fill="#8a6fb8" fillOpacity="0.75" />
    </svg>
  )
}

export function Brand({ size = 36 }: Props) {
  return (
    <div className="brand">
      <LogoMark size={size} />
      <div>
        <span className="brand-name">
          Between<span>Us</span>
        </span>
        <span className="brand-sub">Öz-yansıtma asistanı</span>
      </div>
    </div>
  )
}
