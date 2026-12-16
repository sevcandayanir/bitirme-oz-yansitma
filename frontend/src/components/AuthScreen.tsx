import { useState, type FormEvent } from 'react'
import { CONSENTS, login, register } from '../api/auth'
import { Brand } from './Logo'

type Props = { onAuthenticated: (token: string, isNewUser: boolean) => void }

export function AuthScreen({ onAuthenticated }: Props) {
  const [mode, setMode] = useState<'login' | 'register'>('register')
  const [nickname, setNickname] = useState('')
  const [password, setPassword] = useState('')
  const [accepted, setAccepted] = useState<string[]>([])
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const allAccepted = CONSENTS.every((c) => accepted.includes(c.type))
  const canSubmit = nickname && password && (mode === 'login' || allAccepted) && !busy

  const toggle = (type: string) =>
    setAccepted((prev) => (prev.includes(type) ? prev.filter((t) => t !== type) : [...prev, type]))

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const action = mode === 'register' ? register : login
      onAuthenticated(await action(nickname.trim(), password), mode === 'register')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Bir hata oluştu.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="page auth">
      <Brand size={44} />
      <h1>Kendinle baş başa, düşünerek.</h1>
      <p className="lead">
        Düşüncelerini ve duygularını keşfetmene yardımcı olan bir yapay zekâ asistanı. Gerçek adını
        vermen gerekmez; bir takma ad yeterli.
      </p>

      <ul className="pillars">
        <li>Düşündüren sorular</li>
        <li>Tanı koymaz, yargılamaz</li>
        <li>Takma adla kullanılır</li>
      </ul>

      <div className="tabs" role="tablist">
        <button role="tab" aria-selected={mode === 'register'} onClick={() => setMode('register')}>
          Kayıt ol
        </button>
        <button role="tab" aria-selected={mode === 'login'} onClick={() => setMode('login')}>
          Giriş yap
        </button>
      </div>

      <form className="card" onSubmit={submit}>
        <label>
          Takma ad
          <input
            value={nickname}
            onChange={(e) => setNickname(e.target.value)}
            autoComplete="username"
            required
          />
        </label>
        <label>
          Parola {mode === 'register' && <span className="hint">(en az 8 karakter)</span>}
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete={mode === 'register' ? 'new-password' : 'current-password'}
            required
          />
        </label>

        {mode === 'register' && (
          <fieldset className="consents">
            <legend>Devam etmek için lütfen okuyup onayla</legend>
            {CONSENTS.map((c) => (
              <label key={c.type} className="consent">
                <input
                  type="checkbox"
                  checked={accepted.includes(c.type)}
                  onChange={() => toggle(c.type)}
                />
                <span>{c.text}</span>
              </label>
            ))}
          </fieldset>
        )}

        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <button type="submit" className="primary" disabled={!canSubmit}>
          {busy ? 'Bekleyin…' : mode === 'register' ? 'Kayıt ol' : 'Giriş yap'}
        </button>
      </form>
    </main>
  )
}
