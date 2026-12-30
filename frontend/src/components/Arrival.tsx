import { useEffect } from 'react'
import { Scene } from './Scene'

// "Giriş yap"a basınca bir kez oynayan 3 saniyelik geçiş. Sohbet bu sırada altta yüklenir.
// Dokunarak atlanamaz (Sevcan'ın kararı).
const DURATION_MS = 3000

export function Arrival({ onDone }: { onDone: () => void }) {
  useEffect(() => {
    const timer = window.setTimeout(onDone, DURATION_MS)
    return () => window.clearTimeout(timer)
  }, [onDone])

  return (
    <div className="arrival" aria-hidden="true">
      <Scene meeting />
    </div>
  )
}
