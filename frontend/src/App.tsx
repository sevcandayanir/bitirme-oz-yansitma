import { useEffect, useState } from 'react'
import { fetchHealth } from './api/health'

type State = 'loading' | 'ok' | 'error'

const labels: Record<State, string> = {
  loading: 'Backend kontrol ediliyor…',
  ok: 'Backend çalışıyor',
  error: 'Backend’e ulaşılamadı',
}

function App() {
  const [state, setState] = useState<State>('loading')

  useEffect(() => {
    fetchHealth()
      .then((health) => setState(health.status === 'ok' ? 'ok' : 'error'))
      .catch(() => setState('error'))
  }, [])

  return (
    <main className="page">
      <h1>Öz-Yansıtma ve Rehberlik Sistemi</h1>
      <p className="note">
        Bu sistem bir psikolog veya terapist değildir; tanı ve tedavi sunmaz. Acil bir durumda
        112’yi arayın.
      </p>
      <p className={`status status-${state}`} role="status">
        {labels[state]}
      </p>
    </main>
  )
}

export default App
